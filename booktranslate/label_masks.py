"""Preview measured, upright or quarter-turned GMHS labels. Never approve a PDF."""
from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path
from struct import pack
import re
import sys
import unicodedata

from .pipeline import SPLIT, assess
from .proof_layout import _reserve
from .render_proofs import _clean_art, _dependencies, _font_names, _identity, _markup
from .storage import decode, digest, encode, fields, identifier, publish, read, require, write_files
from .visual import _retention


# Do not blanket-NFKC-fold marks: super/subscript placement is meaningful.
# Only ASCII hyphens clearly joining words are punctuation instead of signs.
_MARK_WIDTH = str.maketrans("＜＞＝！＋", "<>=!+")
_MARK_ALIAS = {">=": "≥", "<=": "≤", "!=": "≠", "~": "≈", "−": "-", "－": "-"}
_MARK = re.compile(r">=|<=|!=|[<>=≤≥≠≈~≡≢≃≄≅≇≮≯±∓+−－⁺⁻⁼₊₋₌×÷]"
                   r"|(?<![^\W\d_]{2})-|-(?![^\W\d_]{2})")
_TAG_LIKE = re.compile(r"</?[A-Za-z][^<>\n]*>|<[!?]")


def _visual_marks(value):
    text = unicodedata.normalize("NFC", value).translate(_MARK_WIDTH)
    return [_MARK_ALIAS.get(mark, mark) for mark in _MARK.findall(text)]


def _orientation(item):
    direction = item.get("dir", [1, 0])
    require(isinstance(direction, list) and all(type(v) in (int, float) for v in direction),
            "invalid label direction")
    degree = {(1, 0): 0, (0, -1): 90, (0, 1): 270}.get(tuple(direction))
    angle = item.get("angle", 0)
    require(degree is not None and type(angle) in (int, float) and
            angle in (0, degree, -90 if degree == 270 else degree), "unsupported or conflicting label rotation")
    return degree


def _plate(run, side, figure):
    """Select one complete Tier 1 figure, not a user-supplied subset of labels."""
    rows = {r["id"]: r for r in run.segments}
    cap = rows.get(identifier(figure))
    meta = side["graphics"].get(figure)
    require(cap and cap["kind"] == "caption" and meta and meta["graphic_body"] is False
            and type(meta["tier"]) is int and meta["tier"] == 1
            and meta["page"] == cap["page"] and meta["asset"] == cap["asset"],
            "expected a GMHS Tier 1 figure")
    page, = [p for p in side["pages"] if (p["chapter"], p["page"]) ==
             (cap["chapter"], cap["page"])]
    spec = page["figures"][figure]
    require(spec["policy"] == "tier1" and spec["bbox"] == meta["graphic_bbox"],
            "wrong figure geometry or policy")
    labels = [r for r in rows.values() if r["kind"] == "label" and
              r.get("asset") == cap["asset"]]
    require(1 <= len(labels) <= 128 and [r["id"] for r in labels] == meta["labels"],
            "incomplete figure labels")
    return cap, spec, labels


