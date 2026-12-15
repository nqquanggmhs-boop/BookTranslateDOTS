"""Require attributable existing source paint for every remapped link marker."""
from __future__ import annotations

from contextlib import ExitStack
from ctypes import addressof, c_int, c_uint
from math import ceil, floor

from .storage import digest, require


def _active(objects, value):
    from pypdfium2 import raw as k

    for obj in objects:
        require(k.FPDFPageObj_SetIsActive(obj, value), "cannot isolate source marker paint")


def _pointer(obj):
    return addressof(obj.contents)


def _near(values, expected, tolerance=.015):
    return all(abs(x-y) <= tolerance for x, y in zip(values, expected, strict=True))


def _trace(page, traces, mark, origin, size, angle, fill, window, scale):
    """Independently locate the same painted source span and render the same window."""
    import pymupdf as mupdf

    orientation = {0: (1, 0), 90: (0, -1), 270: (0, 1)}[angle]
    h = page.rect.height
    candidates = [(trace, code) for trace in traces for code, _, xy, _ in trace["chars"]
                  if _near(xy, (origin[0], h-origin[1]))]
    require(len(candidates) == 1, "MuPDF marker origin ambiguous")
    trace, code = candidates[0]
    require(code == ord(mark) and len(trace["chars"]) == 1 and trace["type"] == 0
            and trace["opacity"] == 1 and trace["colorspace"] == 3
            and _near(trace["dir"], orientation) and abs(trace["size"]-size) < .015
            and _near(tuple(c*255 for c in trace["color"]), fill, 1.5),
            "MuPDF does not confirm a single opaque filled source marker")
    clip = mupdf.Rect(*(p/scale for p in window))
    rgb = page.get_pixmap(matrix=mupdf.Matrix(scale, scale), clip=clip,
                         colorspace=mupdf.csRGB, alpha=False, annots=False)
    x, y, r, b = window
    require((rgb.x, rgb.y, rgb.width, rgb.height) == (x, y, r-x, b-y),
            "MuPDF marker raster origin differs")
    return rgb.samples


def _compare(before, hidden, solo, second, fill, width):
    """The visible shape must follow the contrast the actual glyph would paint."""
    pixels, shape = len(before)//3, []
    require(len(before) == len(hidden) == len(solo) == len(second) and len(before) % 3 == 0,
            "marker raster extent differs")
    for i in range(pixels):
        start = i*3
        actual = before[start:start+3]
        backdrop = hidden[start:start+3]
        template = solo[start:start+3]
        alpha = sum(255-c for c in template)/sum(255-c for c in fill)
        require(0 <= alpha <= 1.015, "source marker color differs from its isolated glyph")
        if alpha < .004:
            require(max(abs(a-b) for a, b in zip(actual, backdrop, strict=True)) <= 4,
                    "changed pixels outside isolated marker shape")
            continue
        expected = [b+alpha*(a-b) for a, b in zip(fill, backdrop, strict=True)]
        require(_near(actual, expected, 7), "source marker paint is clipped, hidden or disagrees")
        if alpha >= .55:
            require(sum(b-a for a, b in zip(actual, backdrop, strict=True)) >= 70,
                    "source marker lacks attributable contrast")
            shape.append(divmod(i, width))
    require(len(shape) >= 16 and len({x for _, x in shape}) >= 3
            and len({y for y, _ in shape}) >= 3, "insufficient individual marker ink")
    height = pixels//width
    # Antialias/hinting differ by engine; verify independent raster agrees at
    # distinctly painted core pixels to within one pixel, not byte equality.
    count = sum(any(sum(second[(v*width+u)*3:(v*width+u)*3+3]) < 570
                    for v in range(max(0, y-1), min(height, y+2))
                    for u in range(max(0, x-1), min(width, x+2))) for y, x in shape)
    require(count >= .9*len(shape), "MuPDF visible marker pixels disagree")
    return dict(core_pixels=len(shape), isolated_rgb_sha256=digest(solo),
                actual_rgb_sha256=digest(before), counterfactual_rgb_sha256=digest(hidden),
                mupdf_rgb_sha256=digest(second))


