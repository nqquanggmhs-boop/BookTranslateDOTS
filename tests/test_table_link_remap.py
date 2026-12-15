"""Synthetic shared source landing point, no actual book or destination names."""
from io import BytesIO
import unittest
from unittest.mock import patch

from importlib.util import find_spec
from booktranslate.storage import decode, digest, encode
from booktranslate.table_link_remap import load
from tests import test_table_links as linked


class ExpectedMap(unittest.TestCase):
    def test_map_scope_and_bijection(self):
        baseline = dict(schema=1, source_pdf_sha256="1"*64, source_page=3,
                        landing_pdf_pt=[26, 19], names={"Paper.Local:1#A": "a", "Paper.Local:1#B": "b"})
        for change in ({}, {"source_page": 2}, {"source_page": 3.0},
                       {"landing_pdf_pt": [26, 520]}, {"landing_pdf_pt": [True, 32]},
                       {"names": {"a": "a", "b": "a"}},
                       {"names": {"a": "a", "https://example.invalid/": "b"}},
                       {"extra": True}):
            with self.subTest(change=change):
                test = encode(dict(baseline, **change))
                if change:
                    with self.assertRaises(ValueError):
                        load(test, "1"*64, 3, [400, 500])
                else:
                    self.assertEqual(load(test, "1"*64, 3, [400, 500]), baseline)


@unittest.skipIf(getattr(linked.LinkedChart, "__unittest_skip__", False)
                 or not find_spec("pymupdf"), "optional PDFium/PyMuPDF PDF stack and fonts")
