"""Validate the local layout sidecar before invoking the optional PDF engine."""
from __future__ import annotations

from collections import defaultdict
from itertools import groupby

from .guardrails import inline_tags
from .pipeline import Assessment, SPLIT
from .storage import fields, require, version

POLICIES = {"tier1", "inseparable_photo", "chemical_structure", "overlapping_graph"}


def _box(box, frame, key):
    require(isinstance(box, list) and len(box) == 4 and
            all(type(v) in (float, int) for v in box) and
            frame[0] <= box[0] < box[2] <= frame[2] and
            frame[1] <= box[1] < box[3] <= frame[3], f"{key}: invalid placement")


def _reserve(box, frame, taken, key):
    _box(box, frame, key)
    for other in taken:
        require(box[2] <= other[0] or box[3] <= other[1] or
                box[0] >= other[2] or box[1] >= other[3], f"{key}: overlap")
    taken.append(box)


def _plate(caption, spec, labels, frame, taken):
    uid = caption["id"]
    fields(spec, "bbox policy", "redactions")
    art, policy = spec["bbox"], spec["policy"]
    _reserve(art, frame, taken, uid)
    require(isinstance(policy, str) and policy in POLICIES, f"{uid}: classify figure")
    direct = policy == "tier1"
    require(not direct or labels, f"{uid}: missing in-place labels")
    strips = spec.get("redactions", {})
    require(isinstance(strips, dict) and strips.keys() <= {s["id"] for s in labels}
            and (direct or not strips), f"{uid}: invalid redactions")
    targets, masks = [], []
    for row in labels:
        key, box = row["id"], row.get("bbox")
        _reserve(box, art, targets, key)
        require("split_count" not in row, f"{key}: split label")
        if direct:
            cuts = strips.get(key, [box])
            require(isinstance(cuts, list) and 1 <= len(cuts) <= 16, f"{key}: invalid strips")
            for cut in cuts:
                _reserve(cut, art, masks, key)
    return {"policy": policy, "asset_sha256": caption["asset_sha256"],
            "labels": {r["id"]: "on_plate" if direct else "side_key" for r in labels}}


