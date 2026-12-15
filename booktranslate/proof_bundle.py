"""Join a measured GMHS batch to two reviewed proofs, offline and fail-closed."""
from __future__ import annotations

import argparse
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
from struct import pack
import sys
import unicodedata

from .export import proof_files, release_files, verify
from .pipeline import assess, INLINE
from .render_proofs import render
from .storage import decode, digest, encode, fields, publish, read, require, write_files
from .visual import _identity, _retention, visual


def coverage(run, project: Path, plan: dict) -> dict:
    """Candidate for external reconciliation; importing alone is not a source census."""
    require(not run.blocked, "resolve text QA before making proofs")
    origin = run.source.project.get("origin", {})
    require(origin.get("format") == "gmhs-visual", "expected a measured GMHS visual batch")
    raw = read(project.parent / "gmhs-visual.json")
    require(digest(raw) == origin["input_sha256"], "intake metadata changed")
    meta = decode(raw)
    records = defaultdict(list)
    seen = set()
    for row in run.segments:
        sid, kind = row["id"], row["kind"]
        key = (row["chapter"], row["page"])
        records[key].append(dict(id=sid, kind=kind, fragments=1 + row.get("split_count", 0)))
        if kind in {"label", "caption", "table_cell"}:
            _retention(row, sid)
        if kind == "caption":
            require(row.get("asset") and row["asset"] not in seen, "missing or shared plate")
            seen.add(row["asset"])
    require(seen == run.source.assets.keys(), "missing or unrepresented asset")
    require(isinstance(plan, dict) and isinstance(plan.get("pages"), list), "missing measured pages")
    locators = []
    for p, (key, entries) in zip(plan["pages"], records.items(), strict=True):
        chapter, number = key
        require(isinstance(p, dict) and p.get("chapter") == chapter
                and type(p.get("page")) is int and p["page"] == number,
                "source coverage out of order")
        require(isinstance(p.get("boxes"), dict) and isinstance(p.get("figures"), dict),
                "invalid coverage geometry")
        locators.append(dict(chapter=chapter, source_page=number,
                             printed=meta["book_pages"][str(number)], items=entries))
    locations = {p["page"]: p for p in plan["pages"]}
    for row in run.segments:
        if row["kind"] == "table_cell":
            table = meta["tables"][row["table"]]
            geom = locations[row["page"]]
            rects = geom["boxes"].get(row["id"])
            require(isinstance(rects, list) and len(rects) == 1
                    and isinstance(rects[0], list) and len(rects[0]) == 4,
                    "missing measured cell")
            a, b, c, d = table["bbox"]
            x, y, r, t = rects[0]
            require(all(type(z) in (int, float) for z in rects[0])
                    and a <= x < r <= c and b <= y < t <= d, "cell outside source table")
    return dict(schema=1, source_fingerprint=run.source.fingerprint,
                batch_sha256=meta["batch_sha256"], source_layout_sha256=meta["layout_sha256"],
                rules_sha256=run.report["inputs"]["rules"],
                glossary_sha256=digest(read(project.parent / "GLOSSARY.md")),
                measured_layout_sha256=digest(encode(plan)), pages=locators,
                assets={k: digest(v) for k, v in run.source.assets.items()})


def _compact(text):
    return "".join(unicodedata.normalize("NFC", text).split())


def _page_text(rows, figures, mode, raster=None):
    # Current renderer paints original text frames first, then on-plate
    # labels. Reflow paints each graphic's labels before its caption.
    # Reviewed rasters already contain their labels; no second text layer.
    labels = defaultdict(list)
    for row in rows:
        if row["kind"] == "label":
            labels[row["asset"]].append(row)
    on_plate = {uid for fig in figures.values() for uid, how in fig["labels"].items()
                if how == "on_plate"}
    result, tail = [], []
    for row in rows:
        if row["kind"] == "label":
            if mode == "original" and row["id"] not in on_plate:
                result.append(row["text"] + " : " + row["translation"])
            continue
        attached = labels[row["asset"]] if row["id"] in figures else []
        for child in attached:
            if child["id"] in on_plate and raster is None:
                (result if mode == "reflow" else tail).append(child["translation"])
        result.append(row["translation"])
        if mode == "reflow":
            result.extend(label["text"] + " : " + label["translation"]
                          for label in attached if label["id"] not in on_plate)
    return _compact("".join(INLINE.sub("", t) for t in result + tail))


