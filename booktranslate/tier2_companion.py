"""Detached EN/VI key and reflow proof for one immutable source figure. No export."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import ExitStack
from io import BytesIO
from math import ceil, floor
from pathlib import Path
import re
import sys
import unicodedata

from . import final_review as technical
from .page_compose import _near_size, _pdf
from .pipeline import assess
from .proof_layout import _reserve
from .render_proofs import _markup
from .source_crop import require_clear_of_links
from .storage import digest, encode, fingerprint, publish, read, require, write_files
from .table_proofs import _lines, _near
from .tier2_key import _inputs, _readback_page

_MODES = ("original", "companion", "reflow")
_SIZE = (595, 842)
_LIMIT = 256 * 1024 * 1024
_INK, _TEAL, _MUTED, _RULE = "#112B40", "#00675E", "#435B6F", "#D2DFE1"
_DRAW_OPS = set(b"BT Tf TL ET rg Tm Tj T* n m l S cm RG w q Q".split()) | {b"INLINE IMAGE"}
_MARKERS = "*†‡§¶‖#⁎⁑"
_PROTECTED = _MARKERS + "+-−±∓≤≥%=<>×÷‰‱°"


def _reference(raw, facts, cap):
    """Bind the exact file and page; never copy, rewrite or activate source links."""
    from pypdf.errors import PyPdfError
    from pypdf.generic import NumberObject

    crop = facts["crop"]
    number = crop["pdf_page"]
    require(type(facts["printed"]) is int and facts["printed"] > 0, "unknown printed page")
    _reserve(cap["bbox"], [0, 0, *crop["page_size_pt"]], [crop["bbox_pt"]], "caption")
    if "outside_links" in crop:
        require_clear_of_links(cap["bbox"], crop["outside_links"])
    try:
        page = _pdf(raw).pages[number-1]
        require("/AA" not in page and page.indirect_reference is not None, "unsupported source page")
        tags = set()
        for annot in (page["/Annots"] if "/Annots" in page else []):
            entry = annot.get_object()
            if "/StructParent" in entry:
                tag = entry["/StructParent"]
                require(type(tag) is NumberObject and tag >= 0 and tag not in tags,
                        "ambiguous link structure")
                tags.add(tag)
        ref = page.indirect_reference
        contents = page.get_contents()
        require(contents is not None, "missing page content")
        locator = dict(source_pdf_sha256=crop["source_pdf_sha256"], pdf_page=number,
                       printed=facts["printed"], page_object=[ref.idnum, ref.generation],
                       page_contents_sha256=digest(contents.get_data()),
                       outside_links_sha256=crop.get("outside_links_sha256"))
    except PyPdfError as exc:
        raise ValueError("unreadable page content") from exc
    plate = dict(page_sha256=fingerprint(locator), figure=facts["figure"],
                 bbox_pt=crop["bbox_pt"], rgb_sha256=crop["rgb_sha256"],
                 png_sha256=crop["png_sha256"], caption_bbox=cap["bbox"],
                 caption_sha256=digest(cap["text"].encode()))
    return dict(**locator, **plate, figure_sha256=fingerprint(plate))


def _signals(en, vi):
    technical._signals(en, vi)
    parts = f"([{re.escape(_MARKERS)}])"
    left, right = re.split(parts, en), re.split(parts, vi)
    require(left[1::2] == right[1::2], "changed reference symbols")
    for before, after in zip(left[::2], right[::2], strict=True):
        technical._signals(before, after)


def _rows(src, key, cap, fonts):
    """Each EN/VI pair starts on one baseline and stays together on one page."""
    rows = [(cap["id"], "caption", cap["text"], cap["translation"])]
    rows.extend((label["id"], label["role"], label["text_en"], vi["text_vi"])
                for label, vi in zip(src["labels"], key["labels"], strict=True))
    sheets, items, y = [[]], [], 142
    for index, (uid, role, en, vi) in enumerate(rows, 1):
        _signals(en, vi)
        cols = [_lines(dict(id=uid, role="cell", translation=text), fonts, 240, 628)
                for text in (en, vi)]
        require(min(size for size, _ in cols) >= 9, f"{uid}: unreadable row")
        height = max(len(lines)*size*1.6 for size, lines in cols) + 12
        if y + height > 780:
            sheets.append([])
            y = 142
        require(y + height <= 780, "oversized bilingual row")
        sheets[-1].append((index, y, cols))
        items.append(dict(id=uid, role=role, order=index, original=cap["page"],
                          companion=len(sheets), reflow=len(sheets)+1, top_pt=y,
                          pair_sha256=fingerprint([en, vi])))
        y += height
    require(len(sheets) <= 32, "split oversized label inventory")
    return sheets, items


def _draw_operations(page):
    """A keyed sheet needs no clipping, obscuring fill, font-render or opacity operators."""
    def rgb(hex_colour):
        return [int(hex_colour[i:i+2], 16)/255 for i in (1, 3, 5)]

    dark = [rgb(colour) for colour in (_INK, _TEAL, _MUTED)]
    for args, op in page.get_contents().operations:
        require(op in _DRAW_OPS, "unexpected proof paint operator")
        if op == b"rg":
            require(any(_near(args, colour) for colour in dark), "unapproved proof text colour")
        if op == b"RG":
            require(_near(args, rgb(_RULE)), "unapproved proof rule colour")
        if op == b"w":
            require(_near(args, [.5]), "unapproved proof rule width")


def _protected(char):
    return bool(char) and (char.isdecimal() or char in _PROTECTED or
            unicodedata.category(char) == "Sm" or any(word in unicodedata.name(char, "")
            for word in ("ARROW", "TRIANGLE", "HARPOON", "POINTER")))


def _ink(data, plans):
    """Read another engine's raster at protected glyphs, not just PDF strings."""
    import pypdfium2 as engine
    from pypdfium2 import raw as pdf

    scale = 3
    try:
        with engine.PdfDocument(data) as doc:
            for i, (_, lines) in enumerate(plans):
                with ExitStack() as stack:
                    def use(resource):
                        stack.callback(resource.close)
                        return resource

                    page = use(doc[i])
                    chars = use(page.get_textpage())
                    image = use(use(page.render(scale=scale, may_draw_forms=False))
                                .to_pil().convert("L"))
                    expected = Counter(c for text, *_ in lines for c in text if _protected(c))
                    found = Counter()
                    for j in range(chars.count_chars()):
                        glyph = chr(pdf.FPDFText_GetUnicode(chars, j))
                        if not _protected(glyph):
                            continue
                        found[glyph] += 1
                        x, y, r, t = chars.get_charbox(j)
                        require(0 <= x < r <= _SIZE[0] and 0 <= y < t <= _SIZE[1],
                                "protected glyph outside proof")
                        rect = (floor(x*scale), floor((_SIZE[1]-t)*scale),
                                ceil(r*scale), ceil((_SIZE[1]-y)*scale))
                        with image.crop(rect) as sample:
                            require(sample.getextrema()[0] < 180, "protected glyph not visible")
                    require(expected == found, "incorrect rendered numbers or signs")
    except engine.PdfiumError as exc:
        raise ValueError("cannot measure proof glyphs") from exc


