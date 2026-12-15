"""Extract an exact measured RGB plate from a pinned local PDF without editing source."""
from __future__ import annotations

import argparse
from io import BytesIO
from math import ceil
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

from .proof_layout import _box
from .storage import digest, encode, fingerprint, publish, read, require, write_files


def require_clear_of_links(box, links):
    # Two points conservatively cover the permitted 1 pt border and raster
    # rounding at 300+ DPI. Even a link *touching* the guard is ambiguous.
    x, y, r, b = box
    for left, top, right, bottom in links["boxes_pt"]:
        require(r+2 < left or right+2 < x or b+2 < top or bottom+2 < y,
                "link touches protected region; review manually")


def _local_destination(dest):
    # Validate syntax, not target meaning. No navigation or action execution.
    from math import isfinite
    from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, IndirectObject,
                               NameObject, NullObject, NumberObject, TextStringObject)

    if type(dest) in (NameObject, TextStringObject):
        value = dest[1:] if type(dest) is NameObject else dest
        return 0 < len(value) <= 1024 and bool(value.strip()) and value.isprintable()
    if not (isinstance(dest, ArrayObject) and 2 <= len(dest) <= 6):
        return False
    page, mode, *params = dest
    if type(mode) is not NameObject or not isinstance(page, IndirectObject):
        return False
    target = page.get_object()
    if not (isinstance(target, DictionaryObject) and type(target.get("/Type")) is NameObject
            and target["/Type"] == "/Page"):
        return False
    count = {"/XYZ": 3, "/Fit": 0, "/FitH": 1, "/FitV": 1, "/FitR": 4,
             "/FitB": 0, "/FitBH": 1, "/FitBV": 1}.get(mode)
    if count != len(params) or not all(
        type(v) in (NumberObject, FloatObject) and isfinite(v)
        or mode != "/FitR" and type(v) is NullObject for v in params
    ):
        return False
    if mode == "/FitR":
        return params[0] < params[2] and params[1] < params[3]
    if mode == "/XYZ":
        return type(params[2]) is NullObject or params[2] >= 0
    return True


def _web_uri(uri):
    from pypdf.generic import TextStringObject

    if not (type(uri) is TextStringObject and 1 <= len(uri) <= 8192
            and all(33 <= ord(c) <= 126 for c in uri) and "\\" not in uri):
        return False
    try:
        parts = urlsplit(uri)
        return (parts.scheme in ("http", "https") and bool(parts.hostname)
                and parts.username is None and parts.password is None
                and (parts.port is None or 1 <= parts.port <= 65535))
    except ValueError:
        return False


def _simple_destination(annotation):
    from pypdf.generic import DictionaryObject, NameObject

    require("/AA" not in annotation and ("/A" in annotation) != ("/Dest" in annotation),
            "missing, multiple or additional link actions")
    if "/Dest" in annotation:
        require(_local_destination(annotation["/Dest"]), "invalid local link destination")
        return
    action = annotation["/A"]
    require(type(action) is DictionaryObject and type(action.get("/S")) is NameObject
            and ("/Type" not in action or type(action["/Type"]) is NameObject
                 and action["/Type"] == "/Action"),
            "invalid link action dictionary")
    kind = action["/S"]
    if kind == "/URI":
        ok = action.keys() <= {"/S", "/URI", "/Type"} and _web_uri(action.get("/URI"))
    elif kind == "/GoTo":
        ok = action.keys() <= {"/S", "/D", "/Type"} and _local_destination(action.get("/D"))
    else:
        ok = False
    require(ok, "unsupported, invalid or chained link action")


