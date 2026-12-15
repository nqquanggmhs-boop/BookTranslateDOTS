"""Synthetic archive receipts; no actual archive, textbooks, OCR or network."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from booktranslate.archival_plate import _inventory, build, main, measure
from booktranslate.guardrails import parse_rules
from booktranslate.storage import decode, digest, encode

_RULES = encode({"traps": [{"hard_forbidden": ["không dùng"]}]})
_GUIDE = b"# Neutral glossary\n"
_ITEMS = [
    ("title", "caption", "en", "Paper sample", "Mẫu giấy", [1, 1, 60, 10]),
    ("axis", "plate_label", "de", "Breite −2,5 cm", "Chiều rộng −2,5 cm", [4, 10, 50, 20]),
    ("body", "historical_body", "de", "Die Probe bleibt trocken.", "Mẫu vẫn khô.", [4, 21, 80, 40]),
]


def reviewed(native):
    src, draft = [], []
    for uid, role, lang, text, vi, box in _ITEMS:
        src.append(dict(id=uid, role=role, source_lang=lang, source_text=text, bbox=box))
        draft.append(dict(id=uid, source_sha256=digest(text.encode()), vi=vi))
    draft = dict(schema=1, plate="plate", target_lang="vi", items=draft)
    scope = dict(schema=1, policy="historical_facsimile", plate="plate", printed=6, native=native,
                 items=src, counts=dict(caption=1, plate_label=1, historical_body=1), unresolved=[],
                 checked=dict(native_image=True, complete_inventory=True, language=True, roles=True),
                 prepared_by="Neutral A", reviewer="Neutral B", glossary_sha256=digest(_GUIDE),
                 glossary_rules_sha256=digest(_RULES), draft_sha256=digest(encode(draft)))
    return deepcopy(scope), deepcopy(draft)


def fixture(change="normal"):
    from PIL import Image
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, EncodedStreamObject,
                               NameObject as N, NumberObject as V)

    mode = "RGB" if change == "color" else "L"
    with Image.new(mode, (300, 200), (28, 53, 82) if mode == "RGB" else 192) as im:
        im.paste((90, 180, 20) if mode == "RGB" else 38, (0, 30, 150, 62))
        jf = BytesIO()
        im.save(jf, "JPEG")
    jpg = jf.getvalue()
    obj = EncodedStreamObject()
    obj._data = jpg  # Set synthetic JPEG bytes; do not invoke a PDF encoder.
    obj.update({N("/Type"): N("/XObject"), N("/Subtype"): N("/Image"), N("/Filter"): N("/DCTDecode"),
                N("/ColorSpace"): N("/DeviceRGB" if mode == "RGB" else "/DeviceGray"),
                N("/Width"): V(301 if change == "dimensions" else 300), N("/Height"): V(200),
                N("/BitsPerComponent"): V(8)})
    if change == "mask":
        obj[N("/SMask")] = N("/None")
    if change == "decode":
        obj[N("/Decode")] = ArrayObject([V(1), V(0)])
    writer = PdfWriter()
    page = writer.add_blank_page(108, 72)
    ref = writer._add_object(obj)
    page[N("/Resources")] = DictionaryObject({N("/XObject"): DictionaryObject({N("/Im"): ref})})
    stream = DecodedStreamObject()
    ops = { "rotate": b"q 0 108 -72 0 72 0 cm /Im Do Q",
            "aspect": b"q 104 0 0 72 0 0 cm /Im Do Q",
            "twice": b"q 108 0 0 72 0 0 cm /Im Do /Im Do Q",
            "unused": b"q 108 0 0 72 0 0 cm Q",
            "clip": b"q 0 0 104 72 re W n 108 0 0 72 0 0 cm /Im Do Q"}
    stream.set_data(ops.get(change, b"q 108 0 0 72 0 0 cm /Im Do Q"))
    page[N("/Contents")] = writer._add_object(stream)
    if change == "annotation":
        page[N("/Annots")] = ArrayObject()
    out = BytesIO()
    writer.write(out)
    return out.getvalue(), jpg


class InventoryTests(unittest.TestCase):
    def test_three_independent_roles_keep_en_and_de(self):
        native = {"bbox_pt": [0, 0, 108, 72]}
        scope, draft = reviewed(native)
        rows, _ = _inventory(scope, draft, native, parse_rules(_RULES))
        self.assertEqual([(row["role"], row["source_lang"]) for row in rows],
                         [("caption", "en"), ("plate_label", "de"), ("historical_body", "de")])

    def test_reject_stale_ambiguous_and_incomplete_item_provenance(self):
        native = {"bbox_pt": [0, 0, 108, 72]}
        mods = [
            lambda s, d: s["items"][1].update(source_lang="fr"),
            lambda s, d: s["items"][2].update(role="caption"),
            lambda s, d: s["items"][1].update(bbox=[4, 4, 400, 20]),
            lambda s, d: d["items"].reverse(),
            lambda s, d: d.update(target_lang="de"),
            lambda s, d: d["items"].pop(),
            lambda s, d: s.update(reviewer="Neutral-A"),
            lambda s, d: s.update(unresolved=["uncertain reading"]),
            lambda s, d: d["items"][1].update(vi="Chiều rộng 2,5 cm"),
            lambda s, d: d["items"][1].update(source_sha256="0"*64),
            lambda s, d: s.update(native={"bbox_pt": [0, 0, 107, 72]}),
        ]
        for i, change in enumerate(mods):
            scope, draft = reviewed(native)
            change(scope, draft)
            with self.subTest(case=i), self.assertRaises(ValueError):
                _inventory(scope, draft, native, parse_rules(_RULES))


@unittest.skipUnless(find_spec("pypdf") and find_spec("PIL"), "Optional archival raster dependencies")
class NativeTests(unittest.TestCase):
    def test_native_200ppi_is_not_viewing_resolution(self):
        for mode in ("normal", "color"):
            pdf, jpg = fixture(mode)
            recovered, report = measure(pdf, digest(pdf), 1)
            self.assertEqual(recovered, jpg)
            self.assertEqual(report["size_px"], [300, 200])
            self.assertEqual(report["bbox_pt"], [0, 0, 108, 72])
            self.assertEqual(report["effective_ppi"], [200.0, 200.0])
            self.assertEqual(report["jpeg_sha256"], digest(jpg))

    def test_reject_unsupported_placements_and_stale_pdf(self):
        cases = ("mask", "decode", "rotate", "aspect", "dimensions", "twice", "unused", "clip", "annotation")
        for case in cases:
            pdf, _ = fixture(case)
            with self.subTest(case=case), self.assertRaises(ValueError):
                measure(pdf, digest(pdf), 1)
        with self.assertRaisesRegex(ValueError, "independent SHA"):
            measure(pdf, "0"*64, 1)

    def test_cli_measure_then_publish_evidence_without_full_page_credit(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw, jpeg = fixture()
            pdf = root / "archive.pdf"
            pdf.write_bytes(raw)
            response = StringIO()
            with redirect_stdout(response):
                self.assertEqual(main(["measure", str(pdf), "--expected", digest(raw), "--page", "1"]), 0)
            scope, draft = reviewed(decode(response.getvalue().encode()))
            src, vi, glossary, rules, out = (root / name for name in
                                              ("scope.json", "draft.json", "GLOSSARY.md", "rules.json", "proof"))
            for path, data in ((src, encode(scope)), (vi, encode(draft)), (glossary, _GUIDE), (rules, _RULES)):
                path.write_bytes(data)
            argv = ["evidence", str(pdf), "--expected", digest(src.read_bytes()), "--scope", str(src),
                    "--draft", str(vi), "--glossary", str(glossary), "--rules", str(rules), "--out", str(out)]
            with redirect_stdout(StringIO()):
                self.assertEqual(main(argv), 0)
            self.assertEqual(pdf.read_bytes(), raw)
            self.assertEqual((out/"native.jpg").read_bytes(), jpeg)
            info = decode((out/"archival-receipt.json").read_bytes())
            for key in ("full_page_proof", "book_approved", "clinical_approval", "authorizes_v1",
                        "satisfies_chapter_coverage"):
                self.assertIs(info[key], False)
            self.assertIsNone(info["review_display_dpi"])
            self.assertEqual(info["glossary_sha256"], digest(_GUIDE))
            self.assertEqual(info["glossary_rules_sha256"], digest(_RULES))
            bad_output = root / "never-created"
            for path in (glossary, rules, vi, src):
                before = path.read_bytes()
                path.write_bytes(before + b" ")
                with self.subTest(path=path.name), redirect_stderr(StringIO()):
                    self.assertEqual(main(argv[:-1] + [str(bad_output)]), 2)
                    self.assertFalse(bad_output.exists())
                path.write_bytes(before)
            with self.assertRaises(ValueError):
                build(pdf, src, digest(src.read_bytes()), vi, glossary, rules, out)
