"""Explicit measured blank cells. All inputs are synthetic paper-grid data."""
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from math import ceil, floor
import unittest

from booktranslate.storage import decode, digest
from booktranslate.table_geometry import inspect_table
from tests.test_table_geometry import inputs, paper
from tests import test_table_proofs as harness

BLANKS = ((2, 1), (5, 4), (12, 0), (16, 3))
PARTS = {"title": {"bbox": [98, 70, 514, 102], "rotated": 0},
         "foot": {"bbox": [98, 712, 514, 738], "rotated": 0}}


def long_grid():
    batch, layout, grid = paper(90)
    page = layout["pages"][0]
    page.update(width=620, height=820)
    region = page["regions"][0]
    region.update(bbox=[80, 68, 540, 758], body_bbox=[98, 106, 514, 706],
                  cell_colspans=[[0, 1, 2]], cell_rowspans=[])
    en = [["Paper", "Length ≥ (cm)", "", "Width (cm)", "Fold"]]
    vi = [["Giấy", "Chiều dài ≥ (cm)", "", "Rộng (cm)", "Nếp"]]
    for n in range(1, 17):
        en.append([f"Paper {n}", f"{n} cm", f"{n+1} cm", f"{n+2} cm", "Fold"])
        vi.append([f"Giấy {n}", f"{n} cm", f"{n+1} cm", f"{n+2} cm", "Nếp"])
    en[1][1] = vi[1][1] = "−2 cm"
    for r, c in BLANKS:
        en[r][c] = vi[r][c] = ""
    region["rows_en"] = deepcopy(en)
    batch["units"][1].update(rows_en=en, rows_vi=vi)
    grid.update(x_edges=[0, 120, 245, 352, 470, 600],
                y_edges=[0, *range(32, 417, 24)], blank_anchors=[list(x) for x in BLANKS])
    return batch, layout, grid


class BlankGeometryTests(unittest.TestCase):
    def test_explicit_blank_is_a_measured_anchor_not_a_span_hole(self):
        result = inspect_table(*inputs(*long_grid()))
        self.assertEqual((result["book_page"], result["page"], result["rotated"]), (8, 3, 90))
        by_id = {r["id"]: r for r in result["cells"]}
        self.assertEqual(len(by_id), 84)
        slots = result["slots"]
        self.assertEqual(slots[0][1], slots[0][2])
        self.assertFalse(by_id[slots[0][2]].get("blank"))
        self.assertEqual({slots[r][c] for r, c in BLANKS},
                         {k for k, v in by_id.items() if v.get("blank")})
        for r, c in BLANKS:
            cell = by_id[slots[r][c]]
            self.assertEqual((cell["text"], cell["translation"], cell["warnings"]), ("", "", []))
            self.assertEqual((cell["row"], cell["col"], cell["rowspan"], cell["colspan"]),
                             (r + 1, c + 1, 1, 1))
        self.assertEqual(by_id[slots[2][1]]["bbox"], [154, 461, 178, 586])

    def test_reject_implicit_ambiguous_or_coerced_blanks(self):
        declared = list(map(list, BLANKS))
        cases = [
            (None, "expected nonempty"),
            ([], "expected nonempty"),
            ({}, "expected nonempty"),
            ([[2, 1], [5, 4]], "empty source table text"),
            ([*declared, [2, 1]], "sorted and unique"),
            (declared[::-1], "sorted and unique"),
            (sorted([*declared, [0, 2]]), "covered slot"),
            (sorted([*declared, [0, 1]]), "unmerged anchor"),
        ]
        for invalid in ([17, 1], [2, 5], [-1, 1], [True, 1], [2.0, 1], [2, 1, 1], ""):
            cases.append(([*declared, invalid], "invalid blank anchor"))
        for value, reason in cases:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, reason):
                batch, layout, grid = long_grid()
                grid["blank_anchors"] = value
                inspect_table(*inputs(batch, layout, grid))
        batch, layout, grid = long_grid()
        grid.pop("blank_anchors")
        with self.assertRaises(ValueError):
            inspect_table(*inputs(batch, layout, grid))

    def test_reject_nonempty_counterpart_or_blank_spanning_more_than_one_slot(self):
        for source, target in [("", " "), (" ", ""), ("Nếp", ""), ("", "Fold"), ("\n", ""),
                               ("", None), ("<b></b>", "")]:
            with self.subTest(source=source, target=target), self.assertRaises(ValueError):
                batch, layout, grid = long_grid()
                batch["units"][1]["rows_vi"][2][1] = target
                batch["units"][1]["rows_en"][2][1] = source
                layout["pages"][0]["regions"][0]["rows_en"][2][1] = source
                inspect_table(*inputs(batch, layout, grid))
        batch, layout, grid = long_grid()
        layout["pages"][0]["regions"][0]["cell_rowspans"] = [[2, 1, 2]]
        for key in ("rows_en", "rows_vi"):
            batch["units"][1][key][3][1] = ""
        layout["pages"][0]["regions"][0]["rows_en"][3][1] = ""
        with self.assertRaises(ValueError):
            inspect_table(*inputs(batch, layout, grid))