def _check_placement(page, geometry, rows, mode, num, reflow_slots):
    """Check actual plate matrices, not only image stream dimensions."""
    identity, stack, matrices = (1., 1., 0., 0.), [], []
    state = identity
    for args, op in page.get_contents().operations:
        if op == b"q":
            stack.append(state)
        elif op == b"Q":
            require(stack, "unbalanced proof state")
            state = stack.pop()
        elif op == b"cm":
            a, b, c, d, x, y = map(float, args)
            require(b == c == 0 and a > 0 and d > 0, "unsupported proof transform")
            sx, sy, tx, ty = state
            state = a*sx, d*sy, x*sx+tx, y*sy+ty
        elif op == b"INLINE IMAGE":
            matrices.append(state)
        elif op == b"Do":
            raise ValueError("unexpected external plate reference")
    require(not stack and len(matrices) == len(rows), "plate count differs")
    for row, (w, h, x, y) in zip(rows, matrices, strict=True):
        left, top, right, bottom = geometry["figures"][row["id"]]["bbox"]
        width, height = right - left, bottom - top
        if mode == "original":
            expected = (width, height, left, geometry["size"][1] - bottom)
        else:
            scale = min(1., 507 / width)
            require(reflow_slots is not None and row["id"] in reflow_slots,
                    "missing reflow plate slot")
            slot_page, sx, sy, sw, sh = reflow_slots[row["id"]]
            require(slot_page == num, "reflow plate page differs")
            require((sw, sh, sx) == (width * scale, height * scale, (595 - width * scale) / 2),
                    "reflow slot differs from measured layout")
            expected = (sw, sh, sx, 842 - sy - sh)
            require(49.99 <= y and y + h <= 792.01, "plate outside reflow content")
        require(all(abs(a - b) < .01 for a, b in zip((w, h, x, y), expected)),
                "actual plate geometry differs")


def _readback(root: Path, run, plan: dict, mask: dict | None, audit: dict, raster=None,
              *, reflow_slots=None) -> dict:
    """Only open local renderer output; no arbitrary PDF inputs."""
    from PIL import Image
    from pypdf import PdfReader

    pages = {(p["chapter"], p["page"]): p for p in plan["pages"]}
    figures = audit["figures"]
    require(audit["fingerprint"] == run.report["fingerprint"], "input changed during render")
    require(audit["segments"].keys() == {s["id"] for s in run.segments}, "lost segment in output")
    results = {}
    for mode in ("original", "reflow"):
        raw = read(root / (mode + ".pdf"), 256 * 1024 * 1024)
        require(digest(raw) == audit[mode + "_sha256"], "PDF hash changed")
        doc = PdfReader(BytesIO(raw), strict=True)
        require(doc.metadata.subject == audit["fingerprint"], "PDF source fingerprint differs")
        if raster is not None:
            require(doc.metadata.get("/Keywords") == "medloom-mask-review-sha256:" + raster.pin,
                    "wrong raster review pin in PDF")
        expected = len(pages) if mode == "original" else audit["reflow_page_count"]
        require(len(doc.pages) == expected, "actual PDF page count differs")
        linked = defaultdict(list)
        for row in run.segments:
            loc = audit["segments"][row["id"]][mode]
            require(len(loc) == 1 and type(loc[0]) is int and 1 <= loc[0] <= expected,
                    "unmapped segment or unsupported multi-page placement")
            linked[loc[0]].append(row)
        mapped = []
        for num, page in enumerate(doc.pages, 1):
            group = linked[num]
            keys = {(r["chapter"], r["page"]) for r in group}
            require(len(keys) == 1, "blank output or ambiguous source page")
            key = keys.pop()
            geometry = pages[key]
            if not mapped or mapped[-1] != key:
                mapped.append(key)
            w, h = geometry["size"] if mode == "original" else [595, 842]
            require(not page.rotation and abs(float(page.mediabox.width) - w) < .01
                    and abs(float(page.mediabox.height) - h) < .01, "wrong output page geometry")
            prefix = f"MEDLOOM/PROOF{key[1]}{num}" if mode == "reflow" else ""
            require(_compact(page.extract_text()) == prefix + _page_text(group, figures, mode, raster),
                    f"{mode} page {num}: extracted text/order differs; inspect page")
            expected_plates = [r for r in group if r["id"] in figures]
            _check_placement(page, geometry, expected_plates, mode, num, reflow_slots)
            images = list(page.images)
            require(len(images) == len(expected_plates), f"{mode} page {num}: image count differs")
            for row, actual in zip(expected_plates, images, strict=True):
                uid = row["id"]
                rendered = actual.image.convert("RGB")
                with Image.open(BytesIO(run.source.assets[row["asset"]])) as src:
                    require(rendered.size == src.size, f"{uid}: plate dimensions changed")
                    if raster is not None and figures[uid]["policy"] == "tier1":
                        raster.verify(uid, src, rendered)
                    elif figures[uid]["policy"] == "tier1":
                        require(mask is not None, f"{uid}: missing ink review")
                        actual_hash = digest(pack(">II", *rendered.size) + rendered.tobytes())
                        require(actual_hash == mask["figures"][uid]["cleaned_pixels_sha256"],
                                f"{uid}: pixels differ from reviewed mask")
                    else:
                        require(rendered.tobytes() == src.convert("RGB").tobytes(),
                                f"{uid}: preserved image changed")
        require(mapped == list(pages), f"{mode}: source pages not in order")
        results[mode] = len(doc.pages)
    return results


