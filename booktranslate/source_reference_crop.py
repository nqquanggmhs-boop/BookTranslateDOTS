"""Proof-only crop beside inert blank Link appearances on an untouched reference PDF."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .proof_layout import _box
from .source_crop import _capture, _local_destination
from .source_link_targets import NamedTargets, check_engine_target
from .storage import encode, publish, read, require, write_files


def _numbers(values, count):
    from pypdf.generic import ArrayObject, FloatObject, NumberObject

    require(type(values) is ArrayObject and len(values) == count and
            all(type(value) in (NumberObject, FloatObject) for value in values),
            "invalid link dimensions")
    return list(map(float, values))


def _name(obj, key, choice):
    from pypdf.generic import NameObject

    return type(obj.get(key)) is NameObject and obj[key] == choice


def _ref(obj):
    from pypdf.generic import IndirectObject

    require(type(obj) is IndirectObject, "need a pinned annotation object reference")
    return [obj.idnum, obj.generation]


def _empty_form(a, box):
    from pypdf.generic import DictionaryObject, EncodedStreamObject, NumberObject

    ap = a.get("/AP")
    require(type(ap) is DictionaryObject and set(ap) == {"/N"},
            "only a blank normal appearance is supported")
    ref = ap.raw_get("/N")
    locator = _ref(ref)
    form = ref.get_object()
    require(type(form) is EncodedStreamObject and
            set(form) == {"/Type", "/Subtype", "/FormType", "/BBox", "/Resources", "/Filter"}
            and _name(form, "/Type", "/XObject") and _name(form, "/Subtype", "/Form")
            and _name(form, "/Filter", "/FlateDecode")
            and type(form.get("/FormType")) is NumberObject and form["/FormType"] == 1
            and _numbers(form.get("/BBox"), 4) == box
            and len(form._data) == 8 and form.get_data() == b"",
            "appearance is not a bounded empty Form")
    _ref(form.raw_get("/Resources"))
    resources = form["/Resources"]
    require(type(resources) is DictionaryObject and not resources, "unexpected appearance resources")
    return locator


def _check_description(annotation):
    """Direct passive metadata only; never copy it into evidence."""
    from pypdf.generic import TextStringObject

    if "/Contents" not in annotation:
        return
    value = annotation.raw_get("/Contents")
    message = "unsupported passive link description"
    require(type(value) is TextStringObject and 0 < len(value) <= 4096
            and value.isprintable() and value.strip(), message)
    try:
        size = len(value.get_original_bytes())
    except Exception as exc:
        raise ValueError(message) from exc
    require(0 < size <= 8194, message)


def _read_links(p, page, sha, number, w, h, allow):
    from pypdf.generic import ArrayObject, DictionaryObject, NumberObject, TextStringObject
    from pypdfium2 import raw as pdf

    annotations = p["/Annots"] if "/Annots" in p else None
    require(allow is True and "/AA" not in p and type(annotations) is ArrayObject and
            1 <= len(annotations) <= 512 and len(annotations) == pdf.FPDFPage_GetAnnotCount(page),
            "missing or disputed blank-reference link census")
    ox, oy, pw, ph = page.get_bbox()
    require(page.get_rotation() == 0 and (ox, oy) == (0, 0) and
            abs(pw-w) < .01 and abs(ph-h) < .01, "ambiguous link coordinate system")
    targets = NamedTargets(p.pdf)
    rectangles, engine_rectangles, boxes, objects, seen = [], [], [], [], set()
    for i, ref in enumerate(annotations):
        annotation = _ref(ref)
        a = ref.get_object()
        require(type(a) is DictionaryObject and set(a) - {"/Contents"} ==
                {"/A", "/AP", "/BS", "/Border", "/H", "/Rect", "/StructParent", "/Subtype", "/Type"}
                and _name(a, "/Type", "/Annot") and _name(a, "/Subtype", "/Link")
                and _name(a, "/H", "/N") and _numbers(a.get("/Border"), 3) == [0, 0, 0],
                "not a passive blank-reference link")
        _check_description(a)
        bs = a.get("/BS")
        require(type(bs) is DictionaryObject and set(bs) == {"/Type", "/S", "/W"} and
                _name(bs, "/Type", "/Border") and _name(bs, "/S", "/S") and
                type(bs.get("/W")) is NumberObject and bs["/W"] == 0, "nonzero or unknown link border")
        tag = a.get("/StructParent")
        require(type(tag) is NumberObject and tag >= 0 and tag not in seen,
                "disputed link structure")
        seen.add(tag)
        action_ref = a.raw_get("/A")
        action = _ref(action_ref)
        destination = action_ref.get_object()
        require(type(destination) is DictionaryObject and set(destination) == {"/S", "/D"}
                and _name(destination, "/S", "/GoTo") and
                type(destination.get("/D")) is TextStringObject and
                _local_destination(destination["/D"]),
                "only a simple local reference destination is supported")
        left, top, right, bottom = raw = _numbers(a.get("/Rect"), 4)
        shape = [left, bottom, right, top]  # this route permits only the measured y-reversed form
        _box(shape, [0, 0, w, h], "blank-reference link")
        appearance = _empty_form(a, shape)
        target = targets.resolve(destination["/D"])
        handle = pdf.FPDFPage_GetAnnot(page, i)
        require(handle, "cannot inspect blank-reference link")
        try:
            rect = pdf.FS_RECTF()
            require(pdf.FPDFAnnot_GetSubtype(handle) == pdf.FPDF_ANNOT_LINK and
                    pdf.FPDFAnnot_GetRect(handle, rect), "disputed link type or rectangle")
            actual = [rect.left, rect.bottom, rect.right, rect.top]
            require(all(abs(a-b) < .001 for a, b in zip(raw, actual, strict=True)),
                    "engines disagree on raw link orientation")
            check_engine_target(page, handle, target)
        finally:
            pdf.FPDFPage_CloseAnnot(handle)
        _box([actual[0], actual[3], actual[2], actual[1]], [0, 0, pw, ph],
             "PDFium blank-reference link")
        rectangles.append(raw)
        engine_rectangles.append(actual)
        boxes.append([min(left, actual[0]), min(h-top, ph-actual[1]),
                      max(right, actual[2]), max(h-bottom, ph-actual[3])])
        objects.append(dict(annotation=annotation, appearance=appearance, action=action,
                            struct_parent=int(tag), target_page=target[0],
                            target_object=target[1], fit=target[2]))
    return dict(mode="blank_normal_appearance_reversed_y_v1", source_pdf_sha256=sha,
                pdf_page=number, rects_pdf_pt=rectangles, pdfium_rects_pdf_pt=engine_rectangles,
                boxes_pt=boxes, objects=objects)


def capture_blank_links(raw, sha, number, box, dpi):
    return _capture(raw, sha, number, box, dpi, True, _read_links, compare_annotations=True)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("source_pdf", type=Path)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--page", required=True, type=int)
    cli.add_argument("--bbox", required=True, type=float, nargs=4)
    cli.add_argument("--dpi", required=True, type=int)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args(argv)
    try:
        raw = read(args.source_pdf, 256 * 1024 * 1024)
        png, receipt = capture_blank_links(raw, args.expected, args.page, args.bbox, args.dpi)
        with publish(args.out) as stage:
            write_files(stage, {"crop.png": png, "crop-receipt.json": encode(receipt)})
    except (ValueError, OSError, ImportError, IndexError, RecursionError, OverflowError) as exc:
        print("source_reference_crop: held:", exc, file=sys.stderr)
        return 2
    print(receipt["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
