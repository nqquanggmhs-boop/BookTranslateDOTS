"""Offline paired proofs of ONE measured table region, never a page or book approval."""
from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
import sys
import unicodedata

from . import table_inline, table_links
from .guardrails import INLINE
from .pipeline import SPLIT
from .proof_layout import _reserve
from .render_proofs import _font_names, _identity, _markup
from .storage import decode, digest, encode, fields, publish, read, require, write_files
from .table_geometry import inspect_table

_MODES = ("original", "reflow")
_OUTLINE_WIDTH = .5
_OUTLINE_INSET = .4  # points; .15 pt between the stroked edge and the cell boundary


def _matrix(box, angle, height):
    # PDF drawing space is bottom-left; measurements are top-left. Each cell
    # has its own local, upright coordinates, including for 90/270 degree grids.
    x, y, r, b = box
    return {0: (1, 0, 0, 1, x, height-b),
            90: (0, 1, -1, 0, r, height-b),
            270: (0, -1, 1, 0, x, height-y)}[angle]


def _items(table, parts):
    """Original part boxes must be measured, never guessed from whitespace."""
    require(isinstance(parts, dict) and parts.keys() == table["parts"].keys(),
            "measure every title/footnote and no other parts")
    taken = [table["body_bbox"]]
    rows = []
    for key in ("title", "body", "foot"):
        if key == "body":
            rows.extend(dict(item, role="cell", rotated=table["rotated"])
                        for item in table["cells"])
        elif key in parts:
            spec = parts[key]
            fields(spec, "bbox rotated")
            require(type(spec["rotated"]) is int and spec["rotated"] in (0, table["rotated"]),
                    "unmeasured direction")
            _reserve(spec["bbox"], table["bbox"], taken, key)
            rows.append(dict(table["parts"][key], role=key, **spec))
    require(len(rows) == len({r["id"] for r in rows}), "ambiguous item")
    return rows


def _plan(table, rows, mode):
    if mode == "original":
        return table["size"], [(r["bbox"], r["rotated"]) for r in rows]
    # Upright, preserving relative widths/heights of all *measured* edges.
    w, h = table["x_edges"][-1], table["y_edges"][-1]
    top = 94 if "title" in table["parts"] else 50
    limit = 724 if "foot" in table["parts"] else 792
    scale = min(507 / w, (limit - top) / h)
    left = (595 - scale*w) / 2
    bottom = top + scale*h
    targets = []
    for r in rows:
        if r["role"] == "title":
            box = [44, 44, 551, top-6]
        elif r["role"] == "foot":
            box = [44, bottom+8, 551, bottom+68]
        else:
            box = [v*scale + (left, top)[i % 2] for i, v in enumerate(r["upright_bbox"])]
        targets.append((box, 0))
    return [595, 842], targets


