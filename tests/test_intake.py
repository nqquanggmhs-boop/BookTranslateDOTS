"""All pages, figures and manifests are created in memory or temporary directories."""
from __future__ import annotations

import hashlib
from importlib.util import find_spec
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from booktranslate.intake import extract_pdf, load_source


def tiny_png():
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0\x80\x80\x80")) + chunk(b"IEND", b""))


def source(*segments):
    return {"schema": 1, "chapters": [{"id": "ch1", "title": "Bản mẫu", "segments": segments}]}


def segment(**fields):
    return {"id": "s1", "page": 1, "kind": "paragraph", "text": "   A\u0301 — ví dụ  ", **fields}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "source.json"
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.png = tiny_png()
        (self.assets / "fig_p1_1.png").write_bytes(self.png)

    def read(self, doc):
        self.path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8-sig")
        return load_source(self.path)

    def test_exact_hash_order_and_segment_types(self):
        doc = source(segment(kind="heading"), segment(id="b", page=2, split_count=2),
                     segment(id="c", page=2, kind="table_cell", table="t", row=1, col=2,
                             bbox=[1, 2, 30.2, 70]))
        doc["chapters"].append(dict(id="ch2", title="B", segments=[segment(id="d", kind="reference")]))
        rows, assets = self.read(doc)
        self.assertEqual([r["id"] for r in rows], ["s1", "b", "c", "d"])
        self.assertEqual(rows[0]["source_sha256"], hashlib.sha256(segment()["text"].encode()).hexdigest())
        self.assertEqual((rows[0]["chapter_title"], rows[-1]["chapter"]), ("Bản mẫu", "ch2"))
        self.assertNotIn("bbox_space", rows[2])
        self.assertEqual(assets, {})

    def test_unknown_keys_duplicate_keys_and_invalid_json(self):
        for data in ('{"schema":1,"schema":1}', '{"a":NaN}', '{"a":1e400}', "[true", "[null]"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.path.write_text(data, encoding="utf-8")
                load_source(self.path)
        for doc in (source(), {**source(segment()), "schema": True}, {**source(segment()), "api": "x"},
                    source(segment(source_sha256="fake")), source(segment(bbox_space="normalized"))):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                self.read(doc)

    def test_strict_types_bounds_and_invariants(self):
        for key, values in {
            "id": ["../oops", "a" * 65, None, 1, ""],
            "page": [0, -1, 1.5, True, 1_000_001, 10**200],
            "kind": [[], None, "fake"], "text": ["", None, "\t\n", "foo\0bar"],
            "split_count": [False, 0, 17, 1.5],
            "bbox": [[0, 0, 0, 1], [True, 0, 2, 3], [0, 1, 3, float("inf")], [0, 1, 2]],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.read(source(segment(**{key: value})))

    def test_duplicate_locations_and_page_order(self):
        cell = segment(kind="table_cell", table="t", row=1, col=1)
        for doc in (source(segment(), segment()), source(segment(page=2), segment(id="s2")),
                    source(segment(row=1)), source(segment(kind="table_cell")),
                    source(segment(kind="reference", split_count=1)),
                    source(cell, {**cell, "id": "s2"}), source({**cell, "row": True})):
            with self.subTest(doc=doc), self.assertRaises(ValueError):
                self.read(doc)
        doc = source(segment())
        doc["chapters"].append(dict(id="ch2", title="Two", segments=[segment()]))
        with self.assertRaises(ValueError):
            self.read(doc)
        doc["chapters"][1].update(id="ch1", segments=[segment(id="s2")])
        with self.assertRaises(ValueError):
            self.read(doc)

    def test_shared_asset_is_staged_once(self):
        name = "assets/fig_p1_1.png"
        doc = source(segment(kind="caption", asset=name), segment(kind="label", id="L", asset=name))
        rows, actual = self.read(doc)
        self.assertEqual(actual, {name: self.png})
        self.assertEqual(rows[1]["asset"], name)
        with self.assertRaises(ValueError):
            self.read(source(segment(asset=name)))

    def test_unsafe_paths_missing_file_bad_signature(self):
        (self.assets / "not.png").write_text("<svg/>", encoding="ascii")
        (self.assets / "not.jpg").write_bytes(self.png)
        for name in ("assets/../bad.png", "assets/not.png", "assets/not.jpg", "assets/a.gif",
                     "assets/CON.png", "assets/Nul.txt.png", "assets/c:foo.jpg", "assets/a.jpg:pic.jpg",
                     "/tmp/y.png", "assets\\file.png", "https://example.org/y.png", "assets/no.png",
                     "assets//evil.png", "assets/./evil.png", "assets/COM2/evil.jpg", "assets/end./a.png"):
            with self.subTest(path=name), self.assertRaises(ValueError):
                self.read(source(segment(kind="caption", asset=name)))

    def test_windows_case_collision_in_prefixes(self):
        for a, b in (("A/a.png", "a/b.png"), ("file.png", "FILE.PNG/deep.png"),
                     ("same.png", "SAME.png")):
            with self.subTest(a=a):
                first = self.assets / a
                first.parent.mkdir(exist_ok=True)
                first.write_bytes(self.png)
                with self.assertRaisesRegex(ValueError, "collision"):
                    self.read(source(segment(kind="caption", asset=f"assets/{a}"),
                                     segment(id="y", kind="label", asset=f"assets/{b}")))

    def test_links_on_file_and_directory(self):
        target = self.root / "external"
        target.mkdir()
        (target / "p.png").write_bytes(self.png)
        try:
            (self.assets / "link").symlink_to(target, target_is_directory=True)
            (self.assets / "link.png").symlink_to(target / "p.png")
        except OSError:
            self.skipTest("Symlink creation not supported")
        for name in ("assets/link/p.png", "assets/link.png"):
            with self.assertRaisesRegex(ValueError, "(?i)links|reparse"):
                self.read(source(segment(kind="caption", asset=name)))

    def test_hard_link_is_not_an_independent_asset(self):
        try:
            (self.assets / "alias.png").hardlink_to(self.assets / "fig_p1_1.png")
        except OSError:
            self.skipTest("Hard links not available")
        with self.assertRaisesRegex(ValueError, "hard.link"):
            self.read(source(segment(kind="caption", asset="assets/alias.png")))

    def luka(self, caption="Page one", **fields):
        item = dict(file="fig_p1_1.png", page=1, box=[0.1, 0.25, 1, 0.7], source="raster",
                    width_px=1, height_px=1, drawings=0, placement="figure",
                    caption=caption, context="Do not translate this instead.")
        item.update(fields)
        doc = dict(pdf="ignored-source.pdf", dpi=180, total_pages=3, scanned_pages=[3], figures=[item])
        (self.assets / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
        return {**source(dict(id="f1", kind="caption", page=1, figure="fig_p1_1.png")),
                "luka_manifest": "assets/manifest.json"}

    def test_luka_manifest_resolves_only_named_figure(self):
        rows, assets = self.read(self.luka())
        self.assertEqual(assets, {"assets/fig_p1_1.png": self.png})
        self.assertEqual(rows[0]["text"], "Page one")
        self.assertEqual(rows[0]["bbox"], [0.1, 0.25, 1, 0.7])
        self.assertEqual(rows[0]["bbox_space"], "normalized")
        self.assertNotIn("context", rows[0])
        self.assertNotIn("figure", rows[0])

    def test_luka_requires_review_for_empty_or_shortened_caption(self):
        for caption in [None, "", "Intro...", "X…"]:
            doc = self.luka(caption)
            with self.subTest(caption=caption), self.assertRaises(ValueError):
                self.read(doc)
            doc["chapters"][0]["segments"][0]["text"] = "Full caption"
            self.assertEqual(self.read(doc)[0][0]["text"], "Full caption")

    def test_luka_bad_page_path_metadata_and_override(self):
        for fields in (dict(file="../evil.png"), dict(page=2), dict(drawings=True),
                       dict(placement="unexpected"), dict(box=[0, 0, 2, 2]), dict(width_px=False)):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.read(self.luka(**fields))
        for fields in (dict(page=2), dict(figure="../evil.png"), dict(text="Override"),
                       dict(asset="assets/fig_p1_1.png")):
            doc = self.luka()
            doc["chapters"][0]["segments"][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.read(doc)
        with self.assertRaises(ValueError):
            self.read({**self.luka(), "luka_manifest": "../manifest.json"})

    def test_pdf_is_optional_and_rejects_invalid_ranges(self):
        path = self.root / "demo.pdf"
        with patch.dict(sys.modules, {"pypdf": None}):
            with self.assertRaisesRegex(ValueError, "optional pypdf"):
                extract_pdf(path, "ch1", "Demo", 1, 1)
            for start, end in [(0, 1), (True, 2), (3, 2), (1, 513), (1, False)]:
                with self.assertRaisesRegex(ValueError, "range|integer"):
                    extract_pdf(path, "ch1", "Demo", start, end)

    @unittest.skipUnless(find_spec("pypdf"), "Optional PDF adapter")
    def test_pdf_page_range_stable_ids_and_blank_page_failure(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as N

        path = self.root / "demo.pdf"
        writer = PdfWriter()
        font = DictionaryObject({N("/Type"): N("/Font"), N("/Subtype"): N("/Type1"),
                                 N("/BaseFont"): N("/Helvetica")})
        for word in ("Alpha", "Bravo"):
            page = writer.add_blank_page(width=400, height=200)
            page[N("/Resources")] = DictionaryObject({N("/Font"): DictionaryObject({N("/F1"): font})})
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 40 100 Td ({word}) Tj ET".encode())
            page.replace_contents(stream)
        writer.add_blank_page(width=400, height=200)
        writer.write(str(path))
        rows, _ = self.read(extract_pdf(path, "ch1", "Demo", 1, 2))
        self.assertEqual([(r["page"], r["text"]) for r in rows], [(1, "Alpha"), (2, "Bravo")])
        one, _ = self.read(extract_pdf(path, "ch1", "Demo", 2, 2))
        self.assertEqual(one[0], rows[1])
        with self.assertRaisesRegex(ValueError, "OCR"):
            extract_pdf(path, "ch1", "Demo", 2, 3)
        with self.assertRaisesRegex(ValueError, "beyond PDF"):
            extract_pdf(path, "ch1", "Demo", 4, 4)
        writer.encrypt("fixture")
        writer.write(str(path))
        with self.assertRaisesRegex(ValueError, "Encrypted"):
            extract_pdf(path, "ch1", "Demo", 1, 1)
