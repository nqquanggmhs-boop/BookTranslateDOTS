"""Generated text, vector paths and mixed raster only."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

from booktranslate.source_crop import capture, require_clear_of_links
from booktranslate.storage import decode, digest, encode, fingerprint


class Clearance(unittest.TestCase):
    def test_all_directions_require_more_than_two_points(self):
        links = {"boxes_pt": [[6, 6, 9, 9]]}
        for safe, held in (([0, 6, 3, 9], [0, 6, 4, 9]), ([6, 0, 9, 3], [6, 0, 9, 4]),
                           ([12, 6, 15, 9], [11, 6, 15, 9]), ([6, 12, 9, 15], [6, 11, 9, 15])):
            require_clear_of_links(safe, links)
            with self.assertRaisesRegex(ValueError, "link touches"):
                require_clear_of_links(held, links)


@unittest.skipUnless(all(find_spec(m) for m in ("pypdf","pypdfium2","reportlab","PIL")),
                     "install optional PDFium/pypdf/Pillow")
class SourceCrop(unittest.TestCase):
    def paper(self, rotation=0, size=(400,580), links=()):
        from PIL import Image
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas

        buf = BytesIO()
        c = Canvas(buf, pagesize=size, invariant=1)
        c.drawString(10, 550, "Different page")
        c.showPage()
        c.setPageRotation(rotation)
        c.saveState()
        c.translate(41, 497)
        c.rotate(90)
        c.setFont("Helvetica", 10)
        c.drawString(0, 0, "FRONT")
        c.restoreState()
        c.setFillColorRGB(.1,.35,.7)
        c.circle(106,525,19,fill=1,stroke=0)
        c.drawImage(ImageReader(Image.new("RGB",(20,20),"yellow")),170,505,35,35)
        c.setFillColorRGB(0,0,0)
        for rect in links:
            c.linkURL("https://example.invalid/private", rect, thickness=0)
        c.drawString(110,441,"do not include this caption")
        c.showPage()
        c.save()
        return buf.getvalue()

    def test_mixed_vector_and_raster_is_exact_crop_at_measured_dpi(self):
        from PIL import Image, ImageChops
        import pypdfium2 as engine

        raw = self.paper(size=(400.13,580.19))
        image, receipt = capture(raw, digest(raw), 2, [10,10,250,130],360)
        self.assertFalse(receipt["label_placement_approved"])
        self.assertEqual(receipt["size_px"], [1200,600])
        self.assertEqual(receipt["source_pdf_sha256"],digest(raw))
        self.assertEqual(receipt["png_sha256"],digest(image))
        doc = engine.PdfDocument(raw)
        page = doc[1]
        full = page.render(scale=5)
        clipped = full.to_pil().convert("RGB").crop((50,50,1250,650))
        rendered = Image.open(BytesIO(image))
        self.assertIsNone(ImageChops.difference(rendered,clipped).getbbox())
        self.assertNotEqual(rendered.getpixel((480,225)), (255,255,255))
        self.assertEqual(rendered.getpixel((875,300)),(255,255,0))
        self.assertEqual(image, capture(raw,digest(raw),2,[10,10,250,130],360)[0])
        full.close()
        page.close()
        doc.close()

    def test_link_rectangles_and_source_digest_bound_to_the_crop(self):
        from PIL import Image
        import pypdfium2 as engine

        links = [(10+i*42, 18, 44+i*42, 29) for i in range(6)]
        raw = self.paper(links=links)
        with self.assertRaisesRegex(ValueError, "annotated"):
            capture(raw, digest(raw), 2, [10,10,250,130], 360)
        png, receipt = capture(raw, digest(raw), 2, [10,10,250,130], 360,
                               allow_outside_links=True)
        info = receipt["outside_links"]
        self.assertEqual(info["rects_pdf_pt"], [list(rect) for rect in links])
        self.assertEqual(info["boxes_pt"][0], [10,551,44,562])
        self.assertEqual(receipt["outside_links_sha256"], fingerprint(info))
        self.assertEqual((info["pdf_page"], info["source_pdf_sha256"]), (2, digest(raw)))
        self.assertNotIn(b"example.invalid", encode(receipt))
        self.assertEqual(receipt["status"], "needs_source_crop_review")
        self.assertIs(receipt["label_placement_approved"], False)
        with engine.PdfDocument(raw) as doc:
            page = doc[1]
            full = page.render(scale=5, draw_annots=True)
            expected = full.to_pil().convert("RGB").crop((50,50,1250,650))
            self.assertEqual(Image.open(BytesIO(png)).tobytes(), expected.tobytes())
            full.close()
            page.close()

    def test_any_link_overlap_touch_or_unusable_rectangle_holds(self):
        for bad in ((20,500,30,520), (20,440,30,450), (250,501,260,520),
                    (251,500,260,520), (251,0,420,20), (100,25,100,30), (30,30,12,10)):
            raw = self.paper(links=[(20,25,30,30), bad])
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "link"):
                capture(raw, digest(raw), 2, [10,10,250,130], 360, allow_outside_links=True)

    def test_nonlink_or_ambiguous_annotation_holds(self):
        from pypdf import PdfWriter
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject
        raw = self.paper(links=[(20,25,30,30)])
        for key, bad in (("/Subtype", NameObject("/Text")), ("/Subtype", TextStringObject("/Link")),
                         ("/Rect", ArrayObject([NumberObject(1)])), ("/F", NumberObject(8)),
                         ("/AP", DictionaryObject()), ("/QuadPoints", ArrayObject()),
                         ("/Border", ArrayObject([NumberObject(i) for i in (0,0,50)]))):
            pdf = PdfWriter(clone_from=BytesIO(raw))
            pdf.pages[1]["/Annots"][0].get_object()[NameObject(key)] = bad
            out = BytesIO()
            pdf.write(out)
            data = out.getvalue()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "link"):
                capture(data, digest(data), 2, [10,10,250,130], 360, allow_outside_links=True)

    def test_disputed_count_or_rect_fails_closed(self):
        from unittest.mock import patch
        from pypdfium2 import raw as pdf
        raw = self.paper(links=[(10,25,35,35)])
        for func in ("FPDFPage_GetAnnotCount", "FPDFAnnot_GetRect"):
            with self.subTest(func=func), patch.object(pdf, func, return_value=0):
                with self.assertRaisesRegex(ValueError, "disputed"):
                    capture(raw, digest(raw), 2, [10,10,250,130], 360, allow_outside_links=True)

    def test_boundary_wrong_edition_rotation_and_sha_stop(self):
        raw = self.paper()
        rotated = self.paper(90)
        for pdf, pin, page, box, dpi, msg in (
            (raw,"0"*64,2,[10,10,250,130],360,"SHA"),
            (raw,digest(raw),3,[10,10,250,130],360,"wrong source"),
            (raw,digest(raw),2,[10.01,10,250,130],360,"pixel grid"),
            (raw,digest(raw),2,[10,10,410,130],360,"invalid placement"),
            (rotated,digest(rotated),2,[10,10,250,130],360,"rotated"),
        ):
            with self.subTest(msg=msg), self.assertRaisesRegex(ValueError,msg):
                capture(pdf,pin,page,box,dpi)


class CommandLine(unittest.TestCase):
    def run_case(self, source, out, expected, *extra):
        return subprocess.run(
            [sys.executable, "-B", "-m", "booktranslate.source_crop", str(source),
             "--expected", expected, "--page", "2", "--bbox", "10", "10", "250", "130",
             "--dpi", "360", "--out", str(out), *extra], capture_output=True, timeout=20)

    def test_wrong_source_sha_does_not_create_output(self):
        with TemporaryDirectory() as tmp:
            source, out = Path(tmp).resolve()/"source.pdf", Path(tmp).resolve()/"out"
            source.write_bytes(b"not the pinned source")
            attempt = self.run_case(source,out,"0"*64)
            self.assertEqual(attempt.returncode,2)
            self.assertIn(b"source PDF SHA differs",attempt.stderr)
            self.assertFalse(out.exists())

    @unittest.skipUnless(all(find_spec(m) for m in ("pypdf","pypdfium2","reportlab","PIL")),
                         "optional PDF stack")
    def test_cli_requires_opt_in_and_writes_nothing_on_mixed_overlap(self):
        with TemporaryDirectory() as tmp:
            source, out = Path(tmp).resolve()/"source.pdf", Path(tmp).resolve()/"out"
            for rect in ((10,500,35,510), (10,25,35,35)):
                raw = SourceCrop().paper(links=[(350,490,370,510), rect])
                source.write_bytes(raw)
                self.assertEqual(self.run_case(source,out,digest(raw)).returncode, 2)
                self.assertFalse(out.exists())
                attempt = self.run_case(source,out,digest(raw),"--allow-outside-links")
                self.assertEqual(source.read_bytes(),raw)
                if rect[1] == 500:
                    self.assertEqual(attempt.returncode,2)
                    self.assertFalse(out.exists())
                else:
                    self.assertEqual(attempt.returncode,0,attempt.stderr)
                    receipt = decode((out/"crop-receipt.json").read_bytes())
                    self.assertEqual(len(receipt["outside_links"]["boxes_pt"]), 2)

    @unittest.skipUnless(all(find_spec(m) for m in ("pypdf","pypdfium2","reportlab","PIL")),
                         "optional PDF stack")
    def test_cli_matches_measured_crop_and_does_not_edit_pdf(self):
        raw = SourceCrop().paper()
        with TemporaryDirectory() as tmp:
            source, out = Path(tmp).resolve()/"source.pdf", Path(tmp).resolve()/"out"
            source.write_bytes(raw)
            attempt = self.run_case(source,out,digest(raw))
            self.assertEqual(attempt.returncode,0,attempt.stderr)
            image, receipt = capture(raw,digest(raw),2,[10,10,250,130],360)
            self.assertEqual((out/"crop.png").read_bytes(),image)
            import json
            observed = json.loads((out/"crop-receipt.json").read_bytes())
            self.assertEqual(observed,receipt)
            self.assertEqual(source.read_bytes(),raw)
            again = self.run_case(source,out,digest(raw))
            self.assertEqual(again.returncode,2)
            self.assertEqual((out/"crop.png").read_bytes(),image)
