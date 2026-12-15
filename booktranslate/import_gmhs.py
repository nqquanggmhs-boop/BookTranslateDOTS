"""Opt-in GMHS visual intake. Read data only, never the manifest's PDF path."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .adapters import _stage_project, gmhs_batch
from .intake import _box, _number
from .storage import decode, digest, encode, identifier, plain, read, require


def _inside(box: list, outer: list) -> tuple:
    _box(box)
    require(outer[0] <= box[0] and outer[1] <= box[1]
            and box[2] <= outer[2] and box[3] <= outer[3],
            "box outside source area")
    return tuple(box)


def _overlap(a: tuple, b: tuple) -> bool:
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _printed(page: object) -> bool:
    # None explicitly means unknown. A JSON bool or numeric float is not a folio.
    return page is None or (type(page) is int and 1 <= page <= 1_000_000)


def _table_geometry(record: dict, row_fields: tuple = ()) -> None:
    rotation = record.get("rotated", False)
    require(rotation is False or (type(rotation) is int and rotation == 0),
            "rotated table needs reviewed geometry")
    require(all(record.get(k, []) == [] for k in ("cell_colspans", "cell_rowspans")),
            "merged table cells need a reviewed cell map")
    require(all(k in row_fields or record.get(k, []) == [] for k in ("rows_en", "rows_vi")),
            "unexpected table row content")


def _records(value: object) -> list:
    require(isinstance(value, list) and all(isinstance(r, dict) for r in value),
            "expected an array of records")
    return value


def _english(row: dict) -> str:
    text = plain(row.get("text_en", row.get("en")), "label source")
    require(row.get("en", text) == text, "conflicting label source")
    return text


def _labels(unit: dict, area: list, side: dict, figure: dict) -> list[dict]:
    """Bind by exact source box, not by translation order or approximate text."""
    targets = {}
    translated = _records(unit.pop("tier1_axis_vi", []))
    require(len(translated) <= 2048, "too many labels in one image; split or inspect")
    for target in translated:
        box = _inside(target.get("bbox"), area)
        key = _inside(target["redact_bbox"], area) if "redact_bbox" in target else box
        require(key not in targets, "duplicate label target")
        require(not target.get("html_vi"), "rich label needs explicit normalization")
        plain(target.get("text_vi"), "label translation (separate masks require review)")
        targets[key] = target

    uid, seen, labels, placements = unit["uid"], set(), [], []
    candidates = _records(unit.pop("tier1_axis_candidates", []))
    require(len(candidates) <= 2048, "too many labels in one image; split or inspect")
    for index, candidate in enumerate(candidates, 1):
        key = _inside(candidate.get("bbox"), area)
        require(key not in seen, "duplicate source label")
        seen.add(key)
        sid = identifier(f"{uid}-label-{index}")
        text = _english(candidate)
        target = targets.pop(key, None)
        if target is not None:
            if "text_en" in target or "en" in target:
                require(_english(target) == text, "label text does not match its box")
            side["tier1_axis_vi"][sid] = target
            if "redact_bbox" in target:
                figure.setdefault("redactions", {})[sid] = [target["redact_bbox"]]
        side["tier1_axis_candidates"][sid] = candidate
        box = (target or candidate)["bbox"]
        effective = tuple(box)
        require(not any(_overlap(effective, old) for old in placements),
                "overlapping label placements in the same image")
        placements.append(effective)
        labels.append(dict(id=sid, kind="label", text=text, page=unit["page"],
                           asset=unit["image"], bbox=box))
    require(not targets, "unmatched label; supply a source candidate or review its mask")
    return labels


def _index(batch: dict, layout: dict, chapter: str, side: dict) -> tuple[dict, dict]:
    """Select only the batch's pages from a chapter-level map."""
    for key in ("chapter_number", "chapter_slug"):
        if key in layout:
            require(batch.get(key) == layout[key], "wrong GMHS chapter")
    selected = batch.get("pages_1based")
    require(isinstance(selected, list) and selected and
            all(type(p) is int for p in selected) and selected == sorted(set(selected)),
            "invalid batch pages")
    pages, regions = {}, {}
    wanted = set(selected)
    for row in _records(layout.get("pages")):
        page = _number(row.get("page_num_1based"))
        if page not in wanted:
            continue
        require(page not in pages, "duplicate layout page")
        require(type(row.get("page_index", page - 1)) is int and
                row.get("page_index", page - 1) == page - 1, "wrong page index")
        size = [row.get("width"), row.get("height")]
        _box([0, 0, *size])
        pages[page] = dict(chapter=chapter, page=page, size=size, boxes={}, figures={})
        folio = row.get("book_page")
        require(_printed(folio), "invalid printed page in layout")
        side["book_pages"][str(page)] = folio
        seen = set()
        for region in _records(row.get("regions")):
            rid = identifier(region.get("id"))
            require(rid not in seen, "duplicate region")
            seen.add(rid)
            kind = plain(region.get("kind"), "region kind")
            require(not region.get("tier1_axis_vi"), "translations belong in the batch")
            if kind == "table":
                _table_geometry(region, () if region.get("graphic_body") else ("rows_en",))
                for suffix, key in (("title", "title_en"), ("foot", "footnote_en")):
                    if region.get(key):
                        sid = identifier(f"{rid}_{suffix}")
                        require(sid not in side["table_parts"], "duplicate table part")
                        side["table_parts"][sid] = dict(page=page, text=region[key], kind="table_" +
                                                        ("title" if suffix == "title" else "footnote"))
                        box = region.get("title_bbox" if suffix == "title" else "footnote_bbox")
                        if box and not (suffix == "title" and region.get("graphic_body")):
                            _inside(box, [0, 0, *size])
                            pages[page]["boxes"][sid] = [box]
            else:
                require(not region.get("graphic_body"), "unexpected graphic body")
            require(type(region.get("graphic_body", False)) is bool, "invalid graphic_body")
            mapped = kind == "figure_caption" or (kind == "table" and region.get("graphic_body"))
            require(mapped or region.get("graphic_bbox") is None,
                    f"page {page}, region {rid}: unbound graphic_bbox")
            if mapped:
                uid = rid if kind == "figure_caption" else identifier(rid + "_title")
                require(uid not in regions, "duplicate graphic")
                regions[uid] = (page, region)
            elif kind == "table":
                require(not (region.get("image") or region.get("tier1_axis_candidates")),
                        "text table needs a reviewed cell map")
                sid = identifier(rid + "_rows")
                require(sid not in side["tables"], "duplicate table")
                side["tables"][sid] = dict(page=page, rows_en=region.get("rows_en"),
                                           bbox=region.get("bbox"))
            elif region.get("image") or region.get("graphic_body") or region.get("tier1_axis_candidates"):
                raise ValueError("unsupported graphic region")
            if kind in ("header", "chapter_title", "chapter_authors", "kp_badge") and "bbox" in region:
                _inside(region["bbox"], [0, 0, *size])
                require(rid not in pages[page]["boxes"], "duplicate layout box")
                pages[page]["boxes"][rid] = [region["bbox"]]
    require(sorted(pages) == selected, "missing layout page")
    if "book_pages" in batch:
        claimed = batch["book_pages"]
        require(isinstance(claimed, list) and all(_printed(p) for p in claimed),
                "invalid printed pages in batch")
        require(claimed == [side["book_pages"][str(p)] for p in selected],
                "printed pages differ")
    side["pages"] = [pages[p] for p in selected]
    return pages, regions


