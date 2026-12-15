"""Replay a full proof pair; record independent technical evidence, never release."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from . import hybrid_pages, page_compose, proof_bundle, tier2_pages
from .guardrails import INLINE, _numbers
from .pipeline import assess
from .proof_bundle import _pinned
from .storage import decode, digest, encode, fields, fingerprint, publish, read, require, write_files
from .vector_labels import _symbol_evidence
from .visual import _identity, _visual_units

_MODES = ("original", "reflow")
_ROLES = {"content": "translation glossary citations captions_labels_cells",
          "appearance": "inspected_at_300dpi no_clipping orientation artwork_and_reading_order"}
_COMMON = "independent source_and_printed_pages signs_and_values units_and_powers all_flags_resolved"
_LIMIT = 256 * 1024 * 1024


def _form(scope, role, *, modes=_MODES):
    """Blank fields only. A completed form must arrive from outside the pipeline."""
    checks = dict.fromkeys((_COMMON + " " + _ROLES[role]).split(), False)
    for page in scope["pages"]:
        checks[f'source:{page["source_page"]}'] = False
        for mode in modes:
            for item in page["items"]:
                checks[f'{mode}:page:{item[mode]}'] = False
                checks[f'{mode}:item:{item["id"]}'] = False
    return dict(schema=1, scope=scope, role=role, reviewer="", unresolved=[], checks=checks)


def _named(name):
    identity = _identity(name)
    require(any(c.isalpha() for c in identity) and len(name.splitlines()) == 1 and
            name == name.strip() and identity not in {"na", "none", "unknown", "tbd", "auto", "self"},
            "need a named technical participant")
    return identity


def _attest(scope, reviews, *, modes=_MODES):
    require(reviews.keys() == _ROLES.keys(), "need both technical reviewers")
    seen = {_named(scope["prepared_by"])}
    evidence = {}
    for role in _ROLES:
        path, pin = reviews[role]
        signed = _pinned(path, pin)
        candidate = _form(scope, role, modes=modes)
        fields(signed, " ".join(candidate))
        for field in ("schema", "scope", "role", "unresolved"):
            # Python equality would otherwise allow 1 == True and 1 == 1.0.
            require(encode(signed[field]) == encode(candidate[field]),
                    f"{role}: stale evidence or unresolved findings: {field}")
        name = signed["reviewer"]
        identity = _named(name)
        require(identity not in seen, "independent named reviewers required")
        seen.add(identity)
        checks = signed["checks"]
        require(isinstance(checks, dict) and checks.keys() == candidate["checks"].keys()
                and all(value is True for value in checks.values()),
                f"{role}: missing, extra or unconfirmed technical checks")
        evidence[role] = dict(reviewer=name, sha256=pin)
    return dict(schema=1, status="technical_evidence_recorded", scope=scope, reviews=evidence,
                identity_authenticated=False, requires_explicit_private_handoff=True,
                authorizes_v1=False, clinical_approval=False, book_approved=False)


def _signals(en, vi):
    def profile(value):
        clean = INLINE.sub("", value)
        scripts = [c for c in clean if c in "⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉"]
        return _numbers(clean)[0], _visual_units(clean)[0], _symbol_evidence(clean), scripts

    require(profile(en) == profile(vi), "changed visual value, sign, direction or unit")


def _table(args, target):
    inputs = {key: args[key] for key in page_compose._KEYS + page_compose._MORE if key in args}
    status = page_compose.assemble(inputs, args["reflow_top"], target,
                                   args["scope"], args["expected"])
    require(status == "needs_combined_visual_review", "need a reconciled pair")
    audit = decode(read(target / "composition-audit.json"))
    source = audit["source"]
    approved = _pinned(args["scope"], args["expected"])
    require(encode(source) == encode(approved["scope"]), "wrong composition scope")
    base = decode(read(inputs["base_audit"]))
    plates = decode(read(inputs["plate_sources"]))["figures"]
    # A table composition cannot attest an unrelated, unreviewed Tier 2 plate.
    require(base["figures"].keys() == plates.keys() and all(
        fig["policy"] == "tier1" and fig["labels"] and set(fig["labels"].values()) == {"on_plate"}
        for fig in base["figures"].values()), "need source-linked, on-plate Tier 1 labels")
    geometry = decode(read(inputs["geometry"]))
    extra = []
    parts = geometry["parts"]
    for item in [parts.get("title"), *geometry["cells"], parts.get("foot")]:
        if item is None:
            continue
        _signals(item["text"], item["translation"])
        extra.append(dict(id=item["id"], kind="blank" if item.get("blank") else "table",
                          warnings=item["warnings"], original=source["original_page"],
                          reflow=source["reflow_page"]))
    return ["composition-audit.json"], base, source["source_pdf_page"], extra


def _keyed(args, target, *, hybrid=False):
    build = hybrid_pages.build if hybrid else tier2_pages.build
    receipt = build(out=target, **{k: v for k, v in args.items()
                                   if k not in {"batch", "source_layout"}})
    require(receipt["status"] == "needs_combined_visual_review", "need a full-page keyed pair")
    # Regenerate baseline evidence separately so the final coverage is not a claimed segment map.
    data = receipt["scope"]
    base = target.parent / "baseline"
    witness = {}
    if hybrid:
        witness = dict(label_reviews=args["label_reviews"], label_pin=args["label_pin"],
                       vector_source=args["source_pdf"],
                       vector_pin=data["region"]["crop"]["source_pdf_sha256"])
    summary = proof_bundle.build(args["project"], args["layout"], {"normal": args["font"]},
                                 base, args["coverage"], args["coverage_pin"], **witness)
    require(encode(summary) == encode(data["base"]), "baseline changed during keyed replay")
    region, placements = data["region"], data["placements"]
    extra = []
    for label in decode(read(args["key"]))["labels"]:
        _signals(label["text_en"], label["text_vi"])
        uid = label["id"]
        extra.append(dict(id=uid, kind="side_key", original=placements["original"]["page"],
                          reflow=placements["reflow"]["page"],
                          warnings=[w for w in region["warnings"] if w["id"] == uid]))
    require([item["id"] for item in extra] == region["label_ids"], "changed key labels")
    audit = decode(read(base / "proofs/layout-audit.json"))
    if hybrid:
        require(data["purpose"] == "hybrid_full_page_preview" and
                receipt["scope_sha256"] == fingerprint(data) and
                encode(audit["segments"]) == encode(data["segments"]),
                "changed hybrid scope or placement")
    name = "hybrid-pages-audit.json" if hybrid else "tier2-pages-audit.json"
    return [name], audit, region["crop"]["pdf_page"], extra


def _hybrid(args, target):
    return _keyed(args, target, hybrid=True)


def _vector(args, target):
    fonts = {k: args[k] for k in ("bold", "italic") if k in args}
    fonts["normal"] = args["font"]
    if "bold_italic" in args:
        fonts["boldItalic"] = args["bold_italic"]
    summary = proof_bundle.build(args["project"], args["layout"], fonts, target,
                                 args["coverage"], args["expected"],
                                 label_reviews=args["label_reviews"], label_pin=args["label_pin"],
                                 vector_source=args["vector_source"], vector_pin=args["vector_pin"])
    audit = decode(read(target / "proofs/layout-audit.json"))
    require(summary["status"] == "needs_independent_reviews" and
            summary["vector_proofs"]["figures"].keys() == audit["figures"].keys(),
            "need a vector witness for each figure")
    return ["proofs/layout-audit.json", "summary.json"], audit, None, []


def _pages(inventory, plan, audit, source, counts, extra_page, extra):
    pages = inventory["pages"]
    require(0 < len(pages) == counts["original"], "unmapped source or original page")
    for key in ("source_page", "printed"):
        numbers = [p[key] for p in pages]
        require(all(type(n) is int and n > 0 for n in numbers) and numbers == sorted(set(numbers)),
                "need ordered, positive source and printed pages")
    document = page_compose._pdf(read(source, _LIMIT))
    require(not extra or extra_page in {p["source_page"] for p in pages}, "unmapped addition")
    for index, (page, frame) in enumerate(zip(pages, plan["pages"], strict=True), 1):
        number = page["source_page"]
        require(number == frame["page"] <= len(document.pages), "source page missing")
        page_compose._near_size(document.pages[number - 1], frame["size"])
        for item in page["items"]:
            for mode in _MODES:
                item[mode], = audit["segments"][item["id"]][mode]
        if number == extra_page:
            page["items"].extend(extra)
        require(page["items"] and all(item["original"] == index for item in page["items"]),
                "unmapped original item")
    items = [item for p in pages for item in p["items"]]
    require(len({item["id"] for item in items}) == len(items), "duplicate item")
    for mode in _MODES:
        numbers = [item[mode] for item in items]
        require(all(type(n) is int for n in numbers)
                and sorted(set(numbers)) == list(range(1, counts[mode] + 1)), "unmapped proof page")
    return pages


def _snapshot(paths):
    return {name: digest(read(path, _LIMIT)) for name, path in paths.items()}


_PRODUCERS = {"table": _table, "tier2": _keyed, "vector": _vector, "hybrid": _hybrid}


def _bind(producer, args, proofs, target):
    inputs = {k: v for k, v in args.items() if isinstance(v, Path)}
    initial = _snapshot(inputs)
    audits, base, number, extra = _PRODUCERS[producer](args, target)
    project = args.get("base_project", args.get("project"))
    layout = args.get("base_plan", args.get("layout"))
    coverage = args.get("base_scope", args.get("coverage"))
    source = "vector_source" if producer == "vector" else "source_pdf"
    prefix = "proofs/" if producer == "vector" else ""
    pdfs = {mode: prefix + mode + ".pdf" for mode in _MODES}
    files = [*audits, *pdfs.values()]
    actual = {f: proofs / f for f in files}
    expected = _snapshot({f: target / f for f in files})
    require(_snapshot(actual) == expected, "final PDFs or audit differ from replay")
    outputs = {mode: expected[name] for mode, name in pdfs.items()}
    require(len(set(outputs.values())) == 2, "two distinct PDFs required")
    counts = {mode: len(page_compose._pdf(read(target / name, _LIMIT)).pages)
              for mode, name in pdfs.items()}
    census = decode(read(coverage))
    inv = census["inventory"]
    if producer != "table":  # table replay already proves the exact source partition
        require(inv["batch_sha256"] == initial["batch"] and
                inv["source_layout_sha256"] == initial["source_layout"], "changed GMHS input")
    run = assess(project)
    require(not run.blocked and base["fingerprint"] == run.report["fingerprint"]
            and digest(read(project.parent / "GLOSSARY.md")) == inv["glossary_sha256"]
            and run.report["inputs"]["rules"] == inv["rules_sha256"], "stale project or terminology")
    for row in run.segments:
        if row["kind"] in {"label", "caption", "table_cell"}:
            _signals(row["text"], row["translation"])
    pages = _pages(inv, decode(read(layout)), base, args[source], counts, number, extra)
    scope = dict(producer=producer, prepared_by=census["prepared_by"],
                 source_pdf_sha256=initial[source], inputs=initial,
                 glossary_sha256=inv["glossary_sha256"], rules_sha256=inv["rules_sha256"],
                 fingerprint=base["fingerprint"], warnings=run.report["findings"],
                 flagged=base["flagged"], pages=pages, page_counts=counts, outputs=outputs,
                 audits={name: expected[name] for name in audits})
    if producer == "hybrid":
        receipt = decode(read(target / audits[0]))
        details = receipt["scope"]
        # Expose the physical locator map to the two reviewers, not just a page total.
        # The producer reads both output page matrices, embedded RGB and key text;
        # the two actual delivered PDFs above have the same bytes as that replay.
        scope["hybrid_visuals"] = dict(scope_sha256=receipt["scope_sha256"],
            ordered_figures=details["order"], source_assets=details["assets"],
            side_key_ids=details["region"]["label_ids"], placements=details["placements"])
    return scope, (inputs, initial), (actual, expected)


def _run(producer, proofs, out, reviews, **args):
    with TemporaryDirectory(prefix="medloom-final-replay-") as tmp:
        scope, inputs, actual = _bind(producer, args, proofs, Path(tmp).resolve() / "replay")
    if reviews:
        receipt = _attest(scope, reviews)
        files = {"technical-receipt.json": encode(receipt)}
        status = receipt["status"]
    else:
        files = {role + ".json": encode(_form(scope, role)) for role in _ROLES}
        status = "needs_independent_technical_reviews"
    require(all(len(data) <= 32 * 1024 * 1024 for data in files.values()), "split oversized batch")
    with publish(out) as stage:
        write_files(stage, files)
        project = args.get("base_project", args.get("project"))
        require(assess(project).report["fingerprint"] == scope["fingerprint"] and
                digest(read(project.parent / "GLOSSARY.md")) == scope["glossary_sha256"],
                "project or glossary changed during verification")
        if reviews:
            require(all(digest(read(p)) == pin for p, pin in reviews.values()), "review changed")
        for paths, pins in (inputs, actual):
            require(_snapshot(paths) == pins, "inputs or proof changed during verification")
    return status


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    kinds = cli.add_subparsers(dest="producer", required=True)
    for name in _PRODUCERS:
        sub = kinds.add_parser(name, allow_abbrev=False)
        for role in _ROLES:
            sub.add_argument("--" + role, type=Path)
            sub.add_argument("--" + role + "-pin")
        sub.add_argument("--expected", required=True)
        paths, optional = ["proofs", "out"], []
        if name == "table":
            paths += [*page_compose._KEYS, "base_project", "scope"]
            optional = [k for k in page_compose._MORE if k != "base_project"]
            sub.add_argument("--reflow-top", type=int, required=True)
        else:
            sub.add_argument("project", type=Path)
            paths += ["batch", "source_layout", "layout", "coverage", "font"]
            if name in ("tier2", "hybrid"):
                paths += ["scope", "source_pdf", "review", "key"]
                sub.add_argument("--review-pin", required=True)
                sub.add_argument("--coverage-pin", required=True)
            else:
                paths += ["vector_source"]
                optional = ["italic", "bold", "bold_italic"]
                sub.add_argument("--vector-pin", required=True)
            if name in ("vector", "hybrid"):
                paths += ["label_reviews"]
                sub.add_argument("--label-pin", required=True)
        for key in paths + optional:
            sub.add_argument("--" + key.replace("_", "-"), type=Path, required=key in paths)
    args = vars(cli.parse_args(argv))
    reviews = {role: (args.pop(role), args.pop(role + "_pin")) for role in _ROLES}
    try:
        if any(v is not None for pair in reviews.values() for v in pair):
            require(all(all(pair) for pair in reviews.values()), "need both reviews with independent SHA")
        else:
            reviews = None
        status = _run(reviews=reviews, **{k: v for k, v in args.items() if v is not None})
    except (ValueError, OSError, ImportError, IndexError, TypeError, KeyError,
            OverflowError, RecursionError) as exc:
        print("final_review: held:", exc, file=sys.stderr)
        return 2
    print(json.dumps(dict(status=status)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