def _grid(cells, boxes):
    """A sparse or reordered table must not become a plausible, different table."""
    width = max(s["col"] for s in cells)
    for i, cell in enumerate(cells):
        require((cell["row"], cell["col"]) == (i // width + 1, i % width + 1)
                and len(cells) % width == 0 and "split_count" not in cell,
                "expected a complete table in row-major order")
        rect = boxes[cell["id"]][0]
        if i % width:
            left = boxes[cells[i - 1]["id"]][0]
            require(left[2] <= rect[0] and left[1::2] == rect[1::2], "misaligned table row")
        if i >= width:
            above = boxes[cells[i - width]["id"]][0]
            require(above[3] <= rect[1] and above[::2] == rect[::2], "misaligned table column")


def validate(run: Assessment, layout: dict) -> tuple[dict, dict]:
    require(not run.blocked, "translation QA errors; no proofs")
    fields(layout, "schema fingerprint pages")
    version(layout)
    require(layout["fingerprint"] == run.report["fingerprint"], "stale layout")
    pages = layout["pages"]
    groups = groupby(run.segments, key=lambda r: (r["chapter"], r["page"]))
    require(isinstance(pages, list) and len(pages) == run.report["pages"], "page count mismatch")
    audit, plates = {}, {}
    seen_tables = set()
    for page, ((chapter, number), items) in zip(pages, groups, strict=True):
        fields(page, "chapter page size boxes figures")
        size, boxes, figures = page["size"], page["boxes"], page["figures"]
        require(type(page["page"]) is int and page["page"] == number and
                page["chapter"] == chapter, "wrong source page/order")
        require(isinstance(size, list) and len(size) == 2 and
                all(type(v) in (int, float) and 72 <= v <= 2880 for v in size), "bad page size")
        require(isinstance(boxes, dict) and isinstance(figures, dict), "bad page map")
        frame, occupied = [0, 0, *size], []
        rows = list(items)
        require(len(rows) <= 1024, "too many segments on a single page")
        captions, labels = {}, defaultdict(list)
        for row in rows:
            key, asset = row["id"], row.get("asset")
            if row["kind"] == "label":
                require(asset, f"{key}: orphan label")
                labels[asset].append(row)
            elif asset:
                require(asset not in captions, f"{key}: ambiguous caption")
                captions[asset] = row
        require(labels.keys() <= captions.keys(), "label without caption on this page")
        require(figures.keys() == {s["id"] for s in captions.values()}, "figure coverage mismatch")
        direct = set()
        for asset, caption in captions.items():
            key = caption["id"]
            audit[key] = _plate(caption, figures[key], labels[asset], frame, occupied)
            plates[key] = (figures[key], labels[asset])
            if audit[key]["policy"] == "tier1":
                direct.update(audit[key]["labels"])
        require(boxes.keys() == {s["id"] for s in rows} - direct, "text coverage mismatch")
        for row in rows:
            key = row["id"]
            if key in direct:
                continue
            parts, rects = row["vi"].split(SPLIT), boxes[key]
            require(isinstance(rects, list) and len(rects) == len(parts) and
                    all(inline_tags(p)[1] for p in parts), f"{key}: invalid split/boxes")
            if row.get("bbox_space") == "normalized":
                original = [n * size[i % 2] for i, n in enumerate(row["bbox"])]
                art = figures[key]["bbox"]
                require(all(abs(a-b) <= .01 for a, b in zip(art, original)), "moved figure")
            elif "bbox" in row and row["kind"] != "label":
                require(row["bbox"] == rects[0], f"{key}: moved source region")
            for rect in rects:
                _reserve(rect, frame, occupied, key)
        for table, group in groupby(rows, key=lambda s: s.get("table")):
            if table:
                require((chapter, table) not in seen_tables, "split table needs normalization")
                seen_tables.add((chapter, table))
                _grid(list(group), boxes)
    return audit, plates


def pinned_pages(metadata, plan):
    """Lock page geometry for both the vector and reviewed raster paths."""
    require(isinstance(metadata, dict) and isinstance(metadata.get("pages"), list),
            "missing GMHS pages")
    for old, page in zip(metadata["pages"], plan["pages"], strict=True):
        fields(old, "chapter page size figures boxes")
        require(all(old[k] == page[k] for k in ("chapter", "page", "size")),
                "changed GMHS page")
        require(isinstance(old["boxes"], dict) and all(
            page["boxes"].get(k) == b for k, b in old["boxes"].items()), "changed GMHS boxes")
        require(isinstance(old["figures"], dict) and old["figures"].keys() ==
                page["figures"].keys(), "changed GMHS figures")
        for uid, src in old["figures"].items():
            fields(src, "bbox policy", "redactions")
            dest = page["figures"][uid]
            require(src["bbox"] == dest["bbox"] and
                    src.get("redactions") == dest.get("redactions") and
                    (src["policy"] == dest["policy"] or
                     (src["policy"] is None and dest["policy"] != "tier1")),
                    "changed GMHS figure or policy")


def pinned_geometry(metadata, plan):
    """The vector renderer never flattens rich labels."""
    pinned_pages(metadata, plan)
    for key in ("tier1_axis_candidates", "tier1_axis_vi"):
        require(isinstance(metadata.get(key), dict), "missing GMHS label data")
        for label in metadata[key].values():
            require(isinstance(label, dict) and label.get("dir", [1, 0]) == [1, 0] and
                    label.get("angle", 0) == 0 and label.get("pad", 0) == 0 and
                    not any(k in label for k in ("fill", "color", "html_vi", "max_width",
                                                 "align", "valign", "italic", "bold")),
                    "unsupported GMHS label style or rotation")
