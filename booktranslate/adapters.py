"""Narrow, validated bridges for legacy interchange. No legacy executable is required."""
from __future__ import annotations

from pathlib import Path
import re

from .intake import extract_pdf
from .pipeline import load_project
from .storage import (decode, digest, encode, identifier, plain, publish, read,
                      require, safe_child, write_files)

_PAGE = re.compile(r"<!--\s*(/?)p:\s*([0-9]+)\s*-->", re.IGNORECASE)
_HEADINGS = {"header", "chapter_title", "kp_heading", "kp_badge",
             "box_title", "table_title", "h1", "h2", "h3", "h4"}
_PROSE = {"chapter_authors", "kp_item", "box_item", "box_footnote",
          "body", "table_footnote", "paragraph", "p", "li", "ul_li"}


def _source(chapter: str, title: str, segments: list[dict]) -> dict:
    return {"schema": 1, "chapters": [{"id": chapter, "title": title, "segments": segments}]}


def luka_markdown(raw: bytes, chapter: str, title: str) -> dict:
    """Preserve one opaque block per page. Never fetch embedded media or execute markup."""
    md = raw.decode("utf-8-sig")
    cursor, opened, records = 0, None, []
    for tag in _PAGE.finditer(md):
        closing, page_no = tag.groups()
        page = int(page_no)
        if closing:
            require(opened == page, "stray or mismatched Luka page tag")
            records.append({"id": f"{chapter}-p{page}", "page": page, "kind": "paragraph",
                            "text": plain(md[cursor:tag.start()].strip(), "page text")})
            opened = None
        else:
            require(opened is None and not md[cursor:tag.start()].strip()
                    and page > 0 and (not records or page == records[-1]["page"] + 1),
                    "Luka pages must be contiguous; no content outside page markers")
            opened = page
        cursor = tag.end()
    require(records and opened is None and not md[cursor:].strip(), "incomplete Luka pages")
    return _source(chapter, title, records)


def _rows(unit: dict, uid: str, page: int) -> list[tuple[dict, str]]:
    en, vi = unit.get("rows_en"), unit.get("rows_vi", [])
    require(isinstance(en, list) and en and isinstance(vi, list)
            and (not vi or len(en) == len(vi)), f"{uid}: invalid table height")
    pairs = []
    for i, row in enumerate(en, 1):
        target = vi[i - 1] if vi else None
        require(isinstance(row, list) and row and
                (not vi or isinstance(target, list) and len(target) == len(row)),
                f"{uid}: invalid table row width")
        for j, cell in enumerate(row, 1):
            segment = {"id": f"{uid}-r{i}c{j}", "kind": "table_cell", "page": page,
                       "table": uid, "row": i, "col": j, "text": plain(cell, "table cell")}
            pairs.append((segment, target[j - 1] if vi else ""))
    return pairs


def _markers(unit: dict) -> int:
    split = unit.get("split_needed", False)
    require(type(split) is bool, "split_needed must be a boolean")
    if not split:
        require(not any(key.startswith("split_") and key != "split_needed" for key in unit),
                "split metadata without split_needed")
        return 0
    target_ids = unit.get("split_target_uids")
    if "split_target_uid" in unit:
        require(target_ids is None and identifier(unit["split_target_uid"]) != unit["uid"],
                "conflicting or recursive split target")
    if target_ids is not None:
        require(isinstance(target_ids, list) and target_ids, "invalid split targets")
        require(unit["uid"] not in target_ids and
                len({identifier(key) for key in target_ids}) == len(target_ids),
                "duplicate split targets")
    count = len(target_ids) if target_ids else 1
    if "split_ratios" in unit:
        require(isinstance(unit["split_ratios"], list) and len(unit["split_ratios"]) == count,
                "inconsistent split ratios")
    return count