def _render(mode, ref, pin, sheets, fonts, image=None):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen.canvas import Canvas

    pages = ([None] if image is not None else []) + sheets
    subject = (f'{mode}; source={ref["source_pdf_sha256"]}; page={ref["pdf_page"]}; '
               f'object={ref["figure_sha256"]}; scope={pin}')
    buf = BytesIO()
    canvas = Canvas(buf, pagesize=_SIZE, invariant=1, pageCompression=1)
    canvas.setTitle("MedLoom | " + mode + " | technical proof only")
    canvas.setSubject(subject)
    plans = []

    def draw(text, left, top, size, colour, width):
        _markup(text, fonts, "companion")
        require(stringWidth(text, fonts["normal"], size) <= width, "header or text overflow")
        canvas.setFont(fonts["normal"], size)
        canvas.setFillColor(colour)
        lines.append((text, left, 842-top, size))
        canvas.drawString(left, 842-top, text)

    for n, sheet in enumerate(pages, 1):
        lines, box = [], None
        draw("MEDLOOM  /  " + ("TRANG ĐỐI CHIẾU RIÊNG" if mode == "companion" else "BẢN DÀN LẠI"),
             36, 40, 10, _TEAL, 420)
        draw(f"{n} / {len(pages)}", 494, 40, 10, _MUTED, 80)
        title = "Hình gốc · Xem chú giải ở trang tiếp" if sheet is None else "Chú giải song ngữ"
        draw(title, 36, 68, 17, _INK, 520)
        draw(f'PDF {ref["pdf_page"]}  /  Trang in {ref["printed"]}  /  {ref["figure"]}',
             36, 91, 9, _MUTED, 525)
        if sheet is None:
            x, y, r, b = ref["bbox_pt"]
            w, h = r-x, b-y
            scale = min(1, 507/w, 640/h)
            w, h = w*scale, h*scale
            left = (595-w)/2
            box = [left, 120, left+w, 120+h]
            canvas.drawInlineImage(image, left, 842-box[3], w, h)
        else:
            draw("EN  /  Nguyên văn", 70, 120, 11, _TEAL, 240)
            draw("VI  /  Bản dịch", 323, 120, 11, _TEAL, 240)
            canvas.setStrokeColor(_RULE)
            canvas.setLineWidth(.5)
            for index, top, cols in sheet:
                canvas.line(36, 846-top, 559, 846-top)
                draw(str(index), 36, top+12, 9, _MUTED, 30)
                for x, (size, parts) in zip((70, 323), cols, strict=True):
                    for i, part in enumerate(parts):
                        draw(part, x, top+12+i*size*1.6, size, _INK, 234)
        draw("Bản kiểm hình, chưa duyệt chuyên môn  /  " + ref["figure_sha256"][:16],
             36, 810, 9, _MUTED, 520)
        plans.append((box, lines))
        canvas.showPage()
    canvas.save()
    data = buf.getvalue()
    pdf = _pdf(data)
    require(pdf.metadata.subject == subject and len(pdf.pages) == len(plans), "wrong proof scope")
    for page, (box, lines) in zip(pdf.pages, plans, strict=True):
        _near_size(page, _SIZE)
        require("/Annots" not in page and "/AA" not in page, "unexpected output annotations")
        _draw_operations(page)
        _readback_page(page, _SIZE, box, image if box else None, lines)
    _ink(data, plans)
    return data


