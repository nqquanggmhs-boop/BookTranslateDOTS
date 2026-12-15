"""Run with python -m booktranslate; no services, keys or global configuration."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import __version__
from .adapters import initialize
from .checkpoint import checkpoint, progress, resume
from .export import proof_files, release_files, verify
from .pipeline import assess, prepare
from .planning import plan
from .visual import visual
from .storage import decode, digest, publish, read, write_files


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="python -m booktranslate", description=__doc__)
    cli.add_argument("--version", action="version", version=__version__)
    commands = cli.add_subparsers(dest="cmd", required=True)
    for name, help_text in [
        ("init", "convert one Luka Markdown, GMHS batch or text PDF to a local project"),
        ("prepare", "write a translation packet from project sources"),
        ("progress", "count filled and pending units by chapter without writing"),
        ("checkpoint", "save a private translation draft in a fresh directory"),
        ("resume", "restore a missing draft from a pinned checkpoint"),
        ("check", "write a bilingual proof, QA report and pending review"),
        ("release", "recheck and export only an approved snapshot"),
        ("plan", "allocate study work from a pinned, reviewed release"),
        ("visual", "inventory or verify manual review of reflow and original-layout proofs"),
        ("verify", "verify release inventory and hashes"),
    ]:
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("path", type=Path, help="input file, project.json, or release directory")
        if name not in ("verify", "progress", "resume"):
            sub.add_argument("--out", type=Path, required=True, help="fresh output directory")
        elif name == "resume":
            sub.add_argument("--from", dest="snapshot", type=Path, required=True)
            sub.add_argument("--expected", required=True, help="trusted SHA256 of checkpoint.json")
        elif name == "verify":
            sub.add_argument("--expected", help="trusted SHA256 of receipt.json")
        if name == "init":
            sub.add_argument("--format", required=True, choices=["luka", "gmhs", "pdf"])
            for field in ("book", "chapter", "title"):
                sub.add_argument("--" + field, required=True)
            sub.add_argument("--first", type=int)
            sub.add_argument("--last", type=int)
            sub.add_argument("--assets", type=Path)
        elif name == "visual":
            sub.add_argument("--audit", type=Path, required=True, help="dual render audit JSON")
            sub.add_argument("--reflow", type=Path, required=True)
            sub.add_argument("--original", type=Path, required=True, help="translated near-source PDF")
            sub.add_argument("--review", type=Path, help="completed visual checklist")
            sub.add_argument("--expected", help="independently saved SHA256 of completed checklist")
        elif name == "plan":
            sub.add_argument("--release", type=Path, required=True, help="reviewed output directory")
            sub.add_argument("--expected", required=True, help="trusted SHA256 of receipt.json")
            sub.add_argument("--request", type=Path, required=True, help="study counts by segment")
        elif name == "release":
            sub.add_argument("--review", type=Path, required=True, help="completed review.json")
    return cli


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    result = {"action": args.cmd}
    code = 0
    try:
        if args.cmd == "init":
            markers = initialize(args.path, args.out, args.format, args.book, args.chapter,
                                 args.title, args.first, args.last, args.assets)
            result.update(status="needs_local_rules_and_translation")
            if markers:
                result.update(pdf_page_marker_only=markers)
        elif args.cmd == "verify":
            result.update(status="verified", receipt_sha256=verify(args.path, args.expected))
        elif args.cmd == "visual":
            result.update(visual(args.path, args.reflow, args.original, args.out,
                                 args.audit, args.review, args.expected))
        elif args.cmd == "plan":
            result.update(plan(args.path, args.release, args.expected, args.request, args.out))
        elif args.cmd == "progress":
            result.update(progress(args.path))
        elif args.cmd == "checkpoint":
            result.update(checkpoint(args.path, args.out))
        elif args.cmd == "resume":
            result.update(resume(args.path, args.snapshot, args.expected))
        elif args.cmd == "prepare":
            packet = prepare(args.path)
            with publish(args.out) as temp:
                write_files(temp, packet)
            result.update(status="prepared")
        else:
            run = assess(args.path)
            result.update({k: run.report[k] for k in (
                "chapters", "pages", "segments", "assets", "rule_groups", "study_items",
                "errors", "warnings", "fingerprint")})
            if args.cmd == "check":
                files = proof_files(run)
                result.update(status="blocked" if run.blocked else "needs_review")
                code = 1 if run.blocked else 0
            else:
                files = release_files(run, decode(read(args.review)))
                result.update(status="released", receipt_sha256=digest(files["receipt.json"]))
            with publish(args.out) as temp:
                write_files(temp, files)
                if args.cmd == "release":
                    verify(temp, result["receipt_sha256"])
    except (ValueError, OSError, RecursionError, OverflowError) as exc:
        if args.cmd in ("progress", "checkpoint", "resume", "plan", "visual") and isinstance(exc, OSError):
            print("booktranslate: local I/O error; check paths and permissions", file=sys.stderr)
        else:
            print(f"booktranslate: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