def gmhs_batch(raw: bytes, chapter: str, title: str) -> tuple[dict, dict[str, str]]:
    """Import one batch, retaining uid, 1-based locations, cell coordinates and VI drafts."""
    batch = decode(raw)
    require(isinstance(batch, dict) and isinstance(batch.get("units"), list)
            and batch["units"], "missing GMHS units")
    pages = batch.get("pages_1based")
    require(isinstance(pages, list) and pages
            and all(type(p) is int and p > 0 for p in pages)
            and pages == sorted(set(pages)), "invalid pages_1based")
    count_hint = batch.get("units_count", len(batch["units"]))
    require(type(count_hint) is int and count_hint == len(batch["units"]),
            "GMHS units_count mismatch")
    seen, segments, values = set(), [], {}
    for unit in batch["units"]:
        require(isinstance(unit, dict), "invalid GMHS unit")
        uid = identifier(unit.get("uid"))
        require(uid not in seen, "duplicate GMHS uid")
        seen.add(uid)
        page = unit.get("page")
        require(type(page) is int and page in pages, f"{uid}: page outside batch")
        kind = plain(unit.get("kind"), "unit kind", 100)
        require(not any(unit.get(key) for key in
                        ("tier1_axis_candidates", "tier1_axis_vi", "graphic_body"))
                and (kind == "figure_caption" or not unit.get("image")),
                f"{uid}: graphic tables/axis labels require manual normalization")
        count = _markers(unit)
        if kind == "table_rows":
            require(not count, "split tables require manual normalization")
            pairs = _rows(unit, uid, page)
        else:
            if kind in _HEADINGS:
                normalized = "heading"
            elif kind in _PROSE:
                normalized = "paragraph"
            elif kind == "figure_caption":
                normalized = "caption"
            else:
                raise ValueError(f"{uid}: unsupported GMHS unit kind")
            rec = {"id": uid, "kind": normalized, "page": page,
                   "text": plain(unit.get("en"), "unit text")}
            if count:
                rec["split_count"] = count
            if normalized == "caption":
                rec["asset"] = plain(unit.get("image"), "figure path", 210)
            pairs = [(rec, unit.get("vi", ""))]
        for row, target in pairs:
            require(isinstance(target, str), f"{uid}: expected a text translation")
            segments.append(row)
            values[row["id"]] = target
    require(sorted({s["page"] for s in segments}) == pages,
            "GMHS batch contains unrepresented pages; normalize continuations manually")
    return _source(chapter, title, segments), values


def initialize(path: Path, out: Path, fmt: str, book: str, chapter: str, title: str,
               first: int | None, last: int | None, assets: Path | None) -> list[int]:
    """Create a local project and return PDF pages needing inspection before translation."""
    identifier(book)
    identifier(chapter)
    plain(title, "title", 500)
    require(assets is None or fmt == "gmhs", "--assets is for GMHS batches only")
    require(fmt == "pdf" or (first is None and last is None), "page range is PDF-only")
    values = {}
    raw = read(path, (256 if fmt == "pdf" else 32) * 1024 * 1024)
    if fmt == "luka":
        source = luka_markdown(raw, chapter, title)
    elif fmt == "gmhs":
        source, values = gmhs_batch(raw, chapter, title)
    else:
        require(fmt == "pdf" and first is not None and last is not None,
                "PDF requires --first and --last")
        source = extract_pdf(path, chapter, title, first, last)
        require(raw == read(path, 256 * 1024 * 1024), "PDF changed during intake")
    return _stage_project(out, book, title, fmt, raw, source, values, assets)


def _stage_project(out: Path, book: str, title: str, fmt: str, raw: bytes, source: dict,
                   values: dict[str, str], assets: Path | None) -> list[int]:
    project = {"schema": 1, "book": book, "title": title, "source": "source.json",
               "rules": "glossary_rules.json", "translations": "translations.json",
               "origin": {"format": fmt, "input_sha256": digest(raw)}}
    files = {"project.json": encode(project), "source.json": encode(source)}
    if fmt == "gmhs-visual":
        files["gmhs-visual.json"] = raw
    for row in source["chapters"][0]["segments"]:
        name = row.get("asset")
        if name:
            require(assets is not None and name.startswith("assets/") and
                    Path(name).suffix.lower() in (".jpg", ".jpeg", ".png"),
                    "provide --assets pointing at the GMHS assets folder")
            if name not in files:
                files[name] = read(safe_child(assets, name[7:]), 16 * 1024 * 1024)
    with publish(out) as staged:
        write_files(staged, files)
        validated = load_project(staged / "project.json")
        write_files(staged, {"translations.json": encode(validated.packet(values))})
        markers = list(validated.pdf_page_markers().values())
    return markers
