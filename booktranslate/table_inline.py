"""Measured table-region runs only. Literal tokens, no HTML or style engine."""
from __future__ import annotations

from contextlib import ExitStack
from io import BytesIO
from math import ceil, floor
import re
import unicodedata

from .guardrails import INLINE, _numbers
from .pipeline import SPLIT
from .storage import digest, read, require
from .table_geometry import _marks
from .visual import _visual_units


_NOTE = re.compile(r"[a-zA-Z*†‡]")
_SCRIPT = re.compile(r"[+−±∓-]?[0-9]+|[+−±∓-]")


def runs(value):
    """Flat, attribute-free runs only. Never reinterpret the text as instructions."""
    text = unicodedata.normalize("NFC", value)
    visible = INLINE.sub("", text)
    require(len(text) <= 4096 and SPLIT not in text and
            not re.search(r"<(?! *(?:=?[+−-]?[0-9]|=?$))|[\t\r]|  ", visible) and
            all(s and s.strip() == s for s in visible.split("\n")) and
            all((c in " \n" or not c.isspace()) and
                unicodedata.bidirectional(c) not in ("R", "AL", "AN") for c in visible),
            "unsupported inline text")
    pieces, style, opened = [], "", 0
    for fragment in re.split(f"({INLINE.pattern})", text):
        if not fragment:
            continue
        if not INLINE.fullmatch(fragment):
            pieces.append((style, fragment))
        elif fragment.startswith("</"):
            require(style == fragment[2:-1] and len(pieces) > opened and
                    pieces[-1][1].strip() == pieces[-1][1] and "\n" not in pieces[-1][1],
                    "empty, unbalanced or multiline inline run")
            style = ""
        else:
            require(not style and fragment in ("<i>", "<sup>", "<sub>"),
                    "unsupported inline style")
            style, opened = fragment[1:-1], len(pieces)
    require(not style and 0 < len(pieces) <= 128, "unclosed or excessive inline runs")
    return pieces


def _quantities(parts):
    """Measure the plain runs without swallowing superscript footnote letters.

    Quantities must be retained in order on both sides of each note. In the
    whole view a note is a token boundary, never part of a unit; scanning it
    too keeps a compound measurement like cm<sup>a</sup>/s together.
    """
    groups = [""]
    for style, text in parts:
        if style in ("", "i"):
            groups[-1] += text
        elif style == "sup" and _NOTE.fullmatch(text):
            groups.append("")
        else:
            require(_SCRIPT.fullmatch(text), "unsupported inline script")
            base = groups[-1][-1:]
            require(base and not base.isspace(), "inline scientific script requires a base")
            text = text.replace("−", "-")
            if style == "sup":
                groups[-1] += "^" + text
            else:
                # Keep recognized names spanning subscripts (cm H₂O), but
                # do not fuse a subscript digit to a preceding scalar.
                groups[-1] += (" " if base.isdigit() else "") + text

    def signature(value):
        value = value.strip()
        nums, _ = _numbers(value)
        units, remaining = _visual_units(value)
        return nums, units, _marks(remaining)

    return signature(" ".join(groups)), [signature(group) for group in groups]


def check_pair(source, target):
    a, b = runs(source), runs(target)

    def marks(parts):
        return [(style, word if style != "i" else None) for style, word in parts if style]

    require(marks(a) == marks(b), "changed inline markers")
    require(_quantities(a) == _quantities(b),
            "changed inline quantities, units, signs, or note attachment")
    if "✓" in source or "✓" in target:
        require(source == target == "✓", "expected the same checkmark in this exact cell")


def _source_text(raw, table, rows):
    """Hold scans, unmapped glyphs or shifted cells for human source reconciliation."""
    import pypdfium2 as engine

    def compact(text):
        return "".join(unicodedata.normalize("NFC", text).split())

    try:
        with ExitStack() as stack:
            doc = engine.PdfDocument(raw)
            stack.callback(doc.close)
            require(table["page"] <= len(doc), "source page count disagrees")
            page = doc[table["page"] - 1]
            stack.callback(page.close)
            require(all(abs(a - b) < .01 for a, b in zip(page.get_size(), table["size"], strict=True)),
                    "source engines disagree on page size")
            text = page.get_textpage()
            stack.callback(text.close)
            h = table["size"][1]
            for row in rows:
                x, y, r, b = row["bbox"]
                found = text.get_text_bounded(x, h-b, r, h-y, errors="strict")
                require(compact(found) == compact(INLINE.sub("", row["text"])),
                        f"{row['id']}: source text does not match measured slot")
    except engine.PdfiumError as exc:
        raise ValueError("cannot verify measured source text") from exc


def bind(inputs, source_pdf, expected, italic, *, linked=False, remap_file=None):
    """Review the actual page identity. Do not lose unresolved source links."""
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    table, rows, normal, form = inputs
    raw = read(source_pdf, 256 * 1024 * 1024)
    require(digest(raw) == expected, "wrong source PDF SHA-256")
    try:
        pdf = PdfReader(BytesIO(raw), strict=True)
        require(not pdf.is_encrypted and table["page"] <= len(pdf.pages), "wrong source page")
        page = pdf.pages[table["page"] - 1]
        require(not page.rotation and page.user_unit == 1 and page.cropbox == page.mediabox
                and all(abs(float(a) - b) < .01 for a, b in
                        zip(page.mediabox, [0, 0, *table["size"]], strict=True)),
                "source size, crop or rotation differs")
        if linked:
            from . import table_links

            remap = None
            if remap_file is not None:
                from . import table_link_remap

                mapping = read(remap_file, 32*1024)
                remap = table_link_remap.load(mapping, expected, table["page"], table["size"])
                form = dict(form, source_remap=remap, remap_sha256=digest(mapping))
            info = table_links.inspect(raw, table["page"], table["size"], rows, pdf=pdf, remap=remap)
            info.update(table_bbox=table["bbox"], page_size=table["size"],
                        page_object=[page.indirect_reference.idnum, page.indirect_reference.generation])
            form = dict(form, source_links=info)
        else:
            require("/Annots" not in page, "source annotations: hold for measured link review")
    except PyPdfError as exc:
        raise ValueError("unreadable source PDF") from exc
    for row in rows:
        if not row.get("blank"):
            try:
                check_pair(row["text"], row["translation"])
            except ValueError as exc:
                raise ValueError(f"{row['id']}: {exc}") from exc
    _source_text(raw, table, rows)
    font = read(italic, 16 * 1024 * 1024)
    return (table, rows, dict(normal=normal, italic=font),
            dict(form, purpose=("shared_landing_table_region_only" if remap_file else
                                "linked_table_region_only" if linked else "inline_table_region_only"),
                 source_pdf_sha256=expected,
                 italic_sha256=digest(font)))


