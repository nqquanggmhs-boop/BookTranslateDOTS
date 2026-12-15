"""Neutral proof only: no active annotation follows a source reference."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from booktranslate.source_crop import capture
from booktranslate.source_reference_crop import capture_blank_links
from booktranslate.storage import decode, digest, encode, fingerprint
from booktranslate.tier2_companion import build
from tests.test_tier2_key import ART, FONT, fixture


def link_source(data, edit=None, *, target_page=0, nested=False):
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject as N,
                               NumberObject, TextStringObject)
    from pypdf.annotations import Link

    def obj(**kw):
        return DictionaryObject({N("/"+key): value for key, value in kw.items()})

    def arr(*values):
        return ArrayObject(NumberObject(value) for value in values)

    writer = PdfWriter(clone_from=BytesIO(data))
    if target_page:
        writer.add_blank_page(width=300, height=400)
    writer.add_named_destination("neutral-source", target_page)
    if nested:
        root = writer.root_object["/Names"]["/Dests"]
        pairs = root.pop("/Names")
        child = obj(Names=pairs, Limits=ArrayObject([pairs[0], pairs[-2]]))
        root[N("/Kids")] = ArrayObject([writer._add_object(child)])
    for i in range(6):
        x, right = 10+i*43, 47+i*43
        a = writer.add_annotation(0, Link(rect=(x, 5, right, 15), url="https://example.invalid/"))
        a.pop(N("/P"), None)
        a[N("/Rect")] = arr(x, 15, right, 5)
        a[N("/Type")] = N("/Annot")
        a[N("/H")] = N("/N")
        a[N("/Border")] = arr(0, 0, 0)
        a[N("/BS")] = obj(Type=N("/Border"), S=N("/S"), W=NumberObject(0))
        a[N("/StructParent")] = NumberObject(i)
        a[N("/A")] = writer._add_object(obj(S=N("/GoTo"), D=TextStringObject("neutral-source")))
        form = DecodedStreamObject()
        form.set_data(b"")
        form.update(obj(Type=N("/XObject"), Subtype=N("/Form"), FormType=NumberObject(1),
                        BBox=arr(x, 5, right, 15), Resources=writer._add_object(DictionaryObject())))
        a[N("/AP")] = obj(N=writer._add_object(form.flate_encode()))
        if i == 5 and edit:
            edit(a, writer)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


@unittest.skipUnless(all(find_spec(k) for k in ("PIL", "reportlab", "pypdf", "pypdfium2"))
                     and FONT.is_file(), "install optional PDF stack and choose a TTF")
class ReferenceCrop(unittest.TestCase):
    def setup(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return fixture(Path(tmp.name))

    def cli(self, opts, *args):
        cmd = [sys.executable, "-B", "-m", "booktranslate.tier2_companion", str(opts["project"])]
        for name, value in opts.items():
            if name != "project":
                cmd.extend(["--"+name.replace("_", "-"), str(value)])
        return subprocess.run(cmd+list(args), capture_output=True, timeout=60)

    def test_six_inverted_empty_forms_need_explicit_reference_mode_and_exact_replay(self):
        from pypdf import PdfReader

        opts = self.setup()
        inp, out = opts["source_pdf"], opts["out"]
        base = inp.read_bytes()
        raw = link_source(base)
        sha = digest(raw)
        with self.assertRaisesRegex(ValueError, "not a simple rectangular link"):
            capture(raw, sha, 1, ART, 360, allow_outside_links=True)
        inp.write_bytes(raw)
        dst = inp.parent/"crop"
        cmd = [sys.executable, "-B", "-m", "booktranslate.source_reference_crop", str(inp),
               "--expected", sha, "--page", "1", "--dpi", "360", "--bbox", *map(str, ART),
               "--out", str(dst)]
        result = subprocess.run(cmd, timeout=60, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((dst/"crop.png").read_bytes(), capture(base, digest(base), 1, ART, 360)[0])
        crop = decode((dst/"crop-receipt.json").read_bytes())
        links = crop["outside_links"]
        self.assertEqual(crop["rgb_sha256"], crop["annotation_off_rgb_sha256"])
        self.assertEqual(links["rects_pdf_pt"], links["pdfium_rects_pdf_pt"])
        self.assertEqual(links["rects_pdf_pt"][0], [10, 15, 47, 5])
        self.assertEqual(links["boxes_pt"][0], [10, 385, 47, 395])
        self.assertEqual(len(links["objects"]), 6)
        self.assertEqual({link["target_page"] for link in links["objects"]}, {1})
        self.assertEqual({link["fit"] for link in links["objects"]}, {"/FitH"})
        self.assertEqual(len({tuple(link["target_object"]) for link in links["objects"]}), 1)
        self.assertEqual(crop["outside_links_sha256"], fingerprint(links))
        self.assertNotIn(b"neutral-source", encode(crop))
        scope = decode(opts["scope"].read_bytes())
        del scope["key_bbox"], scope["checked_key_space"]
        scope.update(checked_no_key_space=True, crop=crop)
        opts["scope"].write_bytes(encode(scope))
        opts["expected"] = digest(encode(scope))
        code = self.cli(opts)
        self.assertEqual(code.returncode, 2, code.stderr)
        self.assertFalse(out.exists())
        code = self.cli(opts, "--blank-reference-links")
        self.assertEqual(code.returncode, 0, code.stderr)
        for name in ("companion.pdf", "reflow.pdf"):
            data = (out/name).read_bytes()
            pdf = PdfReader(BytesIO(data), strict=True)
            self.assertTrue(all("/Annots" not in p and "/AA" not in p for p in pdf.pages))
            self.assertFalse({"/OpenAction", "/AA", "/Names", "/AcroForm"}
                             & pdf.trailer["/Root"].keys())
            self.assertNotIn(b"neutral-source", data)
        self.assertEqual(inp.read_bytes(), raw)
        self.assertFalse((out/"original.pdf").exists())
        reviews = {}
        for role in ("content", "appearance"):
            path = out/(role+".json")
            form = decode(path.read_bytes())
            form.update(reviewer=role+" QA", checks=dict.fromkeys(form["checks"], True))
            path.write_bytes(encode(form))
            reviews[role] = (path, digest(path.read_bytes()))
        opts.update(proofs=out, reviews=reviews, out=out.parent/"evidence")
        proof = build(**opts, blank_reference_links=True)
        self.assertEqual(proof["status"], "technical_evidence_recorded")
        self.assertIs(proof["scope"]["same_page_vi"], False)
        self.assertIs(proof["book_approved"], False)
        crop["annotation_off_rgb_sha256"] = "0"*64
        opts["scope"].write_bytes(encode(scope))
        opts.update(expected=digest(encode(scope)), out=out.parent/"stale")
        with self.assertRaisesRegex(ValueError, "wrong receipt"):
            build(**opts, blank_reference_links=True)
        self.assertFalse(opts["out"].exists())

    def test_passive_description_is_never_carried_to_crop_evidence(self):
        from pypdf.generic import NameObject, TextStringObject

        opts = self.setup()
        source = opts["source_pdf"]
        base = source.read_bytes()
        expected_pixels = capture(base, digest(base), 1, ART, 360)[0]
        token = "Paper sample ♦ chú thích"

        def edit(a, _):
            a[NameObject("/Contents")] = TextStringObject(token)

        raw = link_source(base, edit)
        source.write_bytes(raw)
        out = source.parent/"crop"
        cmd = [sys.executable, "-B", "-m", "booktranslate.source_reference_crop", str(source),
               "--expected", digest(raw), "--page", "1", "--dpi", "360", "--bbox",
               *map(str, ART), "--out", str(out)]
        result = subprocess.run(cmd, timeout=60, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(source.read_bytes(), raw)
        self.assertEqual((out/"crop.png").read_bytes(), expected_pixels)
        evidence = (out/"crop-receipt.json").read_bytes()
        self.assertNotIn(token.encode(), evidence + result.stdout + result.stderr)
        self.assertNotIn(b"/Contents", evidence)
        self.assertEqual(len(decode(evidence)["outside_links"]["objects"]), 6)

    def test_non_direct_or_unbounded_descriptions_hold(self):
        from pypdf.generic import (ArrayObject, ByteStringObject, NameObject,
                                   NumberObject, TextStringObject)

        base = self.setup()["source_pdf"].read_bytes()
        for label, value in {
            "numeric": lambda _: NumberObject(2),
            "array": lambda _: ArrayObject([TextStringObject("Paper")]),
            "binary": lambda _: ByteStringObject(b"\x7f"),
            "indirect": lambda w: w._add_object(TextStringObject("Paper")),
            "blank": lambda _: TextStringObject(" "),
            "control": lambda _: TextStringObject("Paper\nmodel"),
            "bidi": lambda _: TextStringObject("Paper\u202emodel"),
            "oversized": lambda _: TextStringObject("X" * 4097),
            "encoded-size": lambda _: TextStringObject("🙂" * 2049),
        }.items():
            def edit(a, w):
                a[NameObject("/Contents")] = value(w)
            with self.subTest(label=label), self.assertRaisesRegex(ValueError,
                    "unsupported passive link description"):
                raw = link_source(base, edit)
                capture_blank_links(raw, digest(raw), 1, ART, 360)

    def test_narrow_admission_refuses_other_shapes_and_actions(self):
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject as N, NumberObject as I

        raw = self.setup()["source_pdf"].read_bytes()
        for name, change in {
            "nonempty": lambda a, w: a["/AP"]["/N"].set_data(b"q Q"),
            "alternate appearance": lambda a, w: a["/AP"].update({N("/R"): a["/AP"].raw_get("/N")}),
            "matrix": lambda a, w: a["/AP"]["/N"].update({N("/Matrix"): ArrayObject()}),
            "resource": lambda a, w: a["/AP"]["/N"]["/Resources"].update({N("/Font"): DictionaryObject()}),
            "quad": lambda a, w: a.update({N("/QuadPoints"): ArrayObject()}),
            "additional action": lambda a, w: a["/A"].update({N("/Next"): DictionaryObject()}),
            "nonlocal action": lambda a, w: a["/A"].update({N("/S"): N("/URI")}),
            "duplicate tag": lambda a, w: a.update({N("/StructParent"): I(0)}),
            "sorted rectangle": lambda a, w: a["/Rect"].__setitem__(
                slice(1, 4, 2), sorted(a["/Rect"][1::2])),
            "nonzero border": lambda a, w: a["/Border"].__setitem__(2, I(1)),
        }.items():
            with self.subTest(name=name):
                candidate = link_source(raw, change)
                with self.assertRaises(ValueError):
                    capture_blank_links(candidate, digest(candidate), 1, ART, 360)

    def test_named_target_resolves_to_second_physical_page_in_nested_tree(self):
        base = self.setup()["source_pdf"].read_bytes()
        raw = link_source(base, target_page=1, nested=True)
        _, proof = capture_blank_links(raw, digest(raw), 1, ART, 360)
        self.assertEqual({link["target_page"] for link in proof["outside_links"]["objects"]}, {2})
        self.assertNotIn(b"neutral-source", encode(proof))
        with patch("pypdfium2.raw.FPDFDest_GetDestPageIndex", return_value=0):
            with self.assertRaisesRegex(ValueError, "destination page differs"):
                capture_blank_links(raw, digest(raw), 1, ART, 360)

    def test_xyz_fit_with_null_zoom_keeps_values_out_of_receipt(self):
        from pypdf.generic import ArrayObject, FloatObject, NameObject as N, NullObject

        def xyz(a, w):
            del a
            node = w.root_object["/Names"]["/Dests"]["/Names"][1].get_object()
            ref = node["/D"][0]
            node[N("/D")] = ArrayObject([ref, N("/XYZ"), FloatObject(137.125),
                                        FloatObject(81.75), NullObject()])

        raw = link_source(self.setup()["source_pdf"].read_bytes(), xyz)
        _, proof = capture_blank_links(raw, digest(raw), 1, ART, 360)
        self.assertEqual({link["fit"] for link in proof["outside_links"]["objects"]}, {"/XYZ"})
        self.assertNotIn(b"137.125", encode(proof))

    def test_missing_duplicate_forged_page_and_malformed_fit_hold(self):
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject as N, NullObject
        from pypdf.generic import TextStringObject as Text

        def pairs(w):
            return w.root_object["/Names"]["/Dests"]["/Names"]

        def duplicate(a, w):
            del a
            pairs(w).extend(pairs(w)[:])

        def update(a, w, which):
            del a
            leaf = pairs(w)[1].get_object()
            ref = leaf["/D"][0]
            if which == "ghost":
                ref = w._add_object(DictionaryObject({N("/Type"): N("/Page")}))
            leaf[N("/D")] = ArrayObject(
                [ref, N("/Fit")] if which == "ghost" else [ref, N("/XYZ"), NullObject()])

        base = self.setup()["source_pdf"].read_bytes()
        mutations = (
            ("does not exist", lambda a, w: a["/A"].update({N("/D"): Text("absent-destination")})),
            ("duplicate", duplicate),
            ("not in document page tree", lambda a, w: update(a, w, "ghost")),
            ("malformed named destination fit", lambda a, w: update(a, w, "malformed")),
            ("unambiguous named destination tree",
             lambda a, w: w.root_object.update({N("/Dests"): DictionaryObject()})),
        )
        for error, change in mutations:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                raw = link_source(base, change)
                capture_blank_links(raw, digest(raw), 1, ART, 360)

    def test_annotation_raster_disagreement_or_touch_blocks(self):
        from booktranslate.source_crop import _render_rgb

        raw = link_source(self.setup()["source_pdf"].read_bytes())
        with self.assertRaisesRegex(ValueError, "link touches protected region"):
            capture_blank_links(raw, digest(raw), 1, [10, 360, 250, 390], 360)

        def render(*args, **kw):
            image = _render_rgb(*args, **kw)
            if kw["annotations"]:
                image.putpixel((0, 0), (225, 0, 0))
            return image

        with patch("booktranslate.source_crop._render_rgb", side_effect=render):
            with self.assertRaisesRegex(ValueError, "visible annotation change"):
                capture_blank_links(raw, digest(raw), 1, ART, 360)
