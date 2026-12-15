"""Neutral paper labels only. Never tests any real book."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO, StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import unicodedata
from unittest.mock import patch

from booktranslate.import_gmhs import import_batch
from booktranslate.label_masks import check, preview as raster
from booktranslate.storage import decode, digest, encode
from booktranslate.vector_labels import _symbol_evidence, main, preview

FONT = Path(os.environ.get("MEDLOOM_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"))


def paper(root, defect="", arrow=None):
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas
    import pypdfium2 as pdfium

    root.mkdir(exist_ok=True)
    labels = [
        ("Front", "Mặt\ntrước", 90, [0, -1], [18, 61, 43, 89], 35, 313),
        ("Back", "Mặt sau", 270, [0, 1], [215, 26, 228, 65], 218, 366),
        ("Paper", "Giấy", 0, [1, 0], [84, 57, 117, 72], 87, 333),
    ]
    if arrow:
        en, vi = arrow
        labels[0] = (en, vi, 90, [0, -1], [24, 57 if len(en) <= 3 else 48, 40, 91], 35, 313)
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont("NeutralArrows", str(FONT)))
    if defect == "oversize":
        labels[2][4][:] = [70, 45, 170, 84]
    buf = BytesIO()
    size = (300.13, 400.19) if defect == "fractional" else (300, 400)
    c = Canvas(buf, pagesize=size, invariant=1)
    c.drawString(20, 385, "Another page")
    c.showPage()
    if defect == "gradient":
        c.saveState()
        c.rect(70, 317, 100, 31, fill=0, stroke=0)
        c.linearGradient(80, 300, 162, 343, ((0.8, 0.8, 0.8), (1, 1, 1)))
        c.restoreState()
    c.setFont("Helvetica", 10)
    for en, _, angle, _, _, left, baseline in labels:
        if defect == "missing" and en == "Paper":
            continue
        c.saveState()
        if defect == "line" and en == "Paper":
            c.line(74, 337, 140, 337)
        if defect == "dot" and en == "Paper":
            c.setFillColorRGB(1, 0, 0)
            c.circle(115, 334, 1, fill=1, stroke=0)
            c.setFillColorRGB(0, 0, 0)
        if defect == "clip" and en == "Paper":
            clip = c.beginPath()
            clip.rect(86, 329, 12, 11)
            c.clipPath(clip, stroke=0, fill=0)
        if defect == "colored":
            c.setFillColorRGB(.2, .2, .3)
        if defect == "ambiguous" and en == "Paper":
            c.drawString(left, baseline-9, en)
        c.translate(left, baseline)
        c.rotate(angle)
        if arrow and angle == 90:
            c.setFont("NeutralArrows", 10)
        c.drawString(0, 0, en)
        c.restoreState()
    if defect == "unmapped":
        c.drawString(60, 290, "Not in label inventory")
    c.setLineWidth(.5)
    c.line(17, 288, 17, 386)  # Black protected line just outside first mask.
    c.setFillColorRGB(0, .35, .7)
    c.circle(133, 374, 12, fill=1, stroke=0)
    c.drawImage(ImageReader(Image.new("RGB", (20, 20), "yellow")), 172, 295, 20, 20)
    c.drawString(14, 246, "External caption")
    c.showPage()
    c.save()
    raw = buf.getvalue()
    (root / "source.pdf").write_bytes(raw)
    doc = pdfium.PdfDocument(raw)
    page = doc[1]
    if defect == "fractional":
        # This page spans 1501 x 2001 pixels. Direct crop only: hinting can
        # differ from full-page-then-clip on non-integral page dimensions.
        bmp = page.render(scale=5, crop=(9.9, 270.1, 50.1, 9.9), draw_annots=False)
        rgb = bmp.to_pil().convert("RGB")
    else:
        bmp = page.render(scale=5, draw_annots=False)
        rgb = bmp.to_pil().convert("RGB").crop((50, 50, 1250, 650))
    bmp.close()
    doc.close()
    if defect == "changed":
        rgb.putpixel((10, 10), (0, 0, 0))
    assets = root / "images"
    assets.mkdir()
    rgb.save(assets / "paper.png")
    candidates = [dict(text_en=s, dir=d, bbox=box, size=10)
                  for s, _, _, d, box, _, _ in labels]
    targets = [dict(text_vi=t, dir=d, bbox=box, pad=0, size_vi=8)
               for _, t, _, d, box, _, _ in labels]
    if defect == "wrong":
        candidates[0]["text_en"] = "Other"
    if defect == "reversed":
        candidates[1]["dir"] = targets[1]["dir"] = [0, -1]
    if defect == "signal":
        targets[0]["text_vi"] = "Mặt+"
    if defect == "overflow":
        targets[2]["text_vi"] = "Mặt" * 70
    graphic = dict(kind="figure_caption", image="assets/paper.png", en="Paper.",
                   tier1_axis_candidates=candidates)
    caption = dict(graphic, page=2, uid="model", vi="Giấy.", tier1_axis_vi=targets)
    region = dict(graphic, id="model", bbox=[10, 140, 250, 169],
                  graphic_bbox=[10, 10, 250, 130])
    batch = dict(pages_1based=[2], units=[caption])
    layout = dict(pages=[dict(page_num_1based=2, width=size[0], height=size[1], regions=[region])])
    (root/"layout.json").write_bytes(encode(layout))
    (root/"batch.json").write_bytes(encode(batch))
    dest = root/"gmhs"
    import_batch(root/"batch.json", root/"layout.json", assets, dest, "paper", "c2", "Giấy")
    (dest/"glossary_rules.json").write_bytes(encode({"traps":[{"hard_forbidden":["forbidden"]}]}))
    return dest/"project.json", raw


class DirectionSymbols(unittest.TestCase):
    def test_preserves_explicit_glyphs_nfd_and_existing_aliases(self):
        a = _symbol_evidence("Hẹp↑>=≤⇀↓↑")
        b = _symbol_evidence(unicodedata.normalize("NFD", "Hẹp↑≥≤⇀↓↑"))
        self.assertEqual(a, b)
        self.assertEqual([g[0] for g in a[0]], ["↑", "≥", "≤", "⇀", "↓", "↑"])
        self.assertEqual(_symbol_evidence("a\u20d7 −2\u202fmm"),
                         _symbol_evidence("a\u20d7 -2 mm"))

    def test_holds_unknown_relations_symbol_modifiers_and_numeric_anchor_swaps(self):
        for original, changed in (("↑↑", "⇑"), ("▲", "▼"), ("↑", "↑\u0338"),
                                  ("⊂", "⊃"), ("≤", "≰"), ("≪", "≫"),
                                  ("⩽", "⩾"), ("↾", "⇂"), ("x\u20d7", "y\u20d7"),
                                  ("x\u0338", "x"), ("a->b", "a<-b"),
                                  ("2 mm↑ 3 mm", "2 mm 3 mm↑")):
            with self.subTest(original=original, changed=changed):
                self.assertNotEqual(_symbol_evidence(original), _symbol_evidence(changed))


@unittest.skipUnless(all(find_spec(k) for k in ("PIL", "pypdfium2", "pypdf", "reportlab"))
                     and FONT.is_file(), "install optional PDFium stack and choose a TTF")
class Isolation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project, self.raw = paper(self.root)
        self.args = [str(self.project), "--source", str(self.root/"source.pdf"),
                     "--expected", digest(self.raw), "--font", str(FONT),
                     "--figure", "model", "--dpi", "360"]

    def call(self, args):
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            return main(self.args + args)

    def test_real_three_directions_labels_protected_line_and_outside_pixels(self):
        from PIL import Image, ImageChops
        with self.assertRaisesRegex(ValueError, "uncertain ink"):
            raster(self.project, "model", FONT)
        folder = self.root / "trial"
        self.assertEqual(self.call(["--out", str(folder)]), 0)
        form = decode((folder/"review.json").read_bytes())
        self.assertEqual(form["source_layer"]["pdf_sha256"], digest(self.raw))
        self.assertEqual([x["ccw"] for x in form["labels"].values()], [90, 270, 0])
        with Image.open(folder/"original.png") as src:
            for plate in ("candidate", "underlay"):
                with Image.open(folder/f"{plate}.png") as out:
                    difference = ImageChops.difference(src, out)
                    for evidence in form["labels"].values():
                        box = tuple(evidence["mask_px"])
                        self.assertTrue(difference.crop(box).getbbox())
                        self.assertGreater(evidence["antialiased_pixels"], 10)
                        difference.paste((0, 0, 0), box)
                    self.assertIsNone(difference.getbbox())
        with Image.open(folder/"edit-mask.png") as mask, Image.open(folder/"original.png") as src, \
                Image.open(folder/"candidate.png") as candidate:
            delta = ImageChops.difference(src, candidate)
            self.assertIsNone(ImageChops.multiply(delta.convert("L"), ImageChops.invert(mask)).getbbox())
            self.assertEqual(mask.histogram()[255], sum(v["edit_pixels"] for v in form["labels"].values()))
        self.assertEqual((self.root/"source.pdf").read_bytes(), self.raw)
        form.update(prepared_by="Maker", reviewer="Reader")
        for x in form["labels"].values():
            x.update(ink_only=True, direction_and_text_checked=True)
        review = self.root/"reviewed.json"
        review.write_bytes(encode(form))
        out = self.root/"recorded"
        review_args = ["--review", str(review), "--preview", str(folder), "--out", str(out)]
        self.assertEqual(self.call(review_args), 2)
        self.assertEqual(self.call(review_args + ["--review-pin", "0"*64]), 2)
        self.assertFalse(out.exists())
        self.assertEqual(self.call(review_args + ["--review-pin", digest(review.read_bytes())]), 0)
        status = decode((out/"mask-receipt.json").read_bytes())["status"]
        self.assertEqual(status, "mask_review_recorded_only")

    def test_wrong_source_hash_dpi_and_incomplete_witness(self):
        args = (self.project, "model", FONT, self.raw)
        for pin, dpi in (("a"*64, 360), (digest(self.raw), 72), (digest(self.raw), 400)):
            with self.subTest(dpi=dpi), self.assertRaises(ValueError):
                preview(*args, pin, dpi)
        images, form = preview(*args, digest(self.raw), 360)
        folder = self.root/"verified"
        folder.mkdir()
        for name, blob in images.items():
            (folder/name).write_bytes(blob)
        signed = deepcopy(form)
        signed.update(prepared_by="A", reviewer="B")
        for row in signed["labels"].values():
            row.update(ink_only=True, direction_and_text_checked=True)
        reviewed = self.root/"other.json"
        for patching in (dict(source_layer={}), dict(reviewer="A"), dict(labels={}),
                         dict(purpose="mask_preview_only")):
            reviewed.write_bytes(encode(dict(signed, **patching)))
            with self.assertRaises(ValueError):
                check(images, form, folder, reviewed)
        reviewed.write_bytes(encode(signed))
        (folder/"glyphs.png").write_bytes(images["candidate.png"])
        with self.assertRaises(ValueError):
            check(images, form, folder, reviewed)

    def test_ambiguous_or_non_glyph_marks_or_changed_direction_hold(self):
        for defect in ("line", "gradient", "dot", "clip", "oversize", "ambiguous", "colored", "wrong",
                       "missing", "unmapped", "reversed", "changed", "signal", "overflow"):
            with self.subTest(defect=defect):
                project, raw = paper(self.root/defect, defect)
                with self.assertRaises(ValueError):
                    preview(project, "model", FONT, raw, digest(raw), 360)

    def test_real_rotated_arrows_keep_direction_count_and_order(self):
        retained = [("Up↑", "Lên↑"), ("Up↑↓", unicodedata.normalize("NFD", "Lên↑↓")),
                    ("Up▲", "Lên▲"), ("Up⊂", "Lên⊂")]
        rejected = [("Up↑", "Lên↓"), ("Up↑", "Lên"), ("Up", "Lên↑"),
                    ("Up↑↓", "Lên↓↑"), ("Up↑", "Lên↑↑"), ("Up↑≥", "Lên≥↑"), ("Up▲", "Lên▼"),
                    ("Up↑", "Lên↑\u0338"), ("Up⊂", "Lên⊃")]
        for i, (en, vi) in enumerate(retained + rejected):
            with self.subTest(en=en, vi=vi):
                case = self.root / f"arrows-{i}"
                project, raw = paper(case, arrow=(en, vi))
                output = case / "proof"
                args = [str(project), "--figure", "model", "--font", str(FONT),
                        "--source", str(case/"source.pdf"), "--expected", digest(raw),
                        "--dpi", "360", "--out", str(output)]
                err = StringIO()
                with redirect_stderr(err), redirect_stdout(StringIO()):
                    rc = main(args)
                if i < len(retained):
                    self.assertEqual(rc, 0, err.getvalue())
                    form = decode((output/"review.json").read_bytes())
                    row = form["labels"]["model-label-1"]
                    self.assertEqual(row["ccw"], 90)
                    self.assertGreater(row["antialiased_pixels"], 10)
                else:
                    self.assertEqual(rc, 2, err.getvalue())
                    self.assertIn("changed ordered direction marks", err.getvalue())
                    self.assertFalse(output.exists())
                self.assertEqual((case/"source.pdf").read_bytes(), raw)

    def test_fractional_page_dimensions_direct_render_oracle(self):
        project, raw = paper(self.root/"fractional", "fractional")
        images, form = preview(project, "model", FONT, raw, digest(raw), 360)
        self.assertEqual(form["source_layer"]["size_pt"], [300.13, 400.19])
        self.assertEqual(images["original.png"], (self.root/"fractional/images/paper.png").read_bytes())
        if find_spec("booktranslate.source_crop"):
            from booktranslate.source_crop import capture
            crop, receipt = capture(raw, digest(raw), 2, [10, 10, 250, 130], 360)
            self.assertEqual(crop, images["original.png"])
            self.assertEqual(receipt["page_size_pt"], form["source_layer"]["size_pt"])

    def test_unavailable_renderer_is_not_downgraded(self):
        import pypdfium2 as engine
        with patch.object(engine.raw, "FPDFPageObj_SetIsActive", return_value=False):
            out = self.root/"held"
            self.assertEqual(self.call(["--out", str(out)]), 2)
            self.assertFalse(out.exists())
