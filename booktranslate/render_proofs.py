"""Produce an offline pair of *unreviewed* proofs. Never export or approve a book."""
from __future__ import annotations

import argparse
from io import BytesIO
from itertools import groupby
from math import ceil, floor
from pathlib import Path
import re
import unicodedata
from xml.sax.saxutils import escape

from .guardrails import INLINE
from .pipeline import SPLIT, assess
from .proof_layout import pinned_geometry, validate
from .storage import decode, digest, encode, publish, read, require, write_files


def _dependencies():
    try:
        import PIL.Image
        import reportlab.pdfgen.canvas
    except ImportError as exc:
        raise ValueError("install optional ReportLab and Pillow for PDF proofs") from exc


def _font_names(fonts):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, TTFError

    family = "MedLoom" + digest(encode({k: digest(v) for k, v in fonts.items()}))[:16]
    names = {}
    for role, data in fonts.items():
        name = family if role == "normal" else family + role
        try:
            face = TTFont(name, BytesIO(data))
        except TTFError as exc:
            raise ValueError(f"invalid {role} TTF") from exc
        pdfmetrics.registerFont(face)
        # ReportLab aliases by internal face name. Do not silently use another file.
        require(pdfmetrics.getFont(name).face._ttf_data == data, "ambiguous font family")
        names[role] = name
    pdfmetrics.registerFontFamily(family, **{
        key: names.get(key, family + "missing" + key)
        for key in ("normal", "italic", "bold", "boldItalic")})
    return names


def _markup(value, names, uid):
    from reportlab.pdfbase import pdfmetrics

    # Only allow the existing attribute-free inline vocabulary, never arbitrary
    # Paragraph markup (in particular image, callback, file or hyperlink tags).
    value = unicodedata.normalize("NFC", value)
    tags = INLINE.findall(value)
    bold = any(x in tags for x in ("<b>", "<strong>"))
    italic = any(x in tags for x in ("<i>", "<em>"))
    roles = ["normal"] + (["bold"] if bold else []) + (["italic"] if italic else [])
    if bold and italic:
        roles.append("boldItalic")
    chars = {ord(c) for c in INLINE.sub("", value) if c not in "\r\n\t"}
    for role in roles:
        require(role in names, f"{uid}: missing {role} font")
        cmap = pdfmetrics.getFont(names[role]).face.charToGlyph
        require(all(c <= 65535 and cmap.get(c) for c in chars), f"{uid}: missing glyph")
    return "".join(x if INLINE.fullmatch(x) else escape(x).replace("\n", "<br/>")
                   for x in re.split(f"({INLINE.pattern})", value))


def _text(row, original, names, width, height=1e6):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    uid, kind = row["id"], row["kind"]
    markup = _markup(original, names, uid)
    base = {"heading": 15, "label": 9, "reference": 9,
            "caption": 10, "table_cell": 10}.get(kind, 11)
    require(width > 4 and height > 4, f"{uid}: no printable area")
    for size in range(base, max(7, ceil(base * .7)) - 1, -1):
        para = Paragraph(markup, ParagraphStyle(
            "proof", fontName=names["normal"], fontSize=size, leading=size * 1.55,
            splitLongWords=False, textColor="#126255" if kind == "heading" else "#14262A"))
        if para.minWidth() > width - 4:
            continue
        _, used = para.wrap(width - 4, height - 4)
        if used <= height - 4 and all(
                (line[0] if isinstance(line, tuple) else line.extraSpace) >= -.001
                for line in para.blPara.lines):
            return para, used + 4, size / base
    raise ValueError(f"{uid}: text overflow; adjust the plan and review again")


