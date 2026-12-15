"""Replay a source crop and corroborate its direct archival image tiles. No composition."""
from __future__ import annotations

import argparse
from ctypes import byref, c_float
from io import BytesIO
import json
from math import isfinite
from pathlib import Path
import sys

from .proof_bundle import _pinned
from .source_crop import capture
from .source_reference_crop import capture_blank_links
from .storage import decode, digest, encode, fields, publish, read, require, version, write_files
from .visual import _identity

_LIMIT = 256 * 1024 * 1024
_MARGIN = .01
# Only simple graphics/text operators; other paint is independently checked by PDFium.
_OTHERS = set(b"w J j M d ri i CS cs SC SCN sc scn G g RG rg K k BT ET Tc Tw Tz TL Tf Tr "
              b"Ts Td TD Tm T* Tj TJ ' \" BMC BDC EMC MP DP".split())
_PATH = {b"m", b"l", b"c", b"v", b"y", b"h"}
_END_PATH = {b"S", b"s", b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*", b"n"}


def _nums(values, count):
    from pypdf.generic import FloatObject, NumberObject

    require(len(values) == count and all(type(v) in (FloatObject, NumberObject)
            and isfinite(v) and abs(v) <= 1_000_000 for v in values), "unsupported PDF coordinates")
    return list(map(float, values))


def _near(a, b):
    return len(a) == len(b) and all(abs(x-y) < _MARGIN for x, y in zip(a, b))


def _intersection(a, b):
    x, y, r, t = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return [x, y, r, t] if x < r and y < t else None


def _top(box, height):
    return [round(n, 6) for n in (box[0], height-box[3], box[2], height-box[1])]


def _paint(page, area):
    """Interpret only axis-aligned transforms and rectangle clips, not content text."""
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject

    contents = page.get_contents()
    require(contents is not None and 0 < len(contents.get_data()) <= 8 * 1024 * 1024,
            "missing or oversized source page stream")
    ops = contents.operations
    require(0 < len(ops) <= 40_000, "missing or oversized operator list")
    resources = page["/Resources"]
    require(type(resources) is DictionaryObject, "unsupported source resources")
    objects = resources["/XObject"]
    require(type(objects) is DictionaryObject, "missing image resources")
    s, t, x, y = 1., 1., 0., 0.
    stack, clips, result = [], [], []
    path, pending = None, False
    for args, op in ops:
        require(not pending or op == b"n", "complex clip terminator")
        if op == b"q":
            require(path is None and len(stack) < 64, "unsupported graphics nesting")
            stack.append((s, t, x, y, clips[:]))
        elif op == b"Q":
            require(path is None and stack, "unbalanced graphics state")
            s, t, x, y, clips = stack.pop()
        elif op == b"cm":
            a, b, c, d, e, f = _nums(args, 6)
            require(a > 0 and d > 0 and b == c == 0, "unsupported page transform")
            s, t, x, y = s*a, t*d, x+s*e, y+t*f
            require(all(isfinite(v) and abs(v) <= 1_000_000 for v in (s,t,x,y)),
                    "oversized accumulated transform")
        elif op == b"re":
            left, bottom, w, h = _nums(args, 4)
            path = [x+s*left, y+t*bottom, x+s*(left+w), y+t*(bottom+h)] if (
                path is None and w > 0 and h > 0) else False
        elif op in _PATH:
            path = False
        elif op in (b"W", b"W*"):
            require(type(path) is list and len(clips) < 32, "nonrectangular or oversized source clip")
            pending = True
        elif op in _END_PATH:
            if pending:
                clips.append(path)
            path, pending = None, False
        elif op == b"Do":
            require(path is None and len(args) == 1 and type(args[0]) is NameObject and
                    len(result) < 1024, "unsupported image reference")
            ref = objects.raw_get(args[0])
            require(type(ref) is IndirectObject, "image has no stable source object")
            obj = ref.get_object()
            require(obj.get("/Subtype") == "/Image", "only direct image XObjects are supported")
            full = [x,y,x+s,y+t]
            visible = _intersection(full, area)
            for clip in clips:
                if visible:
                    visible = _intersection(visible, clip)
            result.append((ref, [s,0,0,t,x,y], full, clips[:], visible))
        else:
            require(op in _OTHERS and (op != b"Tr" or _nums(args, 1)[0] in (0,1,2,3)) and
                    not (op in {b"BMC", b"BDC", b"MP", b"DP"}
                    and isinstance(args, (list, ArrayObject)) and args and args[0] == "/OC"),
                    "unsupported source operation")
    require(not stack and path is None and not pending, "unbalanced or incomplete page content")
    return resources, result


def _image(ref, resources, matrix, full, visible, height):
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject

    obj = ref.get_object()
    require(isinstance(obj, StreamObject) and obj.keys() <= {
        "/Type","/Subtype","/Width","/Height","/BitsPerComponent","/ColorSpace","/Length",
        "/Filter","/Decode","/Interpolate","/Intent"} and
        type(obj.get("/BitsPerComponent")) is NumberObject and obj["/BitsPerComponent"] == 8,
        "unknown image attributes, transparency or sample width")
    cols, rows = obj["/Width"], obj["/Height"]
    require(type(cols) is type(rows) is NumberObject and 0 < cols <= 16000 and
            0 < rows <= 16000 and cols*rows <= 16_000_000, "bad native sample dimensions")
    cs = obj["/ColorSpace"]
    if type(cs) is NameObject and cs not in {"/DeviceGray", "/DeviceRGB", "/DeviceCMYK"}:
        cs = resources["/ColorSpace"][cs]
    filt = obj.get("/Filter")
    require(filt in (None, "/FlateDecode", "/DCTDecode"), "unsupported source encoding")
    if type(cs) is ArrayObject:
        require(len(cs) == 4 and cs[0] == "/Separation" and type(cs[1]) is NameObject
                and cs[2] == "/DeviceCMYK", "unsupported source color space")
        # One simple exponential tint transform, never a PostScript function.
        fn = cs[3].get_object()
        require(type(fn) is DictionaryObject and fn.keys() == {
                "/FunctionType","/Domain","/C0","/C1","/N"} and fn["/FunctionType"] == 2 and
                _nums(fn["/Domain"],2) == [0,1] and all(0 <= k <= 1 for part in ("/C0","/C1")
                for k in _nums(fn[part],4)) and 0 < _nums([fn["/N"]],1)[0] <= 10,
                "unsupported spot tint transform")
        mode = "Separation/DeviceCMYK"
    else:
        require(type(cs) is NameObject and cs in {"/DeviceGray","/DeviceRGB","/DeviceCMYK"},
                "unsupported source color space")
        mode = str(cs)[1:]
    if "/Decode" in obj:
        n = {"DeviceGray":1,"DeviceRGB":3,"DeviceCMYK":4,"Separation/DeviceCMYK":1}[mode]
        decode_params = _nums(obj["/Decode"],2*n)
        require(decode_params == [0,1]*n or (mode == "DeviceCMYK" and filt == "/DCTDecode"
                and decode_params == [1,0]*4), "unsupported image decode map")
    data = obj.get_data()
    require(0 < len(data) <= 64 * 1024 * 1024, "image byte budget")
    if filt == "/DCTDecode":
        from PIL import Image

        with Image.open(BytesIO(data), formats=("JPEG",)) as check:
            jpeg_mode = {"DeviceGray":"L", "DeviceRGB":"RGB", "DeviceCMYK":"CMYK",
                         "Separation/DeviceCMYK":"L"}[mode]
            require(check.size == (cols, rows) and check.mode == jpeg_mode and
                    check.getexif().get(274,1) == 1, "JPEG native samples disagree with declaration")
            check.load()
    else:
        bands = {"DeviceGray":1,"DeviceRGB":3,"DeviceCMYK":4,"Separation/DeviceCMYK":1}[mode]
        require(len(data) == cols*rows*bands, "decoded sample dimensions differ")
    return dict(object=[ref.idnum,ref.generation], placement_pt=_top(full,height),
                crop_part_pt=_top(visible,height), size_px=[int(cols),int(rows)],
                native_ppi=[round(cols*72/matrix[0],6), round(rows*72/matrix[3],6)],
                source_color=mode, source_filter=str(filt) if filt else None,
                image_bytes_sha256=digest(data))


def _engine_clips(a, obj):
    clip = a.FPDFPageObj_GetClipPath(obj)
    count = a.FPDFClipPath_CountPaths(clip)
    require(-1 <= count <= 32, "unsupported PDFium clipping tree")
    result = []
    for i in range(count):
        require(a.FPDFClipPath_CountPathSegments(clip,i) == 5, "nonrectangular PDFium clip")
        points = []
        for j in range(5):
            seg = a.FPDFClipPath_GetPathSegment(clip,i,j)
            x,y = c_float(),c_float()
            require(seg and a.FPDFPathSegment_GetType(seg) == (
                a.FPDF_SEGMENT_MOVETO if j == 0 else a.FPDF_SEGMENT_LINETO) and
                bool(a.FPDFPathSegment_GetClose(seg)) == (j == 4) and
                a.FPDFPathSegment_GetPoint(seg,byref(x),byref(y)), "unreadable PDFium clip")
            points.append((x.value,y.value))
        (x,y),(r,y1),(r1,t),(x1,t1),(x2,y2)=points
        require(_near([y,r,t,x,y],[y1,r1,t1,x1,y2]) and _near([x],[x2]) and x < r and y < t,
                "disputed rectangle clipping")
        result.append([x,y,r,t])
    return result


def _tiles(raw, receipt):
    from pypdf import PdfReader
    from pypdfium2 import PdfDocument, raw as a

    doc = PdfReader(BytesIO(raw), strict=True)
    require(not ({"/OCProperties","/AcroForm","/OpenAction","/AA"} & doc.root_object.keys()),
            "unsupported document rendering context")
    n = receipt["pdf_page"]
    page = doc.pages[n-1]
    w,h = receipt["page_size_pt"]
    require("/AA" not in page and page.indirect_reference is not None, "unsupported source page")
    x,y,r,t = receipt["bbox_pt"]
    area = [x,h-t,r,h-y]
    resources, requested = _paint(page, area)
    evidence = []
    with PdfDocument(raw) as pdf:
        view = pdf[n-1]
        try:
            require(_near(view.get_size(),[w,h]), "independent media differs")
            images = []
            for obj in view.get_objects(max_depth=1):
                if obj.type == a.FPDF_PAGEOBJ_IMAGE:
                    images.append(obj)
                else:
                    require(obj.type != a.FPDF_PAGEOBJ_FORM and not _intersection(obj.get_bounds(),
                        [area[0]-.24, area[1]-.24, area[2]+.24, area[3]+.24]),
                        "non-image content in or touching the crop")
            for (ref,matrix,full,clips,visible), obj in zip(requested,images,strict=True):
                require(_near(obj.get_matrix().get(),matrix) and _near(obj.get_bounds(),full),
                        "readers disagree about image placement")
                if _intersection(full,area):
                    actual = _engine_clips(a,obj)
                    require(len(actual) == len(clips) and all(_near(x,y) for x,y in zip(actual,clips)),
                            "readers disagree about source clip")
                if visible:
                    tile = _image(ref, resources, matrix, full, visible, h)
                    require(list(obj.get_px_size()) == tile["size_px"], "readers disagree about native pixels")
                    evidence.append(tile)
        finally:
            view.close()
    require(0 < len(evidence) <= 32, "missing or excessive image tiles")
    return page, evidence


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("source", type=Path)
    for arg in ("scope","crop","receipt","out"):
        cli.add_argument("--"+arg, required=True, type=Path)
    cli.add_argument("--expected", required=True)
    args = cli.parse_args(argv)
    phase = "scope"
    try:
        scope = _pinned(args.scope,args.expected)
        fields(scope,"schema source_pdf_sha256 pdf_page bbox_pt dpi link_mode crop_receipt_sha256 "
                     "tiles prepared_by reviewer checked_source_image_only unresolved")
        version(scope)
        require(_identity(scope["prepared_by"]) != _identity(scope["reviewer"]) and
                scope["checked_source_image_only"] is True and scope["unresolved"] == [],
                "need independent source-only review")
        phase = "crop_replay"
        receipt_raw = read(args.receipt)
        require(digest(receipt_raw) == scope["crop_receipt_sha256"], "wrong official receipt pin")
        receipt = decode(receipt_raw)
        require(all(encode(receipt[k]) == encode(scope[k]) for k in (
            "source_pdf_sha256","pdf_page","bbox_pt","dpi")), "wrong crop locator")
        raw = read(args.source,_LIMIT)
        mode = scope["link_mode"]
        require(mode in ("none","outside","blank_reference"), "unsupported link mode")
        params = raw, scope["source_pdf_sha256"], scope["pdf_page"], scope["bbox_pt"], scope["dpi"]
        png, replay = capture_blank_links(*params) if mode == "blank_reference" else capture(
            *params, allow_outside_links=mode == "outside")
        require(read(args.crop,64*1024*1024) == png and encode(replay) == encode(receipt),
                "official crop/receipt replay differs")
        phase = "tile_geometry"
        page, tiles = _tiles(raw,replay)
        # The independent worksheet inventories measured tile identities, bounds and native sizes.
        require(encode(scope["tiles"]) == encode([{k: t[k] for k in (
            "object","placement_pt","crop_part_pt","size_px")} for t in tiles]), "tile census differs")
        ref = page.indirect_reference
        result = dict(schema=1,status="source_image_evidence_only",source_pdf_sha256=scope["source_pdf_sha256"],
                      source_review_sha256=args.expected,pdf_page=scope["pdf_page"],
                      page_object=[ref.idnum,ref.generation],
                      page_contents_sha256=digest(page.get_contents().get_data()),
                      bbox_pt=scope["bbox_pt"],review_dpi=scope["dpi"],crop_receipt_sha256=digest(receipt_raw),
                      crop_png_sha256=digest(png),crop_rgb_sha256=replay["rgb_sha256"],
                      tiles=tiles,whole_page_proof=False,color_equivalence_claimed=False,
                      authorizes_v1=False,clinical_approval=False)
        phase = "snapshot_changed"
        with publish(args.out) as target:
            write_files(target,{"archival-crop-evidence.json":encode(result)})
            require(digest(read(args.source,_LIMIT)) == scope["source_pdf_sha256"] and
                    digest(read(args.scope)) == args.expected and read(args.receipt) == receipt_raw and
                    read(args.crop,64*1024*1024) == png, "inputs changed")
    except Exception:
        print("archival_crop: HOLD: "+phase,file=sys.stderr)
        return 2
    print(result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