def verify(raw, number, page, tx, markers):
    """Raster counterfactuals mutate only in-memory renderer object visibility."""
    from pypdfium2 import raw as k
    import pymupdf as mupdf

    scale = 4
    width, height = (ceil(v*scale) for v in page.get_size())
    objects = list(page.get_objects(max_depth=0))
    active = {}
    require(0 < len(objects) <= 4096 and 0 < len(markers) <= 80, "marker paint evidence exceeds budget")
    for obj in objects:
        flag = c_int()
        require(k.FPDFPageObj_GetIsActive(obj, flag) and flag.value in (0, 1),
                "cannot determine source visibility")
        active[_pointer(obj.raw)] = (obj, flag.value)
    try:
        mirror = mupdf.open(stream=raw, filetype="pdf")
    except (RuntimeError, mupdf.FileDataError, mupdf.mupdf.FzErrorBase) as exc:
        raise ValueError("MuPDF could not open the remapped source") from exc
    with mirror:
        other = mirror[number-1]
        require(not other.rotation and _near(other.rect, (0, 0, *page.get_size())),
                "different source marker page geometry")
        traces = other.get_texttrace()
        evidence = {}
        for key, role, marker, index, box, angle, origin in markers:
            obj = tx.get_textobj(index)
            require(obj and _pointer(obj.raw) in active and active[_pointer(obj.raw)][1]
                    and obj.extract().strip() == marker and obj.get_font().is_embedded,
                    "source marker is not one active embedded glyph")
            require(k.FPDFTextObj_GetTextRenderMode(obj) == k.FPDF_TEXTRENDERMODE_FILL
                    and not k.FPDFPageObj_HasTransparency(obj),
                    "source marker paint must be opaque fill")
            clip = k.FPDFPageObj_GetClipPath(obj)
            require(not clip or k.FPDFClipPath_CountPaths(clip) <= 0, "source marker uses clipping")
            colour = [c_uint() for _ in range(4)]
            require(k.FPDFPageObj_GetFillColor(obj, *colour) and colour[-1].value == 255,
                    "source marker is transparent")
            fill = [v.value for v in colour[:3]]
            require(max(fill) <= 140, "source marker uses light or white paint")
            l, low, r, high = box
            h = page.get_height()
            x, y = max(0, floor(l*scale)-4), max(0, floor((h-high)*scale)-4)
            rr, bb = min(width, ceil(r*scale)+4), min(height, ceil((h-low)*scale)+4)
            window = x, y, rr, bb
            require(0 < (rr-x)*(bb-y) <= 100_000, "marker raster window exceeds budget")
            arguments = tuple(max(0, (n-.5)/scale) for n in (x, height-bb, width-rr, y))

            def raster():
                with ExitStack() as scope:
                    bmp = page.render(scale=scale, draw_annots=False, may_draw_forms=False,
                                      crop=arguments)
                    scope.callback(bmp.close)
                    img = scope.enter_context(bmp.to_pil().convert("RGB"))
                    require(img.size == (rr-x, bb-y), "PDFium marker raster origin differs")
                    return img.tobytes()

            before = raster()
            other_active = [o for ptr, (o, on) in active.items() if on and ptr != _pointer(obj.raw)]
            try:
                _active([obj], 0)
                hidden = raster()
                _active([obj], 1)
                _active(other_active, 0)
                solo = raster()
            finally:
                _active([obj, *other_active], 1)
            require(raster() == before, "source visibility was not restored")
            second = _trace(other, traces, marker, origin, obj.get_font_size(), angle, fill, window, scale)
            shape = _compare(before, hidden, solo, second, fill, rr-x)
            evidence[key] = dict(role=role, glyph=marker, origin_pdf_pt=origin, bbox_pdf_pt=box,
                                 color_rgb=fill, window_px=list(window), dpi=scale*72, **shape)
        return evidence
