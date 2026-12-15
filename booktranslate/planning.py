"""Build a private allocation of authoring work, not questions or approvals."""
from __future__ import annotations

from pathlib import Path

from .export import release_files, verify
from .pipeline import assess
from .storage import (decode, digest, encode, fields, no_links,
                      publish, read, require, version, write_files)
from .study import source_locator


def plan(project: Path, release: Path, expected: str, request: Path, out: Path) -> dict:
    no_links(out)
    no_links(release)
    out = out.resolve()  # do not create intermediate directories across ".."
    require(not out.is_relative_to(release.resolve()),
            "keep the plan outside the reviewed release")
    require(isinstance(expected, str) and expected, "a trusted receipt SHA is required")
    verify(release, expected)

    # verify() checks integrity, not approval. Re-run QA and the existing approval
    # gate. Require the current project to reproduce the exact pinned snapshot.
    run = assess(project)
    receipt = release_files(run, decode(read(release / "review.json")))["receipt.json"]
    require(digest(receipt) == expected, "project does not reproduce reviewed release")

    spec = decode(read(request))
    fields(spec, "schema fingerprint targets")
    version(spec)
    require(spec["fingerprint"] == run.report["fingerprint"], "stale plan request")
    targets = spec["targets"]
    require(isinstance(targets, dict) and targets, "specify counts by segment")
    totals = dict(mcq=0, flashcard=0, cloze=0)
    allocations = []
    for row in run.segments:
        uid = row["id"]
        if uid not in targets:
            continue
        require(row["kind"] != "reference", "references are not study sources")
        counts = targets[uid]
        require(isinstance(counts, dict) and counts and counts.keys() <= totals.keys(),
                "expected mcq, flashcard or cloze counts")
        for kind, n in counts.items():
            require(type(n) is int and 1 <= n <= 1_000_000, "invalid study count")
            totals[kind] += n
        allocations.append(dict(source=source_locator(row), counts=counts))
    require(len(allocations) == len(targets), "unknown segment in plan request")

    inputs = run.report["inputs"]
    data = encode(dict(schema=1, kind="study-plan", book=run.report["book"],
                       fingerprint=run.report["fingerprint"], receipt_sha256=expected,
                       pipeline=inputs["pipeline"], rules_sha256=inputs["rules"],
                       totals=totals, allocations=allocations))
    with publish(out) as temp:
        write_files(temp, {"plan.json": data})
        require(read(temp / "plan.json") == data, "incomplete plan")
    return dict(status="planned", segments=len(allocations), totals=totals,
                plan_sha256=digest(data))
