"""Offline proof only: isolate measured text objects from a pinned PDFium plate.

Never edit the PDF; never relax the grayscale rule for a raster-only label.
"""
from __future__ import annotations

import argparse
import ctypes
from io import BytesIO
import math
from pathlib import Path
import re
import sys
import unicodedata

from . import label_masks as masks
from .guardrails import _numbers
from .pipeline import assess
from .proof_layout import _box
from .render_proofs import _font_names
from .storage import decode, digest, encode, publish, read, require, write_files
from .visual import _visual_units


_ASCII_ARROW = re.compile(r"<-+>|-+>|<-+|<==+>|==+>|<==+|=>")
_SYMBOL_NAME = re.compile(
    r"\b(?:ARROWS?|ARROWHEADS?|HARPOONS?|TRIANGLES?|POINTERS?|POINTING|OVERLAYS?|ENCLOSING)\b"
)


def _symbol_evidence(text):
    """Pin exact glyphs and their numeric/unit anchors; translate normal letters."""
    text = unicodedata.normalize("NFC", text).translate(masks._MARK_WIDTH)
    glyphs, gaps, start, i = [], [], 0, 0
    while i < len(text):
        ch = text[i]
        name = unicodedata.name(ch, "")
        category = unicodedata.category(ch)
        ascii_arrow = _ASCII_ARROW.match(text, i)
        mark = masks._MARK.match(text, i)
        if not (ascii_arrow or mark or category == "Sm" or _SYMBOL_NAME.search(name)):
            i += 1
            continue
        end = (ascii_arrow or mark).end() if (ascii_arrow or mark) else i + 1
        glyph = text[i:end]
        token = glyph if ascii_arrow else masks._MARK_ALIAS.get(glyph, glyph)
        # A combining symbol bound to ordinary text has a meaningful operand
        # (e.g. a crossed-out class or a vector). Preserve that bond exactly.
        operand = text[i-1:i] if category.startswith("M") else ""
        last = end
        while end < len(text) and unicodedata.category(text[end]).startswith("M"):
            end += 1
        glyphs.append((token, text[last:end], operand))
        gaps.append(text[start:i])
        i = start = end
    if not glyphs:
        return [], []
    gaps.append(text[start:])
    return glyphs, [(_numbers(gap)[0], _visual_units(gap)[0]) for gap in gaps]


def _png(image):
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _touches(a, b):
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _objects(page, textpage, data, labels, source, art, page_height):
    """No inferred OCR, path erasure, Form traversal or partial text objects."""
    from pypdfium2 import raw as api

    count = api.FPDFPage_CountObjects(page)
    require(0 < count <= 20_000, "unsupported page complexity")
    selected = {}
    objects = list(page.get_objects(max_depth=0, textpage=textpage))
    require(len(objects) == count, "incomplete page inventory")
    for index, obj in enumerate(objects):
        require(obj.type in (api.FPDF_PAGEOBJ_TEXT, api.FPDF_PAGEOBJ_IMAGE,
                             api.FPDF_PAGEOBJ_PATH), "unsupported page object")
        xl, yl, xr, yr = obj.get_bounds()
        rect = [xl, page_height - yr, xr, page_height - yl]
        require(all(map(math.isfinite, rect)), "invalid page object bounds")
        if not _touches(rect, art):
            continue
        hits = [row for row in labels if _touches(row["bbox"], rect)]
        if obj.type != api.FPDF_PAGEOBJ_TEXT:
            require(not hits, "protected graphic touches a measured label")
            continue
        require(len(hits) == 1, "unmapped or ambiguous vector text in plate")
        label = hits[0]
        uid, box = label["id"], label["bbox"]
        require(uid not in selected, "multiple source objects in a label")
        _box(rect, box, uid)
        active = ctypes.c_int()
        require(api.FPDFPageObj_GetIsActive(obj, active) and active.value and
                api.FPDFTextObj_GetTextRenderMode(obj) == 0 and
                not api.FPDFPageObj_HasTransparency(obj) and
                api.FPDFPageObj_CountMarks(obj) == 0 and
                api.FPDFClipPath_CountPaths(api.FPDFPageObj_GetClipPath(obj)) <= 0,
                f"{uid}: hidden, stroked, transparent or clipped label")
        rgba = [ctypes.c_uint() for _ in range(4)]
        require(api.FPDFPageObj_GetFillColor(obj, *rgba) and
                [v.value for v in rgba] == [0, 0, 0, 255],
                f"{uid}: only opaque black text is supported")
        require(obj.extract() == label["text"] and "\ufffd" not in label["text"],
                f"{uid}: source text differs")
        m = obj.get_matrix()
        expected = {0: (1, 0, 0, 1), 90: (0, 1, -1, 0), 270: (0, -1, 1, 0)}
        require((m.a, m.b, m.c, m.d) == expected[data[uid]["ccw"]],
                f"{uid}: wrong direction, scaling or skew")
        size = ctypes.c_float()
        require(api.FPDFTextObj_GetFontSize(obj, size) and
                abs(size.value - source[uid]["size"]) < .001,
                f"{uid}: font size differs")
        data[uid].update(pdf_object_index=index, object_bounds_pt=rect,
                         source_font_pt=size.value)
        selected[uid] = obj
    require(selected.keys() == data.keys(), "missing source text object")
    return list(selected.values())


