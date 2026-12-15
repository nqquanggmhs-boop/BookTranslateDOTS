"""Synthetic paper chart only. No manuscript or third-party data."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from booktranslate.storage import decode, digest
from booktranslate.table_geometry import inspect_table
from booktranslate.table_inline import check_pair, runs
from tests import test_table_proofs as basic
from tests.test_table_geometry import inputs, paper

ROOT = Path("/usr/share/fonts/truetype/dejavu")
NORMAL, ITALIC = ROOT / "DejaVuSans.ttf", ROOT / "DejaVuSans-Oblique.ttf"
PARTS = {"title": {"bbox": [20, 30, 50, 480], "rotated": 90},
         "foot": {"bbox": [181, 30, 240, 480], "rotated": 90}}


def chart(quantities=False):
    batch, layout, grid = paper()
    region = layout["pages"][0]["regions"][0]
    title, rows, foot = batch["units"]
    title.update(en="<i>Paper</i> chart", vi="<i>Giấy</i> mẫu")
    foot.update(en="<sup>a</sup> Yellow; <sup>b</sup> Blue. Fold<sub>2</sub> −2 cm",
                vi="<sup>a</sup> Vàng; <sup>b</sup> Xanh. Nếp<sub>2</sub> −2 cm")
    if quantities:
        title["en"] += " −2 cm<sup>a</sup>"
        title["vi"] += " −2 cm<sup>a</sup>"
        foot.update(en="<sup>a</sup> Yellow; <sup>b</sup> Blue. −2 cm<sup>b</sup>",
                    vi="<sup>a</sup> Vàng; <sup>b</sup> Xanh. −2 cm<sup>b</sup>")
    bases = ("5 cm", "5 mg", "cm", "Z") if quantities else tuple("WXYZ")
    headers = [f"{v}<sup>{m}</sup>" for v, m in zip(bases, "abab")] + list("EFGH")
    marks = [["✓" if (r, c) not in ((0, 3), (2, 6)) else "" for c in range(8)]
             for r in range(3)]
    en = [["Paper", *headers]] + [[color, *m] for color, m in zip(("Red", "Blue", "Pink"), marks)]
    vi = [["Giấy", *headers]] + [[color, *m] for color, m in zip(("Đỏ", "Xanh", "Hồng"), marks)]
    rows.update(rows_en=en, rows_vi=vi)
    region.update(rows_en=en, cell_colspans=[], cell_rowspans=[], bbox=[20, 30, 240, 480],
                  body_bbox=[55, 30, 175, 480], title_en=title["en"], footnote_en=foot["en"])
    grid.update(x_edges=list(range(0, 451, 50)), y_edges=list(range(0, 121, 30)),
                blank_anchors=[[1, 4], [3, 7]])
    return batch, layout, grid


class InlineGuards(unittest.TestCase):
    def test_quantity_boundaries_preserve_both_units_and_note_binding(self):
        for source, target in [
            ("5 cm<sup>a</sup>", "5 mm<sup>a</sup>"),
            ("5 mg<sup>a</sup>", "5 kg<sup>a</sup>"),
            ("cm<sup>a</sup>", "mm<sup>a</sup>"),
            ("5 cm<sup>a</sup>", "5<sup>a</sup>"),
            ("4 cm<sup>a</sup> and 6 mm", "4 cm và 6 mm<sup>a</sup>"),
            ("2<sup>−2</sup> cm", "2<sup>+2</sup> cm"),
            ("2 cm<sup>2</sup>/s", "2 mm<sup>2</sup>/s"),
            ("3 cm H<sub>2</sub>O", "3 cm H<sub>3</sub>O"),
            ("4 <i>cm</i><sup>a</sup>", "4 <i>mm</i><sup>a</sup>"),
            ("−5 cm<sup>a</sup>", "+5 cm<sup>a</sup>"),
        ]:
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                check_pair(source, target)
        for source, target in [
            ("Length 1.5 cm<sup>a</sup>", "Dài 1,5 cm<sup>a</sup>"),
            ("Length 1.5 cm<sup>a</sup>/s", "Dài 1,5 cm<sup>a</sup>/s"),
            ("Rate 3 cm<sup>−2</sup>/s", "Tốc độ 3 cm<sup>−2</sup>/s"),
            ("Gauge 3 cm H<sub>2</sub>O", "Thước 3 cm H<sub>2</sub>O"),
            ("Paper<sup>a</sup>", "Giấy<sup>a</sup>"),
            ("Paper <i>5 cm</i><sup>a</sup>", "Giấy <i>5 cm</i><sup>a</sup>"),
            ("<sup>a</sup> Paper", "<sup>a</sup> Giấy"),
        ]:
            with self.subTest(source=source, target=target):
                check_pair(source, target)


    def test_markup_is_data_not_html(self):
        for text in ("<b>fold</b>", "<i>yellow<sup>a</sup></i>", "<i>x</i><i></i>",
                     "<sup>x</sub>", "<img src='x'>", "<script>x</script>", "<a href='x'>",
                     "<i style='x'>x</i>", "Z  Z", "Z\tZ", "<i> </i>", "<i>a\nb</i>"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                runs(text)
        self.assertEqual(runs("X<sup>a</sup> <5"), [("", "X"), ("sup", "a"), ("", " <5")])

    def test_changed_markers_and_changed_or_lost_checks_hold(self):
        for a, b in [("X<sup>a</sup>", "X<sup>b</sup>"), ("X<sub>x</sub>", "X<sup>x</sup>"),
                    ("✓", "✔"), ("✓", "x"), ("-", "✓"), ("✓✓", "✓")]:
            with self.subTest(source=a), self.assertRaises(ValueError):
                check_pair(a, b)
        data = chart()
        self.assertEqual(len(inspect_table(*inputs(*data))["cells"]), 36)
        data[0]["units"][1]["rows_vi"][1][1] = "✔"
        with self.assertRaisesRegex(ValueError, "checkmark"):
            inspect_table(*inputs(*data))


@unittest.skipUnless(NORMAL.is_file() and ITALIC.is_file() and
                     all(find_spec(m) for m in ("reportlab", "pypdf", "pypdfium2", "PIL")),
                     "optional inline PDF stack and DejaVu Sans")
class InlinePDF(unittest.TestCase):
    run_case = basic.TableProofTests.run_case
    signed = basic.TableProofTests.signed
    pin = basic.TableProofTests.pin

    def setup(self, data=None, links=0, extra_check=False, quantities=False):
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.pdfgen.canvas import Canvas

        basic.TableProofTests.setup_case(self, data or chart(quantities), PARTS)
        (self.root / "font").write_bytes(NORMAL.read_bytes())
        (self.root / "italic").write_bytes(ITALIC.read_bytes())
        buf = BytesIO()
        c = Canvas(buf, pagesize=(400, 500), invariant=1)
        c.showPage()
        c.showPage()
        # Independent source: PDF coordinates, no renderer code or measured JSON.
        pdfmetrics.registerFont(TTFont("ChartNormal", str(NORMAL)))
        pdfmetrics.registerFont(TTFont("ChartItalic", str(ITALIC)))
        c.saveState()
        c.translate(0, 20)
        c.rotate(90)

        def put(x, y, label, face="ChartNormal", size=10):
            c.setFont(face, size)
            c.drawString(x, -y, label)

        put(5, 40, "Paper", "ChartItalic")
        put(38, 40, "chart" if not quantities else "chart −2 cm")
        if quantities:
            put(96, 37, "a", size=7)
        bases = ("5 cm", "5 mg", "cm", "Z") if quantities else tuple("WXYZ")
        for r, label in enumerate(("Paper", "Red", "Blue", "Pink")):
            c.rect(0, -85 - 30*r, 50, 30)
            put(5, 73 + 30*r, label)
            for col, letter in enumerate((*bases, *"EFGH"), 1):
                c.rect(col*50, -85 - 30*r, 50, 30)
                if not r:
                    put(5 + 50*col, 73, letter)
                    if col <= 4:
                        put((34 if quantities else 14) + 50*col, 69, "abab"[col-1], size=7)
                elif (r, col) not in ((1, 4), (3, 7)) or extra_check:
                    put(5 + 50*col, 73 + 30*r, "✓")
        put(5, 194, "a", size=7)
        put(12, 198, "Yellow;")
        put(52, 194, "b", size=7)
        if quantities:
            put(60, 198, "Blue. −2 cm")
            put(122, 194, "b", size=7)
        else:
            put(60, 198, "Blue. Fold")
            put(110, 201, "2", size=7)
            put(120, 198, "−2 cm")
        c.restoreState()
        for i in range(links):
            c.linkURL("https://example.invalid/", [60, 35+i*50, 75, 40+i*50])
        c.save()
        (self.root / "source").write_bytes(buf.getvalue())
        self.argv.extend(["--italic", str(self.root / "italic"), "--source-pdf",
                          str(self.root / "source"), "--source-sha256", digest(buf.getvalue())])

    def test_annotations_and_unpinned_or_stale_source_held(self):
        self.setup(extra_check=True)
        self.assertIn("source text", self.run_case("held", expect=2))
        self.setup(links=4)
        self.assertIn("source annotations", self.run_case("held", expect=2))
        self.setup()
        args = self.pin(self.signed())
        self.argv[-1] = "0"*64
        self.assertIn("source PDF SHA", self.run_case("held", args, 2))
        self.argv[-1] = digest((self.root / "source").read_bytes())
        (self.root / "italic").write_bytes(NORMAL.read_bytes())
        self.assertIn("stale", self.run_case("held", args, 2))
        self.setup()
        (self.root / "italic").write_bytes(NORMAL.read_bytes())
        self.assertIn("regular and italic", self.run_case("held", self.pin(self.signed()), 2))
        self.argv = self.argv[:-2]
        self.assertIn("--source-sha256", self.run_case("held", expect=2))

    def test_cli_both_layouts_markers_faces_and_blank_coordinates(self):
        import pypdfium2 as engine
        from pypdfium2 import raw as k

        self.setup()
        args = self.pin(self.signed())
        out = self.root / "proof"
        subprocess.run([sys.executable, "-B", "-m", "booktranslate.table_proofs",
                        *self.argv, *args, "--out", str(out)], check=True)
        audit = decode((out / "table-audit.json").read_bytes())
        self.assertEqual(audit["purpose"], "inline_table_region_only")
        self.assertEqual(audit["status"], "needs_visual_review")
        for mode in ("original", "reflow"):
            original = mode == "original"
            positions = audit[mode]["positions"]
            self.assertEqual(positions["sheet_rows-r2c5"]["lines"], 0)
            self.assertEqual(positions["sheet_rows-r4c8"]["lines"], 0)
            self.assertEqual(positions["sheet_rows-r2c6"]["lines"], 1)
            self.assertEqual(positions["sheet_rows-r1c1"]["rotated"], 90 if original else 0)
            doc = engine.PdfDocument(out / f"table-{mode}.pdf")
            try:
                page = doc[0]
                chars = page.get_textpage()
                objs = list(page.get_objects(filter=[k.FPDF_PAGEOBJ_TEXT], textpage=chars))
                labels = [o.extract().strip() for o in objs]
                self.assertEqual(labels.count("✓"), 22)
                self.assertEqual([t for t in labels if t in ("a", "b")], list("ababab"))
                self.assertEqual(labels[:4], ["Giấy", "mẫu", "Giấy", "W"])
                self.assertIn("−2 cm", labels[-1])
                self.assertEqual(objs[0].get_font().get_base_name(), "DejaVuSans-Oblique")
                step = 4 if original else 5

                def baseline(i):
                    return objs[i].get_matrix().get()[step] * (-1 if original else 1)

                self.assertGreater(baseline(4), baseline(3))
                self.assertLess(baseline(-2), baseline(-3))
                self.assertEqual(objs[4].get_matrix().get()[:4],
                                 (0, 1, -1, 0) if original else (1, 0, 0, 1))
            finally:
                doc.close()

    def test_measured_unit_and_note_in_each_pdf_or_explicit_hold(self):
        import pypdfium2 as engine
        from pypdfium2 import raw as k

        self.setup(quantities=True)
        self.run_case("valid", self.pin(self.signed()))
        for mode in ("original", "reflow"):
            doc = engine.PdfDocument(self.root / "valid" / f"table-{mode}.pdf")
            try:
                page = doc[0]
                textpage = page.get_textpage()
                objs = page.get_objects(filter=[k.FPDF_PAGEOBJ_TEXT], textpage=textpage)
                labels = [obj.extract().strip() for obj in objs]
                for label, marker in [("5 cm", "a"), ("5 mg", "b"), ("cm", "a")]:
                    self.assertEqual(labels[labels.index(label)+1], marker)
                self.assertTrue(any("−2 cm" in label for label in labels))
            finally:
                doc.close()
        # Regression: the legacy geometry guard accepts the same-shape quantity
        # changes because the combined text sees "cma", "mgb" or "cmb".
        for where, before, after in [("cell", "5 cm", "5 mm"),
                                      ("cell", "5 mg", "5 kg"),
                                      ("cell", "cm", "mm"),
                                      ("title", "−2 cm", "−2 mm"),
                                      ("foot", "−2 cm<sup>b</sup>", "−2 mm<sup>b</sup>")]:
            with self.subTest(where=where, before=before):
                data = chart(quantities=True)
                title, body, foot = data[0]["units"]
                if where == "cell":
                    col = {"5 cm": 1, "5 mg": 2, "cm": 3}[before]
                    head = body["rows_vi"][0]
                    head[col] = head[col].replace(before, after)
                else:
                    row = title if where == "title" else foot
                    row["vi"] = row["vi"].replace(before, after)
                self.setup(data, quantities=True)
                self.assertIn("inline quantities", self.run_case("hold", expect=2))

    def test_missing_glyph_overflow_and_damaged_second_pdf_never_published(self):
        from reportlab.pdfgen.canvas import Canvas

        for text, message in [("X"*100, "overflow"), ("\U0001f4c3", "missing inline glyph")]:
            data = chart()
            data[0]["units"][1]["rows_vi"][0][0] = text
            self.setup(data)
            self.assertIn(message, self.run_case("bad", self.pin(self.signed()), 2))
        self.setup()
        args = self.pin(self.signed())
        from booktranslate import table_inline

        original_draw = table_inline.draw

        def overlap(canvas, names, matrix, box, line, baseline, expected):
            if line[0][0] == "W":
                line[1][3] = line[0][3]
            original_draw(canvas, names, matrix, box, line, baseline, expected)

        with patch.object(table_inline, "draw", overlap):
            self.assertIn("overlapping", self.run_case("bad", args, 2))

        orig = Canvas.drawString
        for fault in ("baseline", "substitute", "white", "clip"):
            def damaged(c, x, y, text):
                if c._pagesize[0] == 595:
                    if fault == "baseline" and text == "a":
                        y -= 2
                    if fault == "substitute":
                        text = text.replace("✓", "X")
                    if fault == "white" and text == "✓":
                        c.setFillColorRGB(1, 1, 1)
                    if fault == "clip" and text == "−2 cm":
                        mask = c.beginPath()
                        mask.moveTo(x+9, y-3)
                        mask.lineTo(x+60, y-3)
                        mask.lineTo(x+60, y+20)
                        mask.lineTo(x+9, y+20)
                        mask.close()
                        c.clipPath(mask, stroke=0, fill=0)
                orig(c, x, y, text)
            with self.subTest(fault=fault), patch.object(Canvas, "drawString", damaged):
                self.assertIn("clip" if fault == "clip" else "inline", self.run_case("bad", args, 2))
