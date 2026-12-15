"""Generated text, vector paths and mixed raster only."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

from booktranslate.source_crop import capture
from booktranslate.storage import digest


@unittest.skipUnless(all(find_spec(m) for m in ("pypdf","pypdfium2","reportlab","PIL")),
                     "install optional PDFium/pypdf/Pillow")
class SourceCrop(unittest.TestCase):
    def paper(self, rotation=0, size=(400,580)):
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
    def run_case(self, source, out, expected):
        return subprocess.run(
            [sys.executable, "-B", "-m", "booktranslate.source_crop", str(source),
             "--expected", expected, "--page", "2", "--bbox", "10", "10", "250", "130",
             "--dpi", "360", "--out", str(out)], capture_output=True, timeout=20)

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
