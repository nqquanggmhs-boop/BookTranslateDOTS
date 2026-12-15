"""Extract an exact measured RGB plate from a pinned local PDF without editing source."""
from __future__ import annotations

import argparse
from io import BytesIO
from math import ceil
import json
from pathlib import Path
import sys

from .proof_layout import _box
from .storage import digest, encode, publish, read, require, write_files


def capture(raw: bytes, sha: str, number: int, box: list, dpi: int) -> tuple[bytes, dict]:
    """Use the physical top-left box and DPI; do not discover or alter label content."""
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
            p.mediabox.left == p.mediabox.bottom == 0 and
            not p.get("/Annots"), "annotated, rotated or nonstandard source page; review manually")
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
            # PDFium ceils full and cropped dimensions separately. Derive cutoffs in
            # pixels, then map to its arguments half a pixel below the ceil boundary.
            cuts = (round(x*scale), ceil(sh*scale)-round(b*scale),
                    ceil(sw*scale)-round(r*scale), round(y*scale))
            crop = tuple(max(0, (n-.5) / scale) for n in cuts)
            bmp = page.render(scale=scale, crop=crop, may_draw_forms=False,
                              draw_annots=False)
            try:
                rgb = bmp.to_pil().convert("RGB")
                require(list(rgb.size) == size, "PDFium crop differs from measured bounds")
                out = BytesIO()
                rgb.save(out, "PNG")
                image = out.getvalue()
                px = digest(rgb.tobytes())
                rgb.close()
            finally:
                bmp.close()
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
    return image, receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source_pdf", type=Path)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--page", required=True, type=int)
    cli.add_argument("--bbox", required=True, type=float, nargs=4)
    cli.add_argument("--dpi", required=True, type=int)
    cli.add_argument("--out", required=True, type=Path)
    a = cli.parse_args(argv)
    try:
        raw = read(a.source_pdf, 256*1024*1024)
        image, receipt = capture(raw, a.expected, a.page, a.bbox, a.dpi)
        with publish(a.out) as stage:
            write_files(stage, {"crop.png":image,"crop-receipt.json":encode(receipt)})
    except (OSError, ValueError, ImportError, IndexError, RecursionError) as exc:
        print("source_crop: held: "+str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status":receipt["status"],"png_sha256":receipt["png_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