def _graphics(batch: dict, pages: dict, regions: dict, side: dict) -> dict:
    by_uid, tables, parts, assets = {}, set(), set(), set()
    for unit in _records(batch.get("units")):
        uid, page = identifier(unit.get("uid")), _number(unit.get("page"))
        require(page in pages, "unit outside layout")
        kind = unit.get("kind")
        _table_geometry(unit, ("rows_en", "rows_vi") if kind == "table_rows" else ())
        require(type(unit.get("graphic_body", False)) is bool, "invalid graphic_body")
        if uid in side["table_parts"] or unit.get("kind") in ("table_title", "table_footnote"):
            require(side["table_parts"].get(uid) == dict(page=page, text=unit.get("en"),
                                                         kind=unit.get("kind")), "stale table part")
            parts.add(uid)
        if unit.get("split_needed"):
            side["splits"][uid] = {k: v for k, v in unit.items() if k.startswith("split_")}
        if unit.get("kind") == "table_rows":
            table = side["tables"].get(uid)
            require(table and table["page"] == page and table["rows_en"] == unit.get("rows_en"),
                    "missing or stale table cells")
            _inside(table["bbox"], [0, 0, *pages[page]["size"]])
            tables.add(uid)
        if uid not in regions:
            require(unit.get("graphic_bbox") is None,
                    f"page {page}, unit {uid}: unbound graphic_bbox")
            require(unit.get("kind") != "figure_caption" and not unit.get("graphic_body")
                    and not unit.get("image") and not unit.get("tier1_axis_candidates")
                    and not unit.get("tier1_axis_vi"), "unmapped visual unit")
            continue
        actual, reg = regions.pop(uid)
        table = reg["kind"] == "table"
        kind = "table_title" if table else "figure_caption"
        num = "table_num" if table else "fig_num"
        require(page == actual and unit.get("kind") == kind and unit.get(num) == reg.get(num) and
                unit.get("en") == reg.get("title_en" if table else "en")
                and unit.get("graphic_body", table) is table, "wrong graphic location or title")
        asset = plain(reg.get("image"), "graphic path", 210)
        require(asset not in assets and unit.get("image", asset if table else None) == asset,
                "reused or mismatched graphic path")
        assets.add(asset)
        require(encode(unit.get("tier1_axis_candidates", [])) ==
                encode(reg.get("tier1_axis_candidates", [])),
                "stale label candidates")
        unit.update(kind="figure_caption", image=asset)
        area = reg.get("graphic_bbox")
        cap = reg.get("title_bbox" if table else "bbox")
        page_area = [0, 0, *pages[page]["size"]]
        _inside(area, page_area)
        _inside(cap, page_area)
        boxes = [cap]
        if "cont_bbox" in reg:
            _inside(reg["cont_bbox"], page_area)
            boxes.append(reg["cont_bbox"])
        require(bool(unit.get("split_needed")) == (len(boxes) > 1), "caption split mismatch")
        require(uid not in pages[page]["boxes"], "conflicting caption box")
        pages[page]["boxes"][uid] = boxes
        figure = {"bbox": area, "policy": None}
        labels = _labels(unit, area, side, figure)
        if labels:
            figure["policy"] = "tier1"
        pages[page]["figures"][uid] = figure
        side["graphics"][uid] = dict(page=page, asset=asset, graphic_body=table,
                                     graphic_bbox=area, tier=1 if labels else None,
                                     labels=[r["id"] for r in labels])
        by_uid[uid] = labels
        unit.pop("graphic_body", None)
    require(not regions and tables == side["tables"].keys()
            and parts == side["table_parts"].keys(), "unrepresented figure or table")
    return by_uid


