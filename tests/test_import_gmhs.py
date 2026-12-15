"""Neutral, synthetic geometry. No PDF or legacy code is needed."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from booktranslate.checkpoint import checkpoint, progress, resume
from booktranslate.import_gmhs import import_batch, main
from booktranslate.pipeline import assess, load_project
from booktranslate.storage import decode, digest, encode
from tests.test_intake import tiny_png


def pair():
    x = dict(text_en="Width −1.5 cm", bbox=[12, 15, 95, 25], dir=[1, 0], size=8)
    y = dict(text_en="Front side", bbox=[14, 30, 68, 40], dir=[0, -1], size=7)
    h = dict(en="Paper color", bbox=[21, 198, 80, 212], dir=[1, 0], size=8, bold=True)
    figure = dict(id="fig", kind="figure_caption", image="assets/paper.png",
                  bbox=[10, 130, 240, 149], graphic_bbox=[10, 10, 240, 122],
                  en="The sample", tier1_axis_candidates=[x, y])
    graphic = dict(id="grid", kind="table", graphic_body=True, rows_en=[],
                   title_en="Colors", title_bbox=[10, 156, 220, 184],
                   graphic_bbox=[10, 188, 225, 287], image="assets/colors.png",
                   tier1_axis_candidates=[h])
    grid = dict(id="data", kind="table", bbox=[10, 300, 260, 425],
                rows_en=[["Side", "Length"], ["Left", "2 cm"]])
    page = dict(page_num_1based=3, book_page=21, width=300, height=450,
                regions=[figure, graphic, grid])
    layout = dict(chapter_slug="paper", source_pdf="never/open/a/project/path",
                  pages=[page, dict(page_num_1based=4)])
    caption = dict(uid="fig", kind="figure_caption", page=3, image=figure["image"],
                   en=figure["en"], vi="Mẫu giấy", tier1_axis_candidates=[x, y],
                   tier1_axis_vi=[
                       dict(bbox=y["bbox"], text_vi="Mặt trước", dir=[0, -1]),
                       dict(bbox=[12, 15, 99, 25], redact_bbox=x["bbox"], size_vi=7.5,
                            text_vi="Chiều rộng −1,5 cm", pad=0)])
    title = dict(uid="grid_title", kind="table_title", page=3, en="Colors", vi="Màu sắc",
                 tier1_axis_candidates=[h], tier1_axis_vi=[
                     dict(bbox=h["bbox"], text_vi="Màu giấy", bold=True)])
    cells = dict(uid="data_rows", kind="table_rows", page=3, rows_en=grid["rows_en"],
                 rows_vi=[["Cạnh", "Độ dài"], ["Trái", "2 cm"]])
    batch = dict(chapter_slug="paper", pages_1based=[3], book_pages=[21],
                 units=[caption, title, cells])
    return deepcopy(batch), deepcopy(layout)


class GMHSVisualTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.batch, self.layout = self.root / "batch.json", self.root / "layout.json"
        self.out, self.assets = self.root / "project", self.root / "assets"
        self.path = self.out / "project.json"
        self.assets.mkdir()
        for name in ("paper.png", "colors.png"):
            (self.assets / name).write_bytes(tiny_png())

    def run_import(self, batch, layout):
        self.batch.write_bytes(encode(batch))
        self.layout.write_bytes(encode(layout))
        import_batch(self.batch, self.layout, self.assets, self.out, "demo", "C3", "Mẫu giấy")
        (self.out / "glossary_rules.json").write_bytes(
            encode({"traps": [{"hard_forbidden": ["không dùng"]}]}))

    def test_batch_and_layout_bind_by_source_coordinate_not_order(self):
        self.run_import(*pair())
        run = assess(self.path)
        self.assertFalse(run.blocked)
        cap, label, second, title, header, *cells = run.segments
        self.assertEqual((label["id"], label["text"], label["translation"]),
                         ("fig-label-1", "Width −1.5 cm", "Chiều rộng −1,5 cm"))
        self.assertEqual(label["bbox"], [12, 15, 99, 25])
        self.assertEqual(second["translation"], "Mặt trước")
        self.assertEqual(cap["asset"], label["asset"])
        self.assertEqual(header["text"], "Paper color")
        self.assertEqual(header["asset"], title["asset"])
        self.assertEqual(title["id"], "grid_title")
        self.assertEqual([s["kind"] for s in run.segments[:5]],
                         ["caption", "label", "label", "caption", "label"])
        self.assertEqual([(c["row"], c["col"]) for c in cells],
                         [(1, 1), (1, 2), (2, 1), (2, 2)])
        self.assertEqual(run.source.assets["assets/colors.png"], tiny_png())
        raw = (self.out / "gmhs-visual.json").read_bytes()
        self.assertEqual(run.source.project["origin"]["input_sha256"], digest(raw))
        side = decode(raw)
        self.assertEqual(side["layout_sha256"], digest(self.layout.read_bytes()))
        self.assertEqual(side["batch_sha256"], digest(self.batch.read_bytes()))
        self.assertEqual(side["tier1_axis_vi"]["fig-label-1"]["size_vi"], 7.5)
        self.assertTrue(side["graphics"]["grid_title"]["graphic_body"])
        self.assertEqual(side["pages"][0]["figures"]["fig"]["redactions"],
                         {"fig-label-1": [[12, 15, 95, 25]]})
        self.assertNotIn(b"never/open", raw)

    def test_pending_label_and_checkpoint_pin_sidecar(self):
        batch, layout = pair()
        batch["units"][0]["tier1_axis_vi"].pop()
        self.run_import(batch, layout)
        self.assertEqual(progress(self.path)["next_uid"], "fig-label-1")
        with self.assertRaisesRegex(ValueError, "translation"):
            assess(self.path)
        snapshot = self.root / "snapshot"
        pin = checkpoint(self.path, snapshot)["checkpoint_sha256"]
        packet = self.out / "translations.json"
        packet.unlink()
        meta = self.out / "gmhs-visual.json"
        raw = meta.read_bytes()
        meta.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "metadata"):
            resume(self.path, snapshot, pin)
        self.assertFalse(packet.exists())
        meta.write_bytes(raw)
        resume(self.path, snapshot, pin)
        self.assertEqual(progress(self.path)["pending"], 1)
        source = self.out / "source.json"
        source.write_bytes(source.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "metadata"):
            load_project(self.path)

    def test_caption_split_and_table_footnote_keep_draft_boxes_and_order(self):
        batch, layout = pair()
        fig, table, _ = layout["pages"][0]["regions"]
        fig["cont_bbox"] = [243, 130, 270, 146]
        batch["units"][0].update(split_needed=True, split_ratio=0.4, vi="Mẫu||SPLIT||giấy")
        table.update(footnote_en="Note", footnote_bbox=[10, 288, 210, 298])
        units = batch["units"]
        units.insert(2, dict(kind="table_footnote", uid="grid_foot", page=3,
                             en="Note", vi="Ghi chú"))
        self.run_import(batch, layout)
        run = assess(self.path)
        self.assertEqual(run.segments[0]["translation"], "Mẫu giấy")
        self.assertEqual(run.segments[5]["id"], "grid_foot")
        self.assertEqual(run.segments[5]["bbox"], table["footnote_bbox"])
        side = decode((self.out / "gmhs-visual.json").read_bytes())
        self.assertEqual(side["pages"][0]["boxes"]["fig"], [fig["bbox"], fig["cont_bbox"]])
        self.assertEqual(side["splits"]["fig"]["split_ratio"], 0.4)

    def test_no_detected_labels_is_not_a_tier2_approval(self):
        batch, layout = pair()
        del batch["units"][0]["tier1_axis_candidates"]
        del batch["units"][0]["tier1_axis_vi"]
        layout["pages"][0]["regions"][0]["tier1_axis_candidates"] = []
        self.run_import(batch, layout)
        side = decode((self.out / "gmhs-visual.json").read_bytes())
        self.assertIsNone(side["graphics"]["fig"]["tier"])
        self.assertIsNone(side["pages"][0]["figures"]["fig"]["policy"])

    def test_assessment_checks_signs_and_units_on_labels_and_cells(self):
        batch, layout = pair()
        batch["units"][0]["tier1_axis_vi"][1]["text_vi"] = "Chiều rộng 1,5 cm"
        batch["units"][2]["rows_vi"][1][1] = "2 mm"
        self.run_import(batch, layout)
        run = assess(self.path)
        self.assertTrue(run.blocked)
        self.assertEqual({x["id"] for x in run.report["findings"] if x["severity"] == "error"},
                         {"fig-label-1", "data_rows-r2c2"})

    def test_reject_bad_joins_geometry_and_unsupported_masks_without_output(self):
        for case in range(19):
            batch, layout = pair()
            fig, table, rows = batch["units"]
            regions = layout["pages"][0]["regions"]
            target = fig["tier1_axis_vi"][0]
            with self.subTest(case=case), self.assertRaises(ValueError):
                if case == 0:
                    layout["chapter_slug"] = "unrelated"
                elif case == 1:
                    batch["book_pages"] = [10]
                elif case == 2:
                    regions[0]["graphic_bbox"] = [10, 10, 400, 200]
                elif case == 3:
                    target["bbox"] = [1, 1, 11, 19]
                elif case == 4:
                    target["text_en"] = "Different label"
                elif case == 5:
                    fig["tier1_axis_vi"].append(target)
                elif case == 6:
                    target["text_vi"] = ""
                elif case == 7:
                    target["html_vi"] = "<b>unreviewed</b>"
                elif case == 8:
                    table["tier1_axis_candidates"][0]["en"] = "changed"
                elif case == 9:
                    regions[1]["image"] = "assets/../colors.png"
                elif case == 10:
                    regions[2]["cell_colspans"] = [[0, 0, 2]]
                elif case == 11:
                    rows["rows_en"][1].reverse()
                elif case == 12:
                    batch["units"].pop(1)
                elif case == 13:
                    target["bbox"] = [False, 30, 68, 40]
                elif case == 14:
                    regions[1]["footnote_en"] = "Missing footnote"
                elif case == 15:
                    layout["pages"][0]["page_index"] = 7
                elif case == 16:
                    regions[1]["rows_en"] = [["unmapped"]]
                elif case == 17:
                    regions[0]["fig_num"] = "wrong"
                else:
                    batch["units"].append(dict(uid="fig-label-1", kind="p", en="A", page=3))
                self.run_import(batch, layout)
            self.assertFalse(self.out.exists())

    def test_boundary_touching_labels_and_standalone_units_keep_exact_text(self):
        batch, layout = pair()
        fig = batch["units"][0]
        fig["vi"] = "Mẫu giấy"
        fig["tier1_axis_candidates"][0]["text_en"] = "°C"
        fig["tier1_axis_candidates"][1]["text_en"] = "mL/kg"
        layout["pages"][0]["regions"][0]["tier1_axis_candidates"] = fig["tier1_axis_candidates"]
        fig["tier1_axis_vi"][0]["text_vi"] = "mL/kg"
        fig["tier1_axis_vi"][1].update(bbox=[12, 15, 99, 30], text_vi="°C")
        batch["units"][2]["rows_en"][1][1] = "cm"
        layout["pages"][0]["regions"][2]["rows_en"][1][1] = "cm"
        batch["units"][2]["rows_vi"][1][1] = "cm"
        self.run_import(batch, layout)
        records = {r["id"]: (r["text"], r["vi"]) for r in assess(self.path).segments}
        self.assertEqual(records["fig-label-1"], ("°C", "°C"))
        self.assertEqual(records["fig-label-2"], ("mL/kg", "mL/kg"))
        self.assertEqual(records["data_rows-r2c2"], ("cm", "cm"))

    def test_reject_conflicting_effective_label_boxes_via_cli(self):
        for mode in ("same", "overlap", "pending"):
            batch, layout = pair()
            labels = batch["units"][0]["tier1_axis_vi"]
            colliding = labels[0]["bbox"]
            if mode == "pending":
                labels.pop(0)
            labels[-1]["bbox"] = colliding if mode != "overlap" else [16, 32, 105, 42]
            with self.subTest(mode=mode):
                self.assert_cli_refused(batch, layout, "overlapping label placements")

    def test_reject_unbound_graphic_bbox_before_staging_via_cli(self):
        for where, box in (("region", [12, 425, 120, 442]), ("text_table", [15, 310, 80, 340]),
                           ("unit", [15, 310, 80, 340]), ("region", []), ("unit", False)):
            batch, layout = pair()
            regions = layout["pages"][0]["regions"]
            if where == "region":
                regions.append(dict(id="loose", kind="figure", fig_num="Z", graphic_bbox=box))
            elif where == "text_table":
                regions[2]["graphic_bbox"] = box
            else:
                batch["units"][2]["graphic_bbox"] = box
            with self.subTest(where=where, box=box):
                self.assert_cli_refused(batch, layout, "unbound graphic_bbox")

    def test_accept_plain_boxes_null_placeholders_and_ignore_unselected_regions(self):
        batch, layout = pair()
        box = [12, 425, 120, 442]
        regions = layout["pages"][0]["regions"]
        regions.append(dict(id="line", kind="divider", bbox=box))
        regions[2]["graphic_bbox"] = None
        batch["units"][2]["graphic_bbox"] = None
        layout["pages"][1]["regions"] = [dict(id="loose", kind="figure", graphic_bbox=box)]
        self.run_import(batch, layout)
        side = decode((self.out / "gmhs-visual.json").read_bytes())
        self.assertEqual(set(side["graphics"]), {"fig", "grid_title"})
        self.assertEqual([p["page"] for p in side["pages"]], [3])

    def test_reject_rotated_tables_extra_rows_and_spans_via_cli(self):
        for location, value, diagnostic in (
                ("graphic_region", {"rotated": True}, "rotated"),
                ("graphic_region", {"rotated": 90}, "rotated"),
                ("graphic_region", {"cell_rowspans": [[0, 0, 2]]}, "merged"),
                ("graphic_region", {"rows_vi": [["Màu cam"]]}, "unexpected table row content"),
                ("text_region", {"rotated": 270}, "rotated"),
                ("text_region", {"rows_vi": [["Màu cam"]]}, "unexpected table row content"),
                ("graphic_unit", {"rows_en": [["Object A"]], "rows_vi": [["Vật A"]]},
                 "unexpected table row content"),
                ("graphic_unit", {"rotated": 90}, "rotated"),
                ("text_unit", {"cell_rowspans": [[0, 0, 2]]}, "merged"),
                ("text_unit", {"cell_colspans": [[0, 0, 2]]}, "merged"),
                ("text_unit", {"rotated": 180}, "rotated"),
                ("text_unit", {"cell_colspans": False}, "merged")):
            batch, layout = pair()
            regions = layout["pages"][0]["regions"]
            records = dict(graphic_region=regions[1], text_region=regions[2],
                           graphic_unit=batch["units"][1], text_unit=batch["units"][2])
            records[location].update(value)
            with self.subTest(location=location, value=value):
                self.assert_cli_refused(batch, layout, diagnostic)

    def test_reject_boolean_or_malformed_printed_page_via_cli(self):
        for observed, claimed in ((1, [True]), (True, [1]), (0, [0]), (1, [1.0]),
                                  (1, 1), (1, [1, 2]), (1, [2]), (1, [None])):
            batch, layout = pair()
            layout["pages"][0]["book_page"] = observed
            batch["book_pages"] = claimed
            with self.subTest(observed=observed, claimed=claimed):
                self.assert_cli_refused(batch, layout, "printed page")

    def assert_cli_refused(self, batch, layout, message):
        self.batch.write_bytes(encode(batch))
        self.layout.write_bytes(encode(layout))
        with TemporaryDirectory(dir=self.root) as case:
            folder = Path(case)
            out = folder / "project"
            argv = [str(self.batch), "--layout", str(self.layout), "--assets", str(self.assets),
                    "--out", str(out), "--book", "paper", "--chapter", "C3", "--title", "Paper"]
            output = StringIO()
            with redirect_stdout(StringIO()), redirect_stderr(output):
                result = main(argv)
            self.assertEqual(result, 2, output.getvalue())
            self.assertIn(message, output.getvalue())
            self.assertFalse(out.exists())
            self.assertFalse(list(folder.glob(".booktranslate-*")))

    def test_cli_fresh_output_only(self):
        batch, layout = pair()
        self.batch.write_bytes(encode(batch))
        self.layout.write_bytes(encode(layout))
        argv = [str(self.batch), "--layout", str(self.layout), "--assets", str(self.assets),
                "--out", str(self.out), "--book", "paper", "--chapter", "C3", "--title", "Paper"]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(argv), 0)
            before = self.path.read_bytes()
            self.assertEqual(main(argv), 2)
            self.assertEqual(self.path.read_bytes(), before)