def _measure(label, side, occupied, art, sx, sy):
    uid, box = label["id"], label["bbox"]
    source = side["tier1_axis_candidates"][uid]
    target = side["tier1_axis_vi"].get(uid)
    fields(source, "text_en bbox dir size")
    fields(target, "bbox text_vi", "text_en dir angle size size_vi pad redact_bbox")
    require(source["text_en"] == label["text"] == target.get("text_en", label["text"])
            and box == source["bbox"] == target["bbox"] == target.get("redact_bbox", box),
            f"{uid}: source, mask and placement must match")
    require(type(target.get("pad", 0)) in (int, float) and target.get("pad", 0) == 0,
            f"{uid}: no automatic padding")
    angle = _orientation(source)
    require(_orientation(target) == angle, f"{uid}: changed orientation")
    points = target.get("size_vi", target.get("size", source["size"]))
    require(all(type(value) in (int, float) and 0 < value <= 96
                for value in (source["size"], target.get("size", points))),
            f"{uid}: invalid GMHS size")
    require(type(points) in (int, float) and 5 <= points <= 48, f"{uid}: bad label size")
    _reserve(box, art, occupied, uid)
    # Same outward integer crop as render_proofs. Require reviewed boundaries
    # to land exactly on the pixel grid: never erase a fractional outside row.
    coords = [(value - art[i % 2]) * (sx, sy)[i % 2] for i, value in enumerate(box)]
    require(all(p == round(p) for p in coords), f"{uid}: fractional mask boundary")
    bounds = [round(p) for p in coords]
    left, top, right, bottom = bounds
    require(min(right - left, bottom - top) >= 8, f"{uid}: label too small")
    # Original image and label patch coordinates are pixel centres, top-left
    # origin. Apply x' = a*x + b*y + c, y' = d*x + e*y + f before compositing.
    matrix = {0: [1, 0, left, 0, 1, top],
              90: [0, 1, left, -1, 0, bottom - 1],
              270: [0, -1, right - 1, 1, 0, top]}[angle]
    return dict(mask_px=bounds, bbox_pt=box, ccw=angle, affine=matrix,
                font_px=round(points * min(sx, sy)), source_sha256=label["source_sha256"],
                translation_sha256=label["translation_sha256"])


