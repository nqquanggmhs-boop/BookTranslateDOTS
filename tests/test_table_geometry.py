"""Measured paper-sheet grid, never a medical document or a publication."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from booktranslate.import_gmhs import import_batch
from booktranslate.storage import decode, digest, encode
from booktranslate.table_geometry import inspect_table, main


def paper(rotation=90):
    horizontal = [30, 50, 330, 170]
    vertical = [30, 50, 150, 350]
    en = [["Paper", "Length (cm)", ""], ["", "Left", "Right"], ["Fold", "−2 cm", "1.5 cm"]]
    vi = [["Giấy", "Chiều dài (cm)", ""], ["", "Trái", "Phải"], ["Nếp", "−2 cm", "1,5 cm"]]
    region = dict(id="sheet", kind="table", table_num="5.1", title_en="Paper size",
                  footnote_en="Before cutting", rotated=rotation, bbox=[20, 30, 350, 380],
                  body_bbox=vertical if rotation else horizontal, rows_en=deepcopy(en),
                  cell_colspans=[[0, 1, 2]], cell_rowspans=[[0, 0, 2]])
    page = dict(page_num_1based=3, page_index=2, book_page=8, width=400, height=500,
                regions=[region])
    layout = dict(chapter_slug="sheets", chapter_number=5, pages=[page])
    title = dict(uid="sheet_title", page=3, kind="table_title", table_num="5.1",
                 en=region["title_en"], vi="Khổ giấy")
    rows = dict(uid="sheet_rows", page=3, kind="table_rows", table_num="5.1",
                rows_en=en, rows_vi=vi, is_continuation=False)
    foot = dict(uid="sheet_foot", page=3, kind="table_footnote",
                en=region["footnote_en"], vi="Trước khi cắt")
    batch = dict(chapter_slug="sheets", chapter_number=5, pages_1based=[3], book_pages=[8],
                 units_count=3, units=[title, rows, foot])
    grid = dict(schema=1, page=3, table="sheet", rotated=rotation,
                x_edges=[0, 70, 195, 300], y_edges=[0, 30, 80, 120])
    return batch, layout, grid


def inputs(batch, layout, grid):
    return (encode(batch), encode(layout),
            encode(dict(grid, batch_sha256=digest(encode(batch)),
                        layout_sha256=digest(encode(layout)))),
            encode({"traps": [{"hard_forbidden": ["không được phép"]}]}))


class GeometryTests(unittest.TestCase):
    def test_source_to_upright_round_trip_and_distinct_anchors(self):
        for angle, first, last in [(0, [30, 50, 100, 130], [225, 130, 330, 170]),
                                   (90, [30, 280, 110, 350], [110, 50, 150, 155]),
                                   (270, [70, 50, 150, 120], [30, 245, 70, 350])]:
            with self.subTest(angle=angle):
                result = inspect_table(*inputs(*paper(angle)))
                cells, slots = result["cells"], result["slots"]
                self.assertEqual((result["page"], result["book_page"]), (3, 8))
                self.assertEqual(len(cells), 7)
                self.assertEqual((cells[0]["bbox"], cells[-1]["bbox"]), (first, last))
                self.assertEqual((cells[0]["rowspan"], cells[1]["colspan"]), (2, 2))
                self.assertEqual(slots[0][0], slots[1][0])
                self.assertEqual(slots[0][1], slots[0][2])
                self.assertEqual(set(sum(slots, [])), {c["id"] for c in cells})
                self.assertEqual(cells[-2]["translation"], "−2 cm")
                self.assertEqual(result["parts"]["foot"]["translation"], "Trước khi cắt")
                for cell in cells:
                    x, y, u, v = cell["bbox"]
                    expected = {0: [x-30, y-50, u-30, v-50],
                                90: [350-v, x-30, 350-y, u-30],
                                270: [y-50, 150-u, v-50, 150-x]}[angle]
                    self.assertEqual(cell["upright_bbox"], expected)

    def test_crossing_span_with_two_free_starts_and_nonempty_covered_slot(self):
        batch, layout, grid = paper()
        reg = layout["pages"][0]["regions"][0]
        reg.update(cell_colspans=[[1, 0, 2]], cell_rowspans=[[0, 1, 2]])
        for k, v in (("rows_en", [["Paper", "Width", "Length"], ["Side", "", "Right"]]),
                     ("rows_vi", [["Giấy", "Rộng", "Dài"], ["Cạnh", "", "Phải"]])):
            batch["units"][1][k][:2] = v
        reg["rows_en"] = batch["units"][1]["rows_en"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            inspect_table(*inputs(batch, layout, grid))
        for key in ("rows_en", "rows_vi"):
            batch, layout, grid = paper()
            batch["units"][1][key][0][2] = "extra"
            layout["pages"][0]["regions"][0]["rows_en"] = batch["units"][1]["rows_en"]
            with self.assertRaisesRegex(ValueError, "covered slot"):
                inspect_table(*inputs(batch, layout, grid))

    def test_strict_span_geometry_and_cross_record_checks(self):
        for index, key, bad in [
                (0, "rotated", 270), (0, "cell_colspans", [[0, 1, 1]]),
                (0, "is_continuation", True), (0, "table_num", "7.9"),
                (0, "page", 3.0), (0, "graphic_body", True), (1, "rotated", True),
                (1, "cell_rowspans", [[0, 0, 2], [0, 0, 2]]),
                (1, "cell_colspans", [[0, 1, 3]]), (1, "cell_rowspans", [[False, 0, 2]]),
                (1, "cell_rowspans", [[0, 0, 2], [0, 2, 2]]),
                (1, "cell_rowspans", [[0, -1, 2]]), (1, "is_continuation", True),
                (1, "title_en", "unexpected"), (1, "footnote_en", ""),
                (1, "body_bbox", [1, 50, 121, 350]), (1, "rows_vi", []),
                (2, "rotated", 270), (2, "x_edges", [0, 70, 70, 300]),
                (2, "x_edges", [0, 1, 5, 305]), (2, "y_edges", [False, 30, 80, 120]),
                (3, "book_page", True), (3, "page_num_1based", 3.0), (3, "page_index", 1),
                (4, "chapter_slug", "wrong"), (4, "book_pages", [9]), (4, "units_count", True)]:
            batch, layout, grid = paper()
            page = layout["pages"][0]
            (batch["units"][1], page["regions"][0], grid, page, batch)[index][key] = bad
            with self.subTest(index=index, key=key, bad=bad), self.assertRaises(ValueError):
                inspect_table(*inputs(batch, layout, grid))

    def test_translation_guard_and_input_pins(self):
        for row, col, value in [(0, 1, "Chiều dài (mm)"), (2, 1, "2 cm"), (2, 2, "1,5 mm"),
                                (2, 0, "không được phép"), (2, 2, "")]:
            batch, layout, grid = paper()
            batch["units"][1]["rows_vi"][row][col] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                inspect_table(*inputs(batch, layout, grid))
        for index in (0, 1):
            raw = list(inputs(*paper()))
            raw[index] += b"\n"
            with self.assertRaisesRegex(ValueError, "stale"):
                inspect_table(*raw)

    def test_compound_extent_is_one_cell_and_ambiguous_content_stays_blocked(self):
        batch, layout, grid = paper(270)
        reg = layout["pages"][0]["regions"][0]
        reg["cell_colspans"] = [[0, 0, 2]]
        for rows in (batch["units"][1]["rows_en"], batch["units"][1]["rows_vi"]):
            rows[0][2], rows[0][1], rows[1][1] = rows[0][1], "", ""
        reg["rows_en"] = batch["units"][1]["rows_en"]
        result = inspect_table(*inputs(batch, layout, grid))
        self.assertEqual(len(result["cells"]), 6)
        self.assertEqual(result["slots"][0][0], result["slots"][1][1])
        self.assertEqual(result["cells"][0]["bbox"], [70, 50, 150, 245])
        batch["units"].append(dict(uid="sheet_rows-r1c1", page=3, kind="body"))
        batch["units_count"] = 4
        with self.assertRaisesRegex(ValueError, "conflicting generated"):
            inspect_table(*inputs(batch, layout, grid))

    def test_merged_header_and_bare_marks_preserve_symbol_meaning(self):
        for en, vi in [("Length ≥ (cm)", "Chiều dài ≤ (cm)"),
                       ("Length ≥ (cm)", "Chiều dài (cm)"),
                       ("≥", "≤"), (">", "<"), ("≈", "="),
                       ("X+", "X−"), ("X−", "X"), ("X⁺", "X-"),
                       ("X₋", "X₊"), ("A >= B", "A > B")]:
            with self.subTest(en=en, vi=vi):
                batch, layout, grid = paper(270)
                row = batch["units"][1]
                row["rows_en"][0][1], row["rows_vi"][0][1] = en, vi
                layout["pages"][0]["regions"][0]["rows_en"] = deepcopy(row["rows_en"])
                with self.assertRaisesRegex(ValueError, "symbols or units"):
                    inspect_table(*inputs(batch, layout, grid))

    def test_rotated_merged_header_equivalent_marks_do_not_rewrite_text(self):
        from unicodedata import normalize
        for angle, en, vi in [
                (90, "Length ≥ (cm)", normalize("NFD", "Chiều dài >= (cm)")),
                (270, "Length ＜＝ (cm)", "Chiều dài ≤ (cm)"),
                (90, "X−", "X-"), (270, "X⁺", "X⁺"),
                (90, "Width ≥2 cm", "Rộng >=2 cm")]:
            with self.subTest(angle=angle, en=en, vi=vi):
                batch, layout, grid = paper(angle)
                row = batch["units"][1]
                row["rows_en"][0][1], row["rows_vi"][0][1] = en, vi
                layout["pages"][0]["regions"][0]["rows_en"] = deepcopy(row["rows_en"])
                anchor = inspect_table(*inputs(batch, layout, grid))["cells"][1]
                self.assertEqual((anchor["text"], anchor["translation"], anchor["colspan"]),
                                 (en, vi, 2))

    def test_extra_parts_and_duplicate_same_page_table_number_are_ambiguous(self):
        for uid, kind, number in [
                ("sheet_other_rows", "table_rows", "5.1"),
                ("sheet_other_title", "table_title", "5.1"),
                ("sheet_other_foot", "table_footnote", None)]:
            with self.subTest(uid=uid):
                batch, layout, grid = paper()
                part = dict(uid=uid, page=3, kind=kind)
                if number is not None:
                    part["table_num"] = number
                batch["units"].append(part)
                batch["units_count"] += 1
                with self.assertRaisesRegex(ValueError, "ambiguous table"):
                    inspect_table(*inputs(batch, layout, grid))
        batch, layout, grid = paper()
        layout["pages"][0]["regions"].append(dict(id="second", kind="table", table_num="5.1"))
        with self.assertRaisesRegex(ValueError, "ambiguous table"):
            inspect_table(*inputs(batch, layout, grid))

    def test_unrelated_table_same_page_and_same_number_other_page_are_not_selected(self):
        batch, layout, grid = paper(270)
        expected = inspect_table(*inputs(batch, layout, grid))
        other = dict(id="other", kind="table", table_num="5.2")
        layout["pages"][0]["regions"].append(other)
        batch.update(pages_1based=[3, 4], book_pages=[8, 9], units_count=6)
        batch["units"] += [dict(uid="other_rows", page=3, kind="table_rows", table_num="5.2"),
                           dict(uid="other_foot", page=3, kind="table_footnote"),
                           dict(uid="different_rows", page=4, kind="table_rows", table_num="5.1")]
        result = inspect_table(*inputs(batch, layout, grid))
        self.assertEqual((result["cells"], result["parts"]), (expected["cells"], expected["parts"]))

    def test_cli_sidecar_does_not_authorize_old_import(self):
        with TemporaryDirectory() as d, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            root = Path(d).resolve()
            files = [root / n for n in ("batch", "layout", "grid", "rules")]
            raw = inputs(*paper())
            for p, data in zip(files, raw):
                p.write_bytes(data)
            output = root / "proof"
            args = [str(files[0]), "--layout", str(files[1]), "--grid", str(files[2]),
                    "--rules", str(files[3]), "--out", str(output)]
            files[0].write_bytes(raw[0] + b" ")
            self.assertEqual(main(args), 2)
            self.assertFalse(output.exists())
            files[0].write_bytes(raw[0])
            self.assertEqual(main(args), 0)
            data = decode((output / "table-geometry.json").read_bytes())
            self.assertEqual(data, inspect_table(*raw))
            self.assertEqual(data["status"], "needs_geometry_review")
            self.assertEqual(main(args), 2)
            with self.assertRaisesRegex(ValueError, "rotated"):
                import_batch(files[0], files[1], root, root / "unsupported", "book", "c5", "Paper")
            self.assertFalse((root / "unsupported").exists())