def _pinned(path, pin):
    raw = read(path)
    require(digest(raw) == pin, "file differs from independent SHA")
    value = decode(raw)
    require(isinstance(value, dict), "expected a review object")
    return value


def build(project, layout, fonts, out, scope, expected, masks=None,
          editorial=None, editorial_pin=None, review=None, visual_pin=None,
          label_reviews=None, label_pin=None, *, vector_source=None, vector_pin=None):
    """Build an unsigned preview or regenerate both proofs before a sealed export."""
    require((label_reviews is None) == (label_pin is None) and not (label_reviews and masks),
            "pair --label-reviews and --label-pin instead of --mask-reviews")
    decision = (editorial, editorial_pin, review, visual_pin)
    signing = any(x is not None for x in decision)
    if vector_source is not None or vector_pin is not None:
        require(vector_source is not None and vector_pin and label_reviews is not None,
                "pair --vector-source and --vector-pin with --label-reviews and --label-pin")
        require(not signing, "vector proofs require separate final review; proof only")
    require(not signing or all(decision), "need both reviews and independent SHA values")
    run = assess(project)
    plan = decode(read(layout))
    trusted = _pinned(scope, expected)
    fields(trusted, "inventory prepared_by reviewer checked_against_source checked_glossary")
    require(encode(trusted["inventory"]) == encode(coverage(run, project, plan)),
            "source census differs")
    author = _identity(trusted["prepared_by"])
    require(trusted["checked_against_source"] is True and trusted["checked_glossary"] is True
            and author != _identity(trusted["reviewer"]),
            "reconcile the complete inventory with the source independently")
    form = _pinned(review, visual_pin) if signing else None
    book = _pinned(editorial, editorial_pin) if signing else None
    if signing:
        require(author == _identity(form.get("prepared_by")), "source and layout preparers differ")
    with publish(out) as stage:
        proof = stage / "proofs"
        raster = None
        reflow_slots = {}  # Ephemeral: no changes to the pinned audit or receipt formats.
        if label_reviews is None:
            audit = render(project, layout, fonts, proof, masks, reflow_slots=reflow_slots)
        else:
            from .mask_proofs import render_reviewed
            audit, raster = render_reviewed(project, run, plan, digest(read(layout)), fonts,
                                            proof, expected, author, label_reviews, label_pin,
                                            reflow_slots=reflow_slots, vector_source=vector_source,
                                            vector_pin=vector_pin)
        require(digest(read(layout)) == audit["layout_sha256"]
                and encode(plan) == encode(decode(read(layout))), "measured plan changed")
        mask = decode(read(proof / "mask-reviews.json")) if masks else None
        if mask:
            require(_identity(mask["prepared_by"]) == author,
                    "mask and layout preparers differ")
        result = _readback(proof, run, plan, mask, audit, raster, reflow_slots=reflow_slots)
        # Both reviewers sign the same reconciled scope and the actual proof bytes.
        # Only after checking the signed envelope may v1 consume its unchanged schema.
        binding = dict(coverage_sha256=expected, glossary_sha256=trusted["inventory"]["glossary_sha256"],
                       original_sha256=audit["original_sha256"], reflow_sha256=audit["reflow_sha256"],
                       audit_sha256=digest(read(proof / "layout-audit.json")))
        if raster is not None:
            binding["label_reviews_sha256"] = label_pin
        if vector_source is not None:
            require(raster.vectors and digest(read(vector_source, 256 * 1024 * 1024)) == vector_pin,
                    "vector proof evidence missing or source changed")
            binding["vector_proofs"] = dict(source_pdf_sha256=vector_pin, figures=raster.vectors)
        core_path = core_pin = None
        if signing:
            for signed in (book, form):
                require(signed.pop("bundle_scope", None) == binding, "stale bundle review scope")
            run.require_approval(book)
            require(_identity(book["reviewer"]) not in {author, _identity(form.get("reviewer"))},
                    "independent editorial decision required")
            raw = encode(form)
            core_path, core_pin = stage / "visual-core.json", digest(raw)
            write_files(stage, {core_path.name: raw})
        evidence = visual(project, proof / "reflow.pdf", proof / "original.pdf", stage / "visual",
                          proof / "layout-audit.json", core_path, core_pin)
        require(assess(project).report == run.report and
                digest(read(project.parent / "GLOSSARY.md")) == trusted["inventory"]["glossary_sha256"],
                "project or glossary changed during checks")
        summary = dict(schema=1, fingerprint=run.report["fingerprint"], **binding,
                       status="needs_independent_reviews", pages=result, segments=len(run.segments),
                       assets=len(run.source.assets), visual_status=evidence["status"])
        if signing:
            require(evidence["status"] == "visual_evidence_recorded", "unconfirmed visual checks")
            files = release_files(run, book)
            target = stage / "v1"
            write_files(target, files)
            sha = verify(target, digest(files["receipt.json"]))
            summary.update(status="local_reviews_recorded", editorial_sha256=editorial_pin,
                           visual_sha256=visual_pin, v1_receipt_sha256=sha)
        else:
            draft = proof_files(run)
            draft["review.json"] = encode(dict(run.decision(), bundle_scope=binding))
            write_files(stage / "editorial", draft)
            candidate = stage / "visual/visual-review.json"
            scoped = encode(dict(decode(read(candidate)), bundle_scope=binding))
            require(len(scoped) <= 32 * 1024 * 1024, "split the visual review into smaller batches")
            candidate.write_bytes(scoped)
        write_files(stage, {"summary.json": encode(summary)})
    return summary


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("--layout", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--census-only", action="store_true")
    for key in ("coverage", "font", "italic", "bold", "bold-italic", "mask-reviews",
                "editorial", "review", "label-reviews", "vector-source"):
        cli.add_argument("--" + key, type=Path)
    for key in ("expected", "editorial-pin", "visual-pin", "label-pin", "vector-pin"):
        cli.add_argument("--" + key)
    args = cli.parse_args(argv)
    try:
        fonts = {"normal": args.font, "italic": args.italic,
                 "bold": args.bold, "boldItalic": args.bold_italic}
        if args.census_only:
            require(not any(fonts.values()) and not any((args.coverage, args.expected,
                    args.mask_reviews, args.editorial, args.editorial_pin, args.review,
                    args.visual_pin, args.label_reviews, args.label_pin, args.vector_source, args.vector_pin)),
                    "census only accepts project, layout and out")
            inventory = coverage(assess(args.project), args.project, decode(read(args.layout)))
            snapshot = dict(inventory=inventory, prepared_by="", reviewer="",
                            checked_against_source=False, checked_glossary=False)
            with publish(args.out) as stage:
                write_files(stage, {"candidate.json": encode(snapshot)})
            result = dict(status="needs_source_reconciliation", pages=len(inventory["pages"]))
        else:
            require(args.font and args.coverage and args.expected,
                    "need font and independently reconciled coverage with SHA")
            result = build(args.project, args.layout, {k: v for k, v in fonts.items() if v}, args.out,
                           args.coverage, args.expected, args.mask_reviews,
                           args.editorial, args.editorial_pin, args.review, args.visual_pin,
                           args.label_reviews, args.label_pin,
                           vector_source=args.vector_source, vector_pin=args.vector_pin)
    except (ValueError, ImportError, OSError, OverflowError, RecursionError, TypeError, KeyError,
            AttributeError, IndexError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        print("proof_bundle: held: " + detail, file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
