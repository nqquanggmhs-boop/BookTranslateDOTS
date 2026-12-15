"""Validate a local source.json and flatten its chapter/page order, without writing.

A normal figure segment includes {"kind":"caption","page":1,"id":"f1",
"text":"Example","asset":"assets/fig.png"}. For Luka-Loop's full, on-disk
manifest, add "luka_manifest":"assets/manifest.json" at the document root
and use {"kind":"caption","page":1,"id":"f1","figure":"fig_p1_1.png"}.
A missing/truncated caption needs explicit reviewed "text", never "context".
Only referenced figures are staged; adjacent PNGs stay byte-for-byte intact.
Input directories must be private, stable and local. No EXE or scripts run.
"""

from __future__ import annotations

import io
from pathlib import Path
import re

from .storage import decode, digest, fields, filename, identifier, plain, read, require


_MIB = 1 << 20
_KINDS = {"heading", "paragraph", "caption", "label", "table_cell", "reference"}
_LUKA = "assets/manifest.json"


def _read(path: Path, limit: int) -> bytes:
    try:
        return read(path, limit)
    except (OSError, OverflowError) as exc:
        raise ValueError("Unreadable local input") from exc


def _json(path: Path) -> dict:
    try:
        return decode(_read(path, 16 * _MIB))
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc


def _items(items: list) -> list:
    require(isinstance(items, list) and bool(items), "Expected a non-empty list")
    return items


def _number(value: int, maximum: int = 1_000_000) -> int:
    require(type(value) is int and 1 <= value <= maximum, "Invalid positive integer")
    return value


def _text(value: str) -> str:
    plain(value, "source text")
    require(not re.search(r"[\x80-\x9f]", value), "Control characters not allowed")
    return value


def _box(box: list, limit: int = 1_000_000) -> None:
    require(isinstance(box, list) and len(box) == 4 and
             all(type(n) in (int, float) and 0 <= n <= limit for n in box) and
             box[0] < box[2] and box[1] < box[3], "Invalid bounding box")


def _luka(path: Path) -> dict:
    """Parse only the static 1.1.87 figure exchange contract; never open its pdf field."""
    raw = _json(path)
    fields(raw, "figures total_pages", "pdf dpi scanned_pages")
    pages = _number(raw["total_pages"])
    if "pdf" in raw:
        _text(raw["pdf"])
    if "dpi" in raw:
        _number(raw["dpi"], 10000)
    scans = raw.get("scanned_pages", [])
    require(isinstance(scans, list), "Invalid scanned_pages")
    for page in scans:
        _number(page, pages)
    figures = {}
    for item in _items(raw["figures"]):
        fields(item, "file page box", "caption context width_px height_px source drawings placement")
        name = _text(item["file"])
        page = _number(item["page"], pages)
        require(re.fullmatch(rf"fig_p{page}_[1-9][0-9]{{0,6}}\.png", name) and
                 name not in figures, "Invalid or duplicate Luka figure")
        _box(item["box"], 1)
        for key in ("width_px", "height_px"):
            if key in item:
                _number(item[key])
        for key in ("caption", "context"):
            if key in item:
                value = item[key]
                require(value is None or isinstance(value, str), "Invalid figure metadata")
        if "source" in item:
            require(item["source"] in ("raster", "vector", "hybrid"), "Invalid figure source")
        if "placement" in item:
            require(item["placement"] in ("figure", "table_cell"), "Invalid figure placement")
        if "drawings" in item:
            n = item["drawings"]
            require(type(n) is int and 0 <= n <= 1_000_000, "Invalid drawing count")
        figures[name] = item
    return figures


def _join_figure(record: dict, figures: dict) -> None:
    fields(record, "kind page id figure", "text split_count")
    name = _text(record.pop("figure"))
    require(record["kind"] == "caption" and name in figures, "Unknown or repeated Luka figure")
    fig = figures.pop(name)
    require(fig["page"] == record["page"], "Figure on wrong page")
    caption = fig.get("caption") or ""
    if caption.strip() and not caption.rstrip().endswith(("...", "…")):
        require(record.setdefault("text", caption) == caption, "Conflicting figure caption")
    text = _text(record.get("text"))
    require(not text.rstrip().endswith(("...", "…")), "Truncated caption; review required")
    record.update(asset=f"assets/{name}", bbox=fig["box"])


