"""Only synthetic paper shapes. No book, credentials, network or bundled fonts."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

from booktranslate.pipeline import assess, load_project
from booktranslate.proof_layout import pinned_geometry, validate
from booktranslate.render_proofs import inspect_masks, render
from booktranslate.storage import decode, digest, encode


def _sample_plate():
    # RGB paper shape and a tiny block-font “A”, five pixels per point.
    def part(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    white, blue, ink = b"\xff" * 3, bytes((36, 133, 166)), b"\x22" * 3
    rows = []
    for y in range(480):
        row = bytearray(white * 1200)
        row[920*3:1140*3] = blue * 220 if 60 <= y < 420 else white * 220
        if 180 <= y < 255:
            pattern = ("010", "101", "111", "101", "101")[(y-180)//15]
            row[205*3:250*3] = b"".join((ink if c == "1" else white)*15 for c in pattern)
        rows.append(b"\0" + row)
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 1200, 480, 8, 2, 0, 0, 0)) +
            part(b"IDAT", zlib.compress(b"".join(rows))) + part(b"IEND", b""))


def sample(root):
    project = root / "project.json"
    data = {"schema": 1, "book": "paper", "title": "Mô hình giấy",
            "source": "source.json", "rules": "rules.json", "translations": "vi.json"}
    project.write_bytes(encode(data))
    (root / "rules.json").write_bytes(encode({"traps": [{"hard_forbidden": ["forbidden"]}]}))
    (root / "assets").mkdir()
    (root / "assets/a.png").write_bytes(_sample_plate())
    terms = [
        ("heading", "Paper form", "Mô hình giấy", {}),
        ("paragraph", "Read both columns.", "Đọc cả||SPLIT||hai cột.", {"split_count": 1}),
        ("caption", "A blue rectangle.", "Hình chữ nhật màu xanh.", {"asset": "assets/a.png"}),
        ("label", "A", "Điểm A", {"asset": "assets/a.png", "bbox": [72, 229, 205, 255]}),
        ("table_cell", "Side", "Cạnh", {"table": "paper", "row": 1, "col": 1}),
        ("table_cell", "12 cm", "12 cm", {"table": "paper", "row": 1, "col": 2}),
        ("reference", "Paper model, 2026.", "Paper model, 2026.", {})]
    rows = [dict(meta, id=f"s{i}", kind=kind, text=en, page=8 if i < 6 else 9)
            for i, (kind, en, _, meta) in enumerate(terms)]
    (root / "source.json").write_bytes(encode({"schema": 1, "chapters": [
        {"id": "paper", "title": "Mẫu", "segments": rows}]}))
    source = load_project(project)
    (root / "vi.json").write_bytes(encode(source.packet(
        {f"s{i}": vi for i, (_, _, vi, _) in enumerate(terms)})))
    plan = {"schema": 1, "fingerprint": assess(project).report["fingerprint"], "pages": [
        {"chapter": "paper", "page": 8, "size": [510, 690], "boxes": {
            "s0": [[40, 40, 460, 78]], "s1": [[40, 86, 240, 180], [260, 86, 460, 180]],
            "s2": [[40, 304, 460, 340]], "s4": [[40, 420, 210, 450]], "s5": [[210, 420, 420, 450]]},
         "figures": {"s2": {"bbox": [40, 200, 280, 296], "policy": "tier1"}}},
        {"chapter": "paper", "page": 9, "size": [490, 675],
         "boxes": {"s6": [[40, 50, 450, 600]]}, "figures": {}}]}
    return project, plan


class Geometry(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name).resolve()
        self.project, self.plan = sample(self.root)
        self.first = self.plan["pages"][0]
        self.run_data = assess(self.project)
        self.layout = self.root / "plan.json"

    def test_valid_and_stale(self):
        figs, _ = validate(self.run_data, self.plan)
        self.assertEqual(figs["s2"]["labels"], {"s3": "on_plate"})
        self.plan["fingerprint"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "stale"):
            validate(self.run_data, self.plan)

    def test_geometry_coverage(self):
        for mutation in ("page", "clip", "overlap", "missing", "extra", "split", "grid",
                         "unknown", "outside", "policy", "mask", "side", "label"):
            plan, run = deepcopy(self.plan), deepcopy(self.run_data)
            page = plan["pages"][0]
            boxes = page["boxes"]
            art = page["figures"]["s2"]
            if mutation == "page": page["page"] = 2
            if mutation == "clip": boxes["s0"][0][2] = 800
            if mutation == "overlap": boxes["s0"][0][3] = 170
            if mutation == "missing": del boxes["s1"]
            if mutation == "extra": boxes["s99"] = boxes["s1"]
            if mutation == "split": boxes["s1"].pop()
            if mutation == "grid": boxes["s5"], boxes["s4"] = boxes["s4"], boxes["s5"]
            if mutation == "unknown": art["other"] = 0
            if mutation == "outside": art["bbox"] = [40, 260, 280, 296]
            if mutation == "policy": art["policy"] = "not_sure"
            if mutation == "mask": art["redactions"] = {"s3": [[0, 0, 10, 10]]}
            if mutation == "side": art["policy"] = "chemical_structure"
            if mutation == "label": del run.segments[3]["asset"]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate(run, plan)

    def test_legacy_geometry_not_silently_downgraded(self):
        meta = {"pages": deepcopy(self.plan["pages"]), "tier1_axis_candidates": {},
                "tier1_axis_vi": {"s3": {"dir": [1, 0]}}}
        pinned_geometry(meta, self.plan)
        meta["tier1_axis_vi"]["s3"]["dir"] = [0, -1]
        with self.assertRaisesRegex(ValueError, "rotation"):
            pinned_geometry(meta, self.plan)
        self.first["figures"]["s2"]["policy"] = "chemical_structure"
        with self.assertRaisesRegex(ValueError, "policy"):
            pinned_geometry(meta, self.plan)

    def test_no_qa_bypass(self):
        packet = decode((self.root / "vi.json").read_bytes())
        packet["units"][5]["vi"] = "13 cm"
        (self.root / "vi.json").write_bytes(encode(packet))
        self.layout.write_bytes(encode(self.plan))
        with self.assertRaisesRegex(ValueError, "QA errors"):
            render(self.project, self.layout, {}, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())


FONT = Path(os.environ.get("MEDLOOM_TEST_FONT", "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"))
HAS_PDF = FONT.is_file() and all(importlib.util.find_spec(lib) for lib in ("reportlab", "PIL", "pypdf"))


@unittest.skipUnless(HAS_PDF, "optional local TTF, ReportLab, Pillow and pypdf")
class Proofs(unittest.TestCase):
    setUp = Geometry.setUp

    def reviewed_masks(self):
        template = inspect_masks(self.project, self.layout, self.root / "mask-preview")
        form = self.root / "mask-approved.json"
        self.assertFalse(template["figures"]["s2"]["label_ink_only"])
        self.assertTrue(template["figures"]["s2"]["changed_pixels"])
        template.update(prepared_by="Fixture author", reviewer="Fixture reviewer")
        for item in template["figures"].values():
            item["label_ink_only"] = True
        form.write_bytes(encode(template))
        return form

    def test_both_modes_via_cli(self):
        from pypdf import PdfReader
        self.layout.write_bytes(encode(self.plan))
        cmd = [sys.executable, "-B", "-m", "booktranslate.render_proofs", str(self.project),
               "--layout", str(self.layout)]
        preview = self.root / "cli-preview"
        res = subprocess.run(cmd + ["--inspect-masks", "--out", str(preview)], capture_output=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual({p.name for p in preview.iterdir()},
                         {"before-s2.png", "after-s2.png", "mask-reviews.json"})
        self.assertEqual((preview / "before-s2.png").read_bytes(),
                         (self.root / "assets/a.png").read_bytes())
        cmd += ["--font", str(FONT), "--mask-reviews", str(self.reviewed_masks()), "--out"]
        for name in ("first", "second"):
            result = subprocess.run(cmd + [str(self.root / name)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        first = self.root / "first"
        audit = decode((first / "layout-audit.json").read_bytes())
        self.assertTrue(audit["review_required"])
        raw = (first / "mask-reviews.json").read_bytes()
        self.assertEqual(audit["reflow_page_count"], 2)
        self.assertEqual(len(audit["segments"]), 7)
        self.assertEqual(audit["segments"]["s3"], {"original": [1], "reflow": [1]})
        self.assertEqual(audit["segments"]["s6"]["original"], [2])
        for mode in ("original", "reflow"):
            path = first / (mode + ".pdf")
            self.assertEqual(digest(path.read_bytes()), audit[mode + "_sha256"])
            self.assertEqual(path.read_bytes(), (self.root / "second" / path.name).read_bytes())
            doc = PdfReader(path)
            self.assertIn("medloom-mask-review-sha256:" + digest(raw), doc.metadata.keywords)
            self.assertEqual(len(doc.pages), 2)
            self.assertEqual(doc.pages[0].mediabox.width, 510 if mode == "original" else 595)
            content = doc.pages[0].extract_text()
            for word in ("Điểm A", "Cạnh", "12 cm", "hai cột.", "Đọc cả", "Hình chữ nhật"):
                self.assertIn(word, content)
            self.assertNotIn("SPLIT", content)
            self.assertIn("Paper model, 2026.", doc.pages[1].extract_text())

    def test_intact_side_key_and_mask_safety(self):
        from booktranslate.render_proofs import _clean_art
        from pypdf import PdfReader
        art = self.first["figures"]["s2"]
        blob = self.run_data.source.assets["assets/a.png"]
        row = self.run_data.segments[3]
        cleaned, _ = _clean_art(blob, art, [row])
        self.assertEqual(cleaned.getpixel((220, 183)), (255, 255, 255))
        self.assertEqual(cleaned.getpixel((990, 220)), (36, 133, 166))
        art["policy"] = "overlapping_graph"
        self.first["boxes"]["s3"] = [[40, 345, 460, 390]]
        original, _ = _clean_art(blob, art, [row])
        self.assertEqual(original.getpixel((220, 183)), (34, 34, 34))
        self.layout.write_bytes(encode(self.plan))
        result = render(self.project, self.layout, {"normal": FONT}, self.root / "proof")
        self.assertEqual(result["figures"]["s2"]["labels"], {"s3": "side_key"})
        doc = PdfReader(self.root / "proof/original.pdf")
        self.assertIn("A : Điểm A", doc.pages[0].extract_text())
        self.assertEqual(blob, (self.root / "assets/a.png").read_bytes())

    def test_bad_output_is_never_published(self):
        for case in ("too_small", "touches_ink", "undersampled", "no_glyph"):
            base = self.root / "review-basis"
            base.mkdir(exist_ok=True)
            form = base / "empty.json"
            form.write_bytes(encode({}))
            plan = deepcopy(self.plan)
            first = plan["pages"][0]
            art = first["figures"]["s2"]
            if case == "too_small": first["boxes"]["s0"] = [[40, 40, 45, 50]]
            if case == "touches_ink": art["redactions"] = {"s3": [[84, 237, 88, 246]]}
            if case == "undersampled": art["bbox"] = [40, 200, 360, 295]
            if case == "no_glyph":
                packet = decode((self.root / "vi.json").read_bytes())
                packet["units"][0]["vi"] += " 🫠"
                (self.root / "vi.json").write_bytes(encode(packet))
                plan["fingerprint"] = assess(self.project).report["fingerprint"]
            self.layout.write_bytes(encode(plan))
            with self.subTest(case=case), self.assertRaises(ValueError):
                render(self.project, self.layout, {"normal": FONT}, self.root / "broken", form)
            self.assertFalse((self.root / "broken").exists())

    def test_mask_review_required_independent_and_bound(self):
        self.layout.write_bytes(encode(self.plan))
        with self.assertRaisesRegex(ValueError, "mask review"):
            render(self.project, self.layout, {"normal": FONT}, self.root / "bad")
        form = self.reviewed_masks()
        signed = decode(form.read_bytes())
        for key, value, expected in (
                ("reviewer", "FIXTURE AUTHOR", "independent"),
                ("layout_sha256", "0"*64, "stale"),
                ("fingerprint", "0"*64, "stale"),
                ("figures", {}, "incomplete")):
            form.write_bytes(encode(dict(signed, **{key: value})))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, expected):
                render(self.project, self.layout, {"normal": FONT}, self.root / "bad", form)
        signed["figures"]["s2"]["label_ink_only"] = False
        form.write_bytes(encode(signed))
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            render(self.project, self.layout, {"normal": FONT}, self.root / "bad", form)
        self.assertFalse((self.root / "bad").exists())

    def test_glyph_mask_interior_marker_or_gradient_blocks_before_pdf(self):
        from PIL import Image, ImageDraw

        file = self.root / "assets/a.png"
        original = file.read_bytes()
        observed = decode((self.root / "vi.json").read_bytes())
        for case in ("marker", "gradient"):
            file.write_bytes(original)
            with Image.open(file) as src:
                img = src.copy()
            draw = ImageDraw.Draw(img)
            if case == "marker":
                draw.ellipse((300, 180, 360, 243), fill=(254, 17, 0))
            else:
                for y in range(195, 260):
                    draw.line((310, y, 680, y), fill=(255, 214+y//7, 220))
            img.save(file)
            source = load_project(self.project)
            (self.root / "vi.json").write_bytes(encode(source.packet(
                {row["uid"]: row["vi"] for row in observed["units"]})))
            self.plan["fingerprint"] = assess(self.project).report["fingerprint"]
            self.layout.write_bytes(encode(self.plan))
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "unsafe redaction"):
                inspect_masks(self.project, self.layout, self.root / "must-not-exist")
            self.assertFalse((self.root / "must-not-exist").exists())

    def test_inline_same_rgb_bytes_different_shapes(self):
        from PIL import Image, ImageDraw
        from pypdf import PdfReader

        path = self.root / "assets"
        horizontal = Image.new("RGB", (1000, 500), (255, 255, 255))
        ImageDraw.Draw(horizontal).line((320, 0, 320, 499), fill=(36, 133, 166), width=8)
        vertical = Image.frombytes("RGB", (500, 1000), horizontal.tobytes())
        horizontal.save(path / "first.png")
        vertical.save(path / "second.png")
        art = decode((self.root / "source.json").read_bytes())
        rows = art["chapters"][0]["segments"]
        rows[6:6] = [
            {"id": "f1", "page": 9, "kind": "caption", "text": "Horizontal card", "asset": "assets/first.png"},
            {"id": "f2", "page": 9, "kind": "caption", "text": "Vertical card", "asset": "assets/second.png"}]
        source_path = self.root / "source.json"
        original = decode((self.root / "vi.json").read_bytes())
        source_path.write_bytes(encode(art))
        translations = {row["uid"]: row["vi"] for row in original["units"]}
        translations.update(f1="Tấm ngang", f2="Tấm dọc")
        (self.root / "vi.json").write_bytes(encode(load_project(self.project).packet(translations)))
        self.plan["fingerprint"] = assess(self.project).report["fingerprint"]
        page = self.plan["pages"][1]
        page["boxes"].update(f1=[[40, 220, 240, 260]], f2=[[300, 220, 420, 260]],
                             s6=[[40, 400, 450, 600]])
        page["figures"] = {"f1": {"bbox": [40, 100, 240, 200], "policy": "overlapping_graph"},
                           "f2": {"bbox": [300, 10, 400, 210], "policy": "inseparable_photo"}}
        self.layout.write_bytes(encode(self.plan))
        out = self.root / "proof"
        render(self.project, self.layout, {"normal": FONT}, out, self.reviewed_masks())
        for mode in ("original", "reflow"):
            with self.subTest(mode=mode):
                actual_images = [entry.image for entry in PdfReader(out / (mode + ".pdf")).pages[1].images]
                self.assertEqual([img.size for img in actual_images], [horizontal.size, vertical.size])
                self.assertEqual([img.tobytes() for img in actual_images],
                                 [horizontal.tobytes(), vertical.tobytes()])

    def test_superscript_and_literal_tags(self):
        from pypdf import PdfReader
        raw = decode((self.root / "source.json").read_bytes())
        val = raw["chapters"][0]["segments"][0]
        val["text"] = 'Area 12 cm<sup>2</sup> <img src="example.png"/>'
        (self.root / "source.json").write_bytes(encode(raw))
        packet = decode((self.root / "vi.json").read_bytes())
        translations = {u["uid"]: u["vi"] for u in packet["units"]}
        translations["s0"] = 'Diện tích 12 cm<sup>2</sup> <img src="example.png"/>'
        (self.root / "vi.json").write_bytes(encode(load_project(self.project).packet(translations)))
        self.plan["fingerprint"] = assess(self.project).report["fingerprint"]
        self.layout.write_bytes(encode(self.plan))
        render(self.project, self.layout, {"normal": FONT}, self.root / "proof", self.reviewed_masks())
        for doc in (self.root / "proof").glob("*.pdf"):
            page = PdfReader(doc).pages[0]
            self.assertIn("example.png", page.extract_text())
            self.assertEqual(len(page.images), 1)
