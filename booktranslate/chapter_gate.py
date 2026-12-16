"""Opt-in fresh EN chapter evidence. No translation, clinical approval or release."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import secrets
import sys
from tempfile import TemporaryDirectory

from . import final_review, page_compose, proof_bundle
from .import_gmhs import import_batch
from .pipeline import assess, load_project, load_rules, review_marker
from .storage import (decode, digest, encode, fingerprint, no_links, publish, read, require,
                      write_files)

_ROLES = ("producer", "source", "content", "appearance")
_LIMIT = 256 * 1024 * 1024


def _engine():
    """Pin source bytes, not just the legacy protocol version or a claimed commit."""
    return fingerprint({p.name: digest(read(p)) for p in Path(__file__).parent.glob("*.py")})


def _generation(args, nonce, start):
    require(re.fullmatch("[0-9a-f]{64}", nonce) and re.fullmatch("[0-9a-f]{40}", args.commit),
            "invalid generation or commit")
    require(_engine() == args.engine_pin, "engine changed")
    pdf = read(args.source_pdf, _LIMIT)
    require(digest(pdf) == args.pdf_pin, "changed source PDF")
    project = args.project
    root = project.parent
    src = load_project(project)
    cfg = src.project
    require(cfg.get("origin", {}).get("format") == "gmhs-visual" and "study" not in cfg,
            "need one measured visual chapter without study material")
    chapter = src.records[0]["chapter"]
    require(all(r["chapter"] == chapter for r in src.records), "mixed chapters")
    pages = list(dict.fromkeys(r["page"] for r in src.records))
    require(1 <= args.first <= args.last <= len(page_compose._pdf(pdf).pages)
            and pages == list(range(args.first, args.last + 1)), "chapter coverage mismatch")
    packet = root / cfg["translations"]
    blank = encode(src.packet())
    if start:
        require(read(packet) == blank and review_marker(packet)[1] is None,
                "start only in a fresh EN workspace")
    # A manually cleared imported legacy packet is not an English-only intake.
    with TemporaryDirectory(prefix="medloom-en-") as tmp:
        replay = Path(tmp).resolve() / "new"
        import_batch(args.batch, args.source_layout, root / "assets", replay,
                     cfg["book"], chapter, cfg["title"])
        require(read(replay / "translations.json") == blank
                and read(replay / "gmhs-visual.json") == read(root / "gmhs-visual.json"),
                "changed source map or non-empty batch")
    side = decode(read(root / "gmhs-visual.json"))
    require(side["batch_sha256"] == digest(read(args.batch))
            and side["layout_sha256"] == digest(read(args.source_layout)),
            "unbound source inputs")
    require([p["page"] for p in side["pages"]] == pages, "unrepresented layout page")
    folios = [side["book_pages"][str(n)] for n in pages]
    require(all(type(n) is int and n > 0 for n in folios) and folios == sorted(set(folios)),
            "unresolved printed page order")
    require(all(not f["graphic_body"] and f["tier"] == 1 and f["labels"]
                for f in side["graphics"].values()), "specialist plate or table review required")
    _, rules = load_rules(root, cfg)
    glossary = read(root / "GLOSSARY.md")
    require(glossary.decode("utf-8-sig").strip(), "empty glossary")
    return dict(schema=1, kind="fresh-en-chapter", nonce=nonce, commit=args.commit,
                engine_sha256=args.engine_pin, source_pdf_sha256=args.pdf_pin,
                chapter_sha256=fingerprint(chapter), first=args.first, last=args.last,
                project_sha256=digest(read(project)), source_fingerprint=src.fingerprint,
                batch_sha256=side["batch_sha256"], source_layout_sha256=side["layout_sha256"],
                seed_sha256=digest(blank), glossary_sha256=digest(glossary), rules_sha256=rules)


def _actor(name):
    key = final_review._named(name)
    require(not key.startswith(("demo", "fixture", "test", "synthetic", "sample", "mock")),
            "test reviewer not accepted")
    return key


def _inventory(root):
    """Check names before reading any entries in the supplied preview."""
    pending, found = [root], set()
    while pending:
        directory = pending.pop()
        no_links(directory)
        for child in directory.iterdir():
            no_links(child)
            key = child.relative_to(root).as_posix()
            require(len(found) < 10000 and len(child.relative_to(root).parts) <= 16,
                    "unexpected preview inventory")
            if child.is_dir():
                found.add(key + "/")
                pending.append(child)
            else:
                found.add(key)
    return found


def _compare(root, pins):
    require(_inventory(root) == pins.keys(), "wrong preview layout or inventory")
    require(all(key.endswith("/") or digest(read(root / key, _LIMIT)) == pin
                for key, pin in pins.items()), "proof or audit changed")


def _render_inputs(args):
    options = dict(normal=args.font, bold=args.bold, italic=args.italic, boldItalic=args.bold_italic)
    fonts = {k: v for k, v in options.items() if v is not None}
    return fonts, dict(layout_sha256=digest(read(args.layout)), fonts=final_review._snapshot(fonts),
                       masks=digest(read(args.mask_reviews)) if args.mask_reviews else None)


def _scope(args, generation):
    run = assess(args.project)
    require(not run.blocked, "text QA blocked; inspect check report")
    coverage = proof_bundle._pinned(args.coverage, args.expected)
    participants = {role: _actor(coverage[key]) for role, key in
                    (("producer", "prepared_by"), ("source", "reviewer"))}
    require(len(set(participants.values())) == 2, "independent source check required")
    fonts, render_inputs = _render_inputs(args)
    # Never accept arbitrary summary shapes (in particular a detached key),
    # signatures copied from an earlier generation, or v1's HTML-only receipt.
    with TemporaryDirectory(prefix="medloom-chapter-") as tmp:
        target = Path(tmp).resolve() / "preview"
        summary = proof_bundle.build(args.project, args.layout, fonts, target,
                                     args.coverage, args.expected, masks=args.mask_reviews)
        require(summary["status"] == "needs_independent_reviews"
                and run.report["fingerprint"] == summary["fingerprint"], "wrong preview")
        pins = {key: None if key.endswith("/") else digest(read(target / key, _LIMIT))
                for key in _inventory(target)}
        _compare(args.preview, pins)
        audit = decode(read(target / "proofs/layout-audit.json"))
        require(summary["original_sha256"] != summary["reflow_sha256"], "need two distinct PDFs")
        require(render_inputs == dict(layout_sha256=audit["layout_sha256"], fonts=audit["fonts"],
                                      masks=pins.get("proofs/mask-reviews.json")),
                "different layout, font or mask")
        inv = coverage["inventory"]
        pages = final_review._pages(inv, decode(read(args.layout)), audit, args.source_pdf,
                                    summary["pages"], None, [])
        for row in run.segments:
            if row["kind"] in {"label", "caption", "table_cell"}:
                final_review._signals(row["text"], row["translation"])
    return dict(generation=generation, run_sha256=args.run_pin, producer="measured-proof-bundle",
                prepared_by=coverage["prepared_by"], source_reviewer=coverage["reviewer"],
                fingerprint=summary["fingerprint"], coverage_sha256=args.expected,
                layout="translated-same-page-and-reflow", pages=pages,
                page_counts=summary["pages"], proof_inputs=pins, render_inputs=render_inputs,
                flags=audit["flagged"],
                warnings=run.report["warnings"], errors=run.report["errors"],
                outputs={k: summary[k + "_sha256"] for k in ("original", "reflow")})


def _form(scope, role):
    if role in ("content", "appearance"):
        template = final_review._form(scope, role)
        for label in ("warnings", "flags"):
            template["checks"].update(dict.fromkeys((label + ":" + x for x in scope[label]), False))
        return template
    items = ["translated_afresh_from_english", "legacy_not_reused"] if role == "producer" else [
        "independent", "compared_to_english_pdf", "all_pages_and_objects", "both_glossaries"]
    items += ["source:" + str(p["source_page"]) for p in scope["pages"]]
    return dict(schema=1, role=role, scope=scope, reviewer="", unresolved=[],
                checks=dict.fromkeys(items, False))


def _record(scope, reviews):
    require(reviews.keys() == set(_ROLES), "need four independent reviews")
    actors = set()
    pins = {}
    for role, (path, pin) in reviews.items():
        signed = proof_bundle._pinned(path, pin)
        template = _form(scope, role)
        identity = _actor(signed["reviewer"])
        require(identity not in actors, "all four roles must differ")
        actors.add(identity)
        if role in ("producer", "source"):
            field = "prepared_by" if role == "producer" else "source_reviewer"
            require(identity == _actor(scope[field]), "wrong source participant")
        template["reviewer"] = signed["reviewer"]
        template["checks"] = dict.fromkeys(template["checks"], True)
        require(encode(signed) == encode(template), "wrong scope, unresolved or incomplete review")
        pins[role] = pin
    generation = scope["generation"]
    # Receipt intentionally contains no raw manuscript, participant names or URLs.
    return dict(schema=1, status="technical_evidence_only", scope_sha256=fingerprint(scope),
                run_sha256=scope["run_sha256"], inputs=generation, outputs=scope["outputs"],
                pages=[{k: p[k] for k in ("source_page", "printed")} for p in scope["pages"]],
                layout=scope["layout"], qa_sha256=scope["proof_inputs"]["editorial/qa.json"],
                warnings=scope["warnings"], errors=scope["errors"], reviews=pins,
                physician_review="required", clinical_approval=False, book_approved=False,
                authorizes_v1=False, authorizes_upload=False, identity_authenticated=False)


def _run(args):
    start = args.cmd == "begin"
    if start:
        generation = _generation(args, secrets.token_hex(32), True)
        files = {"generation.json": encode(generation)}
        result = dict(status="fresh_start", run_sha256=fingerprint(generation))
    else:
        receipt = proof_bundle._pinned(args.run, args.run_pin)
        generation = _generation(args, receipt["nonce"], False)
        require(encode(receipt) == encode(generation), "stale generation")
        scope = _scope(args, generation)
        reviews = {role: (getattr(args, role), getattr(args, role + "_pin")) for role in _ROLES}
        if any(v is not None for pair in reviews.values() for v in pair):
            require(all(all(pair) for pair in reviews.values()), "need all four pinned roles")
            body = _record(scope, reviews)
            files = {"chapter-receipt.json": encode(body)}
            result = dict(status=body["status"], receipt_sha256=fingerprint(body))
        else:
            files = {role + ".json": encode(_form(scope, role)) for role in _ROLES}
            result = dict(status="needs_fresh_technical_reviews")
    require(all(len(v) <= 32 * 1024 * 1024 for v in files.values()), "oversized chapter evidence")
    with publish(args.out) as stage:
        write_files(stage, files)
        require(_generation(args, generation["nonce"], start) == generation, "source drift")
        if not start:
            _compare(args.preview, scope["proof_inputs"])
            require(assess(args.project).report["fingerprint"] == scope["fingerprint"]
                    and _render_inputs(args)[1] == scope["render_inputs"]
                    and digest(read(args.run)) == args.run_pin
                    and digest(read(args.coverage)) == args.expected
                    and all(not path or digest(read(path)) == pin for path, pin in reviews.values()),
                    "review or proof changed")
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    subs = cli.add_subparsers(dest="cmd", required=True)
    subs.add_parser("engine", allow_abbrev=False)
    for mode in ("begin", "review"):
        sub = subs.add_parser(mode, allow_abbrev=False)
        sub.add_argument("project", type=Path)
        for name in ("source-pdf", "batch", "source-layout", "out"):
            sub.add_argument("--" + name, type=Path, required=True)
        for name in ("pdf-pin", "engine-pin", "commit"):
            sub.add_argument("--" + name, required=True)
        for name in ("first", "last"):
            sub.add_argument("--" + name, type=int, required=True)
        if mode == "review":
            for name in ("run", "coverage", "layout", "font", "preview"):
                sub.add_argument("--" + name, type=Path, required=True)
            for name in ("run-pin", "expected"):
                sub.add_argument("--" + name, required=True)
            for name in ("italic", "bold", "bold-italic", "mask-reviews", *_ROLES):
                sub.add_argument("--" + name, type=Path)
            for name in _ROLES:
                sub.add_argument("--" + name + "-pin")
    args = cli.parse_args(argv)
    try:
        result = dict(engine_sha256=_engine()) if args.cmd == "engine" else _run(args)
    except (ValueError, OSError, ImportError, IndexError, TypeError, KeyError, AttributeError,
            OverflowError, RecursionError) as exc:
        print("chapter_gate: held:", exc if isinstance(exc, ValueError) else type(exc).__name__,
              file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