def _links(p, page, sha, number, w, h, allow):
    """Compare ordered pypdf and PDFium link geometry; never follow a target."""
    from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject
    from pypdfium2 import raw as pdf

    annots = p["/Annots"] if "/Annots" in p else ArrayObject()
    require(isinstance(annots, ArrayObject) and len(annots) <= 512 and
            len(annots) == pdf.FPDFPage_GetAnnotCount(page), "invalid or disputed link census")
    if not annots:
        return None
    require(allow is True, "annotated source page; review manually")
    require("/AA" not in p, "page actions make links ambiguous")
    ox, oy, pw, ph = page.get_bbox()
    require(page.get_rotation() == 0 and (ox, oy) == (0, 0)
            and abs(pw-w) < .01 and abs(ph-h) < .01,
            "ambiguous link coordinate system")
    rects, pdfium_rects, boxes = [], [], []
    for i, ref in enumerate(annots):
        a = ref.get_object()
        require(type(a) is DictionaryObject and type(a.get("/Subtype")) is NameObject
                and a["/Subtype"] == "/Link"
                and ("/Type" not in a or type(a["/Type"]) is NameObject and a["/Type"] == "/Annot")
                and a.keys() <= {"/Type", "/Subtype", "/Rect", "/Border", "/BS", "/P", "/F",
                                 "/A", "/AA", "/Dest", "/Contents", "/H", "/C", "/NM", "/M",
                                 "/StructParent"}
                and ("/H" not in a or type(a["/H"]) is NameObject and a["/H"] in ("/I", "/N"))
                and ("/F" not in a or type(a["/F"]) is NumberObject and a["/F"] in (0, 4))
                and ("/P" not in a or a.raw_get("/P") == p.indirect_reference),
                "not a simple rectangular link")
        _simple_destination(a)
        width = None
        if "/Border" in a:
            border = a["/Border"]
            require(isinstance(border, ArrayObject) and len(border) == 3
                    and all(type(v) in (NumberObject, FloatObject) for v in border)
                    and border[:2] == [0, 0] and 0 <= border[2] <= 1, "ambiguous link border")
            width = border[2]
        if "/BS" in a:
            style = a["/BS"]
            require(type(style) is DictionaryObject and style.keys() <= {"/Type", "/W", "/S"}
                    and ("/Type" not in style or type(style["/Type"]) is NameObject
                         and style["/Type"] == "/Border")
                    and ("/S" not in style or type(style["/S"]) is NameObject and style["/S"] == "/S")
                    and type(style.get("/W")) in (NumberObject, FloatObject)
                    and 0 <= style["/W"] <= 1 and (width is None or style["/W"] == width),
                    "ambiguous link border style")
        rect = a.get("/Rect")
        require(isinstance(rect, ArrayObject) and len(rect) == 4
                and all(type(v) in (NumberObject, FloatObject) for v in rect), "invalid link rectangle")
        left, low, right, high = coords = list(map(float, rect))
        _box(coords, [0, 0, w, h], "link rectangle")
        handle = pdf.FPDFPage_GetAnnot(page, i)
        require(handle, "unreadable PDFium link")
        try:
            measured = pdf.FS_RECTF()
            require(pdf.FPDFAnnot_GetSubtype(handle) == pdf.FPDF_ANNOT_LINK
                    and pdf.FPDFAnnot_GetRect(handle, measured), "disputed link type or rectangle")
            actual = [measured.left, measured.bottom, measured.right, measured.top]
            require(all(abs(x-y) < .001 for x, y in zip(coords, actual, strict=True)),
                    "engines disagree on link geometry")
        finally:
            pdf.FPDFPage_CloseAnnot(handle)
        _box(actual, [0, 0, pw, ph], "PDFium link rectangle")
        rects.append(coords)
        pdfium_rects.append(actual)
        # Both readers agree within tolerance, but either may round towards the
        # protected edge. Use their union after converting both origins.
        boxes.append([min(left, actual[0]), min(h-high, ph-actual[3]),
                      max(right, actual[2]), max(h-low, ph-actual[1])])
    return dict(source_pdf_sha256=sha, pdf_page=number, rects_pdf_pt=rects,
                pdfium_rects_pdf_pt=pdfium_rects, boxes_pt=boxes)


def capture(raw: bytes, sha: str, number: int, box: list, dpi: int, *,
            allow_outside_links=False) -> tuple[bytes, dict]:
    """Use the physical top-left box and DPI; do not discover or alter label content."""
    return _capture(raw, sha, number, box, dpi, allow_outside_links, _links)


def _render_rgb(page, scale, crop, *, annotations):
    bitmap = page.render(scale=scale, crop=crop, may_draw_forms=False, draw_annots=annotations)
    try:
        return bitmap.to_pil().convert("RGB")
    finally:
        bitmap.close()