def import_batch(path: Path, layout: Path, assets: Path, out: Path,
                 book: str, chapter: str, title: str) -> None:
    """Normalize one batch into a new project; retain display metadata as inert evidence."""
    identifier(book)
    identifier(chapter)
    plain(title, "title", 500)
    batch_raw, layout_raw = read(path), read(layout)
    batch, manifest = decode(batch_raw), decode(layout_raw)
    require(isinstance(batch, dict) and isinstance(manifest, dict), "invalid GMHS JSON")
    side = dict(schema=1, splits={}, table_parts={}, batch_sha256=digest(batch_raw),
                layout_sha256=digest(layout_raw),
                book_pages={}, graphics={}, tables={}, tier1_axis_candidates={}, tier1_axis_vi={})
    pages, regions = _index(batch, manifest, chapter, side)
    by_uid = _graphics(batch, pages, regions, side)
    source, values = gmhs_batch(encode(batch), chapter, title)
    segments = source["chapters"][0]["segments"]
    ordered = []
    for row in segments:
        uid = row["id"]
        boxes = pages[row["page"]]["boxes"].get(uid)
        if boxes:
            row["bbox"] = boxes[0]
        ordered.append(row)
        for label in by_uid.get(uid, []):
            sid = label["id"]
            require(sid not in values, "generated label ID collision")
            values[sid] = side["tier1_axis_vi"].get(sid, {}).get("text_vi", "")
            ordered.append(label)
    for target in values.values():
        if target != "":
            plain(target, "draft translation")
    segments[:] = ordered
    side["source_sha256"] = digest(encode(source))
    _stage_project(out, book, title, "gmhs-visual", encode(side), source, values, assets)


def main(argv: list[str] | None = None) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path)
    for key in ("layout", "assets", "out"):
        cli.add_argument("--" + key, type=Path, required=True)
    for key in ("book", "chapter", "title"):
        cli.add_argument("--" + key, required=True)
    try:
        import_batch(**vars(cli.parse_args(argv)))
    except (OSError, ValueError, RecursionError, OverflowError) as exc:
        print(f"import_gmhs: {exc}", file=sys.stderr)
        return 2
    print("Imported draft. Verify rules, labels, cell geometry and image policy before review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
