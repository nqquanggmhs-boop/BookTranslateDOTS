"""Verify one source-classified inseparable figure and its external bilingual key.

Region evidence only. No Tier 1 fallback, redaction, project edits or book export.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import re
import sys
import unicodedata

from .guardrails import _numbers, check_text
from .label_masks import _MARK, _MARK_WIDTH, _TAG_LIKE, _visual_marks
from .pipeline import SPLIT, assess, load_rules
from .proof_bundle import _check_placement, _pinned
from .proof_layout import _box, _reserve
from .render_proofs import _font_names
from .source_crop import capture, require_clear_of_links
from .storage import (decode, digest, encode, fields, fingerprint, identifier,
                      plain, publish, read, require, version, write_files)
from .table_proofs import _lines, _near
from .visual import _EXCEPTIONS, _identity, _retention, _visual_units

_MODES = ("original", "reflow")
_ROLES = ("label", "legend", "axis", "tick", "unit")
_ASCII_ARROW = re.compile(r"<-+>|-+>|<-+|<==+>|==+>|<==+|=>")


def _arrow_evidence(text):
    """Keep directional/math glyphs and their order relative to numeric evidence."""
    text = unicodedata.normalize("NFC", text).translate(_MARK_WIDTH)
    parts, start, i = [], 0, 0
    while i < len(text):
        match = _ASCII_ARROW.match(text, i)
        name = unicodedata.name(text[i], "")
        # Common math aliases are handled by _visual_marks (e.g. >= and ≥).
        special = any(token in name for token in ("ARROW", "TRIANGLE", "OVERLAY", "ENCLOSING"))
        if match or special or (unicodedata.category(text[i]) == "Sm" and not _MARK.match(text, i)):
            preceding = text[start:i]
            end = match.end() if match else i+1
            parts.append((_numbers(preceding)[0], _visual_units(preceding)[0],
                          _visual_marks(preceding), text[i:end],
                          text[i-1:i] if name.startswith("COMBINING") else ""))
            i = start = end
        else:
            i += 1
    if parts:
        tail = text[start:]
        parts.append((_numbers(tail)[0], _visual_units(tail)[0], _visual_marks(tail), None))
    return parts


def _figure(run, side, uid):
    """Only a figure without a prior separable inventory may enter this route."""
    rows = {r["id"]: r for r in run.segments}
    cap, meta = rows.get(identifier(uid)), side["graphics"].get(uid)
    require(cap and cap["kind"] == "caption" and not cap.get("split_count") and meta
            and meta["graphic_body"] is False and meta["tier"] is None and meta["labels"] == []
            and meta["page"] == cap["page"] and meta["asset"] == cap["asset"]
            and [r["id"] for r in rows.values() if r.get("asset") == cap["asset"]] == [uid],
            "expected one unclassified GMHS figure; never downgrade Tier 1")
    page, = [p for p in side["pages"] if (p["chapter"], p["page"]) ==
             (cap["chapter"], cap["page"])]
    spec = page["figures"][uid]
    fields(spec, "bbox policy")
    require(spec["policy"] is None and spec["bbox"] == meta["graphic_bbox"]
            and page["boxes"][uid] == [cap["bbox"]], "wrong graphic policy or geometry")
    return cap, page, spec["bbox"]


def _check(row, rules):
    uid, en, vi = row["id"], row["text"], row["translation"]
    for text in (en, vi):
        plain(text, uid, 4096)
        require(not _TAG_LIKE.search(text) and SPLIT not in text, f"{uid}: plain text only")
    _retention(row, uid)
    require(_arrow_evidence(en) == _arrow_evidence(vi),
            f"{uid}: changed arrows, math glyphs or numeric anchors")
    require(_visual_marks(en) == _visual_marks(vi), f"{uid}: changed visual signs")
    scripts = "⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉"
    require([c for c in en if c in scripts] == [c for c in vi if c in scripts],
            f"{uid}: changed superscripts or subscripts")
    findings = check_text(en, vi, rules)
    require(all(f["severity"] == "warning" and f["code"] != "number_order" for f in findings),
            f"{uid}: resolve text, glossary or numeric error")
    return [dict(id=uid, **f) for f in findings]


def _align(cap, labels, translations, art, taken, rules, *, roles=_ROLES):
    require(isinstance(labels, list) and 1 <= len(labels) <= 512 and
            isinstance(translations, list) and len(labels) == len(translations),
            "require a complete, ordered bilingual inventory")
    rows = [dict(id=cap["id"], role="title", translation=cap["translation"])]
    findings = _check(cap, rules)
    for source, target in zip(labels, translations, strict=True):
        fields(source, "id role text_en bbox")
        fields(target, "id text_en text_vi")
        uid = identifier(source["id"])
        require(uid not in taken and source["role"] in roles and uid == target["id"] and
                source["text_en"] == target["text_en"], "duplicate, stale or reordered label")
        taken.add(uid)
        # Overlaps are allowed here because nothing paints over the source plate.
        _box(source["bbox"], art, uid)
        en, vi = source["text_en"], target["text_vi"]
        findings.extend(_check(dict(id=uid, kind="label", text=en, translation=vi), rules))
        rows.append(dict(id=uid, role="cell", translation=en + " : " + vi))
    return rows, findings


def _plan(page, art, cap, key_box, mode, tables):
    if mode == "original":
        # The extra key area must be measured and reviewed, not inferred from
        # apparent whitespace in a page missing its other sections.
        caption, uid = cap["bbox"], cap["id"]
        occupied = [f["bbox"] for k, f in page["figures"].items() if k != uid]
        occupied.extend(b for k, boxes in page["boxes"].items() if k != uid for b in boxes)
        occupied.extend(t["bbox"] for t in tables.values() if t["page"] == cap["page"])
        frame = [0, 0, *page["size"]]
        for box in occupied:
            _box(box, frame, "other content")
        for name, box in (("plate", art), ("caption", caption), ("key", key_box)):
            _reserve(box, frame, occupied, name)
        return page["size"], art, caption, key_box
    w, h = art[2]-art[0], art[3]-art[1]
    scale = min(1.0, 507/w, 460/h)
    left = (595 - scale*w)/2
    end = 50 + h*scale
    return ([595, 842], [left, 50, left+w*scale, end],
            [44, end+6, 551, end+76], [44, end+80, 551, 792])


def _readback(data, pin, size, box, image, lines):
    """Check actual placement, RGB, text and coordinates, not just producer claims."""
    from pypdf import PdfReader

    doc = PdfReader(BytesIO(data), strict=True)
    require(len(doc.pages) == 1 and doc.metadata.subject == pin, "wrong figure proof")
    page = doc.pages[0]
    require(not page.rotation and _near(page.mediabox, [0, 0, *size]), "wrong proof size")
    _readback_page(page, size, box, image, lines)


def _readback_page(page, size, box, image, lines):
    geometry = {"figures": {"plate": {"bbox": box}}, "size": size}
    # Both layouts pass their exact, already planned page rectangle.
    plates = [] if image is None else [{"id": "plate"}]
    _check_placement(page, geometry, plates, "original", 1, None)
    images = list(page.images)
    require(len(images) == len(plates), "wrong image count")
    if image is not None:
        actual = images[0].image
        require(actual.mode == "RGB" and actual.size == image.size
                and actual.tobytes() == image.tobytes(), "changed source pixels")
    pending = iter(lines)

    def check(text, cm, tm, _face, points):
        if text.strip():
            item = next(pending, None)
            require(item is not None and text.rstrip("\n") == item[0]
                    and _near(cm, [1, 0, 0, 1, 0, 0])
                    and _near(tm, [1, 0, 0, 1, item[1], item[2]])
                    and points == item[3], "proof text or coordinates changed")

    page.extract_text(visitor_text=check)
    require(next(pending, None) is None, "missing caption or key")


def _render(image, rows, plan, fonts, mode, pin):
    from reportlab.pdfgen.canvas import Canvas

    size, box, caption, key = plan
    out = BytesIO()
    c = Canvas(out, pagesize=size, invariant=1, pageCompression=1)
    c.setTitle("MedLoom | Tier 2 region | " + mode + " | UNREVIEWED")
    c.setSubject(pin)
    x, y, right, bottom = box
    c.drawInlineImage(image, x, size[1]-bottom, right-x, bottom-y)
    lines = []
    for i, row in enumerate(rows):
        if i in (0, 1):
            x, y, right, bottom = caption if i == 0 else key
        points, values = _lines(row, fonts, right-x, bottom-y)
        c.setFont(fonts["normal"], points)
        y += 2
        for value in values:
            at = (x+3, size[1]-y-points*1.15)
            lines.append((value, *at, points))
            c.drawString(*at, value)
            y += points*1.6
        y += 2
    c.save()
    data = out.getvalue()
    _readback(data, pin, size, box, image, lines)
    return data


def _same_crop(measured, claimed):
    """Only geometric coordinates may differ in their integer vs float encoding."""
    fields(claimed, " ".join(measured))
    for field in ("page_size_pt", "bbox_pt"):
        coords = claimed[field]
        if not (isinstance(coords, list) and all(type(v) in (int, float) for v in coords)
                and coords == measured[field]):
            return False
    return encode(dict(claimed, page_size_pt=measured["page_size_pt"],
                       bbox_pt=measured["bbox_pt"])) == encode(measured)


@dataclass(frozen=True)
class _Inputs:
    src: dict
    key: dict
    cap: dict
    page: dict
    tables: dict
    raw: bytes
    png: bytes
    rows: list
    fonts: dict
    facts: dict
    people: set


def _inputs(project, source_pdf, scope, expected, key, font, *, companion=False,
            blank_reference_links=False):
    """Shared classification, measured pixels, glossary and label inventory."""
    src = _pinned(scope, expected)
    space = "checked_no_key_space" if companion else "key_bbox checked_key_space"
    fields(src, f"schema figure tier policy reason crop {space} labels prepared_by reviewer "
           "observed_labels unresolved "
           "checked_inseparable checked_inventory checked_glossary "
           "assessment_sha256 glossary_sha256 key_sha256")
    version(src)
    plain(src["reason"], "source reason", 500)
    require(type(src["tier"]) is int and src["tier"] == 2 and src["policy"] in _EXCEPTIONS
            and type(src["observed_labels"]) is int and isinstance(src["labels"], list)
            and len(src["labels"]) == src["observed_labels"] and src["unresolved"] == []
            and all(src[k] is True for k in src if k.startswith("checked_")),
            "require explicit reviewed source classification, labels and key space")
    people = {_identity(src["prepared_by"]), _identity(src["reviewer"])}
    require(len(people) == 2, "independent source reviewer required")
    run = assess(project)
    origin = run.source.project.get("origin", {})
    require(not run.blocked and origin.get("format") == "gmhs-visual"
            and run.report["fingerprint"] == src["assessment_sha256"],
            "resolve QA or recheck changed GMHS assessment")
    side_raw = read(project.parent / "gmhs-visual.json")
    require(digest(side_raw) == origin["input_sha256"], "stale GMHS metadata")
    side = decode(side_raw)
    uid = src["figure"]
    cap, page, art = _figure(run, side, uid)
    glossary = read(project.parent / "GLOSSARY.md")
    rules, rules_sha = load_rules(project.parent, run.source.project)
    require(glossary.decode("utf-8-sig").strip() and b"\0" not in glossary and
            digest(glossary) == src["glossary_sha256"] and rules_sha == run.report["inputs"]["rules"],
            "missing or stale glossary")
    crop = src["crop"]
    require(isinstance(crop, dict), "missing crop receipt")
    raw = read(source_pdf, 256*1024*1024)
    if blank_reference_links:
        from .source_reference_crop import capture_blank_links

        require(companion, "blank appearance links are for immutable references only")
        png, measured = capture_blank_links(raw, crop.get("source_pdf_sha256"),
                                            cap["page"], art, crop.get("dpi"))
    else:
        png, measured = capture(raw, crop.get("source_pdf_sha256"), cap["page"],
                                art, crop.get("dpi"), allow_outside_links="outside_links" in crop)
    require(_same_crop(measured, crop) and _near(measured["page_size_pt"], page["size"])
            and png == run.source.assets[cap["asset"]], "wrong receipt or changed source plate")
    target = _pinned(key, src["key_sha256"])
    fields(target, "schema figure labels")
    version(target)
    require(target["figure"] == uid, "key belongs to another figure")
    roles = _ROLES + ("title", "key", "statement") if companion else _ROLES
    rows, warnings = _align(cap, src["labels"], target["labels"],
                            art, {r["id"] for r in run.segments}, rules, roles=roles)
    known = {w["code"] for w in warnings if w["id"] == uid}
    warnings.extend(f for f in run.report["findings"] if f.get("id") == uid and f["code"] not in known)
    ttf = read(font, 16*1024*1024)
    names = _font_names({"normal": ttf})
    facts = dict(schema=1, purpose="tier2_region_only", figure=uid, crop=measured,
                 printed=side["book_pages"][str(cap["page"])], policy=src["policy"],
                 placement="side_key", chapter=cap["chapter"], source=run.source.fingerprint,
                 source_review_sha256=expected, assessment_sha256=src["assessment_sha256"],
                 key_sha256=src["key_sha256"], glossary_sha256=src["glossary_sha256"],
                 rules_sha256=rules_sha, font_sha256=digest(ttf), warnings=warnings,
                 label_ids=[r["id"] for r in rows[1:]])
    return _Inputs(src, target, cap, page, side["tables"], raw, png, rows, names, facts, people)


def build(project, source_pdf, scope, expected, key, font, out, review=None, review_pin=None):
    """Regenerate before comparing an independently pinned appearance review."""
    from PIL import Image

    require((review is None) == (review_pin is None), "supply review and SHA together")
    state = _inputs(project, source_pdf, scope, expected, key, font)
    facts, rows = state.facts, state.rows
    measured = facts["crop"]
    art = measured["bbox_pt"]
    pin = fingerprint(facts)
    files, proofs = {}, {}
    with Image.open(BytesIO(state.png), formats=("PNG",)) as image:
        for mode in _MODES:
            plan = _plan(state.page, art, state.cap, state.src["key_bbox"], mode, state.tables)
            if mode == "original" and "outside_links" in measured:
                for box in plan[2:]:  # Caption and key are protected too.
                    require_clear_of_links(box, measured["outside_links"])
            data = _render(image, rows, plan, state.fonts, mode, pin)
            files[f"tier2-{mode}.pdf"] = data
            proofs[mode] = dict(sha256=digest(data), page_size=plan[0], art=plan[1],
                                caption=plan[2], key=plan[3])
    accepted = review is not None
    form = dict(**facts, proofs=proofs, reviewer="", unresolved=[], checked_warnings=accepted,
                checked={mode: {r["id"]: accepted for r in rows} for mode in _MODES},
                checked_unchanged_art=dict.fromkeys(_MODES, accepted))
    if accepted:
        signed = _pinned(review, review_pin)
        fields(signed, " ".join(form))
        require(_identity(signed["reviewer"]) not in state.people, "independent appearance review required")
        form["reviewer"] = signed["reviewer"]
        require(encode(signed) == encode(form), "incomplete or stale appearance review")
        for name, data in files.items():
            require(read(review.parent/name, 128*1024*1024) == data, "reviewed PDF changed")
    receipt = dict(**facts, proofs=proofs, visual_review_sha256=review_pin, book_approved=False,
                   status="region_checked" if accepted else "needs_visual_review")
    files.update({"tier2-review.json": encode(form), "tier2-receipt.json": encode(receipt)})
    with publish(out) as stage:
        write_files(stage, files)
    return receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    for name in ("source-pdf", "scope", "key", "font", "out"):
        cli.add_argument("--"+name, required=True, type=Path)
    cli.add_argument("--expected", required=True)
    cli.add_argument("--review", type=Path)
    cli.add_argument("--review-pin")
    try:
        receipt = build(**vars(cli.parse_args(argv)))
    except (ValueError, OSError, ImportError, KeyError, TypeError, IndexError) as exc:
        print("tier2_key: held:", exc, file=sys.stderr)
        return 2
    print(receipt["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
