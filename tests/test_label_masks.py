"""Neutral measurements only. No source books or fonts in this repository."""
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
import importlib.util
from io import BytesIO, StringIO
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from booktranslate.import_gmhs import import_batch
from booktranslate.label_masks import _measure, _orientation, _visual_marks, check, main, preview
from booktranslate.storage import decode, digest, encode

FONT = Path(os.environ.get("MEDLOOM_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"))


def objects():
    labels = [("Front", "Mặt\ntrước", [0, -1], [16, 16, 52, 126]),
              ("Back", "Mặt sau", [0, 1], [201, 16, 244, 126]),
              ("Blue paper", "Giấy\nxanh", [1, 0], [68, 47, 195, 90])]
    cand = [dict(bbox=b, text_en=s, dir=d, size=8) for s, _, d, b in labels]
    vi = [dict(bbox=b, text_vi=v, dir=d, pad=0) for _, v, d, b in labels]
    asset = "assets/model.png"
    graphic = dict(id="model", kind="figure_caption", image=asset, en="A paper model.",
                   bbox=[10, 140, 250, 166], graphic_bbox=[10, 10, 250, 130],
                   tier1_axis_candidates=cand)
    caption = dict(uid="model", kind="figure_caption", image=asset, page=8,
                   en=graphic["en"], vi="Mô hình giấy.", tier1_axis_candidates=cand,
                   tier1_axis_vi=vi)
    page = dict(page_num_1based=8, width=300, height=400, regions=[graphic])
    return dict(pages_1based=[8], units=[caption]), dict(pages=[page])


class Mapping(unittest.TestCase):
    def test_wrong_or_diagonal_angles(self):
        for axis in (dict(dir=[0, True]), dict(dir=[0, 1], angle=90),
                     dict(dir=[0.7, -0.7]), dict(angle=180), dict(dir="up")):
            with self.subTest(axis=axis), self.assertRaises(ValueError):
                _orientation(axis)
        self.assertEqual(_orientation(dict(dir=[0.0, 1.0], angle=-90)), 270)

    def test_marks_use_exact_order_and_explicit_aliases(self):
        self.assertEqual(_visual_marks("≥ X <= Y != Z ≈ X−Y W- X+"),
                         ["≥", "≤", "≠", "≈", "-", "-", "+"])
        self.assertEqual(_visual_marks("X >= Y ＜＝ Z ！＝ W ~ V ＋ X－"),
                         ["≥", "≤", "≠", "≈", "+", "-"])
        self.assertEqual(_visual_marks("Cross-section, mid-range, Mặt cắt"), [])
        self.assertEqual(_visual_marks("X⁺ X₋ X⁼"), ["⁺", "₋", "⁼"])
        self.assertEqual(_visual_marks("X-Y 5-10"), ["-", "-"])

    def test_mask_must_bind_to_original_measurement(self):
        batch, _ = objects()
        unit = batch["units"][0]
        source = unit["tier1_axis_candidates"][0]
        target = unit["tier1_axis_vi"][0]
        label = dict(id="L", text="Front", bbox=source["bbox"],
                     source_sha256="a"*64, translation_sha256="b"*64)
        for mutation in (dict(dir=[0, 1]), dict(pad=1), dict(redact_bbox=[16, 16, 55, 126]),
                         dict(fill="auto_vgrad"), dict(html_vi="<i>"), dict(size_vi=True)):
            side = dict(tier1_axis_candidates={"L": source}, tier1_axis_vi={"L": dict(target, **mutation)})
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                _measure(label, side, [], [10, 10, 250, 130], 5, 5)


def make_project(root, marker="none", edit=None, source_text=None):
    from PIL import Image, ImageDraw, ImageFont
    batch, layout = objects()
    if source_text is not None:
        batch["units"][0]["tier1_axis_candidates"][0]["text_en"] = source_text
    if edit:
        edit(batch["units"][0]["tier1_axis_vi"][0])
    assets = root / "images"
    assets.mkdir()
    image = Image.new("RGB", (1200, 600), "white")
    draw = ImageDraw.Draw(image)
    # Protected colored/monochrome strokes immediately outside the first box.
    draw.line((210, 5, 210, 588), fill="red")
    draw.line((29, 0, 29, 599), fill="black")
    draw.ellipse((450, 55, 540, 145), fill="blue")
    for candidate in batch["units"][0]["tier1_axis_candidates"]:
        glyph = Image.new("RGB", (170, 35), "white")
        paint = ImageDraw.Draw(glyph)
        paint.fontmode = "1"
        paint.text((1, 2), candidate["text_en"], font=ImageFont.truetype(str(FONT), 20), fill="black")
        dx, dy = candidate["dir"]
        image.paste(glyph.rotate(-dy * 90, expand=True), {
            (0, -1): (95, 150), (0, 1): (1010, 180), (1, 0): (480, 270)}[(dx, dy)])
    if marker == "color":
        draw.ellipse((110, 380, 140, 410), fill="red")
    if marker == "grey":
        draw.rectangle((110, 380, 140, 410), fill=(195, 195, 195))
    image.save(assets / "model.png")
    (root / "batch.json").write_bytes(encode(batch))
    (root / "layout.json").write_bytes(encode(layout))
    dest = root / "paper"
    import_batch(root/"batch.json", root/"layout.json", assets, dest, "paper", "c8", "Mẫu giấy")
    (dest/"glossary_rules.json").write_bytes(encode({"traps": [{"hard_forbidden": ["forbidden"]}]}))
    return dest / "project.json"


