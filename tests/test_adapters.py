"""Synthetic legacy contracts exercise import, check, approval and release together."""
from __future__ import annotations

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest

from booktranslate.adapters import gmhs_batch, initialize, luka_markdown
from booktranslate.export import release_files
from booktranslate.pipeline import assess, load_project
from booktranslate.storage import decode, encode
from tests.test_intake import tiny_png


def batch():
    return {"pages_1based": [3, 4], "units_count": 4, "units": [
        {"uid": "h1", "kind": "chapter_title", "page": 3, "en": "The board", "vi": "Tấm bảng"},
        {"uid": "body", "kind": "p", "page": 3, "en": "Top, center, bottom",
         "vi": "Trên,||SPLIT||giữa,||SPLIT||dưới",
         "split_needed": True, "split_target_uids": ["c1", "c2"], "split_ratios": [0.3, 0.7]},
        {"uid": "t_rows", "kind": "table_rows", "page": 4,
         "rows_en": [["Side", "Length"], ["Blue", "6.2 cm"]],
         "rows_vi": [["Cạnh", "Độ dài"], ["Xanh", "6,2 cm"]]},
        {"uid": "fig", "kind": "figure_caption", "page": 4, "image": "assets/fig.png",
         "en": "The blue tile", "vi": "Ô màu xanh"},
    ]}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.input = self.root / "input"
        self.out = self.root / "result"

    def start(self, fmt, data, assets=None):
        self.input.write_bytes(data)
        initialize(self.input, self.out, fmt, "demo", "ch", "Minh họa", None, None, assets)
        path = self.out / "project.json"
        (self.out / "glossary_rules.json").write_bytes(
            encode({"traps": [{"hard_forbidden": ["không dùng"]}]}))
        return path

    def test_luka_order_and_opaque_markup(self):
        md = b"<!-- p:4 -->Alpha<!-- /p:4 -->\n<!-- P: 5 -->**Bravo**<!-- /P: 5 -->"
        path = self.start("luka", md)
        packet = decode((self.out / "translations.json").read_bytes())
        self.assertEqual([(u["uid"], u["en"]) for u in packet["units"]],
                         [("ch-p4", "Alpha"), ("ch-p5", "**Bravo**")])
        self.assertEqual(load_project(path).project["origin"]["format"], "luka")
        with self.assertRaisesRegex(ValueError, "translation"):
            assess(path)

    def test_luka_rejects_dropped_pages_and_broken_tags(self):
        good = "<!-- p:4 -->Hello<!-- /p:4 -->"
        for raw in ("", "body", good + good, "before" + good, good + "after",
                    good + good.replace("4", "6"), good.replace("4", "0"),
                    "<!-- p:1 --><!-- p:2 -->A<!-- /p:2 --><!-- /p:1 -->",
                    "<!-- p:2 -->A<!-- /p:1 -->", "<!-- p:2 -->", "<!-- /p:2 -->",
                    "<!-- p:2 -->   <!-- /p:2 -->"):
            with self.subTest(markup=raw), self.assertRaises(ValueError):
                luka_markdown(raw.encode(), "ch", "Sample")

    def test_gmhs_source_draft_figures_grid_and_multi_split(self):
        assets = self.root / "assets"
        assets.mkdir()
        (assets / "fig.png").write_bytes(tiny_png())
        path = self.start("gmhs", encode(batch()), assets)
        run = assess(path)
        self.assertFalse(run.blocked)
        self.assertEqual(run.report["segments"], 7)
        self.assertEqual(run.report["pages"], 2)
        self.assertEqual(run.report["assets"], 1)
        self.assertEqual(run.segments[1]["translation"], "Trên, giữa, dưới")
        self.assertEqual(run.segments[5]["id"], "t_rows-r2c2")
        self.assertEqual(run.segments[5]["translation"], "6,2 cm")
        approval = {**run.decision(), "reviewer": "TEST", "approve_book": True,
                    "acknowledge": run.report["warnings"]}
        files = release_files(run, approval)
        self.assertEqual(files["assets/fig.png"], tiny_png())
        self.assertIn(b"<table>", files["reader.html"])
        self.assertIn(b'<td id="seg-t_rows-r2c2">6,2 cm</td>', files["reader.html"])
        path_vi = self.out / "translations.json"
        packet = decode(path_vi.read_bytes())
        packet["units"][1]["vi"] = "Trên,||SPLIT||giữa, dưới"
        path_vi.write_bytes(encode(packet))
        self.assertTrue(assess(path).blocked)

    def test_gmhs_missing_asset_and_unsafe_asset_paths_rollback(self):
        with self.assertRaises(ValueError):
            self.start("gmhs", encode(batch()))
        self.assertFalse(self.out.exists())
        for asset in ["assets/../pic.png", "C:/pic.png", "https://host/a.png",
                      "assets/missing.jpg", "assets/file.svg", "assets//x.png"]:
            doc = batch()
            doc["units"][-1]["image"] = asset
            with self.subTest(asset=asset), self.assertRaises(ValueError):
                self.start("gmhs", encode(doc), self.root)
            self.assertFalse(self.out.exists())

    def test_gmhs_incomplete_or_unsupported_data_never_dropped(self):
        for index, change in [
            (0, {"page": 0}), (0, {"uid": "body"}), (0, {"kind": "unknown"}),
            (1, {"split_target_uids": ["body", "next"]}), (1, {"split_ratios": [1]}),
            (1, {"split_needed": "yes"}), (1, {"split_needed": False}),
            (1, {"split_target_uid": "c1"}), (1, {"vi": 123}),
            (2, {"rows_vi": [["X"]]}), (2, {"rows_vi": [["Cạnh"], ["Xanh", "6,2 cm"]]}),
            (2, {"rows_en": []}), (2, {"graphic_body": True}),
            (3, {"tier1_axis_candidates": ["x"]}), (3, {"page": "4"}),
        ]:
            doc = batch()
            doc["units"][index].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                gmhs_batch(encode(doc), "ch", "Chapter")
        for meta in ({"units_count": 3}, {"pages_1based": [3, 4, 5]}, {"units": []},
                     {"pages_1based": [4, 3]}, {"pages_1based": [3, 3, 4]}, {"units": [{}]}):
            with self.subTest(meta=meta), self.assertRaises(ValueError):
                gmhs_batch(encode({**batch(), **meta}), "ch", "Chapter")

    def test_gmhs_single_split_and_english_only_table(self):
        for kind in ("p", "li", "ul_li"):
            doc = deepcopy(batch())
            doc["units"][1] = {"kind": kind, "page": 3, "uid": "li1", "en": "A B",
                               "split_needed": True, "split_target_uid": "li2", "split_ratio": 0.5}
            doc["units"][2]["rows_vi"] = []
            doc, values = gmhs_batch(encode(doc), "ch", "Demo")
            self.assertEqual(doc["chapters"][0]["segments"][1]["split_count"], 1)
            self.assertEqual(values["t_rows-r2c2"], "")

    def test_bad_format_arguments_do_not_open_other_files(self):
        self.input.write_bytes(b"unreadable")
        for fmt, first, last, assets in [("pdf", 1, None, None), ("luka", 1, 2, None),
                                         ("pdf", 1, 2, self.root), ("bogus", None, None, None)]:
            with self.assertRaises(ValueError):
                initialize(self.input, self.out, fmt, "b", "c", "T", first, last, assets)
            self.assertFalse(self.out.exists())

    @unittest.skipUnless(find_spec("pypdf"), "Optional PDF adapter")
    def test_pdf_init_on_broken_file_never_leaves_partial_output(self):
        self.input.write_bytes(b"not a pdf")
        with self.assertRaises(ValueError):
            initialize(self.input, self.out, "pdf", "b", "c", "Test", 1, 1, None)
        self.assertFalse(self.out.exists())
