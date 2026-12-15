"""Neutral plot only. All review names and checks in these tests are synthetic."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from booktranslate.source_crop import capture
from booktranslate.storage import decode, digest, encode, fingerprint
from booktranslate.tier2_companion import _signals, build
from tests.test_tier2_key import ART, FONT, fixture


def save(path, obj):
    raw = encode(obj)
    path.write_bytes(raw)
    return digest(raw)


class Contract(unittest.TestCase):
    def test_reference_symbols_and_numeric_anchors(self):
        _signals("Blue line † 4 mm ↑", "Đường xanh † 4 mm ↑")
        for after in ("4 mm ↑", "‡ 4 mm ↑", "4 mm † ↑", "† 4 cm ↑", "† 4 mm ↓"):
            with self.subTest(after=after), self.assertRaises(ValueError):
                _signals("Blue line † 4 mm ↑", "Đường xanh " + after)


@unittest.skipUnless(all(find_spec(k) for k in ("PIL", "reportlab", "pypdf", "pypdfium2"))
                     and FONT.is_file(), "install optional PDF stack and choose a TTF")
class Detached(unittest.TestCase):
    def make(self, link=(15, 110, 35, 120), **kwargs):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        opts = fixture(Path(tmp.name), link=link, **kwargs)
        scope = decode(opts["scope"].read_bytes())
        del scope["key_bbox"], scope["checked_key_space"]
        scope["checked_no_key_space"] = True
        opts["expected"] = save(opts["scope"], scope)
        return opts, scope

    def cli(self, opts, *extra):
        cmd = [sys.executable, "-B", "-m", "booktranslate.tier2_companion", str(opts["project"])]
        for name, value in opts.items():
            if name != "project":
                cmd.extend(["--"+name.replace("_", "-"), str(value)])
        return subprocess.run(cmd+list(extra), timeout=60, capture_output=True)

    def test_tagged_pdf_reference_and_proof_readback(self):
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import ArrayObject, NameObject, NumberObject
        opts, scope = self.make(signals=("↑ †", "↑ †"))
        inp, output = opts["source_pdf"], opts["out"]
        doc = PdfWriter(clone_from=BytesIO(inp.read_bytes()))
        page = doc.pages[0]
        link = page["/Annots"][0].get_object()
        link[NameObject("/StructParent")] = NumberObject(4)
        del link["/A"]
        link[NameObject("/Dest")] = ArrayObject([page.indirect_reference, NameObject("/Fit")])
        buf = BytesIO()
        doc.write(buf)
        raw = buf.getvalue()
        inp.write_bytes(raw)
        _, scope["crop"] = capture(raw, digest(raw), 1, ART, 360, allow_outside_links=True)
        opts["expected"] = save(opts["scope"], scope)
        result = self.cli(opts)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(inp.read_bytes(), raw)
        self.assertFalse((output/"original.pdf").exists())
        receipt = decode((output/"companion-receipt.json").read_bytes())
        self.assertEqual(receipt["status"], "needs_independent_technical_reviews")
        data = receipt["scope"]
        self.assertIs(data["same_page_vi"], False)
        self.assertIs(data["full_page_proof"], False)
        ref = decode((output/"original-reference.json").read_bytes())
        self.assertEqual(ref, data["original_reference"])
        self.assertEqual(ref["source_pdf_sha256"], digest(raw))
        self.assertEqual(ref["outside_links_sha256"], fingerprint(scope["crop"]["outside_links"]))
        self.assertEqual(ref["page_contents_sha256"], digest(page.get_contents().get_data()))
        for name, count in (("companion.pdf", 1), ("reflow.pdf", 2)):
            pdf = PdfReader(BytesIO((output/name).read_bytes()), strict=True)
            self.assertEqual(len(pdf.pages), count)
            self.assertIn(digest(raw), pdf.metadata.subject)
            self.assertIn(ref["figure_sha256"], pdf.metadata.subject)
            self.assertTrue(all("/Annots" not in p for p in pdf.pages))
            txt = pdf.pages[-1].extract_text()
            for part in ("Graph of lines.", "Đồ thị đường.", "Blue line ↑ †", "Đường xanh ↑ †"):
                self.assertIn(part, txt)
            self.assertFalse(len(pdf.pages[-1].images))
            if count == 2:
                self.assertEqual(digest(pdf.pages[0].images[0].image.tobytes()), ref["rgb_sha256"])
        bad = self.cli(opts, "--proofs", str(output), "--content", "partial.json")
        self.assertEqual(bad.returncode, 2)
        self.assertIn(b"both reviews", bad.stderr)

    def test_guarded_inventory_and_link_envelope(self):
        for opts, scope in (self.make(link=(15, 240, 35, 250)), self.make(tier1=True),
                            self.make(changed=True), self.make(signals=("↑", "↓"))):
            with self.assertRaises(ValueError):
                build(**opts)
            self.assertFalse(opts["out"].exists())
        opts, src = self.make()
        for change in ({"checked_no_key_space": 1}, {"key_bbox": ART},
                       {"labels": src["labels"][::-1]}, {"unresolved": ["axis"]},
                       {"labels": src["labels"][:1]}, {"glossary_sha256": "0"*64}):
            opts["expected"] = save(opts["scope"], dict(src, **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                build(**opts)
            self.assertFalse(opts["out"].exists())
        links = src["crop"]["outside_links"]
        links["boxes_pt"][0][1] -= 1
        src["crop"]["outside_links_sha256"] = fingerprint(links)
        opts["expected"] = save(opts["scope"], src)
        with self.assertRaisesRegex(ValueError, "wrong receipt"):
            build(**opts)
        self.assertFalse(opts["out"].exists())

    def test_pagination_preserves_pairs_and_reviews_every_sheet(self):
        opts, scope = self.make()
        # Exercise layout with a long synthetic inventory; no attempt to validate OCR.
        key = decode(opts["key"].read_bytes())
        for i, role in enumerate(("title", "key", "unit", "statement", "tick") * 6):
            uid = f"row{i}"
            scope["labels"].append(dict(scope["labels"][1], id=uid, role=role))
            key["labels"].append(dict(key["labels"][1], id=uid))
        scope["observed_labels"] = len(scope["labels"])
        scope["key_sha256"] = save(opts["key"], key)
        opts["expected"] = save(opts["scope"], scope)
        data = build(**opts)["scope"]
        items = data["pages"][0]["items"][1:]
        self.assertEqual([row["id"] for row in items], ["plot"] + data["label_ids"])
        self.assertGreater(items[-1]["companion"], 1)
        for role in ("content", "appearance"):
            checks = decode((opts["out"]/(role+".json")).read_bytes())["checks"]
            self.assertFalse(any(checks.values()))
            for row in items:
                self.assertEqual(row["reflow"], row["companion"]+1)
                for mode in ("original", "companion", "reflow"):
                    self.assertIn(f'{mode}:item:{row["id"]}', checks)
                    self.assertIn(f'{mode}:page:{row[mode]}', checks)

    def test_visible_sign_instead_of_merely_extractable_text(self):
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen.canvas import Canvas

        opts, _ = self.make(signals=("−5 mm", "−5 mm"))
        normal = Canvas.drawString

        def altered(mode):
            def draw(canvas, x, y, text):
                if text != "Đường xanh −5 mm":
                    return normal(canvas, x, y, text)
                canvas.saveState()
                if mode == "clip":
                    # Knock out only the minus, leaving its PDF text object untouched.
                    start = x + stringWidth("Đường xanh ", canvas._fontname, canvas._fontsize)
                    width = stringWidth("−", canvas._fontname, canvas._fontsize)
                    path = canvas.beginPath()
                    path.rect(0, 0, 595, 842)
                    path.rect(start+.3, y+1, width-.6, 8)
                    canvas.clipPath(path, stroke=0, fill=0, fillMode=0)
                elif mode == "invisible":
                    canvas._code.append("3 Tr")
                else:
                    canvas.setFillColorRGB(1, 1, 1)
                normal(canvas, x, y, text)
                canvas.restoreState()
            return draw

        for mode in ("clip", "invisible", "white"):
            with self.subTest(mode=mode), patch.object(Canvas, "drawString", altered(mode)):
                with self.assertRaisesRegex(ValueError, "operator|colour"):
                    build(**opts)
                self.assertFalse(opts["out"].exists())
        # Even without the operator guard, PDFium ink readback must catch the absent sign.
        with patch.object(Canvas, "drawString", altered("clip")), \
                patch("booktranslate.tier2_companion._draw_operations"):
            with self.assertRaisesRegex(ValueError, "glyph not visible"):
                build(**opts)
        self.assertFalse(opts["out"].exists())

    def test_two_roles_and_byte_replay_required(self):
        opts, _ = self.make()
        initial = build(**opts)
        proofs = opts["out"]
        reviews = {}
        for role in ("content", "appearance"):
            path = proofs/(role+".json")
            form = decode(path.read_bytes())
            form.update(reviewer=role+" QA", checks=dict.fromkeys(form["checks"], True))
            reviews[role] = (path, save(path, form))
        opts.update(proofs=proofs, reviews=reviews, out=proofs.parent/"checked")
        path = reviews["appearance"][0]
        for change in (dict(reviewer="CONtent-qa"), dict(reviewer="Source-checker"),
                       dict(reviewer="TRANSLATOR"), dict(unresolved=["missing"]),
                       dict(checks={**form["checks"], "companion:item:line": 1}),
                       dict(scope={**form["scope"], "same_page_vi": True})):
            reviews["appearance"] = (path, save(path, dict(form, **change)))
            with self.subTest(change=list(change)), self.assertRaises(ValueError):
                build(**opts)
            self.assertFalse(opts["out"].exists())
        reviews["appearance"] = (path, save(path, form))
        for path in (proofs/"original-reference.json", proofs/"companion.pdf", proofs/"reflow.pdf",
                     proofs/"companion-receipt.json", opts["source_pdf"], opts["key"]):
            original = path.read_bytes()
            path.write_bytes(original+b" ")
            with self.subTest(name=path.name), self.assertRaises(ValueError):
                build(**opts)
            self.assertFalse(opts["out"].exists())
            path.write_bytes(original)
        result = build(**opts)
        self.assertEqual(result["status"], "technical_evidence_recorded")
        self.assertEqual(result["scope"], initial["scope"])
        for key in ("book_approved", "clinical_approval", "authorizes_v1", "identity_authenticated"):
            self.assertIs(result[key], False)
