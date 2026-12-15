"""Preflight a measured GMHS text table. Never modify a source or authorize rendering."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

from .guardrails import parse_rules
from .import_gmhs import _inside, _printed, _records
from .intake import _number
from .pipeline import _qa
from .storage import (decode, digest, encode, fields, identifier, plain,
                      publish, read, require, version, write_files)
from .visual import _visual_units


# The unit guard handles numbered expressions; these marks also occur in bare
# headers, titles, notes and charged labels. Only fold explicit glyph aliases.
_MARK_WIDTH = str.maketrans("＜＞＝！＋－", "<>=!+-")
_MARK_ALIAS = {">=": "≥", "<=": "≤", "!=": "≠"}
_MARK = re.compile(r">=|<=|!=|\^[+-]|[<>=≤≥≠≈~/±∓₊₋×÷+-]")
_PART_SUFFIX = {"table_rows": "_rows", "table_title": "_title", "table_footnote": "_foot"}


def _marks(value):
    return [_MARK_ALIAS.get(mark, mark) for mark in _MARK.findall(value.translate(_MARK_WIDTH))]


def _edges(values, count, extent):
    require(isinstance(values, list) and len(values) == count + 1 and
            all(type(n) in (int, float) for n in values) and values[0] == 0
            and abs(values[-1] - extent) < 1e-6 and
            all(b - a >= 1 for a, b in zip(values, values[1:])),
            "need measured increasing edges from zero to the upright body extent")
    return [*values[:-1], extent]


def _project(body, rotation, box):
    """Local upright grid → original top-left PDF points, positive CCW."""
    a, b, c, d = body
    x, y, u, v = box
    if rotation == 90:
        return [a + y, d - u, a + v, d - x]
    if rotation == 270:
        return [c - v, b + x, c - y, b + u]
    return [a + x, b + y, a + u, b + v]


def _spans(entries, height, width, axis):
    require(isinstance(entries, list) and len(entries) <= height * width, "bad spans")
    spans = {}
    for entry in entries:
        require(isinstance(entry, list) and len(entry) == 3
                and all(type(i) is int for i in entry), "expected zero-based span triples")
        r, c, length = entry
        require(0 <= r < height and 0 <= c < width and (r, c) not in spans
                and 2 <= length <= (height - r if axis == "row" else width - c),
                "duplicate or out-of-range span")
        spans[r, c] = length
    return spans


def _content(uid, text, vi, rules):
    plain(text, "source table text")
    plain(vi, "translated table text")
    if "✓" in text or "✓" in vi:
        require(text == vi, f"{uid}: checkmark must be preserved verbatim")
    checks = _qa(dict(kind="table_cell", text=text), vi, rules)
    require(not any(x["severity"] == "error" or x["code"] == "number_order" for x in checks),
            f"{uid}: check translation, tags, numbers and glossary")
    (units, rest), (target, other) = _visual_units(text), _visual_units(vi)
    require(units == target and _marks(rest) == _marks(other),
            f"{uid}: changed symbols or units")
    return dict(id=uid, text=text, translation=vi, warnings=[x["code"] for x in checks])


def _blank_anchors(grid, height, width):
    """Only reviewer-declared, truly empty cells; never identify by whitespace."""
    if "blank_anchors" not in grid:
        return set()
    slots = grid["blank_anchors"]
    require(isinstance(slots, list) and 0 < len(slots) <= height * width,
            "expected nonempty measured blank anchors")
    for slot in slots:
        require(isinstance(slot, list) and len(slot) == 2
                and all(type(v) is int for v in slot)
                and 0 <= slot[0] < height and 0 <= slot[1] < width,
                "invalid blank anchor coordinates")
    anchors = {tuple(slot) for slot in slots}
    require(len(anchors) == len(slots) and slots == sorted(slots),
            "blank anchors must be sorted and unique")
    return anchors


def _cells(grid, region, unit, rules):
    en, vi = region["rows_en"], unit["rows_vi"]
    require(en == unit["rows_en"] and isinstance(en, list) and en
            and isinstance(en[0], list) and isinstance(vi, list) and len(vi) == len(en),
            "incomplete or mismatched table")
    height, width = len(en), len(en[0])
    require(0 < height * width <= 1024 and all(
        isinstance(row, list) and len(row) == width for row in en + vi), "bad table shape")
    body, rotation = region["body_bbox"], grid["rotated"]
    dx, dy = body[2] - body[0], body[3] - body[1]
    xs = _edges(grid["x_edges"], width, dy if rotation else dx)
    ys = _edges(grid["y_edges"], height, dx if rotation else dy)
    blanks = _blank_anchors(grid, height, width)
    down = _spans(region.get("cell_rowspans", []), height, width, "row")
    across = _spans(region.get("cell_colspans", []), height, width, "col")
    owners = [[None] * width for _ in range(height)]
    anchors = []
    for r in range(height):
        for c in range(width):
            slot = (r, c)
            if owners[r][c] is not None:
                require(en[r][c] == vi[r][c] == "" and slot not in down
                        and slot not in across and slot not in blanks,
                        "covered slot has content or a new anchor")
                continue
            uid = identifier(f"{unit['uid']}-r{r + 1}c{c + 1}")
            h, w = down.get(slot, 1), across.get(slot, 1)
            if slot in blanks:
                require(h == w == 1 and en[r][c] == vi[r][c] == "",
                        "declared blank must be a single unmerged anchor empty in both languages")
                item = dict(id=uid, text="", translation="", warnings=[], blank=True)
            else:
                item = _content(uid, en[r][c], vi[r][c], rules)
            for i in range(r, r + h):
                for j in range(c, c + w):
                    require(owners[i][j] is None, "overlapping merged cells")
                    owners[i][j] = uid
            box = [xs[c], ys[r], xs[c+w], ys[r+h]]
            item.update(row=r+1, col=c+1, rowspan=h, colspan=w,
                        upright_bbox=box, bbox=_project(body, rotation, box))
            anchors.append(item)
    return dict(cells=anchors, slots=owners)


def _one(rows, key, value):
    hits = [r for r in _records(rows) if r.get(key) == value]
    require(len(hits) == 1, "missing or ambiguous table locator")
    return hits[0]


def _check_inventory(units, regions, selected, page):
    tables = {}
    for region in regions:
        if region.get("kind") != "table":
            continue
        rid = identifier(region.get("id"))
        require(rid not in tables, "ambiguous table region ID")
        tables[rid] = region
    number = selected["table_num"]
    if number is not None:
        require(sum(r.get("table_num") == number for r in tables.values()) == 1,
                "ambiguous table number on selected page")
    for unit in units:
        kind = unit.get("kind")
        suffix = _PART_SUFFIX.get(kind) if isinstance(kind, str) else None
        if suffix is None or _number(unit.get("page")) != page:
            continue
        owner = tables.get(unit["uid"].removesuffix(suffix)) if unit["uid"].endswith(suffix) else None
        require(owner is not None and (number is None or unit.get("table_num") != number
                                      or owner is selected), "ambiguous table unit on selected page")


def inspect_table(batch_raw: bytes, layout_raw: bytes, grid_raw: bytes, rules_raw: bytes) -> dict:
    """Check one explicitly selected table, not the other regions or the whole book."""
    batch, layout, grid = map(decode, (batch_raw, layout_raw, grid_raw))
    fields(grid, "schema page table rotated batch_sha256 layout_sha256 x_edges y_edges",
           "blank_anchors")
    version(grid)
    require(grid["batch_sha256"] == digest(batch_raw)
            and grid["layout_sha256"] == digest(layout_raw), "stale measurement")
    require(isinstance(batch, dict) and isinstance(layout, dict), "invalid GMHS input")
    slug = plain(batch.get("chapter_slug"), "chapter slug", 200)
    require(slug == layout.get("chapter_slug") and
            encode(batch.get("chapter_number")) == encode(layout.get("chapter_number")),
            "different chapter")
    p, rid = _number(grid["page"]), identifier(grid["table"])
    if "chapter_number" in batch:
        _number(batch["chapter_number"])
    if "total_pdf_pages" in layout:
        require(p <= _number(layout["total_pdf_pages"]), "page exceeds PDF")
    pages = batch.get("pages_1based")
    require(isinstance(pages, list) and all(_number(n) for n in pages)
            and pages == sorted(set(pages)) and p in pages, "invalid batch pages")
    page = _one(layout.get("pages"), "page_num_1based", p)
    require(_number(page["page_num_1based"]) == p and type(page.get("page_index", p-1)) is int
            and page.get("page_index", p-1) == p-1, "wrong PDF page index")
    folios = batch.get("book_pages")
    require(isinstance(folios, list) and len(folios) == len(pages) and
            all(_printed(n) for n in folios) and _printed(page.get("book_page"))
            and folios[pages.index(p)] == page.get("book_page"), "printed page mismatch")
    size = [page.get("width"), page.get("height")]
    require(all(type(n) in (float, int) and 72 <= n <= 2880 for n in size), "bad page size")
    regions = _records(page.get("regions"))
    reg = _one(regions, "id", rid)
    fields(reg, "id kind table_num bbox body_bbox rows_en",
           "rotated cell_rowspans cell_colspans is_continuation title_en footnote_en fill")
    rotation = grid["rotated"]
    if reg["table_num"] is not None:
        plain(reg["table_num"], "table number", 64)
    require(reg["kind"] == "table" and type(rotation) is int and rotation in (0, 90, 270)
            and encode(reg.get("rotated", 0)) == encode(rotation), "unsupported table rotation")
    require(reg.get("is_continuation", False) is False, "continuation requires cross-page review")
    _inside(reg["bbox"], [0, 0, *size])
    _inside(reg["body_bbox"], reg["bbox"])
    units = _records(batch.get("units"))
    count = batch.get("units_count", len(units))
    ids = {identifier(u.get("uid")) for u in units}
    require(type(count) is int and count == len(units) == len(ids), "bad unit inventory")
    _check_inventory(units, regions, reg, p)
    unit = _one(units, "uid", identifier(rid + "_rows"))
    fields(unit, "uid page kind table_num rows_en rows_vi",
           "rotated cell_rowspans cell_colspans is_continuation")
    require(unit["kind"] == "table_rows" and _number(unit["page"]) == p
            and encode(unit["table_num"]) == encode(reg["table_num"]), "wrong table rows")
    for key, default in (("rotated", 0), ("cell_rowspans", []),
                         ("cell_colspans", []), ("is_continuation", False)):
        require(key not in unit or encode(unit[key]) == encode(reg.get(key, default)),
                f"batch disagrees with layout: {key}")
    rules = parse_rules(rules_raw)
    parts = {}
    for suffix, kind in (("title", "table_title"), ("foot", "table_footnote")):
        uid = identifier(rid + "_" + suffix)
        source = reg.get("title_en" if suffix == "title" else "footnote_en", "")
        if source == "":
            require(not any(u["uid"] == uid for u in units), "unexpected table part")
            continue
        part = _one(units, "uid", uid)
        fields(part, "uid page kind en vi", "table_num")
        require(part["kind"] == kind and _number(part["page"]) == p and part["en"] == source
                and encode(part.get("table_num", reg["table_num"])) == encode(reg["table_num"]),
                "changed title or footnote")
        parts[suffix] = _content(uid, source, part["vi"], rules)
    geometry = _cells(grid, reg, unit, rules)
    require(ids.isdisjoint(c["id"] for c in geometry["cells"]), "conflicting generated cell ID")
    return dict(**grid, grid_sha256=digest(grid_raw), rules_sha256=digest(rules_raw),
                chapter_slug=slug, book_page=page.get("book_page"), size=size,
                table_num=reg["table_num"], bbox=reg["bbox"], body_bbox=reg["body_bbox"],
                parts=parts, **geometry, status="needs_geometry_review")


def main(argv=None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("batch", type=Path)
    for option in ("layout", "grid", "rules", "out"):
        cli.add_argument("--" + option, type=Path, required=True)
    args = cli.parse_args(argv)
    try:
        data = inspect_table(*(read(p) for p in (args.batch, args.layout, args.grid, args.rules)))
        with publish(args.out) as stage:
            write_files(stage, {"table-geometry.json": encode(data)})
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"table_geometry: {exc}", file=sys.stderr)
        return 2
    print("Measured table only. Verify notes, cells and placement before rendering.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