def build(project, source_pdf, scope, expected, key, font, out, *, proofs=None, reviews=None,
          blank_reference_links=False):
    """Generate review forms, or replay and compare the actual reviewed files."""
    from PIL import Image

    require((proofs is None) == (reviews is None), "supply proofs with both technical reviews")
    state = _inputs(project, source_pdf, scope, expected, key, font, companion=True,
                    blank_reference_links=blank_reference_links)
    src, cap, facts, fonts = state.src, state.cap, state.facts, state.fonts
    source_checker = technical._named(src["reviewer"])
    require(source_checker != technical._named(src["prepared_by"]), "need independent source review")
    ref = _reference(state.raw, facts, cap)
    sheets, items = _rows(src, state.key, cap, fonts)
    # The plate itself must be checked even though all bilingual text is on continuation pages.
    items.insert(0, dict(id="plate:"+cap["id"], role="plate_reference",
                         original=cap["page"], companion=1, reflow=1))
    facts.update(purpose="tier2_detached_figure_only", placement="companion_not_on_page",
                 prepared_by=src["prepared_by"], source_reviewer=src["reviewer"],
                 pages=[dict(source_page=cap["page"], printed=facts["printed"], items=items)],
                 original_reference=ref, same_page_vi=False, full_page_proof=False)
    pin = fingerprint(facts)
    files = {"original-reference.json": encode(ref),
             "companion.pdf": _render("companion", ref, pin, sheets, fonts)}
    with Image.open(BytesIO(state.png), formats=("PNG",)) as image:
        files["reflow.pdf"] = _render("reflow", ref, pin, sheets, fonts, image)
    require(all(len(data) <= _LIMIT for data in files.values()), "split large proof")
    evidence = dict(facts, outputs={name: digest(data) for name, data in files.items()})
    receipt = dict(schema=1, status="needs_independent_technical_reviews", scope=evidence,
                   clinical_approval=False, book_approved=False, authorizes_v1=False)
    expected_preview = encode(receipt)
    if reviews is None:
        files.update({role+".json": encode(technical._form(evidence, role, modes=_MODES))
                      for role in technical._ROLES})
    else:
        receipt = technical._attest(evidence, reviews, modes=_MODES)
        require(all(technical._named(r["reviewer"]) != source_checker
                    for r in receipt["reviews"].values()), "source reviewer cannot sign final proof")
        files = {}
    files["companion-receipt.json"] = encode(receipt)
    with publish(out) as stage:
        write_files(stage, files)
        require(assess(project).report["fingerprint"] == facts["assessment_sha256"] and
                digest(read(project.parent/"GLOSSARY.md")) == facts["glossary_sha256"] and
                digest(read(source_pdf, _LIMIT)) == ref["source_pdf_sha256"] and
                digest(read(scope)) == expected and digest(read(key)) == facts["key_sha256"] and
                digest(read(font)) == facts["font_sha256"], "inputs changed during review")
        if reviews is not None:
            require(all(digest(read(path)) == sha for path, sha in reviews.values()), "review changed")
            require(read(proofs/"companion-receipt.json") == expected_preview, "preview audit changed")
            require(all(digest(read(proofs/name, _LIMIT)) == sha
                        for name, sha in evidence["outputs"].items()), "reviewed proofs differ from replay")
    return receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("project", type=Path)
    for name in ("source-pdf", "scope", "key", "font", "out"):
        cli.add_argument("--"+name, required=True, type=Path)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--proofs", type=Path)
    cli.add_argument("--blank-reference-links", action="store_true",
                     help="use strict blank-appearance link mode for an untouched source reference")
    for role in technical._ROLES:
        cli.add_argument("--"+role, type=Path)
        cli.add_argument("--"+role+"-pin")
    args = vars(cli.parse_args(argv))
    reviews = {role: (args.pop(role), args.pop(role+"_pin")) for role in technical._ROLES}
    try:
        if any(value is not None for pair in reviews.values() for value in pair):
            require(all(all(pair) for pair in reviews.values()), "need both reviews and SHA values")
        else:
            reviews = None
        receipt = build(reviews=reviews, **args)
    except (ValueError, OSError, ImportError, KeyError, TypeError, IndexError,
            OverflowError, RecursionError) as exc:
        print("tier2_companion: held:", exc, file=sys.stderr)
        return 2
    print(receipt["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