def _clean_art(data, spec, labels):
    """Accept only simple, flat, measured masks. No script runs on the source."""
    from PIL import Image

    x, y, right, bottom = spec["bbox"]
    w, h = right - x, bottom - y
    require(min(w, h) >= 1, "image bounds too small")
    with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as src:
        require(src.width * src.height <= 32_000_000 and src.n_frames == 1 and
                src.mode in ("RGB", "L") and src.getexif().get(274, 1) == 1 and
                "transparency" not in src.info, "unsupported image; normalize first")
        sx, sy = src.width / w, src.height / h
        require(min(src.width - w * 300 / 72, src.height - h * 300 / 72) >= -1 and
                abs(src.width - sy * w) <= max(1, w / h), "wrong aspect or below 300 dpi")
        image = src.convert("RGB")
    if spec["policy"] != "tier1":
        return image

    def pixels(rect):
        l, t, r, b = rect
        return (floor((l-x)*sx), floor((t-y)*sy),
                min(image.width, ceil((r-x)*sx)), min(image.height, ceil((b-y)*sy)))

    for row in labels:
        uid, target = row["id"], pixels(row["bbox"])
        for strip in spec.get("redactions", {}).get(uid, [row["bbox"]]):
            l, t, r, b = pixels(strip)
            require(target[0] <= l < r <= target[2] and target[1] <= t < b <= target[3],
                    f"{uid}: mask outside label")
            patch = image.crop((l, t, r, b))
            a, z = patch.size
            color = patch.getpixel((0, 0))
            require(min(color) >= 180 and patch.getcolors(1) is None and all(
                patch.crop(side).getcolors(1) for side in (
                    (0, 0, a, 1), (0, z-1, a, z), (0, 0, 1, z), (a-1, 0, a, z))),
                f"{uid}: unsafe redaction, inspect boundary and background")
            image.paste(color, (l, t, r, b))
        require(image.crop(target).getcolors(1), f"{uid}: label touches artwork")
    return image


class _Proof:
    def __init__(self, mode, names, audit):
        from reportlab.pdfgen.canvas import Canvas

        self.mode, self.names, self.audit = mode, names, audit
        self.buf = BytesIO()
        self.canvas = Canvas(self.buf, invariant=1, pageCompression=1)
        self.canvas.setTitle("MedLoom | " + mode + " | UNREVIEWED")
        self.canvas.setSubject(audit["fingerprint"])
        self.height = self.y = 0

    def page(self, size, source_no):
        c = self.canvas
        if self.height:
            c.showPage()
        c.setPageSize(size)
        self.height, self.y = size[1], 50
        if self.mode == "reflow":
            c.setFont(self.names["normal"], 9)
            c.setFillColorRGB(.1, .3, .3)
            c.drawString(44, self.height - 30, f"MEDLOOM   /   PROOF     {source_no}")
            c.drawRightString(size[0] - 44, 25, str(c.getPageNumber()))

    def record(self, uid):
        pages = self.audit["segments"][uid][self.mode]
        page = self.canvas.getPageNumber()
        if not pages or pages[-1] != page:
            pages.append(page)

    def draw(self, row, block, rect):
        x, y, right, bottom = rect
        para, height, scale = block
        if scale < .78:
            self.audit["flagged"].add(row["id"])
        if row["kind"] == "table_cell":
            self.canvas.setStrokeColorRGB(.4, .55, .55)
            self.canvas.setLineWidth(.5)
            self.canvas.rect(x, self.height - bottom, right - x, bottom - y)
        para.drawOn(self.canvas, x + 2, self.height - y - height + 2)
        self.record(row["id"])

    def image(self, image, spec, labels, x, y, scale):
        from reportlab.lib.utils import ImageReader

        left, top, right, bottom = spec["bbox"]
        width, height = (right-left)*scale, (bottom-top)*scale
        self.canvas.drawImage(ImageReader(image), x, self.height-y-height, width, height)
        if spec["policy"] == "tier1":
            for label in labels:
                l, t, r, b = label["bbox"]
                block = _text(label, label["translation"], self.names,
                              (r-l)*scale, (b-t)*scale)
                self.draw(label, block, (x+(l-left)*scale, y+(t-top)*scale,
                                         x+(r-left)*scale, y+(b-top)*scale))

    def reserve(self, height, source_no):
        require(height <= 742, "block too tall for reflow; split into smaller units")
        if self.y + height > 792:
            self.page((595, 842), source_no)
        start = self.y
        self.y += height
        return start

    def finish(self):
        self.canvas.save()
        return self.buf.getvalue()


def _key(row):
    return row["text"] + " : " + row["translation"]