def _capture(raw, sha, number, box, dpi, allow, links_reader, *, compare_annotations=False):
    require(digest(raw) == sha, "source PDF SHA differs")
    require(type(number) is int and number > 0, "need one-based source PDF page")
    require(type(dpi) is int and 300 <= dpi <= 600, "choose measured DPI 300 through 600")
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    import pypdfium2 as engine

    try:
        doc = PdfReader(BytesIO(raw), strict=True)
        require(not doc.is_encrypted and number <= len(doc.pages), "wrong source or page")
        p = doc.pages[number-1]
    except PyPdfError as exc:
        raise ValueError("unreadable source PDF") from exc
    w, h = float(p.mediabox.width), float(p.mediabox.height)
    require(not p.rotation and p.user_unit == 1 and p.mediabox == p.cropbox and
            p.mediabox.left == p.mediabox.bottom == 0, "rotated or nonstandard source page; review manually")
    scale = dpi/72
    _box(box, [0,0,w,h], "source crop")
    x,y,r,b = box
    require(all(abs(a*scale-round(a*scale)) < 1e-7 for a in box),
            "bbox must align to the pixel grid at this DPI; do not guess rounding")
    size = [round((r-x)*scale), round((b-y)*scale)]
    require(0 < size[0] * size[1] <= 16_000_000, "crop exceeds pixel budget")
    try:
        pdf = engine.PdfDocument(raw)
    except engine.PdfiumError as exc:
        raise ValueError("could not render source PDF") from exc
    try:
        page = pdf[number-1]
        try:
            sw, sh = page.get_size()
            require(abs(w-sw) < .01 and abs(h-sh) < .01, "source engines disagree about page size")
            try:
                links = links_reader(p, page, sha, number, w, h, allow)
            except (PyPdfError, AttributeError, IndexError, KeyError, TypeError, OverflowError) as exc:
                raise ValueError("unreadable source link geometry") from exc
            if links:
                require_clear_of_links(box, links)
            # PDFium ceils full and cropped dimensions separately. Derive cutoffs in
            # pixels, then map to its arguments half a pixel below the ceil boundary.
            cuts = (round(x*scale), ceil(sh*scale)-round(b*scale),
                    ceil(sw*scale)-round(r*scale), round(y*scale))
            crop = tuple(max(0, (n-.5) / scale) for n in cuts)
            with _render_rgb(page, scale, crop, annotations=bool(links)) as rgb:
                require(list(rgb.size) == size, "PDFium crop differs from measured bounds")
                pixels = rgb.tobytes()
                if compare_annotations:
                    with _render_rgb(page, scale, crop, annotations=False) as without:
                        require(without.size == rgb.size and without.tobytes() == pixels,
                                "visible annotation change in protected crop")
                out = BytesIO()
                rgb.save(out, "PNG")
                image = out.getvalue()
                px = digest(pixels)
        finally:
            page.close()
    except engine.PdfiumError as exc:
        raise ValueError("could not render source crop") from exc
    finally:
        pdf.close()
    receipt = dict(schema=1, status="needs_source_crop_review", source_pdf_sha256=sha,
                   pdf_page=number, page_size_pt=[w,h], bbox_pt=box, size_px=size,
                   engine="PDFium "+str(engine.PDFIUM_INFO), dpi=dpi,
                   format="RGB PNG", png_sha256=digest(image), rgb_sha256=px,
                   label_placement_approved=False)
    if links:
        receipt.update(outside_links=links, outside_links_sha256=fingerprint(links))
    if compare_annotations:
        receipt["annotation_off_rgb_sha256"] = px
    return image, receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source_pdf", type=Path)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--page", required=True, type=int)
    cli.add_argument("--bbox", required=True, type=float, nargs=4)
    cli.add_argument("--dpi", required=True, type=int)
    cli.add_argument("--allow-outside-links", action="store_true",
                     help="allow verified simple PDF links strictly outside this region only")
    cli.add_argument("--out", required=True, type=Path)
    a = cli.parse_args(argv)
    try:
        raw = read(a.source_pdf, 256*1024*1024)
        image, receipt = capture(raw, a.expected, a.page, a.bbox, a.dpi,
                                 allow_outside_links=a.allow_outside_links)
        with publish(a.out) as stage:
            write_files(stage, {"crop.png":image,"crop-receipt.json":encode(receipt)})
    except (OSError, ValueError, ImportError, IndexError, RecursionError) as exc:
        print("source_crop: held: "+str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status":receipt["status"],"png_sha256":receipt["png_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