def layout(row, names, width, height):
    """Wrap only between words; script and emphasis never split an attached token."""
    from reportlab.pdfbase.pdfmetrics import getFont, stringWidth

    faces = {role: getFont(name).face for role, name in names.items()}
    require(faces["normal"].italicAngle == 0 and faces["italic"].italicAngle != 0,
            "expected regular and italic faces")
    words = [[]]
    for style, fragment in runs(row["translation"]):
        face = faces["italic" if style == "i" else "normal"]
        require(all(ord(c) <= 65535 and face.charToGlyph.get(ord(c))
                    for c in fragment if c != "\n"), "missing inline glyph")
        for piece in re.findall(r"[^ \n]+|[ \n]", fragment):
            if piece in (" ", "\n"):
                if piece == "\n":
                    words.append(None)
                words.append([])
            else:
                words[-1].append((style, piece))
    for pt in range({"title": 14, "cell": 11, "foot": 10}[row["role"]], 6, -1):
        space = stringWidth(" ", names["normal"], pt)
        lines, x = [[]], 3
        for word in words:
            if word is None:
                lines.append([])
                x = 3
                continue
            pieces, advance = [], 0
            for style, value in word:
                role = "italic" if style == "i" else "normal"
                size = max(5, .7 * pt) if style in ("sup", "sub") else pt
                rise = {"sup": .36, "sub": -.21}.get(style, 0) * pt
                if pieces:
                    advance += .8
                pieces.append((value, role, size, advance, rise, style))
                advance += stringWidth(value, names[role], size)
            if lines[-1] and x + space + advance > width - 3:
                lines.append([])
                x = 3
            if x + advance > width - 3:
                break
            if lines[-1]:
                x += space
            for value, role, size, dx, rise, style in pieces:
                line = lines[-1]
                if line and not dx and style == line[-1][-1] and style in ("", "i"):
                    line[-1][0] += " " + value
                else:
                    line.append([value, role, size, x + dx, rise, style])
            x += advance
        else:
            if len(lines) * pt * 1.6 <= height - 4:
                return pt, lines
    raise ValueError(f"{row['id']}: inline overflow; review layout")


def draw(canvas, names, matrix, box, line, baseline, expected):
    from reportlab.pdfbase.pdfmetrics import getFont

    a, b, c, d, e, f = matrix
    for value, role, size, x, rise, _style in line:
        y = baseline + rise
        canvas.setFont(names[role], size)
        canvas.drawString(x, y, value)
        origin = [a, b, c, d, e + a*x + c*y, f + b*x + d*y]
        font = getFont(names[role]).face.name.decode("ascii")
        expected.append((value, font, size, origin, box))


def verify(data, size, expected):
    """Read each actual text object, not just extracted strings or requested positions."""
    import pypdfium2 as engine
    from pypdfium2 import raw as k

    require(max(size) <= 1440, "page exceeds raster-check budget")
    try:
        with ExitStack() as stack:
            def use(resource):
                stack.callback(resource.close)
                return resource

            doc = use(engine.PdfDocument(data))
            page = use(doc[0])
            chars = use(page.get_textpage())
            image = use(use(page.render(scale=2)).to_pil().convert("L"))
            objects = page.get_objects(filter=[k.FPDF_PAGEOBJ_TEXT], max_depth=0, textpage=chars)
            bounds, last = [], None
            for obj, (value, font, pt, matrix, box) in zip(objects, expected, strict=True):
                face = obj.get_font()
                require(obj.extract().rstrip(" \r\n") == value and face.is_embedded and
                        face.get_base_name() == font and abs(obj.get_font_size()-pt) < .01 and
                        k.FPDFTextObj_GetTextRenderMode(obj) == k.FPDF_TEXTRENDERMODE_FILL and
                        all(abs(a-b) < .01 for a, b in zip(obj.get_matrix().get(), matrix, strict=True)),
                        "wrong inline text, face or baseline")
                x, bottom, right, top = obj.get_bounds()
                y, low = size[1] - top, size[1] - bottom
                require(box[0]+.7 < x < right < box[2]-.7 and box[1]+.7 < y < low < box[3]-.7,
                        "inline ink exceeds measured slot")
                if box != last:
                    bounds, last = [], box
                require(all(right <= l or x >= r or low <= t or y >= b for l, t, r, b in bounds),
                        "overlapping inline ink")
                bounds.append((x, y, right, low))
                rect = (floor(x*2), floor(y*2), ceil(right*2), ceil(low*2))
                require(image.crop(rect).getextrema()[0] < 180, "invisible inline run")
    except engine.PdfiumError as exc:
        raise ValueError("cannot measure rendered runs") from exc
