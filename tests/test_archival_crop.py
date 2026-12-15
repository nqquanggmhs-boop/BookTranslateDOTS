"""Neutral archived paper samples; no source excerpts."""
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from booktranslate.archival_crop import _intersection, main
from booktranslate.source_crop import capture
from booktranslate.storage import decode, digest, encode


def source(path, extra=b"", shifted=False, color_mismatch=False, optional_layers=False):
    from PIL import Image
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject,
                               EncodedStreamObject, FloatObject, NameObject, NumberObject)
    N, I, A = NameObject, NumberObject, ArrayObject

    def obj(**kw):
        return DictionaryObject({N("/" + key): value for key,value in kw.items()})

    pdf = PdfWriter()
    page = pdf.add_blank_page(width=144,height=120)
    if optional_layers:
        pdf.root_object[N("/OCProperties")] = obj(OCGs=A(), D=obj())
    spot = DecodedStreamObject()
    tint = obj(FunctionType=I(2),Domain=A([I(0),I(1)]), C0=A([I(0)]*4),
               C1=A([I(0),FloatObject(.7),I(1),FloatObject(.1)]),N=I(1))
    spot.set_data(bytes((x//5 + y//3) % 256 for y in range(144) for x in range(200)))
    spot.update(obj(Type=N("/XObject"),Subtype=N("/Image"),Width=I(200),Height=I(144),
                    BitsPerComponent=I(8),ColorSpace=A([N("/Separation"),N("/Sample"),
                                                       N("/DeviceCMYK"),tint])))
    photo = EncodedStreamObject()
    with Image.new("RGB" if color_mismatch else "CMYK",(100,120)) as im, BytesIO() as tmp:
        im.save(tmp,"JPEG")
        photo._data = tmp.getvalue()
    photo.update(obj(Type=N("/XObject"),Subtype=N("/Image"),Width=I(100),Height=I(120),
                     BitsPerComponent=I(8),ColorSpace=N("/DeviceCMYK"),Filter=N("/DCTDecode"),
                     Decode=A([I(1),I(0)]*4)))
    p1,p2 = pdf._add_object(spot),pdf._add_object(photo)
    page[N("/Resources")] = obj(XObject=obj(Spot=p1,Photo=p2))
    stream = DecodedStreamObject()
    stream.set_data((b"q 24 35 59 37 re W n 72 0 0 51.84 20 30 cm /Spot Do Q "
                     b"q 36 0 0 43.2 88 32 cm /Photo Do Q ")
                    .replace(b"88 32",b"87 32" if shifted else b"88 32") + extra)
    page[N("/Contents")] = pdf._add_object(stream)
    with path.open("wb") as file:
        pdf.write(file)
    return [[p1.idnum,0],[p2.idnum,0]]


class Bounds(unittest.TestCase):
    def test_overlap_is_strict_and_axis_aligned(self):
        self.assertEqual(_intersection([0, 0, 8, 9], [3, 4, 9, 11]), [3, 4, 8, 9])
        self.assertIsNone(_intersection([0, 0, 8, 9], [8, 0, 12, 4]))


@unittest.skipUnless(all(find_spec(k) for k in ("PIL","pypdfium2","pypdf")),
                     "requires local PDF engines")
class Crop(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.pdf=self.root/"source.pdf"
        self.png=self.root/"crop.png"
        self.receipt=self.root/"crop-receipt.json"
        self.scope=self.root/"scope.json"
        self.out=self.root/"result"

    def setup_crop(self, **kwargs):
        objects=source(self.pdf,**kwargs)
        raw=self.pdf.read_bytes()
        box=[23.8,41.8,124.2,86.2]
        png, receipt=capture(raw,digest(raw),1,box,360)
        self.png.write_bytes(png)
        self.receipt.write_bytes(encode(receipt))
        a,b=objects
        return dict(schema=1, source_pdf_sha256=digest(raw),pdf_page=1,bbox_pt=box,
                    dpi=360,link_mode="none",crop_receipt_sha256=digest(encode(receipt)),
                    prepared_by="Paper maker",reviewer="Plate examiner",
                    checked_source_image_only=True, unresolved=[],
                    tiles=[dict(object=a,placement_pt=[20.,38.16,92.,90.],
                                crop_part_pt=[24.,48.,83.,85.],size_px=[200,144]),
                           dict(object=b,placement_pt=[88.,44.8,124.,88.],
                                crop_part_pt=[88.,44.8,124.,86.2],size_px=[100,120])])

    def cli(self, scope):
        raw=encode(scope)
        self.scope.write_bytes(raw)
        return subprocess.run([sys.executable,"-B","-m","booktranslate.archival_crop",self.pdf,
            "--scope",self.scope,"--expected",digest(raw),"--crop",self.png,
            "--receipt",self.receipt,"--out",self.out],timeout=60,capture_output=True)

    def hold(self, scope):
        res=self.cli(scope)
        self.assertEqual(res.returncode,2,res.stdout)
        self.assertFalse(self.out.exists())

    def test_replays_clipped_separation_and_cmyk_native_tiles(self):
        res=self.cli(self.setup_crop())
        self.assertEqual(res.returncode,0,res.stderr)
        path=self.out/"archival-crop-evidence.json"
        self.assertEqual([p.name for p in self.out.iterdir()],[path.name])
        obj=decode(path.read_bytes())
        self.assertEqual(obj["status"],"source_image_evidence_only")
        self.assertEqual(obj["review_dpi"],360)
        self.assertEqual(obj["crop_png_sha256"],digest(self.png.read_bytes()))
        self.assertEqual([t["native_ppi"] for t in obj["tiles"]],[[200.,200.],[200.,200.]])
        self.assertEqual([t["source_color"] for t in obj["tiles"]],
                         ["Separation/DeviceCMYK","DeviceCMYK"])
        self.assertFalse(any(obj[k] for k in ("whole_page_proof","authorizes_v1","clinical_approval")))

    def test_repinning_a_wrong_map_or_omitting_tiles_does_not_admit(self):
        scope=self.setup_crop()
        for change in (lambda p:p.reverse(),lambda p:p.pop(),
                       lambda p:p[0].update(size_px=[360,360]),
                       lambda p:p[0]["crop_part_pt"].__setitem__(0,24.2)):
            bad=deepcopy(scope)
            change(bad["tiles"])
            self.hold(bad)
        self.hold(self.setup_crop(shifted=True))
        self.hold(self.setup_crop(color_mismatch=True))

    def test_pinned_png_and_receipt_and_no_vector_paint_over_crop(self):
        scope=self.setup_crop()
        png=self.png.read_bytes()
        self.png.write_bytes(png+b"x")
        self.hold(scope)
        self.png.write_bytes(png)
        receipt=decode(self.receipt.read_bytes())
        receipt.update(rgb_sha256="0"*64)
        self.receipt.write_bytes(encode(receipt))
        self.hold(dict(scope,crop_receipt_sha256=digest(encode(receipt))))
        self.hold(self.setup_crop(extra=b"0 g 26 40 10 10 re f"))
        self.hold(self.setup_crop(extra=b"BT 7 Tr ET"))
        self.hold(self.setup_crop(optional_layers=True))

    def test_independent_clip_disagreement_holds(self):
        scope = self.setup_crop()
        raw = encode(scope)
        self.scope.write_bytes(raw)
        with patch("booktranslate.archival_crop._engine_clips", return_value=[]):
            result = main(list(map(str,[self.pdf,"--scope",self.scope,"--expected",digest(raw),
                "--crop",self.png,"--receipt",self.receipt,"--out",self.out])))
        self.assertEqual(result,2)
        self.assertFalse(self.out.exists())