def _asset(root: Path, name: str, assets: dict[str, bytes], names: dict[str, str]) -> None:
    if name in assets:  # captions and in-image labels may share one source
        return
    parts = name.split("/")
    require(2 <= len(parts) <= 8 and parts[0] == "assets" and len(name) <= 210 and
             len(assets) < 2048, "Invalid asset path or asset count")
    for index, part in enumerate(parts[1:], start=1):
        filename(part)
        prefix = "/".join(parts[:index + 1])
        require(names.setdefault(prefix.lower(), prefix) == prefix and prefix not in assets,
                 "Asset path has a case or file collision")
    ext = Path(name).suffix.lower()
    require(ext in {".png", ".jpg", ".jpeg"}, "Only PNG or JPEG assets supported")
    remaining = 128 * _MIB - sum(map(len, assets.values()))
    data = _read(root / name, min(16 * _MIB, remaining))
    if ext == ".png":
        require(len(data) >= 45 and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                 and data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"), "Invalid PNG signature")
    else:
        require(data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"),
                 "Invalid JPEG signature")
    assets[name] = data


def load_source(path: Path) -> tuple[list[dict], dict[str, bytes]]:
    """Return validated records and referenced PNG/JPEG bytes. Images are not decoded."""
    raw = _json(path)
    fields(raw, "schema chapters", "luka_manifest")
    _number(raw["schema"], 1)
    figures = {}
    if "luka_manifest" in raw:
        require(raw["luka_manifest"] == _LUKA, "Unexpected Luka manifest path")
        figures = _luka(path.parent / _LUKA)
    figure_count = len(figures)
    records, assets = [], {}
    chapters, identifiers, asset_names = set(), set(), {}
    for chapter in _items(raw["chapters"]):
        fields(chapter, "id title segments")
        cid = identifier(chapter["id"])
        require(cid not in chapters, "Duplicate chapter ID")
        chapters.add(cid)
        title = _text(chapter["title"])
        require(len(title) <= 1024, "Chapter title too long")
        previous_page, cells = 0, set()
        for segment in _items(chapter["segments"]):
            require(len(records) < 30000, "Split this source into smaller batches")
            fields(segment, "kind id page", "text bbox asset figure split_count table row col")
            record = dict(segment)
            sid = identifier(record["id"])
            require(sid not in identifiers, "Duplicate segment ID")
            identifiers.add(sid)
            page = _number(record["page"])
            require(page >= previous_page, "Pages out of order")
            previous_page = page
            kind = _text(record["kind"])
            require(kind in _KINDS, "Unknown segment kind")
            if "figure" in record:
                _join_figure(record, figures)
            if kind == "table_cell":
                fields(record, "kind id page text table row col", "split_count bbox")
                loc = (identifier(record["table"]), _number(record["row"]), _number(record["col"]))
                require(loc not in cells, "Duplicate table cell")
                cells.add(loc)
            else:
                fields(record, "kind id page text", "split_count bbox asset")
            if "asset" in record:
                require(kind in {"caption", "label"}, "Unexpected asset")
                _asset(path.parent, _text(record["asset"]), assets, asset_names)
            if "bbox" in record:
                _box(record["bbox"])
            if "figure" in segment:
                record["bbox_space"] = "normalized"
            if "split_count" in record:
                require(kind != "reference", "References must be kept verbatim")
                _number(record["split_count"], 16)
            sha = digest(_text(record["text"]).encode("utf-8"))
            records.append(dict(record, chapter=cid, chapter_title=title, source_sha256=sha))
    require(not figure_count or len(figures) < figure_count, "Unused Luka manifest")
    return records, assets


def extract_pdf(path: Path, chapter_id: str, title: str, first: int, last: int) -> dict:
    """Optional pypdf text adapter. Trusted PDF only; pages are 1-based and inclusive.

    Emits one paragraph per page, not OCR, reading-order correction or layout recovery.
    Verify page text and split/correct labels, cells and captions before translating.
    """
    identifier(chapter_id)
    require(len(_text(title)) <= 1024, "Chapter title too long")
    require(0 <= _number(last) - _number(first) < 512, "Invalid PDF range (max 512 pages)")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF intake requires the optional pypdf package") from exc
    data = _read(path, 256 * _MIB)
    try:
        doc = PdfReader(io.BytesIO(data), strict=True)
        require(not doc.is_encrypted, "Encrypted PDF not supported")
        require(last <= len(doc.pages), "Page beyond PDF")
        segments = []
        prefix = chapter_id if len(chapter_id) <= 55 else digest(chapter_id.encode())[:32]
        for page in range(first, last + 1):
            text = doc.pages[page - 1].extract_text()
            require(text and text.strip(), f"Page {page} needs OCR/manual intake")
            segments.append(dict(id=f"{prefix}-p{page}", page=page, kind="paragraph", text=_text(text)))
    except ValueError:
        raise
    except Exception as exc:  # pypdf exposes several parser exceptions on corrupt documents
        raise ValueError("Cannot extract PDF; check file and page range") from exc
    return {"schema": 1, "chapters": [{"id": chapter_id, "title": title, "segments": segments}]}
