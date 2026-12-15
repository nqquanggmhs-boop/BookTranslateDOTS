"""Proof only: one measured vector plate then one inseparable plate on the same page."""
from __future__ import annotations

import argparse
from math import ceil, floor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .label_masks import _pixels
from .page_compose import _compose, _near_size, _pdf, _reserve_reflow
from .proof_bundle import _check_placement, _pinned, build as preview
from .proof_layout import _reserve
from .render_proofs import _font_names
from .storage import decode, digest, encode, fingerprint, publish, read, require, write_files
from .table_proofs import _near
from .tier2_key import build as region
from .tier2_pages import _key_panel, _objects, _source_space
from .visual import _identity

_MODES = ("original", "reflow")
_LIMIT = 256 * 1024 * 1024


def _inventory(inv, plan, audit, checked, summary):
    uid, crop = checked["figure"], checked["crop"]
    require(checked["purpose"] == "tier2_region_only" and checked["status"] == "region_checked"
            and checked["visual_review_sha256"] and checked["label_ids"] and
            checked["source"] == inv["source_fingerprint"] and
            checked["assessment_sha256"] == audit["fingerprint"] == summary["fingerprint"] and
            checked["glossary_sha256"] == inv["glossary_sha256"] and
            checked["rules_sha256"] == inv["rules_sha256"] and
            checked["font_sha256"] == audit["fonts"]["normal"], "different source or review")
    proof = summary["vector_proofs"]
    require(len(proof["figures"]) == 1 and proof["source_pdf_sha256"] == crop["source_pdf_sha256"],
            "one vector proof from the same PDF required")
    (vector, facts), = proof["figures"].items()
    png = facts["png_sha256"]["original.png"]
    require(uid != vector and facts["labels"] and facts["pdf_page"] == crop["pdf_page"] and
            audit["figures"] == {
                uid: dict(policy=checked["policy"], labels={}, asset_sha256=crop["png_sha256"]),
                vector: dict(policy="tier1", labels=dict.fromkeys(facts["labels"], "on_plate"),
                             asset_sha256=png)} and
            len(inv["assets"]) == len(set(inv["assets"].values())) == 2 and
            set(inv["assets"].values()) == {crop["png_sha256"], png},
            "expect exactly one vector and one inseparable figure on the same source page")
    for key in ("source_page", "printed"):
        pages = [p[key] for p in inv["pages"]]
        require(all(type(n) is int and n > 0 for n in pages) and pages == sorted(set(pages)),
                "missing or unordered page identifiers")
    (i, loc), = ((i, p) for i, p in enumerate(inv["pages"]) if p["source_page"] == crop["pdf_page"])
    page = plan["pages"][i]
    require(loc["chapter"] == page["chapter"] == checked["chapter"] and
            loc["printed"] == checked["printed"] and page["page"] == crop["pdf_page"] and
            page["size"] == crop["page_size_pt"] and
            page["figures"][uid]["bbox"] == crop["bbox_pt"] and
            page["figures"][vector]["bbox"] == facts["bbox_pt"] and
            page["boxes"][uid] == [checked["proofs"]["original"]["caption"]],
            "different source page, plate or caption")
    ids = [row["id"] for row in loc["items"]]
    require([v for v in ids if v in audit["figures"]] == [vector, uid] and ids[-1] == uid,
            "hold: interleaved bilingual key")
    target = audit["segments"][uid]
    require(target["original"] == [i+1] and len(target["reflow"]) == 1 and
            all(audit["segments"][v] == target for v in ids), "hold: split page")
    occupied = [b for boxes in page["boxes"].values() for b in boxes]
    occupied.extend(f["bbox"] for f in page["figures"].values())
    _reserve(checked["proofs"]["original"]["key"], [0, 0, *page["size"]], occupied, "original key")
    return (vector, uid), {m: target[m][0] for m in _MODES}


def _slots(base, index, mode, clip, vector, plate):
    objects = list(_objects(base, index))
    images = [box for image, box in objects if image]
    require(len(images) == 2, "expected two baseline images")
    if mode == "original":
        require(_near(images[0], vector["bbox_pt"]) and _near(images[1], plate["art"]),
                "moved original art")
        return [vector["bbox_pt"], plate["art"]], list(clip)
    # #41 has already matched both matrices to independent reserve() slots.
    bottom = max(b for _, (x, y, r, b) in objects if not (x >= 540 and 807 <= y < b <= 822))
    top = ceil(bottom)+8
    _reserve_reflow(base, index, top)
    dy = top - floor(clip[1])
    target = [clip[0], clip[1]+dy, clip[2], clip[3]+dy]
    require(target[3] <= 792, "hold: no remaining reflow space for complete key")
    return images, target