def _render_layers(raw, pin, number, page_size, art, dpi, labels, data, source, original):
    import pypdfium2 as pdfium
    from pypdfium2 import raw as api
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    from PIL import ImageChops

    require(digest(raw) == pin, "source PDF SHA differs")
    require(type(number) is int and number > 0 and type(dpi) is int and 300 <= dpi <= 600,
            "unsupported physical page or DPI")
    require(hasattr(api, "FPDFPageObj_SetIsActive") and
            hasattr(api, "FPDFPageObj_GetIsActive"), "upgrade PDFium object support")
    try:
        pdf = PdfReader(BytesIO(raw), strict=True)
        require(not pdf.is_encrypted and number <= len(pdf.pages), "wrong source page")
        require("/OCProperties" not in pdf.trailer["/Root"], "optional layers require review")
        page_info = pdf.pages[number - 1]
        fonts = page_info["/Resources"]["/Font"]
        require(all(f.get_object()["/Subtype"] != "/Type3" for f in fonts.values()),
                "Type 3 glyphs can contain artwork")
    except PyPdfError as exc:
        raise ValueError("cannot parse source") from exc
    media = page_info.mediabox
    w, h = float(media.width), float(media.height)
    require(0 < w <= 14400 and 0 < h <= 14400 and page_size == [w, h] and page_info.user_unit == 1 and
            not page_info.rotation and media == page_info.cropbox and
            media.left == media.bottom == 0 and not page_info.get("/Annots"),
            "page size, coordinate system, rotation or annotations unsupported")
    _box(art, [0, 0, w, h], "plate")
    scale = dpi / 72
    require(all(abs(v*scale - round(v*scale)) < 1e-7 for v in art),
            "source plate not pixel-aligned")
    left, top, right, bottom = [round(v*scale) for v in art]
    require(original.size == (right-left, bottom-top), "wrong DPI or image size")
    try:
        doc = pdfium.PdfDocument(raw)
        try:
            page = doc[number-1]
            sw, sh = page.get_size()
            require(abs(sw-w) < .001 and abs(sh-h) < .001, "PDF page dimensions disagree")
            edges = (left, math.ceil(sh*scale)-bottom, math.ceil(sw*scale)-right, top)
            inset = tuple(max(0, (n-.5) / scale) for n in edges)

            def render():
                bitmap = page.render(scale=scale, crop=inset, may_draw_forms=False,
                                     draw_annots=False)
                try:
                    rgb = bitmap.to_pil().convert("RGB")
                    require(rgb.size == original.size, "wrong rendered crop dimensions")
                    return rgb
                finally:
                    bitmap.close()

            require(not ImageChops.difference(render(), original).getbbox(),
                    "source PDF crop does not match the original plate")
            tp = page.get_textpage()
            try:
                objs = _objects(page, tp, data, labels, source, art, sh)
            finally:
                tp.close()
            # These handles live only in this private in-memory document. Do not
            # regenerate page streams, write a source file or persist a hidden layer.
            for obj in objs:
                require(api.FPDFPageObj_SetIsActive(obj, 0), "cannot isolate source text")
            artwork = render()
            for obj in objs:
                require(api.FPDFPageObj_SetIsActive(obj, 1), "cannot restore source text")
            require(not ImageChops.difference(render(), original).getbbox(),
                    "source layer replay differs")
        finally:
            doc.close()
    except pdfium.PdfiumError as exc:
        raise ValueError("failed to isolate vector text") from exc
    return artwork, dict(pdf_sha256=pin, page=number, size_pt=page_size, dpi=dpi,
                         engine=str(pdfium.PDFIUM_INFO), bindings=str(pdfium.PYPDFIUM_INFO))


