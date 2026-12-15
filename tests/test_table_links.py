"""No real publication or personal data. Rotated paper-color sheet with four footnote links."""
from io import BytesIO
import subprocess
import sys
import unittest
from unittest.mock import patch

from booktranslate.storage import decode, digest, encode
from tests import test_table_inline as plain


@unittest.skipIf(getattr(plain.InlinePDF, "__unittest_skip__", False), "optional PDF stack and fonts")
class LinkedChart(unittest.TestCase):
    run_case = plain.InlinePDF.run_case
    signed = plain.InlinePDF.signed
    pin = plain.InlinePDF.pin

    def setup(self, edit=None):
        from pypdf import PdfWriter
        from pypdf.generic import (ArrayObject as A, DictionaryObject as D, NameObject as N,
                                   NumberObject as I, NullObject, TextStringObject as T)
        from reportlab.pdfgen.canvas import Canvas

        data = plain.chart()
        for field in ("rows_en", "rows_vi"):
            data[0]["units"][1][field][0][2] = "X<sup>a</sup>"
        draw = Canvas.drawString

        def linked(c, x, y, text):
            draw(c, x, y, "a" if (x, y, text) == (114, -69, "b") else text)

        with patch.object(Canvas, "drawString", linked):
            plain.InlinePDF.setup(self, data)
        src = self.root / "source"
        doc = PdfWriter(clone_from=BytesIO(src.read_bytes()))
        page = doc.pages[2]
        refs = page[N("/Annots")] = A()
        targets = []
        for mark, y in (("a", 27), ("b", 74)):
            xyz = A([page.indirect_reference, N("/XYZ"), I(192), I(y), NullObject()])
            doc.add_named_destination_array(T("Note."+mark), xyz)
            targets.append(xyz)
        for i, mark in enumerate("aaab"):
            rect = A(map(I, [63, 84+50*i, 71, 89+50*i]))
            ann = D({N("/Type"): N("/Annot"), N("/Subtype"): N("/Link"),
                     N("/Rect"): rect, N("/Border"): A(map(I, [0, 0, 0]))})
            ref = T("Note."+mark)
            if i % 2:
                ann[N("/A")] = D({N("/S"): N("/GoTo"), N("/D"): ref})
            else:
                ann[N("/Dest")] = ref
            refs.append(doc._add_object(ann))
        if edit:
            edit(doc, refs, targets)
        buf = BytesIO()
        doc.write(buf)
        src.write_bytes(buf.getvalue())
        self.argv[-1] = digest(buf.getvalue())
        self.argv.append("--linked-footnotes")

    def test_cli_same_page_four_links_two_targets_both_layouts(self):
        import pypdfium2 as engine
        from pypdf import PdfReader
        from pypdfium2 import raw as k

        self.setup()
        args = self.pin(self.signed())
        out = self.root / "proof"
        subprocess.run([sys.executable, "-B", "-m", "booktranslate.table_proofs",
                        *self.argv, *args, "--out", str(out)], check=True)
        audit = decode((out / "table-audit.json").read_bytes())
        self.assertEqual(audit["purpose"], "linked_table_region_only")
        self.assertEqual(audit["status"], "needs_visual_review")
        self.assertEqual([l["name"] for l in audit["source_links"]["links"]],
                         ["Note.a", "Note.a", "Note.a", "Note.b"])
        for mode in ("original", "reflow"):
            data = (out / f"table-{mode}.pdf").read_bytes()
            info = audit[mode]
            self.assertEqual(digest(data), info["pdf_sha256"])
            self.assertNotIn(b"Note.", data)
            p = PdfReader(BytesIO(data), strict=True).pages[0]
            refs = p["/Annots"]
            self.assertEqual(len(refs), 4)
            self.assertEqual(info["positions"]["sheet_rows-r1c2"]["rotated"],
                             90 if mode == "original" else 0)
            doc = engine.PdfDocument(data)
            try:
                page = doc[0]
                chars = page.get_textpage()
                text = "".join(chars.get_text_range().split())
                self.assertEqual(text.count("✓"), 22)
                self.assertIn("WaXaYaZb", text)
                self.assertIn("aVàng;bXanh.Nếp2−2cm", text)
                destinations = []
                for ref in refs:
                    ann = ref.get_object()
                    self.assertNotIn("/A", ann)
                    self.assertEqual(ann["/Dest"][0], p.indirect_reference)
                    self.assertEqual(ann["/Dest"][1], "/XYZ")
                    x, y, r, b = ann["/Rect"]
                    link = k.FPDFLink_GetLinkAtPoint(page, (x+r)/2, (y+b)/2)
                    self.assertTrue(link)
                    target = k.FPDFLink_GetDest(doc, link)
                    self.assertTrue(target)
                    self.assertEqual(k.FPDFDest_GetDestPageIndex(doc, target), 0)
                    destinations.append(tuple(ann["/Dest"][2:4]))
                self.assertEqual(destinations[:3], [destinations[0]] * 3)
                self.assertNotEqual(destinations[0], destinations[-1])
            finally:
                doc.close()

    def test_no_implicit_opt_in_stale_source_or_modified_review(self):
        self.setup()
        self.argv.pop()
        self.assertIn("source annotations", self.run_case("default", expect=2))
        self.argv.append("--linked-footnotes")
        signed = self.signed()
        self.assertEqual(sum(k.startswith("link:") for k in signed["checked"]), 4)
        for key, change in [
            ("source_links", lambda s: s["links"][0].update(ordinal=3)),
            ("source_links", lambda s: s["links"][0].update(name="Note.b")),
            ("source_links", lambda s: s["links"][0].update(annotation=[5, 0])),
            ("source_links", lambda s: s.update(table_bbox=[1, 2, 300, 499])),
            ("link_plan", lambda s: s["original"]["links"][0].update(slot="sheet_rows-r1c3")),
            ("link_plan", lambda s: s["reflow"]["links"][0].update(xyz=[1, 1])),
            ("link_plan", lambda s: s["reflow"].update(rgb_sha256_144dpi="0"*64)),
            ("link_plan", lambda s: s["original"]["links"][0].update(uri="unexpected")),
            ("checked", lambda s: s.update({"link:1": False})),
        ]:
            copy = decode(encode(signed))
            change(copy[key])
            with self.subTest(key=key):
                self.assertIn("stale", self.run_case("held", self.pin(copy), 2))
        self.argv[-2] = "0"*64
        self.assertIn("source PDF SHA", self.run_case("held", self.pin(signed), 2))

    def test_external_ambiguous_and_unmeasured_source_links_held(self):
        from pypdf.generic import (ArrayObject as A, DictionaryObject as D, NameObject as N,
                                   NumberObject as I, NullObject, TextStringObject as T)

        def change(label):
            def edit(doc, refs, targets):
                first, second = (ref.get_object() for ref in refs[:2])
                if label == "extra":
                    refs.append(refs[-1])
                elif label == "missing":
                    refs.pop()
                elif label == "cross-page":
                    targets[0][0] = doc.pages[1].indirect_reference
                elif label == "unknown":
                    first[N("/Dest")] = T("Unknown")
                elif label == "ambiguous tree":
                    doc.add_named_destination_array(T("Note.a"), targets[1])
                elif label == "wrong note":
                    first[N("/Dest")] = T("Note.b")
                elif label == "shifted":
                    first[N("/Rect")] = A(map(I, [63, 75, 71, 84]))
                elif label == "wrong scope":
                    first[N("/Rect")] = A(map(I, [55, 76, 73, 102]))
                elif label == "neighbor":
                    first[N("/Rect")] = A(map(I, [63, 76, 73, 89]))
                elif label == "alias":
                    refs[0] = refs[1]
                elif label == "null XYZ":
                    targets[0][2] = NullObject()
                elif label == "changed zoom":
                    targets[0][4] = I(2)
                elif label == "extra data":
                    first[N("/Unexpected")] = T("metadata")
                elif label == "extra action":
                    first[N("/A")] = second["/A"]
                elif label == "chain":
                    second["/A"][N("/Next")] = D({N("/S"): N("/GoTo"), N("/D"): T("Note.a")})
                elif label == "external":
                    second[N("/A")] = D({N("/S"): N("/URI"), N("/URI"): T("https://example.invalid/")})
                elif label == "remote":
                    second[N("/A")] = D({N("/S"): N("/GoToR"), N("/D"): T("Note.a")})
                elif label == "wrong target point":
                    targets[1][3] = I(27)
                elif label == "visible border":
                    first["/Border"][2] = I(1)
                else:
                    raise AssertionError(label)
            return edit

        for case in ("extra", "missing", "cross-page", "unknown", "ambiguous tree", "wrong note",
                     "shifted", "wrong scope", "neighbor", "alias", "null XYZ", "changed zoom", "extra data",
                     "extra action", "chain", "external", "remote", "wrong target point", "visible border"):
            with self.subTest(case=case):
                self.setup(change(case))
                self.run_case("held", expect=2)

    def test_damage_to_second_pdf_prevents_either_proof(self):
        from booktranslate import table_links

        self.setup()
        args = self.pin(self.signed())
        draw = table_links.draw
        for issue in ("omission", "extra", "swapped", "moved", "raster"):
            def fault(canvas, spec):
                copy = decode(encode(spec))
                links = copy["links"]
                if canvas._pagesize[0] == 595:
                    if issue == "omission":
                        links.pop()
                    elif issue == "extra":
                        links.append(links[-1])
                    elif issue == "swapped":
                        links[0]["xyz"] = links[-1]["xyz"]
                    elif issue == "moved":
                        links[0]["rect"][0] -= .05
                    elif issue == "raster":
                        # A subtle color change keeps the path/glyph census intact.
                        canvas._code[:] = [s.replace(".35 .48 .5 RG", ".33 .46 .5 RG")
                                           for s in canvas._code]
                draw(canvas, copy)
            with self.subTest(issue=issue), patch.object(table_links, "draw", fault):
                error = self.run_case("never-publish", args, 2)
                if issue in ("moved", "raster"):
                    self.assertIn("stale link plan", error)