def _text_patch(label, info, background, font_data, names):
    from PIL import Image, ImageDraw, ImageFont

    uid = label["id"]
    text = unicodedata.normalize("NFC", label["vi"])
    lines = text.split("\n")
    require(SPLIT not in text and not _TAG_LIKE.search(text) and not any(c in text for c in "\r\t") and
            1 <= len(lines) <= 8 and all(line.strip() and len(line) <= 256 for line in lines),
            f"{uid}: plain lines only")
    require(_visual_marks(label["text"]) == _visual_marks(text),
            f"{uid}: changed visual symbols or signs")
    _retention(label, uid)
    _markup(text, names, uid)  # reject missing glyphs rather than print placeholders
    font = ImageFont.truetype(BytesIO(font_data), size=info["font_px"])
    l, t, r, b = info["mask_px"]
    w, h = (r-l, b-t) if not info["ccw"] else (b-t, r-l)
    tile = Image.new("RGB", (w, h), background)
    draw = ImageDraw.Draw(tile)
    boxes = [draw.textbbox((0, 0), line, font=font) for line in lines]
    spacing = max(2, round(info["font_px"] * .22))
    block = sum(y1-y0 for x0, y0, x1, y1 in boxes) + spacing * (len(lines) - 1)
    require(block <= h - 4 and all(0 < c-a <= w - 4 and d > b0
                                 for a, b0, c, d in boxes), f"{uid}: label overflow")
    y = (h - block) // 2
    for line, (x0, y0, x1, y1) in zip(lines, boxes):
        draw.text(((w - (x1 - x0)) // 2 - x0, y - y0), line, fill=(18, 18, 18), font=font)
        y += y1 - y0 + spacing
    info["lines"] = len(lines)
    if not info["ccw"]:
        return tile
    method = Image.Transpose.ROTATE_90 if info["ccw"] == 90 else Image.Transpose.ROTATE_270
    return tile.transpose(method)


def _pixels(image):
    return digest(pack(">II", *image.size) + image.tobytes())


def preview(project: Path, figure: str, font: Path) -> tuple[dict, dict]:
    """Generate private before/after images and an UNSIGNED verification form."""
    _dependencies()
    from PIL import Image, ImageChops

    run = assess(project)
    origin = run.source.project.get("origin", {})
    require(not run.blocked and origin.get("format") == "gmhs-visual",
            "need a GMHS visual project without QA errors")
    raw = read(project.parent / "gmhs-visual.json")
    require(digest(raw) == origin["input_sha256"], "stale source")
    side = decode(raw)
    cap, spec, labels = _plate(run, side, figure)
    data = run.source.assets[cap["asset"]]
    with Image.open(BytesIO(data), formats=("PNG",)) as src:
        require(src.mode == "RGB" and src.width * src.height <= 16_000_000,
                "normalize to a measured RGB PNG")
        original = src.copy()
    x0, y0, x1, y1 = spec["bbox"]
    sx, sy = original.width / (x1 - x0), original.height / (y1 - y0)
    require(abs(sx - sy) < 1e-7 and 300 <= sx * 72 <= 1200, "distortion or bad dpi")
    info, occupied = {}, []
    for row in labels:
        info[row["id"]] = _measure(row, side, occupied, spec["bbox"], sx, sy)
    font_data = read(font)
    names = _font_names({"normal": font_data})
    after, _ = _clean_art(data, spec, labels)
    for row in labels:
        evidence = info[row["id"]]
        rect = tuple(evidence["mask_px"])
        before = original.crop(rect)
        cleaned = after.crop(rect)
        bg = cleaned.getpixel((0, 0))
        # Deliberately reject mid-tone source ink/gradients in this subset.
        colors = before.getcolors(256)
        require(colors and all(color == bg or color[0] <= 96 for _, color in colors),
                "uncertain ink or background")
        # Original ink can include monochrome artwork: the comparison below
        # limits scope but cannot replace a reviewer looking at each mask.
        patch = _text_patch(row, evidence, bg, font_data, names)
        require(patch.size == before.size, "mask size mismatch")
        after.paste(patch, rect)
        evidence.update(original_pixels_sha256=_pixels(before), preview_pixels_sha256=_pixels(patch),
                        ink_only=False, direction_and_text_checked=False)
    require(original.size == after.size, "resized plate")
    diff = ImageChops.difference(original, after)
    for evidence in info.values():
        rect = tuple(evidence["mask_px"])
        require(diff.crop(rect).getbbox(), "unchanged label; needs manual inspection")
        diff.paste((0, 0, 0), rect)
    require(not diff.getbbox(), "pixels outside approved geometry changed")
    with BytesIO() as buf:
        after.save(buf, "PNG")
        candidate = buf.getvalue()
    form = dict(schema=1, purpose="mask_preview_only", figure=figure, chapter=cap["chapter"],
                page=cap["page"], fingerprint=run.report["fingerprint"],
                gmhs_sha256=digest(raw), asset_sha256=digest(data), font_sha256=digest(font_data),
                candidate_sha256=digest(candidate), size=list(after.size), bbox_pt=spec["bbox"],
                source_pixels_sha256=_pixels(original), candidate_pixels_sha256=_pixels(after),
                labels=info, prepared_by="", reviewer="")
    return {"original.png": data, "candidate.png": candidate}, form


def check(images, expected, directory: Path, review: Path) -> dict:
    form = decode(read(review))
    fields(form, " ".join(expected))
    require(_identity(form["prepared_by"]) != _identity(form["reviewer"]),
            "independent reviewer required")
    expected = dict(expected, prepared_by=form["prepared_by"], reviewer=form["reviewer"])
    expected["labels"] = {uid: dict(row, ink_only=True, direction_and_text_checked=True)
                          for uid, row in expected["labels"].items()}
    require(encode(form) == encode(expected), "stale or incomplete per-label review")
    for name, data in images.items():
        require(read(directory / name, 64 * 1024 * 1024) == data, "preview changed")
    return dict(schema=1, status="mask_review_recorded_only",
                review_sha256=digest(encode(form)), fingerprint=form["fingerprint"],
                candidate_sha256=form["candidate_sha256"])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--figure", required=True)
    cli.add_argument("--font", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--review", type=Path)
    cli.add_argument("--preview", type=Path)
    args = cli.parse_args(argv)
    try:
        require((args.review is None) == (args.preview is None), "pair --review and --preview")
        images, form = preview(args.project, args.figure, args.font)
        if args.review is None:
            files = {**images, "review.json": encode(form)}
        else:
            receipt = check(images, form, args.preview, args.review)
            files = {"mask-receipt.json": encode(receipt)}
        with publish(args.out) as stage:
            write_files(stage, files)
    except (OSError, TypeError, ValueError, KeyError, OverflowError, RecursionError) as exc:
        print(f"label_masks: {exc}", file=sys.stderr)
        return 2
    print("MASK REVIEW ONLY" if args.review else "UNREVIEWED PREVIEW ONLY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