def preview(project: Path, figure: str, font: Path, pdf_bytes: bytes,
            source_pin: str, dpi: int):
    """Return the private before/after plates, ink witness and unsigned form."""
    from PIL import Image, ImageChops

    run = assess(project)
    origin = run.source.project.get("origin", {})
    require(not run.blocked and origin.get("format") == "gmhs-visual",
            "need an assessed GMHS visual project")
    raw = read(project.parent / "gmhs-visual.json")
    require(digest(raw) == origin["input_sha256"], "stale GMHS source")
    side = decode(raw)
    cap, spec, labels = masks._plate(run, side, figure)
    require(not spec.get("redactions") and not any("split_count" in r for r in labels),
            "split labels or alternate masks unsupported")
    p, = [p for p in side["pages"] if (p["chapter"], p["page"]) ==
          (cap["chapter"], cap["page"])]
    asset = run.source.assets[cap["asset"]]
    with Image.open(BytesIO(asset), formats=("PNG",)) as src:
        require(src.mode == "RGB" and src.width*src.height <= 16_000_000 and
                src.n_frames == 1 and not src.getexif() and
                not any(k in src.info for k in ("transparency", "icc_profile", "gamma")),
                "need unmodified, single-frame RGB crop")
        original = src.copy()
    for row in labels:
        require(_symbol_evidence(row["text"]) == _symbol_evidence(row["vi"]),
                f'{row["id"]}: changed ordered direction marks, modifiers or number/unit anchors')
    art = spec["bbox"]
    sx, sy = original.width/(art[2]-art[0]), original.height/(art[3]-art[1])
    require(abs(sx-sy) < 1e-7, "distorted source plate")
    taken = []
    info = {row["id"]: masks._measure(row, side, taken, art, sx, sy) for row in labels}
    artwork, source = _render_layers(pdf_bytes, source_pin, cap["page"], p["size"],
                                     art, dpi, labels, info, side["tier1_axis_candidates"],
                                     original)
    font_data = read(font, 16 * 1024 * 1024)
    names = _font_names({"normal": font_data})
    candidate = artwork.copy()
    ink = ImageChops.difference(original, artwork)
    allowed = Image.new("L", original.size)
    for row in labels:
        uid = row["id"]
        evidence = info[uid]
        rect = tuple(evidence["mask_px"])
        before = original.crop(rect)
        pad = artwork.crop(rect)
        require(pad.getextrema() == ((255, 255),) * 3, f"{uid}: underlying art or nonwhite")
        mask = ink.crop(rect)
        support = mask.getbbox()
        require(support and support[0] >= 2 and support[1] >= 2 and
                support[2] <= pad.width - 2 and support[3] <= pad.height - 2,
                f"{uid}: missing text or ink touches bounds")
        levels = mask.getcolors(256)
        require(levels and all(r == g == b for _, (r, g, b) in levels) and
                any(v[0] >= 159 for _, v in levels), f"{uid}: unsupported glyph ink")
        patch = masks._text_patch(row, evidence, (255, 255, 255), font_data, names)
        require(patch.size == before.size and ImageChops.difference(before, patch).getbbox(),
                f"{uid}: preview unchanged or wrong size")
        target = ImageChops.difference(patch, pad)
        placement = target.getbbox()
        require(placement, f"{uid}: blank replacement")
        # The measured object and its visible support must agree to within
        # raster hinting. Reject partial glyphs, empty or oversized margins.
        visible = [a + b for a, b in zip(support, rect[:2] * 2)]
        bounds = evidence["object_bounds_pt"]
        require(all(abs((v - art[i % 2])*sx - visible[i]) <= 3
                    for i, v in enumerate(bounds)), f"{uid}: glyph extent mismatch")
        union = ImageChops.lighter(target, mask)
        x, y, r, b = union.getbbox()
        margins = (x, y, pad.width-r, pad.height-b)
        em = max(evidence["font_px"], evidence["source_font_pt"] * sx)
        require(min(margins) >= 2 and max(margins) <= em, f"{uid}: remeasure tight box")
        # Binary witness: union of source and target glyph support only, not
        # a color threshold or a rectangular erase over the original.
        local = union.getchannel("R").point([0] + [255] * 255)
        allowed.paste(local, rect)
        candidate.paste(patch, rect, local)
        evidence.update(original_pixels_sha256=masks._pixels(before),
                        preview_pixels_sha256=masks._pixels(patch),
                        glyph_support_px=list(support), target_support_px=list(placement),
                        glyph_mask_sha256=masks._pixels(mask), edit_pixels=local.histogram()[255],
                        antialiased_pixels=sum(n for n, v in levels if 0 < v[0] < 255),
                        ink_only=False, direction_and_text_checked=False)
    for plate in (artwork, candidate):
        delta = ImageChops.difference(original, plate)
        for label in info.values():
            delta.paste((0, 0, 0), tuple(label["mask_px"]))
        require(not delta.getbbox(), "changed pixels outside measured label boxes")
    require(not ImageChops.difference(Image.composite(candidate, original, allowed),
                                      candidate).getbbox(), "changed a non-glyph pixel")
    images = {"original.png": asset, "glyphs.png": _png(ink), "edit-mask.png": _png(allowed),
              "underlay.png": _png(artwork), "candidate.png": _png(candidate)}
    source["evidence"] = {key: digest(val) for key, val in images.items()}
    form = dict(schema=1, purpose="vector_mask_preview_only", figure=figure,
                chapter=cap["chapter"], page=cap["page"], fingerprint=run.report["fingerprint"],
                gmhs_sha256=digest(raw), asset_sha256=digest(asset), font_sha256=digest(font_data),
                candidate_sha256=digest(images["candidate.png"]), size=list(original.size),
                bbox_pt=art, source_pixels_sha256=masks._pixels(original),
                candidate_pixels_sha256=masks._pixels(candidate), labels=info,
                source_layer=source, prepared_by="", reviewer="")
    return images, form


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--font", type=Path, required=True)
    cli.add_argument("--figure", required=True)
    cli.add_argument("--source", type=Path, required=True)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--dpi", type=int, required=True)
    cli.add_argument("--review", type=Path)
    cli.add_argument("--preview", type=Path)
    cli.add_argument("--review-pin")
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        require((args.preview is None) == (args.review is None) == (args.review_pin is None),
                "pair --preview, --review and --review-pin")
        raw = read(args.source, 256 * 1024 * 1024)
        images, form = preview(args.project, args.figure, args.font, raw, args.expected, args.dpi)
        if args.review is None:
            files = {**images, "review.json": encode(form)}
        else:
            checked = read(args.review)
            require(digest(checked) == args.review_pin, "wrong independent review hash")
            receipt = masks.check(images, form, args.preview, args.review)
            require(receipt["review_sha256"] == digest(encode(decode(checked))), "review changed")
            files = {"mask-receipt.json": encode(dict(receipt, review_file_sha256=args.review_pin))}
        with publish(args.out) as staging:
            write_files(staging, files)
    except (ImportError, OSError, ValueError, TypeError, OverflowError, IndexError,
            KeyError, RecursionError, AttributeError) as exc:
        print(f"vector_labels: held: {exc}", file=sys.stderr)
        return 2
    print("VECTOR MASK REVIEW ONLY" if args.review else "UNREVIEWED VECTOR PREVIEW ONLY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