class SharedProof(unittest.TestCase):
    run_case = linked.LinkedChart.run_case
    signed = linked.LinkedChart.signed
    pin = linked.LinkedChart.pin

    def setup(self, fault=None):
        from pypdf.generic import (ArrayObject as A, DecodedStreamObject, DictionaryObject as D,
                                   FloatObject as F, NameObject as N, NumberObject as I, TextStringObject as T)
        from reportlab.pdfgen.canvas import Canvas

        names = {"Paper.Local:1#A": "a", "Paper.Local:1#B": "b"}

        def source(doc, refs, targets):
            page = doc.pages[2]
            for target in targets:
                target[2:4] = [I(26), I(19)]
            root = doc.get_named_dest_root()
            keys = list(names)
            root[0], root[2] = map(T, keys)
            top = doc.root_object["/Names"]["/Dests"]
            del top[N("/Names")]
            top[N("/Kids")] = A([doc._add_object(D({N("/Names"): root}))])
            for i, ref in enumerate(refs):
                a = ref.get_object()
                if "/Dest" in a:
                    del a[N("/Dest")]
                a[N("/A")] = doc._add_object(D({N("/S"): N("/GoTo"), N("/D"): T(keys[int(i == 3)])}))
                a[N("/P")] = page.indirect_reference
                a[N("/StructParent")] = I(i)
                a[N("/H")] = N("/N")
                a[N("/Contents")] = T(("b" if i == 3 else "a")+" ")
                a[N("/BS")] = D({N("/S"): N("/S"), N("/Type"): N("/Border"), N("/W"): I(0)})
                x, y, r, b = a["/Rect"]
                y, b = F(float(y)+.75), F(float(b)+.25)
                if i == 0:
                    r = F(85.151 if fault == "edge too far" else 85.135)
                    if fault == "near other glyph":
                        y = F(float(y)-.55)
                a[N("/Rect")] = A([x, b, r, y])
                stream = DecodedStreamObject()
                stream.set_data(b"")
                stream.update({N("/BBox"): A([x, y, r, b]), N("/FormType"): I(1),
                               N("/Resources"): D(), N("/Subtype"): N("/Form"), N("/Type"): N("/XObject")})
                if i == 3:
                    if fault == "visible":
                        stream.set_data(b"0 0 10 10 re f")
                    elif fault == "bomb":
                        stream.set_data(b" " * 100_000)
                    elif fault == "wrong label":
                        a[N("/Contents")] = T("a ")
                    elif fault == "wrong name":
                        a["/A"][N("/D")] = T(keys[0])
                    elif fault == "active":
                        a["/A"][N("/S")] = N("/Launch")
                    elif fault == "cross-page":
                        targets[1][0] = doc.pages[1].indirect_reference
                a[N("/AP")] = D({N("/N"): doc._add_object(stream.flate_encode())})

        draw = Canvas.drawString

        def nudge(canvas, x, y, text):
            # The glyph ink, unlike its advance, has clearance next to W.
            anchor, target = (x, y, text) == (64, -69, "a"), (x, y, text) == (5, -194, "a")
            dx = x+1 if y == -69 and x in (64, 114, 164, 214) else x
            if fault == "hidden anchor" and anchor or fault == "hidden target" and target:
                draw(canvas, dx, y, text, mode=3)
                canvas.setLineWidth(.4)
                canvas.line(dx+.7, y+1.5, dx+3.2, y+1.5)
            elif fault in ("alpha anchor", "white anchor", "clip anchor", "occluded anchor",
                           "dark backdrop", "clean tint") and anchor:
                canvas.saveState()
                if fault in ("dark backdrop", "clean tint"):
                    canvas.setFillColorRGB(*((.03, .03, .03) if fault == "dark backdrop"
                                              else (.9, .94, .98)))
                    canvas.rect(dx, y-.3, 5, 5, stroke=0, fill=1)
                    canvas.setFillColorRGB(0, 0, 0)
                if fault == "alpha anchor":
                    canvas.setFillAlpha(.3)
                if fault == "white anchor":
                    canvas.setFillColorRGB(1, 1, 1)
                if fault == "clip anchor":
                    path = canvas.beginPath()
                    path.rect(dx, y, 2.5, 5)
                    canvas.clipPath(path, stroke=0, fill=0)
                draw(canvas, dx, y, text)
                if fault in ("alpha anchor", "white anchor", "clip anchor"):
                    canvas.restoreState()
                    canvas.saveState()
                    canvas.setLineWidth(.4)
                    canvas.line(dx+.7, y+1.5, dx+3.2, y+1.5)
                if fault == "occluded anchor":
                    canvas.setFillColorRGB(1, 1, 1)
                    canvas.rect(dx+2, y-.3, 2.2, 4.7, stroke=0, fill=1)
                canvas.restoreState()
            else:
                draw(canvas, dx, y, text)

        with patch.object(Canvas, "drawString", nudge):
            linked.LinkedChart.setup(self, source)
        sha = digest((self.root/"source").read_bytes())
        point = [26, 19] if fault != "wrong landing" else [26, 20]
        self.mapping = self.root/"map"
        self.mapping.write_bytes(encode(dict(schema=1, source_pdf_sha256=sha, source_page=3,
                                            landing_pdf_pt=point, names=names)))
        self.argv += ["--shared-note-map", str(self.mapping)]

    def test_shared_destination_requires_explicit_independent_remap(self):
        from pypdf import PdfReader
        from pypdfium2 import raw as k
        import pypdfium2 as engine

        self.setup()
        clean = self.argv
        self.argv = clean[:-2]
        self.run_case("held-by-default", expect=2)
        self.argv = clean
        signed = self.signed()
        self.assertEqual(signed["purpose"], "shared_landing_table_region_only")
        source_paint = signed["source_links"]["marker_paint"]
        self.assertEqual(sorted(entry["role"] for entry in source_paint.values()),
                         ["anchor"]*4+["target"]*2)
        self.assertTrue(all(entry["core_pixels"] > 16 and
                            entry["actual_rgb_sha256"] != entry["counterfactual_rgb_sha256"]
                            for entry in source_paint.values()))
        self.assertEqual(signed["remap_sha256"], digest(self.mapping.read_bytes()))
        self.assertTrue(signed["checked"]["shared-link-remap"])
        self.assertEqual([x["xyz"] for x in signed["source_links"]["links"]], [[26, 19]]*4)
        self.assertEqual([x["mark"] for x in signed["source_links"]["links"]], list("aaab"))
        self.assertAlmostEqual(signed["source_links"]["links"][0]["source_edge_overhang_pt"], .135, places=4)
        self.assertEqual([x["source_edge_overhang_pt"] for x in signed["source_links"]["links"][1:]],
                         [0, 0, 0])
        self.run_case("paired", self.pin(signed))
        audit = decode((self.root/"paired/table-audit.json").read_bytes())
        self.assertEqual(audit["source_remap"], signed["source_remap"])
        for mode in ("original", "reflow"):
            data = (self.root/"paired"/f"table-{mode}.pdf").read_bytes()
            pdf = PdfReader(BytesIO(data), strict=True)
            doc = engine.PdfDocument(data)
            p = doc[0]
            targets = []
            for ref in pdf.pages[0]["/Annots"]:
                link = ref.get_object()
                self.assertNotIn("/A", link)
                self.assertNotIn("/AP", link)
                box = link["/Rect"]
                handle = k.FPDFLink_GetLinkAtPoint(p, (box[0]+box[2])/2, (box[1]+box[3])/2)
                self.assertTrue(handle)
                target = k.FPDFLink_GetDest(doc, handle)
                self.assertEqual(k.FPDFDest_GetDestPageIndex(doc, target), 0)
                targets.append(tuple(link["/Dest"][2:4]))
            self.assertEqual(len(targets), 4)
            self.assertEqual([x["slot"] for x in audit[mode]["footnotes"]["links"]],
                             [x["slot"] for x in audit["source_links"]["links"]])
            self.assertEqual(audit[mode]["footnotes"]["rgb_sha256_144dpi"],
                             signed["link_plan"][mode]["rgb_sha256_144dpi"])
            self.assertEqual(targets[:3], [targets[0]] * 3)
            self.assertNotIn(targets[3], targets[:3])
            self.assertNotIn((26, 19), targets)
            doc.close()
        self.mapping.write_bytes(self.mapping.read_bytes()+b"\n")
        self.assertIn("stale", self.run_case("held", self.pin(signed), 2))

    def test_visible_unsafe_or_inconsistently_mapped_source_held(self):
        for fault in ("visible", "bomb", "wrong label", "wrong name", "active",
                      "cross-page", "wrong landing", "edge too far", "near other glyph"):
            with self.subTest(fault=fault):
                self.setup(fault)
                reason = self.run_case("held", expect=2)
                if fault == "edge too far":
                    self.assertIn("one-edge clearance", reason)
                if fault == "near other glyph":
                    self.assertIn("multiple glyphs", reason)

    def test_visible_ink_cannot_come_from_a_background_line_or_occlusion(self):
        for fault, problem in (
            ("hidden anchor", "opaque fill"),
            ("hidden target", "opaque fill"),
            ("alpha anchor", "opaque fill"),
            ("white anchor", "light or white"),
            ("clip anchor", "clipping"),
            ("occluded anchor", "hidden"),
            ("dark backdrop", "contrast"),
        ):
            with self.subTest(fault=fault):
                self.setup(fault)
                source_digest = digest((self.root/"source").read_bytes())
                self.assertIn(problem, self.run_case("held", expect=2))
                self.assertEqual(digest((self.root/"source").read_bytes()), source_digest)
        self.setup("clean tint")
        self.run_case("painted-pair", self.pin(self.signed()))
