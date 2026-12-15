"""Require explicit review before redirecting common local document destinations."""
from __future__ import annotations

from math import isfinite
import re
import zlib

from .storage import decode, fields, require, version

NAME = re.compile(r"[A-Za-z0-9.:#_-]{1,128}")


def load(raw, sha, page, size):
    manifest = decode(raw)
    fields(manifest, "schema source_pdf_sha256 source_page landing_pdf_pt names")
    version(manifest)
    require(manifest["source_pdf_sha256"] == sha
            and type(manifest["source_page"]) is int and manifest["source_page"] == page,
            "shared note map belongs to another source")
    point = manifest["landing_pdf_pt"]
    require(type(point) is list and len(point) == 2
            and all(type(v) in (int, float) and 0 <= v <= wh
                    for v, wh in zip(point, size, strict=True)), "invalid original landing point")
    names = manifest["names"]
    require(type(names) is dict and 2 <= len(names) <= 64
            and all(NAME.fullmatch(n) and type(m) is str and re.fullmatch("[a-z]", m)
                    for n, m in names.items())
            and len(set(names.values())) == len(names), "ambiguous named marker map")
    return manifest


def _inert(ref, rect):
    """Prove the reported source appearance is non-painting, never copy it."""
    from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, IndirectObject,
                               NameObject, NumberObject, StreamObject)

    numbers = (NumberObject, FloatObject)
    ap = ref["/AP"]
    require(type(ap) is DictionaryObject and ap.keys() == {"/N"}
            and type(ap.raw_get("/N")) is IndirectObject, "ambiguous source appearance")
    stream = ap["/N"]
    allowed = {"/Length", "/Type", "/Subtype", "/BBox", "/Resources", "/Matrix", "/FormType", "/Filter"}
    require(isinstance(stream, StreamObject) and stream.keys() <= allowed
            and type(stream.get("/Subtype")) is NameObject and stream["/Subtype"] == "/Form"
            and ("/Type" not in stream or type(stream["/Type"]) is NameObject
                 and stream["/Type"] == "/XObject")
            and ("/FormType" not in stream or type(stream["/FormType"]) is NumberObject
                 and stream["/FormType"] == 1)
            and type(stream.get("/Resources")) is DictionaryObject and not stream["/Resources"],
            "unsupported source appearance form")
    b = stream.get("/BBox")
    require(type(b) is ArrayObject and len(b) == 4
            and all(type(v) in numbers and abs(float(v)-m) < .001
                    for v, m in zip(b, rect, strict=True)),
            "appearance does not match link")
    if "/Matrix" in stream:
        a = stream["/Matrix"]
        require(type(a) is ArrayObject and len(a) == 6
                and all(type(v) in numbers for v in a) and list(a) == [1, 0, 0, 1, 0, 0],
                "transformed source appearance")
    # Inspect only the bounded payload, not pypdf's general filter machinery.
    raw = stream._data
    require(isinstance(raw, bytes) and len(raw) <= 128, "oversized source appearance")
    if "/Filter" in stream:
        require(type(stream["/Filter"]) is NameObject and stream["/Filter"] == "/FlateDecode",
                "unsupported appearance filter")
        inflater = zlib.decompressobj()
        try:
            raw = inflater.decompress(raw, 129)
        except zlib.error as exc:
            raise ValueError("malformed compressed appearance") from exc
        require(inflater.eof and not inflater.unconsumed_tail and not inflater.unused_data,
                "incomplete or excessive appearance")
    require(len(raw) <= 128 and not raw.strip(b"\0\t\f\r\n "),
            "appearance paints or is malformed")


def census(pdf_page, page, size):
    """The shared source route accepts only a narrowly shaped invisible GoTo annotation."""
    from pypdf.generic import (ArrayObject, DictionaryObject, FloatObject, NameObject,
                               NumberObject, TextStringObject)
    from pypdfium2 import raw as k

    refs = pdf_page["/Annots"]
    require(type(refs) is ArrayObject and 2 <= len(refs) <= 64
            and len(refs) == k.FPDFPage_GetAnnotCount(page), "invalid remap census")
    rects, native, names, marks = [], [], [], []
    w, h = size
    metadata = {"/Type", "/Subtype", "/P", "/Rect", "/F", "/Border", "/BS", "/H",
                "/A", "/Contents", "/AP", "/StructParent"}
    for i, ref in enumerate(refs):
        ann = ref.get_object()
        require(type(ann) is DictionaryObject and ann.keys() <= metadata
                and all(type(ann.get(k)) is NameObject and ann[k] == v
                        for k, v in (("/Type", "/Annot"), ("/Subtype", "/Link"), ("/H", "/N")))
                and ann.raw_get("/P") == pdf_page.indirect_reference
                and ("/F" not in ann or type(ann["/F"]) is NumberObject and ann["/F"] in (0, 4))
                and ("/StructParent" not in ann or type(ann["/StructParent"]) is NumberObject
                     and ann["/StructParent"] >= 0), "unsupported shared source link")
        label = ann.get("/Contents")
        require(type(label) is TextStringObject and re.fullmatch("[a-z] ?", label),
                "shared source link lacks matching one-letter label")
        act = ann["/A"]
        require(type(act) is DictionaryObject and act.keys() == {"/S", "/D"}
                and type(act.get("/S")) is NameObject and act["/S"] == "/GoTo"
                and type(act.get("/D")) is TextStringObject and NAME.fullmatch(act["/D"]),
                "shared source requires a single named GoTo")
        border, style, rectangle = (ann[k] for k in ("/Border", "/BS", "/Rect"))
        num = (NumberObject, FloatObject)
        require(type(border) is ArrayObject and len(border) == 3
                and all(type(v) in num for v in border) and border == [0, 0, 0]
                and type(style) is DictionaryObject and style.keys() == {"/S", "/Type", "/W"}
                and type(style["/S"]) is NameObject and style["/S"] == "/S"
                and type(style["/Type"]) is NameObject and style["/Type"] == "/Border"
                and type(style["/W"]) in num and style["/W"] == 0
                and type(rectangle) is ArrayObject and len(rectangle) == 4
                and all(type(v) in num and isfinite(v) for v in rectangle),
                "ambiguous rectangle or nonzero border")
        l, y, r, z = map(float, rectangle)
        b, t = sorted((y, z))
        require(0 <= l < r <= w and 0 <= b < t <= h, "invalid shared link area")
        rect = [l, b, r, t]
        _inert(ann, rect)
        measured = k.FS_RECTF()
        handle = k.FPDFPage_GetAnnot(page, i)
        require(handle, "cannot read shared source link")
        try:
            require(k.FPDFAnnot_GetSubtype(handle) == k.FPDF_ANNOT_LINK
                    and k.FPDFAnnot_GetRect(handle, measured), "unexpected shared source annotation")
            low, high = sorted((measured.bottom, measured.top))
            actual = [measured.left, low, measured.right, high]
            require(all(abs(a-b) < .001 for a, b in zip(actual, rect, strict=True)),
                    "shared source link geometry disagreement")
        finally:
            k.FPDFPage_CloseAnnot(handle)
        rects.append(rect)
        native.append(actual)
        names.append(act["/D"])
        marks.append(label.strip())
    return dict(rects_pdf_pt=rects, pdfium_rects_pdf_pt=native), names, marks
