"""Paired, unapproved one-table sheets with independently reviewed running matter.

This separate profile accepts a horizontal running line and its printed folio,
a rectangular colored grid with measured shared rules, and pinned footnotes.
It never imports a source page, paint stream, font, annotation or action.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from ctypes import c_float, c_int, c_uint
from io import BytesIO
from math import ceil, floor
from pathlib import Path
import sys

from . import table_inline, table_links, table_proofs
from .render_proofs import _font_names, _identity
from .storage import decode, digest, encode, fields, plain, publish, read, require, write_files

BAND = 41
MODES = ("original", "reflow")


def _grid(rows):
    """Register measured corners by upright (column, row), never guess a line."""
    vertices, edges, cells = {}, set(), {}
    for item in rows:
        if item["role"] != "cell":
            continue
        require(item["rowspan"] == item["colspan"] == 1, "hold merged background")
        l, t, r, b = item["bbox"]
        corners = [(l, t), (r, t), (r, b), (l, b)]
        turn = item["rotated"] // 90
        corners = corners[-turn:] + corners[:-turn]
        u, v = item["col"]-1, item["row"]-1
        keys = [(u, v), (u+1, v), (u+1, v+1), (u, v+1)]
        for key, point, other in zip(keys, corners, keys[1:]+keys[:1], strict=True):
            require(vertices.setdefault(key, point) == point, "divergent grid corners")
            edges.add(tuple(sorted([key, other])))
        cells[item["id"]] = item["bbox"]
    return vertices, edges, cells


def _rgb(obj, stroke=False):
    from pypdfium2 import raw as k

    values = [c_uint() for _ in range(4)]
    get = k.FPDFPageObj_GetStrokeColor if stroke else k.FPDFPageObj_GetFillColor
    require(get(obj, *values) and values[3].value == 255, "non-opaque paint")
    return [v.value for v in values[:3]]


def _path(obj, h, vertices, edges, cells, frame):
    from pypdfium2 import raw as k

    fill, stroke = c_int(), c_int()
    require(k.FPDFPath_GetDrawMode(obj, fill, stroke) and bool(fill.value) != bool(stroke.value)
            and not k.FPDFPageObj_GetDashCount(obj) and not k.FPDFPageObj_GetLineCap(obj)
            and obj.get_matrix().get()[:4] == (1, 0, 0, 1), "unsupported vector style")
    count = k.FPDFPath_CountSegments(obj)
    require(count == (5 if fill.value else 2), "unsupported vector")
    keys = []
    for i in range(count):
        seg = k.FPDFPath_GetPathSegment(obj, i)
        x, y = c_float(), c_float()
        kind = k.FPDF_SEGMENT_LINETO if i else k.FPDF_SEGMENT_MOVETO
        require(seg and k.FPDFPathSegment_GetType(seg) == kind
                and bool(k.FPDFPathSegment_GetClose(seg)) == (i == 4)
                and k.FPDFPathSegment_GetPoint(seg, x, y), "unexpected segment")
        x, y = obj.get_matrix().on_point(x.value, y.value)
        hits = [key for key, (a, b) in vertices.items() if abs(x-a) < .001 and abs(h-y-b) < .001]
        require(len(hits) == 1, "unmeasured paint outside grid")
        keys.append(hits[0])
    if fill.value:
        require(not frame["rules"] and keys[0] == keys[-1] and len(set(keys)) == 4
                and all(abs(a-c)+abs(b-d) == 1 for (a, b), (c, d) in zip(keys, keys[1:])),
                "not one measured cell fill")
        left = min(vertices[key][0] for key in keys)
        top = min(vertices[key][1] for key in keys)
        matches = [uid for uid, box in cells.items() if box[:2] == [left, top]]
        fill_rgb = _rgb(obj)
        require(len(matches) == 1 and min(fill_rgb) >= 190, "duplicate, missing or dark fill")
        del cells[matches[0]]
        frame["fills"].append(dict(id=matches[0], rgb=fill_rgb))
        return
    a, b = keys
    w = c_float()
    require(not cells and (a[0] == b[0]) != (a[1] == b[1])
            and k.FPDFPageObj_GetStrokeWidth(obj, w) and .2 <= w.value <= 1,
            "incomplete fills or unsupported shared rule")
    left, right = sorted(keys)
    step = (int(left[0] != right[0]), int(left[1] != right[1]))
    while left != right:
        nxt = (left[0]+step[0], left[1]+step[1])
        require((left, nxt) in edges, "duplicate shared edge")
        edges.remove((left, nxt))
        left = nxt
    frame["rules"].append(dict(start=a, end=b, pt=w.value, rgb=_rgb(obj, True)))


def _measure(raw, index, size, rows, folio, faces, *, text_key="text"):
    """Check visible object order, fonts, slots, paths, and opaque paint independently."""
    import pypdfium2 as engine
    from pypdfium2 import raw as k

    vertices, edges, cells = _grid(rows)
    frame = dict(band=[], fills=[], rules=[])
    w, h = size
    seen, ink, characters, replay = [], [], [], []
    per_slot = {}
    expected = [(item["id"], char, faces["italic" if style == "i" else "normal"])
                for item in rows if not item.get("blank")
                for style, text in table_inline.runs(item[text_key])
                for char in text if not char.isspace()]
    with ExitStack() as stack:
        doc = engine.PdfDocument(raw)
        stack.callback(doc.close)
        p = doc[index]
        stack.callback(p.close)
        tx = p.get_textpage()
        stack.callback(tx.close)
        for obj in p.get_objects(max_depth=0, textpage=tx):
            require(not k.FPDFPageObj_HasTransparency(obj)
                    and k.FPDFClipPath_CountPaths(k.FPDFPageObj_GetClipPath(obj)) == -1,
                    "transparency or clipping")
            if obj.type == k.FPDF_PAGEOBJ_PATH:
                require(not seen and len(frame["band"]) == 2, "unexpected paint order")
                _path(obj, h, vertices, edges, cells, frame)
                continue
            require(obj.type == k.FPDF_PAGEOBJ_TEXT
                    and k.FPDFTextObj_GetTextRenderMode(obj) == k.FPDF_TEXTRENDERMODE_FILL
                    and max(_rgb(obj)) < 180 and obj.get_font().is_embedded, "unsupported object or text")
            x, lo, r, hi = obj.get_bounds()
            t, b = h-hi, h-lo
            matrix = obj.get_matrix().get()
            if b <= BAND:
                band = frame["band"]
                label = plain(obj.extract().rstrip(" \r\n"), "running text", 160)
                require(not frame["fills"] and not seen and len(band) < 2
                        and (not band or band[-1]["right"]+1 < x)
                        and 1 < x < r < min(w, 595)-1 and 1 < t < b <= BAND
                        and matrix[:4] == (1, 0, 0, 1)
                        and obj.get_font().get_base_name() == faces["normal"]
                        and 7 <= obj.get_font_size() <= 16 and label.isprintable(),
                        "unsafe running text, font, order or space")
                band.append(dict(text=label, x=matrix[4], baseline=h-matrix[5], right=r,
                                 rgb=_rgb(obj), pt=obj.get_font_size(), face=faces["normal"],
                                 role="folio" if label == str(folio) else "header"))
                continue
            matches = [item for item in rows if not item.get("blank")
                       and item["bbox"][0] < x < r < item["bbox"][2]
                       and item["bbox"][1] < t < b < item["bbox"][3]]
            require(not cells and not edges and len(matches) == 1, "unaccounted text or missing shared rule")
            row = matches[0]
            require(matrix[:4] == table_proofs._matrix(row["bbox"], row["rotated"], h)[:4],
                    "unexpected direction")
            if not seen or seen[-1] != row["id"]:
                seen.append(row["id"])
            face = obj.get_font().get_base_name()
            label = plain(obj.extract().rstrip(" \r\n"), "visible table run", 4096)
            require(face in faces.values() and label.isprintable(), "unsupported exact source run")
            characters.extend((row["id"], c, face) for c in label if not c.isspace())
            occupied = per_slot.setdefault(row["id"], [])
            require(all(r <= l or x >= u or b <= y or t >= d for l, y, u, d in occupied),
                    "overlapping source or proof runs")
            box = [x, t, r, b]
            occupied.append(box)
            ink.append(box)
            replay.append((matrix, face, obj.get_font_size(), _rgb(obj), label))
    require(sorted(item["role"] for item in frame["band"]) == ["folio", "header"]
            and abs(frame["band"][0]["baseline"] - frame["band"][1]["baseline"]) < .1
            and not edges and not cells and seen == [r["id"] for r in rows if not r.get("blank")],
            "incomplete sheet, folio, or reading order")
    require(characters == expected, "missing, repeated, reordered or substituted glyph or font")
    return frame, ink, replay


def _page_rgb(raw, index, scale):
    import pypdfium2 as engine

    with ExitStack() as stack:
        doc = engine.PdfDocument(raw)
        stack.callback(doc.close)
        p = doc[index]
        stack.callback(p.close)
        bitmap = p.render(scale=scale, draw_annots=True, may_draw_forms=False)
        stack.callback(bitmap.close)
        return bitmap.to_pil().convert("RGB")


def _pixel(box, s):
    return (floor(box[0]*s)-1, floor(box[1]*s)-1, ceil(box[2]*s)+1, ceil(box[3]*s)+1)


def _pixels(source, page, data, control, ink, original):
    """One raster pixel for antialiasing; never erase anything in either PDF."""
    receipts = {}
    for scale in (2, 4):
        with _page_rgb(source, page-1, scale) as before, _page_rgb(data, 0, scale) as after:
            width = min(before.width, after.width)
            band = (0, 0, width, (BAND+1)*scale)
            top = before.crop(band).tobytes()
            require(top == after.crop(band).tobytes(), "running band pixels changed")
            receipt = dict(band_sha256=digest(top))
            if original:
                require(before.size == after.size, "changed source page dimensions")
                with before.copy() as old, after.copy() as new:
                    for box in ink:
                        old.paste("white", _pixel(box, scale))
                        new.paste("white", _pixel(box, scale))
                    require(old.tobytes() == new.tobytes(), "changed non-text frame")
                    receipt["static_sha256"] = digest(old.tobytes())
            after.paste("white", _pixel(control, scale))
            if original:
                before.paste("white", _pixel(control, scale))
                require(before.tobytes() == after.tobytes(), "changed exterior")
            receipt["exterior_sha256"] = digest(after.tobytes())
            after.paste("white", band)
            require(all(v == (255, 255) for v in after.getextrema()), "unreviewed exterior ink")
            receipts[str(scale*72)] = receipt
    return receipts


def _paint_frame(canvas, frame, rows, size, names):
    expected = []
    h = size[1]
    for item in frame["band"]:
        canvas.setFont(names["normal"], item["pt"])
        canvas.setFillColorRGB(*(c/255 for c in item["rgb"]))
        x, y = item["x"], h-item["baseline"]
        canvas.drawString(x, y, item["text"])
        expected.append((item["text"], item["face"], item["pt"], [1, 0, 0, 1, x, y], [0, 0, size[0], BAND+1]))
    vertices, _, cells = _grid(rows)
    for fill in frame["fills"]:
        x, y, r, b = cells[fill["id"]]
        canvas.setFillColorRGB(*(c/255 for c in fill["rgb"]))
        canvas.rect(x, h-b, r-x, b-y, fill=1, stroke=0)
    for rule in frame["rules"]:
        x, y = vertices[rule["start"]]
        r, b = vertices[rule["end"]]
        canvas.setLineWidth(rule["pt"])
        canvas.setStrokeColorRGB(*(c/255 for c in rule["rgb"]))
        canvas.line(x, h-y, r, h-b)
    return expected


def _source_replay(raw, table, rows, frame, replay, names):
    """Check all actual source glyphs with pinned fonts, before any masked comparison."""
    from reportlab.pdfbase.pdfmetrics import getFont
    from reportlab.pdfgen.canvas import Canvas

    faces = {getFont(name).face.name.decode("ascii"): name for name in names.values()}
    buffer = BytesIO()
    canvas = Canvas(buffer, pagesize=table["size"], invariant=1, pageCompression=1)
    _paint_frame(canvas, frame, rows, table["size"], names)
    for matrix, face, points, rgb, text in replay:
        canvas.saveState()
        canvas.transform(*matrix)
        canvas.setFont(faces[face], points)
        canvas.setFillColorRGB(*(v/255 for v in rgb))
        canvas.drawString(0, 0, text)
        canvas.restoreState()
    canvas.save()
    canonical = buffer.getvalue()
    receipts = {}
    for scale in (2, 4):
        with _page_rgb(raw, table["page"]-1, scale) as source, _page_rgb(canonical, 0, scale) as check:
            visible = source.tobytes()
            require(source.size == check.size and visible == check.tobytes(),
                    "source visible glyphs or paint differ from pinned font replay")
            receipts[str(scale*72)] = digest(visible)
    return receipts


def _draw(frame, size, rows, names, title, pin, links):
    from reportlab.pdfgen.canvas import Canvas

    buf = BytesIO()
    canvas = Canvas(buf, pagesize=size, invariant=1, pageCompression=1)
    canvas.setTitle(title)
    canvas.setSubject(pin)
    canvas.setViewerPreference("DisplayDocTitle", "true")
    h = size[1]
    expected = _paint_frame(canvas, frame, rows, size, names)
    positions = {}
    canvas.setFillColorRGB(0, 0, 0)
    for item in rows:
        box, angle = item["bbox"], item["rotated"]
        w, d = box[2]-box[0], box[3]-box[1]
        if angle:
            w, d = d, w
        pt, lines = (None, []) if item.get("blank") else table_inline.layout(item, names, w, d)
        matrix = table_proofs._matrix(box, angle, h)
        canvas.saveState()
        canvas.transform(*matrix)
        for i, line in enumerate(lines):
            table_inline.draw(canvas, names, matrix, box, line, d-2-pt*(1.2+i*1.6), expected)
        canvas.restoreState()
        positions[item["id"]] = dict(bbox=box, rotated=angle, font_pt=pt, lines=len(lines))
    if links is not None:
        table_links.draw(canvas, links)
    canvas.save()
    out = buf.getvalue()
    table_inline.verify(out, size, expected)
    return out, positions


def _pair(table, rows, source, names, frame, ink, form, pin, approved=None):
    from pypdf import PdfReader
    from reportlab.pdfbase.pdfmetrics import getFont

    faces = {role: getFont(name).face.name.decode("ascii") for role, name in names.items()}
    pair, records = {}, {}
    for mode in MODES:
        size, plan = table_proofs._plan(table, rows, mode)
        target = [dict(r, bbox=box, rotated=angle) for r, (box, angle) in zip(rows, plan, strict=True)]
        original = mode == "original"
        # Reserve the measured half-stroke of the outer reflow grid, not an arbitrary bleed.
        pad = max(rule["pt"] for rule in frame["rules"]) / 2
        control = table["bbox"] if original else [44-pad, 44, 551+pad, 792]
        for item in target:
            x, y, r, b = item["bbox"]
            inset = pad if item["role"] == "cell" else 0
            require(control[0] <= x-inset < r+inset <= control[2]
                    and control[1] <= y-inset < b+inset <= control[3],
                    "vector placement exceeds the reviewed sheet")
        title = "MedLoom | " + mode + " | RUNNING MATTER PRESERVED | UNREVIEWED SHEET"
        data, positions = _draw(frame, size, target, names, title, pin,
                                approved[mode]["footnotes"] if approved else None)
        pdf = PdfReader(BytesIO(data), strict=True)
        require(len(pdf.pages) == 1 and pdf.metadata.title == title and pdf.metadata.subject == pin
                and not pdf.pages[0].rotation and pdf.pages[0].user_unit == 1
                and list(pdf.pages[0].mediabox) == [0, 0, *size]
                and pdf.pages[0].cropbox == pdf.pages[0].mediabox, "incorrect sheet metadata")
        actual, changed, _ = _measure(data, 0, size, target, table["book_page"], faces,
                                   text_key="translation")
        require(encode(actual) == encode(frame), "changed running matter, cell fills, or rules")
        checked = table_links.inspect(data, 1, size, rows, positions=positions,
                            pins=None if approved else form["source_links"]["links"])
        pixels = _pixels(source, table["page"], data, control, ink+changed, original)
        records[mode] = dict(size=size, control=control, positions=positions,
                             footnotes=checked, checks=pixels, title=title)
        if approved:
            require(encode(records[mode]) == encode(approved[mode]), "changed page, link or raster")
            pair[f"sheet-{mode}.pdf"] = data
    return pair, records


def prove(args):
    from reportlab.pdfbase.pdfmetrics import getFont

    base = table_proofs.prepare(args.batch, args.layout, args.grid, args.rules, args.glossary,
                               args.geometry, args.parts, args.font)
    options = {}
    if args.shared_note_map:
        options["remap_file"] = args.shared_note_map
    table, rows, fonts, form = table_inline.bind(base, args.source_pdf, args.source_sha256,
                            args.italic, linked=True, **options)
    batch_bytes, layout_bytes = read(args.batch), read(args.layout)
    batch, layout = decode(batch_bytes), decode(layout_bytes)
    require(digest(batch_bytes) == table["batch_sha256"] and digest(layout_bytes) == table["layout_sha256"]
            and batch["pages_1based"] == [table["page"]] and len(layout["pages"]) == 1
            and len(layout["pages"][0]["regions"]) == 1 and table["parts"].keys() == {"title", "foot"}
            and [unit["uid"] for unit in batch["units"]] == [table["parts"]["title"]["id"],
                     table["table"]+"_rows", table["parts"]["foot"]["id"]]
            and 45 <= table["bbox"][1] and max(table["size"]) <= 900,
            "need isolated canonical table page with no other units")
    source = read(args.source_pdf, 256*1024*1024)
    require(digest(source) == args.source_sha256, "source changed")
    names = _font_names(fonts)
    faces = {role: getFont(name).face.name.decode("ascii") for role, name in names.items()}
    frame, ink, replay = _measure(source, table["page"]-1, table["size"], rows, table["book_page"], faces)
    visible = _source_replay(source, table, rows, frame, replay, names)
    _, plan = _pair(table, rows, source, names, frame, ink, form, "0"*64)
    checks = ["running-header", "folio", "full-source", "fills-and-rules", "reading-order",
              "original-placement", "reflow-placement", "measured-link-targets", "visible-source-fonts"]
    checks.extend(f"link:{item['ordinal']}" for item in form["source_links"]["links"])
    if "source_remap" in form:
        checks.append("shared-link-remap")
    form.update(purpose="measured_running_sheet", frame=frame, plan=plan,
                visible_source_rgb_sha256=visible)
    form["checked"].update(dict.fromkeys(checks, False))
    if args.review is None and args.expected is None:
        return {"sheet-review.json": encode(form)}
    require(args.review and args.expected, "need independent review and pin")
    raw = read(args.review)
    require(digest(raw) == args.expected, "incorrect review pin")
    signed = decode(raw)
    fields(signed, " ".join(form))
    require(_identity(signed["prepared_by"]) != _identity(signed["reviewer"]), "independent review required")
    form.update(prepared_by=signed["prepared_by"], reviewer=signed["reviewer"],
                checked_source_and_glossary=True, checked=dict.fromkeys(form["checked"], True))
    require(encode(form) == encode(signed), "stale or incomplete running sheet review")
    files, verified = _pair(table, rows, source, names, frame, ink, form, args.expected, plan)
    audit = dict(schema=1, status="needs_visual_review", purpose=form["purpose"], review_sha256=args.expected,
                 source_pdf_sha256=args.source_sha256, page=table["page"], book_page=table["book_page"],
                 fills=len(frame["fills"]), rules=len(frame["rules"]), renders=verified,
                 visible_source_rgb_sha256=visible,
                 pdf_sha256={name: digest(value) for name, value in files.items()})
    files["sheet-audit.json"] = encode(audit)
    return files


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("batch", "layout", "grid", "rules", "glossary", "geometry", "parts", "font", "italic",
                 "source-pdf", "out"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--source-sha256", required=True)
    cli.add_argument("--review", type=Path)
    cli.add_argument("--expected")
    cli.add_argument("--shared-note-map", type=Path)
    args = cli.parse_args(argv)
    try:
        from pypdf.errors import PyPdfError
        from pypdfium2 import PdfiumError

        try:
            files = prove(args)
        except (PyPdfError, PdfiumError) as exc:
            raise ValueError("unreadable page proof") from exc
        with publish(args.out) as folder:
            write_files(folder, files)
    except (ValueError, OSError, ImportError, TypeError, KeyError, IndexError,
            OverflowError, RecursionError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print("table_furniture: held:", message, file=sys.stderr)
        return 2
    print("Needs visual review" if args.review else "Unsigned review; no files for release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