def _both(run, layout, plates, names, audit):
    fixed, flow = (_Proof(mode, names, audit) for mode in ("original", "reflow"))
    width, margin = 507, 44
    groups = groupby(run.segments, key=lambda s: (s["chapter"], s["page"]))
    for page, ((chapter, number), units) in zip(layout["pages"], groups, strict=True):
        rows = list(units)
        fixed.page(page["size"], number)
        flow.page((595, 842), number)
        audit["source_pages"].append({"chapter": chapter, "page": number})
        for row in rows:
            if row["id"] not in page["boxes"]:  # printed directly on the plate below
                continue
            value = _key(row) if row["kind"] == "label" else row["vi"]
            for part, box in zip(value.split(SPLIT), page["boxes"][row["id"]], strict=True):
                fixed.draw(row, _text(row, part, names, box[2]-box[0], box[3]-box[1]), box)

        for table, group in groupby(rows, key=lambda s: s.get("table")):
            if table:
                for _, cells in groupby(group, key=lambda r: r["row"]):
                    cells = list(cells)
                    step = width / len(cells)
                    blocks = [_text(cell, cell["translation"], names, step) for cell in cells]
                    h = max(block[1] for block in blocks)
                    y = flow.reserve(h, number)
                    for i, (cell, block) in enumerate(zip(cells, blocks, strict=True)):
                        x = margin + step * i
                        flow.draw(cell, block, (x, y, x + step, y + h))
                flow.y += 10
                continue
            for row in group:
                if row["kind"] == "label":
                    continue
                content = [(row, _text(row, row["translation"], names, width))]
                art_height = 0
                if row["id"] in plates:
                    spec, labels = plates[row["id"]]
                    if spec["policy"] != "tier1":
                        content.extend((s, _text(s, _key(s), names, width)) for s in labels)
                    x, y, r, b = spec["bbox"]
                    image = _clean_art(run.source.assets[row["asset"]], spec, labels)
                    fixed.image(image, spec, labels, x, y, 1)
                    scale = min(1, width / (r - x))
                    art_height = (b-y)*scale + 6
                top = flow.reserve(art_height + sum(block[1] for _, block in content), number)
                if art_height:
                    flow.image(image, spec, labels, (595 - (r-x)*scale)/2, top, scale)
                    image.close()
                    top += art_height
                for item, block in content:
                    flow.draw(item, block, (margin, top, margin + width, top + block[1]))
                    top += block[1]
                flow.y += 9
    return {"reflow.pdf": flow.finish(), "original.pdf": fixed.finish()}


def render(project: Path, layout: Path, fonts: dict[str, Path], out: Path) -> dict:
    run = assess(project)
    raw = read(layout)
    plan = decode(raw)
    figures, plates = validate(run, plan)
    origin = run.source.project.get("origin", {})
    if origin.get("format") == "gmhs-visual":
        side = read(project.parent / "gmhs-visual.json")
        require(digest(side) == origin["input_sha256"], "stale visual metadata")
        pinned_geometry(decode(side), plan)
    _dependencies()
    buffers = {key: read(path, 16 * 1024 * 1024) for key, path in fonts.items()}
    audit = {"schema": 1, "fingerprint": run.report["fingerprint"], "layout_sha256": digest(raw),
             "fonts": {k: digest(data) for k, data in buffers.items()}, "review_required": True,
             "source_pages": [], "flagged": set(), "figures": figures,
             "segments": {s["id"]: {"original": [], "reflow": []} for s in run.segments}}
    files = _both(run, plan, plates, _font_names(buffers), audit)
    require(all(pages for ref in audit["segments"].values() for pages in ref.values()),
            "missing placement")
    audit["flagged"] = sorted(audit["flagged"])
    for mode in ("original", "reflow"):
        audit[mode + "_sha256"] = digest(files[mode + ".pdf"])
    files["layout-audit.json"] = encode(audit)
    with publish(out) as staged:
        write_files(staged, files)
    return audit


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--layout", type=Path, required=True)
    cli.add_argument("--font", type=Path, required=True)
    cli.add_argument("--bold", type=Path)
    cli.add_argument("--italic", type=Path)
    cli.add_argument("--bold-italic", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args(argv)
    fonts = {"normal": args.font, "bold": args.bold, "italic": args.italic,
             "boldItalic": args.bold_italic}
    try:
        result = render(args.project, args.layout, {k: v for k, v in fonts.items() if v}, args.out)
    except (ValueError, OSError, OverflowError, RecursionError) as exc:
        cli.error(str(exc))
    print("PROOFS ONLY: independent review required.", result["fingerprint"])


if __name__ == "__main__":
    main()
