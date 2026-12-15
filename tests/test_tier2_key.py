"""Synthetic paper plot, no book data, external services, font files or actual signoff."""
from importlib.util import find_spec
from io import BytesIO
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from booktranslate.guardrails import parse_rules
from booktranslate.import_gmhs import import_batch
from booktranslate.pipeline import assess
from booktranslate.source_crop import capture
from booktranslate.storage import decode, digest, encode
from booktranslate.tier2_key import _align, _plan, build

FONT = Path(os.environ.get("MEDLOOM_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"))
RULES = encode(dict(traps=[dict(hard_forbidden=["forbidden"], context_warn=["xanh"])]))
ART = [10, 10, 250, 130]
CAP = dict(id="plot", kind="caption", text="Graph of lines.", translation="Đồ thị đường.",
           page=1, bbox=[10, 140, 250, 172])
LABELS = [dict(id="length", role="axis", text_en="Length -5 mm", bbox=[25, 33, 113, 53]),
          dict(id="line", role="legend", text_en="Blue line", bbox=[77, 48, 140, 69])]
KEY = [dict(id="length", text_en="Length -5 mm", text_vi="Chiều dài -5 mm"),
       dict(id="line", text_en="Blue line", text_vi="Đường xanh")]


class Contract(unittest.TestCase):
    def align(self, labels=LABELS, key=KEY):
        return _align(CAP, labels, key, ART, {"plot"}, parse_rules(RULES))

    def test_overlap_and_warning(self):
        rows, flags = self.align()
        self.assertEqual([r["id"] for r in rows], ["plot", "length", "line"])
        self.assertEqual([f["code"] for f in flags], ["context_warn"])

    def test_complete_ordered_labels(self):
        for key in (KEY[:1], KEY[::-1], KEY*2, [KEY[0], KEY[0]],
                    [KEY[0], dict(KEY[1], text_en="Red line")],
                    [KEY[0], dict(KEY[1], redact_bbox=ART)]):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.align(key=key)
        for bad in (dict(id="plot"), dict(role="redact"), dict(bbox=[5, 5, 120, 120]),
                    dict(bbox=[True, 35, 140, 44])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.align([dict(LABELS[0], **bad), LABELS[1]])
        with self.assertRaises(ValueError):
            self.align([LABELS[0]]*2, [KEY[0]]*2)

    def test_numbers_signs_units_and_glossary(self):
        for text in ("Chiều dài +5 mm", "Chiều dài -5 cm", "Chiều dài -6 mm", "Length -5 mm",
                     "forbidden -5 mm", "<b>Chiều dài -5 mm</b>", "Chiều dài -5 mm||SPLIT||"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.align(key=[dict(KEY[0], text_vi=text), KEY[1]])
        for before, after in (("Rate m/s", "Tốc độ m s"), ("X+", "X-"), ("X ≤ Y", "X ≥ Y"),
                              ("X₁", "X1"), ("X²", "X₂"),
                              ("Length 5 to 8", "Chiều dài 8 đến 5")):
            with self.subTest(before=before), self.assertRaises(ValueError):
                self.align([dict(LABELS[0], text_en=before)],
                           [dict(KEY[0], text_en=before, text_vi=after)])

    def test_preserve_arrow_direction_order_and_numeric_anchors(self):
        for en, vi in (("Blue line ↑", "Đường xanh"), ("Blue line ↑", "Đường xanh ↓"),
                       ("Blue line ↗", "Đường xanh ↘"), ("Blue line ⇄", "Đường xanh ⇆"),
                       ("Blue line ↑ ↓", "Đường xanh ↓ ↑"), ("Blue line ↑", "Đường xanh ↑ ↑"),
                       ("5 mm ↑ 8 mm", "↑ 5 mm 8 mm"), ("5 mm ↑ 8 mm", "5 mm 8 mm ↑"),
                       ("Blue line 🠉", "Đường xanh 🠋"), ("Blue line ⃗", "Đường xanh"),
                       ("A⃗ B", "A B⃗")):
            with self.subTest(en=en, vi=vi), self.assertRaisesRegex(ValueError, "changed.*arrows"):
                self.align([dict(LABELS[0], text_en=en)],
                           [dict(KEY[0], text_en=en, text_vi=vi)])
        for en, vi in (("Blue line ↑", "Đường xanh ↑"), ("5 mm ↑ 8 mm ↓", "5 mm ↑ 8 mm ↓"),
                       ("Blue line ->", "Đường xanh ->"), ("Blue line ↕", "Đường xanh ↕")):
            with self.subTest(en=en, vi=vi):
                self.assertEqual(self.align([dict(LABELS[0], text_en=en)],
                                           [dict(KEY[0], text_en=en, text_vi=vi)])[0][1]["translation"],
                                 f"{en} : {vi}")

    def test_preserve_nonstandard_comparisons_and_directional_glyphs(self):
        for en, vi in (("X ≪ Y", "X ≫ Y"), ("X ≦ Y", "X ≧ Y"), ("X ≲ Y", "X ≳ Y"),
                       ("X ⩽ Y", "X ⩾ Y"), ("X ↑ Y", "X ↑̸ Y"), ("X ▲ Y", "X ▼ Y"),
                       ("0 X ⊕ Y", "X ⊕ 0 Y"), ("X ⟂ Y", "X ∥ Y")):
            with self.subTest(en=en, vi=vi), self.assertRaises(ValueError):
                self.align([dict(LABELS[0], text_en=en)], [dict(KEY[0], text_en=en, text_vi=vi)])
        self.align([dict(LABELS[0], text_en="Blue line <= X")],
                   [dict(KEY[0], text_en="Blue line <= X", text_vi="Đường xanh ≤ X")])

    def test_no_key_over_other_ink(self):
        page = dict(figures={"plot": {"bbox": ART}}, boxes={"plot": [CAP["bbox"]]},
                    size=[300, 400])
        for box in (ART, CAP["bbox"], [10, 199, 250, 290], [40, 200, 299, 450]):
            with self.subTest(box=box), self.assertRaises(ValueError):
                _plan(page, ART, CAP, box, "original",
                      {"t": dict(page=1, bbox=[10, 260, 250, 390])})


def fixture(root, tier1=False, changed=False, signals=None, link=None):
    from reportlab.pdfgen.canvas import Canvas
    from PIL import Image
    buf = BytesIO()
    c = Canvas(buf, pagesize=(300, 400), invariant=1)
    c.setStrokeColorRGB(.1, .4, .8)
    c.setLineWidth(2)
    c.line(20, 362, 190, 303)
    c.drawString(26, 354, LABELS[0]["text_en"])
    labels, keys = LABELS, KEY
    if signals:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        pdfmetrics.registerFont(TTFont("Synthetic Plot", str(FONT)))
        c.setFont("Synthetic Plot", 12)
        en, vi = signals
        labels = [LABELS[0], dict(LABELS[1], text_en=f"Blue line {en}")]
        keys = [KEY[0], dict(KEY[1], text_en=labels[1]["text_en"], text_vi=f"Đường xanh {vi}")]
    c.drawString(78, 340, labels[1]["text_en"])
    c.drawString(12, 245, CAP["text"])
    if link:
        c.linkURL("https://example.invalid/", link, thickness=0)
    c.save()
    raw = buf.getvalue()
    (root/"input.pdf").write_bytes(raw)
    png, receipt = capture(raw, digest(raw), 1, ART, 360, allow_outside_links=bool(link))
    assets = root/"images"
    assets.mkdir()
    (assets/"plot.png").write_bytes(png)
    if changed:
        with Image.open(BytesIO(png)) as img:
            img.putpixel((0, 0), (0, 0, 0))
            img.save(assets/"plot.png")
    common = dict(image="assets/plot.png", kind="figure_caption", en=CAP["text"])
    unit = dict(common, uid="plot", vi=CAP["translation"], page=1)
    region = dict(common, id="plot", bbox=CAP["bbox"], graphic_bbox=ART)
    if tier1:
        unit["tier1_axis_candidates"] = region["tier1_axis_candidates"] = [
            dict(bbox=LABELS[0]["bbox"], text_en=LABELS[0]["text_en"])]
        unit["tier1_axis_vi"] = [dict(bbox=LABELS[0]["bbox"], text_vi=KEY[0]["text_vi"])]
    page = dict(page_num_1based=1, width=300, height=400, regions=[region], book_page=2)
    (root/"batch.json").write_bytes(encode(dict(pages_1based=[1], units=[unit])))
    (root/"layout.json").write_bytes(encode(dict(pages=[page])))
    target = root/"paper"
    import_batch(root/"batch.json", root/"layout.json", assets, target, "paper", "c1", "Đồ thị")
    (target/"glossary_rules.json").write_bytes(RULES)
    (target/"GLOSSARY.md").write_bytes(b"line: duong")
    project = target/"project.json"
    key = encode(dict(schema=1, figure="plot", labels=keys))
    (root/"key.json").write_bytes(key)
    src = dict(schema=1, figure="plot", tier=2, policy="overlapping_graph", crop=receipt,
               reason="Line crosses source glyphs.", observed_labels=2, unresolved=[],
               key_bbox=[10, 185, 260, 320], labels=labels, prepared_by="Translator",
               reviewer="Source checker", checked_inseparable=True, checked_inventory=True,
               checked_glossary=True, checked_key_space=True,
               assessment_sha256=assess(project).report["fingerprint"],
               glossary_sha256=digest(b"line: duong"), key_sha256=digest(key))
    (root/"scope.json").write_bytes(encode(src))
    return dict(project=project, source_pdf=root/"input.pdf", scope=root/"scope.json",
                expected=digest(encode(src)), key=root/"key.json", font=FONT, out=root/"proof")


@unittest.skipUnless(all(find_spec(k) for k in ("PIL", "reportlab", "pypdf", "pypdfium2"))
                     and FONT.is_file(), "install optional PDF stack and choose a TTF")
class Proof(unittest.TestCase):
    def folder(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_real_pair_and_separate_review(self):
        from pypdf import PdfReader
        root = self.folder()
        opts = fixture(root)
        receipt = build(**opts)
        self.assertEqual(receipt["status"], "needs_visual_review")
        self.assertFalse(receipt["book_approved"])
        form = decode((opts["out"]/"tier2-review.json").read_bytes())
        for mode in ("original", "reflow"):
            raw = (opts["out"]/f"tier2-{mode}.pdf").read_bytes()
            self.assertEqual(digest(raw), form["proofs"][mode]["sha256"])
            page = PdfReader(BytesIO(raw)).pages[0]
            self.assertIn("Blue line : Đường xanh", page.extract_text())
            self.assertEqual(digest(page.images[0].image.tobytes()), receipt["crop"]["rgb_sha256"])
            self.assertEqual(form["checked"][mode], dict(plot=False, line=False, length=False))
            form["checked"][mode] = dict(plot=True, line=True, length=True)
            form["checked_unchanged_art"][mode] = True
        form.update(reviewer="Appearance checker", checked_warnings=True)
        opts.update(review=opts["out"]/"checked.json", out=root/"evidence")
        for change in (dict(reviewer="Source-checker"), dict(reviewer="TRANSLATOR"),
                       dict(checked_warnings=1), dict(checked={}), dict(checked_unchanged_art={}),
                       dict(proofs={}), dict(label_ids=["line", "length"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                raw = encode(dict(form, **change))
                opts["review"].write_bytes(raw)
                build(**opts, review_pin=digest(raw))
            self.assertFalse(opts["out"].exists())
        opts["review"].write_bytes(encode(form))
        for stem in ("original", "reflow"):
            path = opts["review"].parent/f"tier2-{stem}.pdf"
            original = path.read_bytes()
            path.write_bytes(original+b" ")
            with self.subTest(stem=stem), self.assertRaisesRegex(ValueError, "reviewed PDF changed"):
                build(**opts, review_pin=digest(encode(form)))
            self.assertFalse(opts["out"].exists())
            path.write_bytes(original)
        result = build(**opts, review_pin=digest(encode(form)))
        self.assertEqual(result["status"], "region_checked")
        self.assertFalse(result["book_approved"])
        self.assertEqual(receipt["proofs"], result["proofs"])

    def test_preserve_arrows_in_both_rendered_keys(self):
        from pypdf import PdfReader
        opts = fixture(self.folder(), signals=("↑ ↓", "↑ ↓"))
        receipt = build(**opts)
        for mode in ("original", "reflow"):
            raw = (opts["out"]/f"tier2-{mode}.pdf").read_bytes()
            page = PdfReader(BytesIO(raw)).pages[0]
            self.assertIn("Blue line ↑ ↓ : Đường xanh ↑ ↓", page.extract_text())
            self.assertEqual(digest(page.images[0].image.tobytes()), receipt["crop"]["rgb_sha256"])

    def test_linked_crop_replayed_in_region_only_never_over_caption_or_key(self):
        from booktranslate.tier2_pages import _source_space
        opts = fixture(self.folder(), link=(15, 10, 35, 20))
        receipt = build(**opts)
        self.assertEqual(receipt["status"], "needs_visual_review")
        self.assertIs(receipt["book_approved"], False)
        with self.assertRaisesRegex(ValueError, "region-only"):
            _source_space(opts["source_pdf"].read_bytes(), {}, receipt)
        src = decode(opts["scope"].read_bytes())
        src["crop"]["outside_links"]["boxes_pt"][0][1] -= 1
        src["crop"]["outside_links_sha256"] = digest(encode(src["crop"]["outside_links"]))
        opts["scope"].write_bytes(encode(src))
        opts.update(expected=digest(encode(src)), out=opts["out"].with_name("stale"))
        with self.assertRaisesRegex(ValueError, "wrong receipt"):
            build(**opts)
        self.assertFalse(opts["out"].exists())
        for link in ((15, 240, 35, 250), (15, 110, 35, 120)):
            opts = fixture(self.folder(), link=link)
            with self.subTest(link=link), self.assertRaisesRegex(ValueError, "link touches"):
                build(**opts)
            self.assertFalse(opts["out"].exists())

    def test_source_crop_cli_float_coordinates_match_gmhs_integers(self):
        root = self.folder()
        opts = fixture(root)
        scope = decode(opts["scope"].read_bytes())
        subprocess.run([sys.executable, "-B", "-m", "booktranslate.source_crop",
                        str(opts["source_pdf"]), "--expected", scope["crop"]["source_pdf_sha256"],
                        "--page", "1", "--dpi", "360", "--bbox", "10", "10", "250", "130",
                        "--out", str(root/"cropped")], check=True, capture_output=True, timeout=20)
        scope["crop"] = decode((root/"cropped"/"crop-receipt.json").read_bytes())
        self.assertIs(type(scope["crop"]["bbox_pt"][0]), float)
        opts["scope"].write_bytes(encode(scope))
        opts["expected"] = digest(encode(scope))
        result = self.cli(opts)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(decode((opts["out"]/"tier2-receipt.json").read_bytes())["status"],
                         "needs_visual_review")

    def cli(self, opts):
        args = [sys.executable, "-B", "-m", "booktranslate.tier2_key", str(opts["project"])]
        for name, value in opts.items():
            if name != "project":
                args.extend(["--"+name.replace("_", "-"), str(value)])
        return subprocess.run(args, capture_output=True, timeout=30)

    def test_cli_blocks_changed_combining_arrow_and_direction_marker(self):
        for en, vi in (("X ↑ Y", "X ↑̸ Y"), ("X ▲ Y", "X ▼ Y")):
            with self.subTest(en=en, vi=vi):
                opts = fixture(self.folder(), signals=(en, vi))
                result = self.cli(opts)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(b"changed arrows, math glyphs or numeric anchors", result.stderr)
                self.assertFalse(opts["out"].exists())

    def test_no_downgrade_or_pixel_edits(self):
        for flag, error in (("tier1", "never downgrade Tier 1"), ("changed", "changed source plate")):
            opts = fixture(self.folder(), **{flag: True})
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, error):
                build(**opts)
            self.assertFalse(opts["out"].exists())

    def test_pins_classification_and_geometry(self):
        opts = fixture(self.folder())
        src = decode(opts["scope"].read_bytes())
        for change in (dict(tier=True), dict(policy="unsupported_vector"), dict(policy="tier1"),
                       dict(reason=""), dict(observed_labels=True), dict(unresolved=["legend"]),
                       dict(checked_inseparable=1), dict(checked_inventory=False),
                       dict(reviewer="Trans_lator"), dict(assessment_sha256="0"*64),
                       dict(glossary_sha256="0"*64), dict(key_sha256="0"*64), dict(key_bbox=ART),
                       dict(key_bbox=[10, 185, 16, 192]), dict(labels=LABELS[:1]),
                       *(dict(crop=dict(src["crop"], **x)) for x in
                         (dict(pdf_page=2), dict(pdf_page=True), dict(dpi=299),
                          dict(size_px=[1200.0, 600]), dict(bbox_pt=[12, 10, 250, 130]),
                          dict(source_pdf_sha256="0"*64), dict(rgb_sha256="0"*64)))):
            raw = encode(dict(src, **change))
            opts["scope"].write_bytes(raw)
            with self.subTest(change=change), self.assertRaises(ValueError):
                build(**dict(opts, expected=digest(raw)))
            self.assertFalse(opts["out"].exists())
        with self.assertRaisesRegex(ValueError, "independent SHA"):
            build(**opts)
