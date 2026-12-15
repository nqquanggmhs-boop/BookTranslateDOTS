"""Replay a mixed chapter census without publishing a composite or approval."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import proof_bundle, tier2_companion
from .chapter_preflight import PDF_LIMIT, _regions, check_source
from .final_review import _named
from .import_gmhs import _records
from .pipeline import assess
from .storage import (decode, digest, encode, fields, identifier, no_links, publish,
                      read, require, version, write_files)

_PINS = "source_review_sha256 key_sha256 content_sha256 appearance_sha256"
_FIELDS = "id route source_language label_ids"


def _tally(run, plan, source, inventory, request, scope, expected, chapter, first, last):
    fields(request, "schema chapter coverage_sha256 source_pdf_sha256 rules_sha256 glossary_sha256 "
                    "prepared_by reviewer checked_against_source unresolved pages")
    version(request)
    author, reviewer = _named(request["prepared_by"]), _named(request["reviewer"])
    require(author == _named(scope["prepared_by"]) and reviewer != author and
            request["checked_against_source"] is True and request["unresolved"] == [],
            "need a distinct chapter source reviewer")
    require(request["coverage_sha256"] == expected and all(
        request[k] == inventory[k] for k in ("rules_sha256", "glossary_sha256")),
        "stale chapter coverage or glossary")
    fields(source, "chapter_slug pages")
    pages = _records(request["pages"])
    require(identifier(chapter) == source["chapter_slug"] == request["chapter"] and
            1 <= first <= last and last - first + 1 == len(pages), "wrong chapter range")
    planned, archival = set(), {}
    used = {row["id"].casefold() for row in run.segments}
    require(len(used) == len(run.segments), "ambiguous chapter item IDs")
    groups = {}
    for row in run.segments:
        groups.setdefault(row["page"], []).append(row)
    last_printed = 0
    for n, declared, mapped, candidate, measured in zip(range(first, last + 1), pages,
            _records(source["pages"]), inventory["pages"], plan["pages"], strict=True):
        fields(declared, "source_page printed route ids figures")
        fields(mapped, "page_num_1based book_page width height regions", "page_index")
        printed = candidate["printed"]
        require(type(printed) is int and printed > last_printed and
                candidate["chapter"] == chapter and encode(
            [declared["source_page"], mapped["page_num_1based"], candidate["source_page"],
             mapped.get("page_index", n - 1), declared["printed"], mapped["book_page"]]
        ) == encode([n, n, n, n - 1, printed, printed]), "wrong page or folio")
        last_printed = printed
        require(measured["size"] == [mapped["width"], mapped["height"]] and
                declared["ids"] == [i["id"] for i in candidate["items"]], "wrong ordered census")
        caps = [row for row in groups[n] if row["kind"] == "caption"]
        page_detached = set()
        for cap, figure in zip(caps, _records(declared["figures"]), strict=True):
            uid = cap["id"]
            require(uid == figure["id"] and uid.casefold() not in planned and
                    figure["source_language"] == "en", "wrong figure order, ID or source language")
            planned.add(uid.casefold())
            spec = measured["figures"][uid]
            labels = figure["label_ids"]
            require(isinstance(labels, list) and labels, "missing figure label census")
            if figure["route"] == "detached":
                fields(figure, _FIELDS + " " + _PINS)
                for label in labels:
                    key = identifier(label).casefold()
                    require(key not in used, "duplicate detached label")
                    used.add(key)
                page_detached.add(uid)
                archival[uid] = (figure, n, printed, spec)
            else:
                fields(figure, _FIELDS)
                require(figure["route"] == spec["policy"] == "tier1" and labels == [
                    row["id"] for row in groups[n]
                    if row.get("asset") == cap["asset"] and row["kind"] == "label"],
                    "unreviewed or incorrect in-place route")
        require(declared["route"] == ("detached" if page_detached else "standard"), "wrong page route")
        _regions(mapped["regions"], groups[n], measured, detached=page_detached)
    require(0 < len(archival) < len(planned), "mixed chapter needs both figure routes")
    return groups, archival


def _replay(args, uid, witness, tmp, request, baseline, inventory):
    claim, page, printed, spec = witness
    here = args.companions / uid
    proofs = here / "proofs"
    preview_receipt = proofs / "companion-receipt.json"
    preview_pin = digest(read(preview_receipt))
    source = here / "source-review.json"
    key = here / "key.json"
    require(digest(read(key)) == claim["key_sha256"], "wrong detached key")
    reviews = {role: (here / (role + ".json"), claim[role + "_sha256"])
               for role in ("content", "appearance")}
    result = tier2_companion.build(args.project, args.source_pdf, source,
                                  claim["source_review_sha256"], key, args.font, tmp,
                                  proofs=proofs, reviews=reviews)
    evidence = result["scope"]
    crop = evidence["crop"]
    require(result["status"] == "technical_evidence_recorded" and
            evidence["purpose"] == "tier2_detached_figure_only" and
            evidence["same_page_vi"] is evidence["full_page_proof"] is False and
            evidence["chapter"] == args.chapter and evidence["figure"] == uid and
            evidence["printed"] == printed and evidence["policy"] == spec["policy"] and
            evidence["label_ids"] == claim["label_ids"] and evidence["key_sha256"] == claim["key_sha256"] and
            evidence["assessment_sha256"] == baseline["fingerprint"] and
            evidence["font_sha256"] == digest(read(args.font)) and
            all(evidence[k] == inventory[k] for k in ("glossary_sha256", "rules_sha256")) and
            crop["source_pdf_sha256"] == request["source_pdf_sha256"] and
            crop["pdf_page"] == page and encode(crop["bbox_pt"]) == encode(spec["bbox"]) and
            "outside_links" not in crop, "mixed route does not cover this exact plate")
    snapshot = {
        preview_receipt: preview_pin,
        source: claim["source_review_sha256"],
        key: claim["key_sha256"],
        **{path: pin for path, pin in reviews.values()},
        **{proofs / name: pin for name, pin in evidence["outputs"].items()},
    }
    return dict(reference=evidence["original_reference"], outputs=evidence["outputs"],
                items=evidence["pages"][0]["items"], replay_sha256=digest(encode(result))), snapshot


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("project", type=Path)
    for name in ("layout", "coverage", "source-map", "source-pdf", "request", "font",
                 "mask-reviews", "companions", "out"):
        cli.add_argument("--" + name, type=Path, required=True)
    for name in ("chapter", "expected", "request-pin"):
        cli.add_argument("--" + name, required=True)
    for name in ("first", "last"):
        cli.add_argument("--" + name, type=int, required=True)
    cli.add_argument("--appendix-preview", action="store_true",
                     help="optional unreviewed pair with detached keys after both replays")
    args = cli.parse_args(argv)
    phase = "inventory"
    try:
        request = proof_bundle._pinned(args.request, args.request_pin)
        scope = proof_bundle._pinned(args.coverage, args.expected)
        run = assess(args.project)
        layout_raw = read(args.layout)
        plan = decode(layout_raw)
        raw_map = read(args.source_map)
        inventory = proof_bundle.coverage(run, args.project, plan)
        require(encode(inventory) == encode(scope["inventory"]) and
                digest(raw_map) == inventory["source_layout_sha256"], "wrong inventory or map")
        groups, archival = _tally(run, plan, decode(raw_map), inventory, request, scope,
                                  args.expected, args.chapter, args.first, args.last)
        no_links(args.companions)
        require({path.name for path in args.companions.iterdir()} == archival.keys(),
                "missing or extra detached input")
        phase = "pinned_source"
        raw = read(args.source_pdf, PDF_LIMIT)
        require(digest(raw) == request["source_pdf_sha256"], "wrong PDF pin")
        check_source(raw, plan, groups, run.source.assets, detached=archival)
        del raw
        with TemporaryDirectory(prefix="medloom-mixed-replay-") as scratch:
            work = Path(scratch).resolve()
            phase = "baseline_replay"
            font_pin = digest(read(args.font))
            ink_pin = digest(read(args.mask_reviews))
            base = proof_bundle.build(args.project, args.layout, {"normal": args.font}, work / "base",
                                      args.coverage, args.expected, args.mask_reviews)
            require(base["status"] == "needs_independent_reviews" and
                    base["fingerprint"] == run.report["fingerprint"], "changed baseline")
            audit = proof_bundle._pinned(work / "base/proofs/layout-audit.json", base["audit_sha256"])
            phase = "detached_replay"
            detached, snapshots = {}, {}
            for index, (uid, witness) in enumerate(archival.items(), 1):
                detached[uid], pins = _replay(args, uid, witness, work / f"d{index}",
                                              request, base, inventory)
                snapshots.update(pins)
                detached[uid]["baseline_caption"] = audit["segments"][uid]
            receipt = dict(schema=1, status="composite_review_required", request_sha256=args.request_pin,
                           source_pdf_sha256=request["source_pdf_sha256"], first=args.first, last=args.last,
                           baseline_not_composite={k: base[k] for k in (
                               "original_sha256", "reflow_sha256", "audit_sha256", "coverage_sha256")},
                           detached=detached, full_chapter_proofs=False, clinical_approval=False,
                           authorizes_v1=False)
            ledger = encode(receipt)
            files = {"chapter-ledger.json": ledger}
            output_status = receipt["status"]
            if args.appendix_preview:
                from .chapter_appendix import _build

                phase = "appendix_preview"
                previews, combined = _build(work / "base/proofs", base, detached, args.companions,
                                            ledger_pin=digest(ledger))
                files.update(previews, **{"appendix-proof.json": encode(combined)})
                output_status = combined["status"]
            phase = "snapshot_changed"
            require(digest(read(args.source_pdf, PDF_LIMIT)) == request["source_pdf_sha256"] and
                    digest(read(args.source_map)) == inventory["source_layout_sha256"] and
                    read(args.layout) == layout_raw and digest(read(args.request)) == args.request_pin and
                    digest(read(args.coverage)) == args.expected and
                    digest(read(args.font)) == font_pin and digest(read(args.mask_reviews)) == ink_pin and
                    digest(read(args.project.parent / "GLOSSARY.md")) == request["glossary_sha256"] and
                    assess(args.project).report["fingerprint"] == run.report["fingerprint"] and
                    {path.name for path in args.companions.iterdir()} == archival.keys() and
                    all(digest(read(path, PDF_LIMIT)) == pin for path, pin in snapshots.items()),
                    "inputs changed during replay")
            with publish(args.out) as target:
                write_files(target, files)
    except Exception:
        print("chapter_composite: HOLD: " + phase, file=sys.stderr)
        return 2
    print(json.dumps(dict(status=output_status, ledger_sha256=digest(ledger)),
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
