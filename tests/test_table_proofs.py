"""Offline measured table proofs. Only a neutral paper-cutting fixture."""
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
from math import ceil, floor
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from booktranslate.storage import decode, digest, encode
from booktranslate.table_geometry import inspect_table
from booktranslate.table_proofs import main
from tests.test_table_geometry import inputs, paper

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf")
PDF = unittest.skipUnless(FONT.is_file() and find_spec("pypdf") and find_spec("reportlab"),
                          "optional PDF stack and DejaVu Serif")
PARTS = {"title": {"bbox": [30, 30, 340, 49], "rotated": 0},
         "foot": {"bbox": [30, 355, 340, 379], "rotated": 0}}


class TableProofTests(unittest.TestCase):
    def setup_case(self, data=None, parts=PARTS):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.argv = []
        sources = inputs(*(data or paper()))
        self.geometry = inspect_table(*sources)
        files = dict(zip(("batch", "layout", "grid", "rules"), sources))
        files.update(geometry=encode(self.geometry), parts=encode(parts),
                     glossary="Paper: Giấy".encode(), font=FONT.read_bytes() if FONT.is_file() else b"stub")
        for key, data in files.items():
            (self.root / key).write_bytes(data)
            self.argv += ["--" + key, str(self.root / key)]

    def run_case(self, out, extra=(), expect=0):
        target = self.root / out
        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            self.assertEqual(main([*self.argv, *extra, "--out", str(target)]), expect, stderr.getvalue())
        if expect:
            self.assertFalse(target.exists())
        return stderr.getvalue()

    def signed(self):
        self.run_case("form")
        form = self.root / "form"
        self.assertEqual([p.name for p in form.iterdir()], ["table-review.json"])
        review = decode((form / "table-review.json").read_bytes())
        self.assertFalse(any(review["checked"].values()))
        review.update(prepared_by="paper", reviewer="reader", checked_source_and_glossary=True,
                      checked=dict.fromkeys(review["checked"], True))
        return review

    def pin(self, review):
        p = self.root / "review"
        p.write_bytes(encode(review))
        return ["--review", str(p), "--expected", digest(p.read_bytes())]

    def test_missing_pin_self_review_partial_or_wrong_scope(self):
        self.setup_case()
        review = self.signed()
        self.assertEqual(len(review["checked"]), 9)
        args = self.pin(review)
        for extra in (args[:2], args[2:], [*args[:3], "0"*64]):
            self.run_case("bad", extra, 2)
        for edit in [dict(reviewer="p-A.p_er"), dict(reviewer=""), dict(page=True),
                     dict(purpose="chapter"), dict(checked_source_and_glossary=1),
                     dict(checked={}), dict(checked=dict(review["checked"], sheet_foot=1))]:
            self.run_case("bad", self.pin(dict(review, **edit)), 2)

    def test_stale_source_geometry_rules_parts_glossary_font(self):
        self.setup_case()
        extra = self.pin(self.signed())
        for key in ("batch", "layout", "grid", "rules", "geometry", "parts", "glossary", "font"):
            with self.subTest(key=key):
                p = self.root / key
                original = p.read_bytes()
                p.write_bytes(original + b"\n")
                self.run_case("bad", extra, 2)
                p.write_bytes(original)

    def test_measured_parts_only_no_color_or_overlap(self):
        for parts in ({}, dict(PARTS, foo=PARTS["foot"]),
                      dict(PARTS, foot=PARTS["title"]),
                      dict(PARTS, title=dict(bbox=[30, 40, 60, 90], rotated=0)),
                      dict(PARTS, title=dict(bbox=[30, 30, 40, 44], rotated=270))):
            self.setup_case(parts=parts)
            self.run_case("bad", expect=2)
        data = paper()
        data[1]["pages"][0]["regions"][0]["fill"] = "green"
        self.setup_case(data)
        self.assertIn("colored", self.run_case("bad", expect=2))

    def test_no_invented_title_or_foot(self):
        data = paper()
        data[0].update(units_count=1, units=data[0]["units"][1:2])
        reg = data[1]["pages"][0]["regions"][0]
        del reg["title_en"], reg["footnote_en"]
        self.setup_case(data, {})
        self.assertEqual(len(self.signed()["checked"]), 7)

    @PDF
    def test_cli_and_physical_orientation_spans_and_text(self):
        from pypdf import PdfReader

        # First merged anchor's expected absolute PDF transformation and size:
        # upright at x=30, y=50 from top; 90° down-left or 270° up-right.
        for angle, expected in [(0, [1, 0, 0, 1, 30, 370]), (90, [0, 1, -1, 0, 110, 150]),
                                (270, [0, -1, 1, 0, 70, 450])]:
            with self.subTest(angle=angle):
                self.setup_case(paper(angle))
                extra = self.pin(self.signed())
                out = self.root / "proof"
                subprocess.run([sys.executable, "-B", "-m", "booktranslate.table_proofs",
                                *self.argv, *extra, "--out", str(out)], check=True, capture_output=True)
                self.run_case("again", extra)
                audit = decode((out / "table-audit.json").read_bytes())
                self.assertEqual(audit["status"], "needs_visual_review")
                self.assertEqual(audit["slots"], self.geometry["slots"])
                for mode in ("original", "reflow"):
                    name = f"table-{mode}.pdf"
                    pdf = (out / name).read_bytes()
                    self.assertEqual(pdf, (self.root / "again" / name).read_bytes())
                    self.assertEqual(audit[mode]["pdf_sha256"], digest(pdf))
                    doc = PdfReader(BytesIO(pdf), strict=True)
                    self.assertEqual(doc.metadata.subject, extra[-1])
                    self.assertEqual(len(doc.pages), 1)
                    page = doc.pages[0]
                    text = page.extract_text()
                    for item in [*self.geometry["cells"], *self.geometry["parts"].values()]:
                        self.assertEqual(text.count(item["translation"]), 1)
                    rects, borders = [], []
                    ops = page.get_contents().operations
                    for i, (args, op) in enumerate(ops[:-1]):
                        if op == b"cm":
                            matrix = args
                        elif op == b"re" and ops[i+1][1] == b"W*":
                            rects.append((matrix, args))
                        elif op == b"re" and ops[i+1][1] == b"S":
                            borders.append((matrix, args))
                    self.assertEqual(len(rects), 7)
                    self.assertEqual(len(borders), 7)
                    for (cm, box), (m, stroke) in zip(rects, borders, strict=True):
                        self.assertEqual(cm, m)
                        self.assertEqual([float(v) for v in stroke[:2]], [.4, .4])
                        self.assertAlmostEqual(float(stroke[2]), float(box[2])-.8, 3)
                        self.assertAlmostEqual(float(stroke[3]), float(box[3])-.8, 3)
                    if mode == "original":
                        self.assertEqual(rects[0], (expected, [0, 0, 70, 80]))
                        self.assertEqual(rects[1][1], [0, 0, 230, 30])
                    else:
                        self.assertTrue(all(cm[:4] == [1, 0, 0, 1] for cm, _ in rects))
                        self.assertAlmostEqual(rects[1][1][2] / rects[0][1][2], 230/70, 5)

    @PDF
    def test_readback_blocks_dropped_sign_border_or_clip_in_second_pdf(self):
        from reportlab.pdfgen.canvas import Canvas

        self.setup_case()
        args = self.pin(self.signed())
        draw = Canvas.drawString
        rect = Canvas.rect
        clip = Canvas.clipPath
        thickness = Canvas.setLineWidth

        def lose_sign(canvas, x, y, text):
            draw(canvas, x, y, text.replace("−", "") if canvas._pagesize[0] == 595 else text)

        def lose_border(canvas, x, y, w, h):
            rect(canvas, x, y, w, h, stroke=int(canvas._pagesize[0] != 595))

        def lose_clip(canvas, path, **options):
            if canvas._pagesize[0] != 595:
                clip(canvas, path, **options)

        def thick_border(canvas, value):
            thickness(canvas, 3 if canvas._pagesize[0] == 595 else value)

        for name, broken, reason in [("drawString", lose_sign, "wrong text"),
                                     ("rect", lose_border, "unstroked cell"),
                                     ("clipPath", lose_clip, "unclipped cell"),
                                     ("setLineWidth", thick_border, "wrong outline width")]:
            with patch.object(Canvas, name, broken):
                self.assertIn(reason, self.run_case("bad", args, 2))

    @PDF
    @unittest.skipUnless(shutil.which("pdftoppm") and find_spec("PIL"),
                         "optional Poppler and Pillow for raster edge verification")
    def test_tight_frame_no_pixels_outside_measured_or_reflow_region(self):
        from PIL import Image, ImageDraw

        for angle in (0, 90, 270):
            with self.subTest(angle=angle):
                data = paper(angle)
                data[0].update(units_count=1, units=data[0]["units"][1:2])
                reg = data[1]["pages"][0]["regions"][0]
                del reg["title_en"], reg["footnote_en"]
                reg["bbox"] = reg["body_bbox"][:]
                self.setup_case(data, {})
                self.run_case("proof", self.pin(self.signed()))
                out = self.root / "proof"
                audit = decode((out / "table-audit.json").read_bytes())
                for mode in ("original", "reflow"):
                    pdf = out / f"table-{mode}.pdf"
                    raw = subprocess.check_output(["pdftoppm", "-png", "-r", "288", "-singlefile", str(pdf)])
                    view = Image.open(BytesIO(raw)).convert("L")
                    boxes = [row["bbox"] for row in audit[mode]["positions"].values()]
                    extent = [min(p[0] for p in boxes), min(p[1] for p in boxes),
                              max(p[2] for p in boxes), max(p[3] for p in boxes)]
                    if mode == "original":
                        self.assertEqual(extent, reg["bbox"])
                    x, y, r, b = [(floor if i < 2 else ceil)(v*4) for i, v in enumerate(extent)]
                    inside = view.crop([x, y, r, b])
                    self.assertGreater(sum(inside.histogram()[:230]), 300, "drawing vanished")
                    outside = view.copy()
                    ImageDraw.Draw(outside).rectangle([x, y, r-1, b-1], fill=255)
                    self.assertEqual(outside.getextrema(), (255, 255), "ink outside measured region")

    @PDF
    def test_no_partial_output_on_overflow_or_unsupported_text(self):
        for target, reason in [("Q"*90, "overflow"), ("Giấy  trắng", "unsupported text"),
                               ("Giấy\U0001f4c3", "missing glyph")]:
            data = paper()
            data[0]["units"][1]["rows_vi"][0][0] = target
            self.setup_case(data)
            self.assertIn(reason, self.run_case("bad", self.pin(self.signed()), 2))