@unittest.skipUnless(all(importlib.util.find_spec(k) for k in ("PIL", "reportlab"))
                     and FONT.is_file(), "install optional image stack and choose a TTF")
class Plate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = make_project(self.root)
        self.before = (self.root/"paper/assets/model.png").read_bytes()
        self.folder = self.root/"trial"

    def test_cli_reads_bound_assets_and_preserves_controls(self):
        from PIL import Image, ImageChops
        args = [sys.executable, "-B", "-m", "booktranslate.label_masks", str(self.project),
                "--figure", "model", "--font", str(FONT)]
        subprocess.run(args + ["--out", str(self.folder)], check=True, capture_output=True)
        report = decode((self.folder/"review.json").read_bytes())
        self.assertEqual(report["page"], 8)
        self.assertEqual(report["asset_sha256"], digest(self.before))
        self.assertEqual(report["size"], [1200, 600])
        self.assertEqual((self.folder/"original.png").read_bytes(), self.before)
        labels = list(report["labels"].values())
        self.assertEqual([r["lines"] for r in labels], [2, 1, 2])
        self.assertEqual([r["ccw"] for r in labels], [90, 270, 0])
        self.assertEqual(labels[0]["affine"], [0, 1, 30, -1, 0, 579])
        self.assertEqual(labels[1]["affine"], [0, -1, 1169, 1, 0, 30])
        with Image.open(BytesIO(self.before)) as original, Image.open(self.folder/"candidate.png") as final:
            change = ImageChops.difference(original, final)
            for row in labels:
                box = tuple(row["mask_px"])
                self.assertTrue(change.crop(box).getbbox())
                change.paste((0, 0, 0), box)
                self.assertFalse(row["ink_only"])
                row.update(ink_only=True, direction_and_text_checked=True)
            self.assertFalse(change.getbbox())
        report.update(prepared_by="Maker", reviewer="Reviewer")
        approved = self.root/"examined.json"
        approved.write_bytes(encode(report))
        subprocess.run(args + ["--out", str(self.root/"record"), "--preview", str(self.folder),
                       "--review", str(approved)], check=True, capture_output=True)
        result = decode((self.root/"record/mask-receipt.json").read_bytes())
        self.assertEqual(result["status"], "mask_review_recorded_only")
        self.assertEqual((self.root/"paper/assets/model.png").read_bytes(), self.before)
        self.assertFalse(list(self.root.rglob("*.pdf")))

    def test_untrusted_stale_review_rejected(self):
        images, form = preview(self.project, "model", FONT)
        self.folder.mkdir()
        for name, data in images.items():
            (self.folder/name).write_bytes(data)
        review = self.root/"accepted.json"
        valid = deepcopy(form)
        valid.update(prepared_by="Maker", reviewer="Verifier")
        for label in valid["labels"].values():
            label.update(ink_only=True, direction_and_text_checked=True)
        for change in (dict(reviewer="MA-keR"), dict(fingerprint="a"*64),
                       dict(candidate_sha256="a"*64), dict(labels={}), dict(size=[600, 1200])):
            review.write_bytes(encode(dict(valid, **change)))
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(images, form, self.folder, review)
        for field, value in (("ink_only", 1), ("direction_and_text_checked", False), ("ccw", 0),
                             ("affine", []), ("translation_sha256", "b"*64)):
            modified = deepcopy(valid)
            modified["labels"]["model-label-1"][field] = value
            review.write_bytes(encode(modified))
            with self.subTest(field=field), self.assertRaises(ValueError):
                check(images, form, self.folder, review)
        review.write_bytes(encode(valid))
        (self.folder/"candidate.png").write_bytes(self.before)
        with self.assertRaisesRegex(ValueError, "preview changed"):
            check(images, form, self.folder, review)

    def test_protected_neighbour_corruption_stops_preview(self):
        from unittest.mock import patch
        from booktranslate.render_proofs import _clean_art

        def damaged(data, spec, labels):
            image, count = _clean_art(data, spec, labels)
            image.putpixel((210, 182), (255, 255, 255))
            return image, count

        with patch("booktranslate.label_masks._clean_art", damaged):
            with self.assertRaisesRegex(ValueError, "outside"):
                preview(self.project, "model", FONT)

    def test_reject_unsupported_and_content_loss(self):
        for label, marker, patch in [
            ("red", "color", {}), ("grey", "grey", {}), ("gradient", "none", {"fill": "auto_vgrad"}),
            ("style", "none", {"italic": True}), ("turn", "none", {"dir": [0, 1]}),
            ("overflow", "none", {"text_vi": "Nội dung " * 40}),
            ("blank", "none", {"text_vi": "Mặt\n\ntrước"}),
            ("units", "none", {"text_vi": "Mặt trước °F"}),
            ("tag", "none", {"text_vi": "Mặt trước <link href='no'>"}),
        ]:
            with self.subTest(label=label):
                root = self.root / label
                root.mkdir()
                path = make_project(root, marker, lambda target: target.update(patch))
                with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                    status = main([str(path), "--figure", "model", "--font", str(FONT),
                                   "--out", str(self.folder)])
                self.assertEqual(status, 2)
                self.assertFalse(self.folder.exists())

    def test_cli_comparisons_and_attached_signs_before_preview_or_review(self):
        cases = [
            ("Limit ≥ (cm)", "Ngưỡng\n≤ (cm)"),
            ("Limit ≥ (cm)", "Ngưỡng\n(cm)"),
            ("Model X+", "Mẫu X−"),
            ("Model X−", "Mẫu X"),
            ("Limit = (cm)", "Ngưỡng\n≠ (cm)"),
            ("Limit (cm)", "Ngưỡng\n≥ (cm)"),
            ("Model X−Y", "Mẫu X+Y"),
            ("Model X⁺", "Mẫu X₊"),
            ("Model ≥ X ≠ Y", "Mẫu ≠ X ≥ Y"),
        ]
        for idx, (en, vi) in enumerate(cases):
            with self.subTest(en=en, vi=vi):
                root = self.root / f"symbols-{idx}"
                root.mkdir()
                project = make_project(root, edit=lambda target: target.update(text_vi=vi),
                                       source_text=en)
                args = [sys.executable, "-B", "-m", "booktranslate.label_masks", str(project),
                        "--figure", "model", "--font", str(FONT)]
                trial, receipt = root / "trial", root / "record"
                stopped = subprocess.run(args + ["--out", str(trial)], capture_output=True)
                self.assertEqual(stopped.returncode, 2, stopped.stdout + stopped.stderr)
                self.assertFalse(trial.exists())
                # Both CLI modes must stop when regenerating the invalid content,
                # even if presented with an existing independent review packet.
                signed = self.root / "prior-review.json"
                signed.write_bytes(encode(dict(prepared_by="Maker", reviewer="Reviewer")))
                stopped = subprocess.run(args + ["--out", str(receipt), "--preview", str(trial),
                                                "--review", str(signed)], capture_output=True)
                self.assertEqual(stopped.returncode, 2, stopped.stdout + stopped.stderr)
                self.assertIn(b"visual symbol", stopped.stderr)
                self.assertFalse(receipt.exists())

    def test_cli_preserves_aliases_and_nfd(self):
        for idx, (en, vi) in enumerate([
            ("Limit ≥ (cm)", "Ngưỡng\n>= (cm)"),
            ("Limit <= (cm)", "Ngưỡng\n≤ (cm)"),
            ("Limit != (cm)", "Ngưỡng\n≠ (cm)"),
            ("Model X-", "Mẫu X−"),
            ("Cross-section", "Mặt cắt"),
        ]):
            with self.subTest(en=en, vi=vi):
                root = self.root / f"alias-{idx}"
                root.mkdir()
                project = make_project(root, edit=lambda target: target.update(
                    text_vi=unicodedata.normalize("NFD", vi)), source_text=en)
                args = [sys.executable, "-B", "-m", "booktranslate.label_masks", str(project),
                        "--figure", "model", "--font", str(FONT)]
                trial, receipt, signed = root / "trial", root / "record", root / "reviewed.json"
                stopped = subprocess.run(args + ["--out", str(trial)], capture_output=True)
                self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
                form = decode((trial/"review.json").read_bytes())
                form.update(prepared_by="Maker", reviewer="Reviewer")
                for item in form["labels"].values():
                    item.update(ink_only=True, direction_and_text_checked=True)
                signed.write_bytes(encode(form))
                stopped = subprocess.run(args + ["--out", str(receipt), "--preview", str(trial),
                                                "--review", str(signed)], capture_output=True)
                self.assertEqual(stopped.returncode, 0, stopped.stdout + stopped.stderr)
                self.assertTrue((receipt / "mask-receipt.json").is_file())