def _check_result(data, binding, scope, mode, lines, shift):
    doc = _pdf(data)
    slot, checked, summary = scope["placements"][mode], scope["region"], scope["base"]
    crop = checked["crop"]
    size = checked["proofs"][mode]["page_size"]
    page = doc.pages[slot["page"]-1]
    require(doc.metadata.subject == binding and len(doc.pages) == summary["pages"][mode] and
            doc.metadata.get("/Keywords") == "medloom-mask-review-sha256:"+summary["label_reviews_sha256"],
            "wrong combined scope or label pin")
    _near_size(page, size)
    ids = scope["order"]
    geometry = dict(size=size, figures={uid: dict(bbox=slot["art"][uid]) for uid in ids})
    _check_placement(page, geometry, [{"id": v} for v in ids], "original", slot["page"], None)
    vector, original = [im.image for im in page.images]
    facts = summary["vector_proofs"]["figures"][ids[0]]
    require(vector.mode == "RGB" and _pixels(vector) == facts["candidate_pixels_sha256"],
            "changed reviewed vector RGB")
    require(original.mode == "RGB" and list(original.size) == crop["size_px"] and
            digest(original.tobytes()) == crop["rgb_sha256"], "changed inseparable plate RGB")
    actual = []

    def inspect(text, cm, tm, _font, points):
        if text.strip():
            actual.append((text.rstrip("\n"), cm, tm, points))

    page.extract_text(visitor_text=inspect)
    require(lines and len(lines) == slot["lines"], "missing key")
    for (text, cm, tm, size_pt), (line, x, y, pt) in zip(actual[-len(lines):], lines, strict=True):
        require(text == line and size_pt == pt and _near(cm, [1, 0, 0, 1, 0, -shift]) and
                _near(tm, [1, 0, 0, 1, x, y]), "key order, size or position differs")


def build(project, source_pdf, scope, expected, key, font, out, review, review_pin,
          layout, coverage, coverage_pin, *, label_reviews, label_pin):
    require(review and review_pin and coverage and coverage_pin and label_reviews and label_pin,
            "need independent region, census and vector reviews")
    source = _pinned(scope, expected)
    census = _pinned(coverage, coverage_pin)
    require(_identity(source["prepared_by"]) == _identity(census["prepared_by"]),
            "different preparers for source and coverage")
    labels = _pinned(key, source["key_sha256"])["labels"]
    with TemporaryDirectory(prefix="medloom-hybrid-") as tmp:
        root = Path(tmp).resolve()
        checked = region(project, source_pdf, scope, expected, key, font, root/"region",
                         review, review_pin)
        pin = checked["crop"]["source_pdf_sha256"]
        summary = preview(project, layout, {"normal": font}, root/"base", coverage, coverage_pin,
                          label_reviews=label_reviews, label_pin=label_pin,
                          vector_source=source_pdf, vector_pin=pin)
        plan = decode(read(layout))
        raw_audit = read(root/"base"/"proofs"/"layout-audit.json")
        inv = census["inventory"]
        require(fingerprint(plan) == inv["measured_layout_sha256"] and
                digest(raw_audit) == summary["audit_sha256"] and
                checked["label_ids"] == [row["id"] for row in labels], "stale plan, audit or key")
        audit = decode(raw_audit)
        ids, pages = _inventory(inv, plan, audit, checked, summary)
        blank = _source_space(read(source_pdf, _LIMIT), plan, checked)
        font_raw = read(font, 16*1024*1024)
        require(digest(font_raw) == checked["font_sha256"], "different key font")
        fonts = _font_names({"normal": font_raw})
        facts = dict(schema=1, purpose="hybrid_full_page_preview", region=checked,
                     coverage_sha256=coverage_pin, source_pages=inv["pages"], base=summary,
                     source_key_space_rgb_sha256=blank, placements={}, assets=inv["assets"],
                     order=list(ids), segments=audit["segments"])
        pending = {}
        for mode in _MODES:
            proof = checked["proofs"][mode]
            reviewed = read(root/"region"/f"tier2-{mode}.pdf", _LIMIT)
            require(digest(reviewed) == proof["sha256"], "changed reviewed region")
            layer, lines, clip = _key_panel(labels, fonts, proof, mode, reviewed)
            base = read(root/"base"/"proofs"/(mode+".pdf"), _LIMIT)
            art, target = _slots(base, pages[mode]-1, mode, clip,
                                 summary["vector_proofs"]["figures"][ids[0]], proof)
            facts["placements"][mode] = dict(page=pages[mode], art=dict(zip(ids, art, strict=True)),
                                              key=target, lines=len(lines), layer_sha256=digest(layer))
            pending[mode] = base, layer, clip, target, lines
        binding = fingerprint(facts)
        files = {}
        for mode, (base, layer, clip, target, lines) in pending.items():
            size = checked["proofs"][mode]["page_size"]
            data = _compose(base, layer, summary[mode+"_sha256"], digest(layer), pages[mode]-1,
                            clip, target, size, binding)
            _check_result(data, binding, facts, mode, lines, target[1]-clip[1])
            files[mode+".pdf"] = data
        receipt = dict(scope=facts, scope_sha256=binding, status="needs_combined_visual_review",
                       outputs={k:digest(v) for k,v in files.items()}, reviewed=False,
                       authorizes_v1=False, clinical_approval=False, book_approved=False)
        files["hybrid-pages-audit.json"] = encode(receipt)
        with publish(out) as stage:
            write_files(stage, files)
        return receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    for name in ("source-pdf", "scope", "key", "font", "out", "review", "layout", "coverage",
                 "label-reviews"):
        cli.add_argument("--"+name, type=Path, required=True)
    for name in ("expected", "review-pin", "coverage-pin", "label-pin"):
        cli.add_argument("--"+name, required=True)
    try:
        result = build(**vars(cli.parse_args(argv)))
    except (ValueError, OSError, ImportError, KeyError, TypeError, IndexError,
            RecursionError, OverflowError) as exc:
        print("hybrid_pages: held:", exc, file=sys.stderr)
        return 2
    print(result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