def _lines(row, font, w, h):
    """Fit plain, left-to-right text. Never truncate, stretch or split a token."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    uid = row["id"]
    text = unicodedata.normalize("NFC", row["translation"])
    require(len(text) <= 4096 and not INLINE.search(text) and SPLIT not in text and
            not any(c in text for c in ("\t", "\r", "  ")) and
            all(x and x.strip() == x for x in text.split("\n")) and
            all(unicodedata.bidirectional(c) not in ("R", "AL", "AN") for c in text),
            f"{uid}: unsupported text, review separately")
    _markup(text, font, uid)  # checks real glyph availability; no markup is executed
    face = font["normal"]
    for size in range({"title": 14, "cell": 11, "foot": 10}[row["role"]], 6, -1):
        lines = []
        for part in text.split("\n"):
            line = ""
            for word in part.split(" "):
                candidate = line + " " + word if line else word
                if line and stringWidth(candidate, face, size) > w - 6:
                    lines.append(line)
                    line = word
                else:
                    line = candidate
            lines.append(line)
        if (len(lines)*size*1.6 <= h-4 and
                all(line.strip() and stringWidth(line, face, size) <= w-6 for line in lines)):
            return size, lines
    raise ValueError(f"{uid}: overflow; review measured layout")


def _near(values, expected):
    return len(values) == len(expected) and all(
        abs(float(a)-b) < .01 for a, b in zip(values, expected))


def _readback(data, size, pin, strokes, lines, *, inline=False):
    """Parse our own buffers only. Compare actual drawn cell outlines and text matrices."""
    from pypdf import PdfReader

    doc = PdfReader(BytesIO(data), strict=True)
    require(len(doc.pages) == 1 and doc.metadata.subject == pin, "wrong proof scope")
    page = doc.pages[0]
    require(not page.rotation and _near(page.mediabox, [0, 0, *size]), "wrong proof size")
    expected = iter(lines)

    def check(text, cm, tm, _font, points):
        if text.strip():
            item = next(expected, None)
            require(item is not None and text.rstrip("\n") == item[0] and
                    _near(cm, item[1]) and _near(tm, [1, 0, 0, 1, 3, item[2]]) and
                    points == item[3], "wrong text or placement in PDF")

    if inline:
        table_inline.verify(data, size, lines)
    else:
        page.extract_text(visitor_text=check)
        require(next(expected, None) is None, "missing table content")
    # Just one local model matrix per q/Q pair. Each centered PDF
    # stroke must sit inside its clip with the prescribed physical clearance.
    observed = []
    current = None
    clip = None
    width = []
    ops = page.get_contents().operations
    for i, (args, op) in enumerate(ops):
        require(op not in {b"f", b"F", b"f*", b"B", b"B*", b"b", b"b*"},
                "unexpected cell fill")
        require(op not in {b"m", b"l", b"c", b"v", b"y", b"h"},
                "unexpected table clip or path")
        if op in {b"W", b"W*"}:
            require(op == b"W*" and clip is not None and i > 0 and
                    ops[i-1][1] == b"re" and i+1 < len(ops) and ops[i+1][1] == b"n",
                    "unexpected table clip")
        if op == b"q":
            require(current is None, "unexpected nesting")
            current = []
            width = []
        elif op == b"Q":
            require(current and clip is None, "invalid clipped placement")
            current = None
        elif op == b"cm" and current is not None:
            require(not current, "unexpected transform")
            current = args
        elif op == b"w" and current is not None:
            require(not width, "unexpected line width change")
            width = args
        elif op == b"re":
            require(current, "missing cell matrix")
            tail = [next_op for _, next_op in ops[i+1:i+3]]
            if tail == [b"W*", b"n"]:
                require(clip is None, "overlapping clip operators")
                clip = args
            else:
                require(tail[:1] == [b"S"], "unstroked cell")
                require(clip is not None and _near(args, _outline(clip[2], clip[3])),
                        "unclipped cell or incorrect inset")
                require(_near(width, [_OUTLINE_WIDTH]), "wrong outline width")
                observed.append([*current, *clip])
                clip = None
    require(current is None and len(strokes) == len(observed) and
            all(_near(a, b) for a, b in zip(observed, strokes)), "wrong merged cell outlines")


def _outline(w, h):
    d = _OUTLINE_INSET
    return [d, d, w-2*d, h-2*d]


def _render(table, rows, mode, names, pin, links=None):
    from reportlab.pdfgen.canvas import Canvas

    size, placement = _plan(table, rows, mode)
    buf = BytesIO()
    canvas = Canvas(buf, pagesize=size, invariant=1, pageCompression=1)
    canvas.setTitle("MedLoom | TABLE REGION ONLY | " + mode + " | UNREVIEWED")
    canvas.setSubject(pin)
    positions, strokes, text = {}, [], []
    inline = "italic" in names
    fit = table_inline.layout if inline else _lines
    for row, (box, angle) in zip(rows, placement, strict=True):
        x, y, right, bottom = box
        w, h = right - x, bottom - y
        if angle:
            w, h = h, w
        matrix = _matrix(box, angle, size[1])
        # Declared blanks keep the identical measured outline but emit no text.
        points, lines = (None, []) if row.get("blank") else fit(row, names, w, h)
        canvas.saveState()
        canvas.transform(*matrix)
        if row["role"] == "cell":
            interior = canvas.beginPath()
            interior.rect(0, 0, w, h)
            canvas.clipPath(interior, stroke=0, fill=0)
            canvas.setLineWidth(_OUTLINE_WIDTH)
            canvas.setStrokeColorRGB(.35, .48, .50)
            canvas.rect(*_outline(w, h))
            strokes.append([*matrix, 0, 0, w, h])
        if lines:
            canvas.setFillColorRGB(*((.05, .32, .32) if row["role"] == "title" else (.08, .13, .17)))
            canvas.setFont(names["normal"], points)
            y0 = h - 2 - 1.2*points
            for i, line in enumerate(lines):
                baseline = y0 - i*points*1.6
                if inline:
                    table_inline.draw(canvas, names, matrix, box, line, baseline, text)
                else:
                    canvas.drawString(3, baseline, line)
                    text.append((line, matrix, baseline, points))
        canvas.restoreState()
        positions[row["id"]] = dict(bbox=box, rotated=angle, font_pt=points, lines=len(lines))
    if links is not None:
        table_links.draw(canvas, links)
    canvas.save()
    data = buf.getvalue()
    _readback(data, size, pin, strokes, text, inline=inline)
    record = dict(page=1, size=size, positions=positions, pdf_sha256=digest(data))
    if links is not None:
        actual = table_links.inspect(data, 1, size, rows, positions=positions)
        require(encode(actual) == encode(links), "stale link plan or altered raster")
        record["footnotes"] = actual
    return data, record


def prepare(batch, layout, grid, rules, glossary, geometry, parts, font):
    source = read(layout)
    table = inspect_table(read(batch), source, read(grid), read(rules))
    for page in decode(source)["pages"]:
        if page["page_num_1based"] == table["page"]:
            for reg in page["regions"]:
                if reg["id"] == table["table"]:
                    # The legacy text-table exporter always writes this exact
                    # default. Treat it as inert metadata, never as paint.
                    require(reg.get("fill", "#ffffff") == "#ffffff",
                            "review colored tables separately")
    raw = read(geometry)
    require(raw == encode(table), "geometry differs; rerun table_geometry")
    metadata, terms = read(parts), read(glossary)
    require(terms.decode("utf-8-sig").strip() and b"\0" not in terms, "invalid glossary")
    ttf = read(font, 16 * 1024 * 1024)
    rows = _items(table, decode(metadata))
    form = dict(schema=1, purpose="table_region_only", table=table["table"],
                page=table["page"], book_page=table["book_page"],
                geometry_sha256=digest(raw), font_sha256=digest(ttf),
                parts_sha256=digest(metadata), glossary_sha256=digest(terms),
                prepared_by="", reviewer="", checked_source_and_glossary=False,
                checked={r["id"]: False for r in rows})
    return table, rows, ttf, form


def make_proofs(inputs, review, pin):
    table, rows, ttf, form = inputs
    if "source_links" in form:
        pins = form["source_links"]["links"]
        trial = {}
        for mode in _MODES:
            data, record = _render(table, rows, mode, _font_names(ttf), "0"*64)
            trial[mode] = table_links.inspect(data, 1, record["size"], rows,
                                              positions=record["positions"], pins=pins)
        checks = {f"link:{p['ordinal']}": False for p in pins}
        if "source_remap" in form:
            checks["shared-link-remap"] = False
        form = dict(form, link_plan=trial, checked={**form["checked"], **checks})
    if review is None and pin is None:
        return {"table-review.json": encode(form)}
    require(review and pin, "supply review and independent SHA-256 together")
    raw = read(review)
    require(digest(raw) == pin, "wrong review SHA-256")
    signed = decode(raw)
    fields(signed, " ".join(form))
    require(_identity(signed["prepared_by"]) != _identity(signed["reviewer"]),
            "independent geometry reviewer required")
    form = dict(form, prepared_by=signed["prepared_by"], reviewer=signed["reviewer"],
                checked_source_and_glossary=True, checked=dict.fromkeys(form["checked"], True))
    require(encode(form) == encode(signed), "stale or incomplete geometry review")
    names = _font_names(ttf if isinstance(ttf, dict) else {"normal": ttf})
    files = {}
    audit = dict(schema=1, purpose=form["purpose"], geometry_sha256=form["geometry_sha256"],
                 review_sha256=pin, page=table["page"], book_page=table["book_page"],
                 table=table["table"], slots=table["slots"], status="needs_visual_review")
    if "source_links" in form:
        audit.update(source_links=form["source_links"], source_pdf_sha256=form["source_pdf_sha256"])
    if "source_remap" in form:
        audit.update(source_remap=form["source_remap"], remap_sha256=form["remap_sha256"])
    for mode in _MODES:
        data, audit[mode] = _render(table, rows, mode, names, pin, form.get("link_plan", {}).get(mode))
        files[f"table-{mode}.pdf"] = data
    files["table-audit.json"] = encode(audit)
    return files


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("batch", "layout", "grid", "rules", "glossary", "geometry", "parts", "font", "out"):
        cli.add_argument("--"+key, type=Path, required=True)
    cli.add_argument("--source-pdf", type=Path)
    cli.add_argument("--source-sha256")
    cli.add_argument("--italic", type=Path)
    cli.add_argument("--linked-footnotes", action="store_true",
                     help="strictly measured same-page internal references to table footnotes")
    cli.add_argument("--shared-note-map", type=Path,
                     help="explicit pinned mapping of named GoTo links with a common landing point")
    cli.add_argument("--review", type=Path)
    cli.add_argument("--expected")
    args = cli.parse_args(argv)
    try:
        require(args.shared_note_map is None or args.linked_footnotes,
                "--shared-note-map requires --linked-footnotes")
        inputs = prepare(args.batch, args.layout, args.grid, args.rules, args.glossary,
                         args.geometry, args.parts, args.font)
        rich = (args.source_pdf, args.source_sha256, args.italic)
        if args.linked_footnotes or any(arg is not None for arg in rich):
            require(all(rich), "supply --source-pdf, --source-sha256 and --italic together")
            inputs = table_inline.bind(inputs, *rich, linked=args.linked_footnotes, remap_file=args.shared_note_map)
        files = make_proofs(inputs, args.review, args.expected)
        with publish(args.out) as staging:
            write_files(staging, files)
    except (OSError, ValueError, ImportError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        print("table_proofs: held:", str(exc) if isinstance(exc, ValueError)
              else type(exc).__name__, file=sys.stderr)
        return 2
    print("TABLE REGION ONLY: " + ("independent visual review needed" if args.review
                                   else "unsigned geometry form; no PDF"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