class BlankProofTests(unittest.TestCase):
    setup_case = harness.TableProofTests.setup_case
    run_case = harness.TableProofTests.run_case
    signed = harness.TableProofTests.signed
    pin = harness.TableProofTests.pin

    def test_missing_or_unchecked_blank_requires_new_independent_signoff(self):
        self.setup_case(long_grid(), PARTS)
        review = self.signed()
        blank_ids = {self.geometry["slots"][r][c] for r, c in BLANKS}
        self.assertEqual(len(review["checked"]), 86)
        for uid in blank_ids:
            with self.subTest(uid=uid):
                self.assertTrue(review["checked"][uid])
                for checked in ({**review["checked"], uid: False},
                                {k: v for k, v in review["checked"].items() if k != uid}):
                    self.assertIn("stale or incomplete", self.run_case(
                        "held", self.pin(dict(review, checked=checked)), 2))

    def test_only_exact_observed_white_or_absent_fill_metadata_is_accepted(self):
        for value, expect in [("#ffffff", 0), ("#FFFFFF", 2), ("#fffffe", 2),
                              (True, 2), (None, 2), ("white", 2)]:
            with self.subTest(fill=value):
                data = paper()
                data[1]["pages"][0]["regions"][0]["fill"] = value
                self.setup_case(data)
                self.run_case("form", expect=expect)

    @harness.PDF
    @unittest.skipUnless(find_spec("fitz"), "optional raster PDF stack")
    def test_legacy_white_metadata_does_not_paint_over_existing_ink(self):
        import fitz
        from pypdf import PdfReader, PdfWriter
        from reportlab.pdfgen.canvas import Canvas

        data = long_grid()
        data[1]["pages"][0]["regions"][0]["fill"] = "#ffffff"
        self.setup_case(data, PARTS)
        self.run_case("proof", self.pin(self.signed()))
        u = self.geometry["slots"][2][1]
        x0,y0,x1,y1 = next(c["bbox"] for c in self.geometry["cells"] if c["id"] == u)
        x,y = round((x0+x1)/2), round((y0+y1)/2)

        # Synthetic opaque marker under an empty box. No book PDF is opened.
        backdrop = BytesIO()
        c = Canvas(backdrop, pagesize=(620,820))
        c.setFillColorRGB(1,0,0)
        c.circle(x,820-y,8,stroke=0,fill=1)
        c.save()
        merged = PdfWriter()
        merged.append_pages_from_reader(PdfReader(BytesIO(backdrop.getvalue())))
        with (self.root/"proof"/"table-original.pdf").open("rb") as proof:
            merged.pages[0].merge_page(PdfReader(proof).pages[0])
            buf = BytesIO()
            merged.write(buf)
        with fitz.open(stream=buf.getvalue(),filetype="pdf") as rendered:
            self.assertEqual(rendered[0].get_pixmap(alpha=False).pixel(x,y), (255,0,0))

    @harness.PDF
    def test_pdf_outlines_no_blank_text_and_pixel_edges_in_both_output_modes(self):
        from pypdf import PdfReader

        data = long_grid()
        data[1]["pages"][0]["regions"][0]["fill"] = "#ffffff"
        self.setup_case(data, PARTS)
        self.run_case("proof", self.pin(self.signed()))
        root = self.root / "proof"
        audit = decode((root / "table-audit.json").read_bytes())
        self.assertEqual((audit["page"], audit["book_page"], audit["status"]),
                         (3, 8, "needs_visual_review"))
        blanks = {self.geometry["slots"][r][c] for r, c in BLANKS}
        for mode, size in [("original", [620, 820]), ("reflow", [595, 842])]:
            with self.subTest(mode=mode):
                pdf = (root / f"table-{mode}.pdf").read_bytes()
                self.assertEqual(digest(pdf), audit[mode]["pdf_sha256"])
                doc = PdfReader(BytesIO(pdf), strict=True)
                page = doc.pages[0]
                self.assertEqual((len(doc.pages), [page.mediabox.width, page.mediabox.height],
                                  page.rotation), (1, size, 0))
                self.assertIn("−2 cm", page.extract_text())
                ops = page.get_contents().operations
                clips = [args for i, (args, op) in enumerate(ops[:-1])
                         if op == b"re" and ops[i+1][1] == b"W*"]
                outlines = [args for i, (args, op) in enumerate(ops[:-1])
                            if op == b"re" and ops[i+1][1] == b"S"]
                self.assertEqual(len(clips), 84)
                self.assertEqual(len(outlines), 84)
                for clip, rect in zip(clips, outlines):
                    expected = [.4, .4, float(clip[2])-.8, float(clip[3])-.8]
                    for actual, want in zip(rect, expected):
                        self.assertAlmostEqual(float(actual), want, places=3)
                self.assertEqual(sum(op in {b"f", b"F", b"f*", b"B", b"B*"}
                                     for _, op in ops), 0)  # never paint white over source content
                positions = audit[mode]["positions"]
                pdf_matrices = []

                def text_position(text, cm, *_):
                    if text.strip():
                        pdf_matrices.append(tuple(float(v) for v in cm))

                page.extract_text(visitor_text=text_position)
                for uid in blanks:
                    x0,y0,x1,y1 = positions[uid]["bbox"]
                    self.assertEqual((positions[uid]["font_pt"], positions[uid]["lines"]), (None, 0))
                    matrix = (0, 1, -1, 0, x1, size[1]-y1) if mode == "original" else (
                        1, 0, 0, 1, x0, size[1]-y1)
                    self.assertFalse(any(all(abs(a-b) < .01 for a, b in zip(cm, matrix))
                                         for cm in pdf_matrices))
                if find_spec("fitz"):
                    import fitz
                    with fitz.open(stream=pdf, filetype="pdf") as rendered:
                        px = rendered[0].get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
                        for uid in blanks:
                            x0,y0,x1,y1 = [2*v for v in positions[uid]["bbox"]]
                            x, y = round((x0+x1)/2), round((y0+y1)/2)
                            self.assertEqual(px.pixel(x, y), (255, 255, 255))
                            for a,b in [(x0,y),(x1,y),(x,y0),(x,y1)]:
                                self.assertTrue(any(min(px.pixel(xx, yy)) < 200
                                                    for xx in range(floor(a)-1, ceil(a)+2)
                                                    for yy in range(floor(b)-1, ceil(b)+2)),
                                                (uid, a, b))
