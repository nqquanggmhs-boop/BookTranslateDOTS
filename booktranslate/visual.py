"""Evidence for an independent, local review of two proofs, not an image classifier."""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
import re
import unicodedata

from .guardrails import INLINE, _NAMES, _SUPER, _UNITS, _unit
from .pipeline import assess
from .storage import decode, digest, encode, fields, identifier, plain, publish, read, require, write_files

_UNIT_START = re.compile(r"(?<!\w)(?:" + _NAMES + r")(?!\w)|[%‰‱°]")
_EXCEPTIONS = ("inseparable_photo", "chemical_structure", "overlapping_graph")
_LOCATORS = ("chapter", "page", "kind", "asset", "asset_sha256", "bbox", "bbox_space",
             "table", "row", "col", "text", "translation", "source_sha256", "translation_sha256")


def _proof(path: Path) -> str:
    data = read(path, 256 * 1024 * 1024)
    # Identify the two artifacts. Never render, load links from, or execute a PDF.
    require(data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"),
            "expected PDF envelope")
    return digest(data)


def _form(run, reflow: Path, original: Path) -> dict:
    v1, v2b = _proof(reflow), _proof(original)
    require(v1 != v2b, "two distinct proofs required")
    evidence, checks = {}, {}
    for row in run.segments:
        kind, key = row["kind"], row["id"]
        if kind not in ("caption", "label", "table_cell"):
            continue
        evidence[key] = {k: row[k] for k in _LOCATORS if k in row}
        item = dict(reflow=False, original=False)
        if kind == "caption":
            item.update(policy="", reason="", intact_300dpi=False, observed_labels=None,
                        explanation_segment=None)
        elif kind == "label":
            item.update(role="", reflow="", original="")
        else:
            item.update(role="")
        checks[key] = item
    require(evidence, "no structured visuals; inventory the source first")
    pages = {f"{r['chapter']}:{r['page']}": dict(inspected=False, captions=None,
                                                 labels=None, cells=None) for r in run.segments}
    return dict(schema=1, fingerprint=run.report["fingerprint"], reflow_sha256=v1,
                original_sha256=v2b, inventory=evidence, checks=checks, pages=pages,
                prepared_by="", reviewer="", unresolved=[], acknowledge=[])


def _audit(path: Path, run, form: dict) -> dict:
    """Match exact renderer artifacts and locators, not just a claimed policy."""
    data = read(path)
    audit = decode(data)
    fields(audit, "schema fingerprint reflow_sha256 original_sha256 segments figures flagged source_pages",
           "layout_sha256 fonts review_required reflow_page_count")
    sources = dict.fromkeys((r["chapter"], r["page"]) for r in run.segments)
    page_index = {key: n for n, key in enumerate(sources, 1)}
    require(encode(audit["source_pages"]) == encode([dict(chapter=c, page=p) for c, p in sources]),
            "layout source pages differ")
    for key in ("schema", "fingerprint", "reflow_sha256", "original_sha256"):
        require(encode(audit[key]) == encode(form[key]), f"layout mismatch: {key}")
    ids = {r["id"] for r in run.segments}
    require(isinstance(audit["segments"], dict) and audit["segments"].keys() == ids,
            "layout needs every source segment")
    reflow_pages = set()
    for row in run.segments:
        uid = row["id"]
        where = audit["segments"][uid]
        fields(where, "reflow original")
        for pages in where.values():
            require(isinstance(pages, list) and pages and all(type(n) is int and n > 0 for n in pages)
                    and pages == sorted(set(pages)), f"{uid}: invalid output page order")
        require(where["original"] == [page_index[row["chapter"], row["page"]]],
                f"{uid}: original output page differs from source page")
        reflow_pages.update(where["reflow"])
        if uid in form["inventory"]:
            form["inventory"][uid]["output_pages"] = where
    require(len(reflow_pages) == max(reflow_pages), "output page numbering has reflow gaps")
    if "reflow_page_count" in audit:
        n = audit["reflow_page_count"]
        require(type(n) is int and n == len(reflow_pages), "reflow output page count differs")
    if isinstance(audit["figures"], dict):
        for uid, item in audit["figures"].items():
            if not isinstance(item, dict) or item.get("policy") != "tier1":
                continue
            labels = item.get("labels")
            require(uid in ids and isinstance(labels, dict), "unknown on-plate figure")
            for label in labels:
                require(label in ids and audit["segments"][uid] == audit["segments"][label],
                        f"{label}: on-plate label must share the figure's output page")
    require(isinstance(audit["flagged"], list) and all(
        identifier(uid) in ids for uid in audit["flagged"]), "unknown flagged segment")
    form.update(audit_sha256=digest(data), flagged=audit["flagged"], checked_flags=[])
    return audit["figures"]


def _legacy(sidecar: dict, rendered: dict, inventory: dict) -> None:
    """The source adapter, not the proof, decides whether labels are separable."""
    graphics = sidecar.get("graphics") if isinstance(sidecar, dict) else None
    require(isinstance(rendered, dict) and isinstance(graphics, dict)
            and rendered.keys() == graphics.keys(), "legacy graphics differ")
    for uid, item in graphics.items():
        caption = inventory.get(uid)
        proof = rendered[uid]
        require(isinstance(item, dict) and isinstance(proof, dict) and caption
                and item.get("page") == caption["page"] and item.get("asset") == caption.get("asset")
                and isinstance(proof.get("labels"), dict) and isinstance(item.get("labels"), list)
                and sorted(proof["labels"]) == sorted(identifier(x) for x in item["labels"]),
                "legacy label or asset mismatch")
        tier = item.get("tier")
        require((tier is None and not item["labels"]) or
                (type(tier) is int and tier == 1 and proof.get("policy") == "tier1"),
                "cannot downgrade legacy Tier 1")


def _identity(name: str) -> str:
    text = unicodedata.normalize("NFKC", plain(name, "review identity", 100)).casefold()
    key = "".join(c for c in text if c.isalnum())
    require(key, "missing review identity")
    return key


def _visual_units(text: str) -> tuple[list[str], str]:
    """Use the numeric guard's unit grammar even when there is no number."""
    text = unicodedata.normalize("NFC", INLINE.sub("", text))
    text = text.replace("µ", "μ").replace("−", "-").replace("⁄", "/")
    text = re.sub(r"^A (?=[a-z])", "", text)  # not Amperes in "A paper model"
    text = _SUPER.sub(lambda m: "^" + unicodedata.normalize("NFKC", m[0]), text)
    text = re.sub(r"°\s+([CF])\b", r"°\1", text)
    symbols, remainder, start = [], [], 0
    while match := _UNIT_START.search(text, start):
        symbol, end, _ = _unit(text, match.start())
        if end <= match.start():
            # A bare degree symbol is legal without a temperature scale.
            symbol, end = match[0], match.end()
        symbols.append(symbol)
        remainder.append(text[start:match.start()])
        start = end
    return symbols, " ".join([*remainder, text[start:]])


def _retention(row: dict, key: str) -> None:
    """Conservative screen for copied words and stand-alone chart units."""
    def tokens(value):
        value = unicodedata.normalize("NFC", INLINE.sub("", value))
        value = re.sub(r"^A (?=[a-z])", "", value)
        return re.findall(r"[^\W\d_]+|[%‰‱°]", value.replace("µ", "μ"))

    units = _UNITS | {"%", "‰", "‱", "°"}

    before, before_rest = _visual_units(row["text"])
    after, after_rest = _visual_units(row["translation"])
    require(before == after, f"{key}: preserve visual unit symbols")
    if row["kind"] == "label":
        mark = re.compile(r"[/±∓₊₋×÷]|(?<!\w)[+-](?!\w)")
        require(mark.findall(before_rest) == mark.findall(after_rest), f"{key}: changed visual marks")
    # Scientific abbreviations and symbols can be retained. This heuristic cannot
    # prove language, detect omitted OCR, or establish the meaning of a term.
    # A connector in a recognized rate is not prose. It cannot supply
    # the missing translation of a label or flag a unit-only axis as copied.
    en, vi = tokens(before_rest), tokens(after_rest)
    words = {s.casefold() for s in en if len(s) > 1 and s.isascii()
             and s not in units and not (s.isupper() and len(s) <= 4)}
    if words:
        require(any(s.isalpha() and s not in units for s in vi), f"{key}: missing visual text")
    require(not words.intersection(s.casefold() for s in vi),
            f"{key}: source word retained; reconcile before visual signoff")


def _review(run, form: dict, signed: dict, rendered: dict) -> dict:
    fields(signed, " ".join(form))
    for name in ("schema", "fingerprint", "reflow_sha256", "original_sha256", "inventory",
                 "audit_sha256", "flagged"):
        require(encode(form[name]) == encode(signed[name]), f"stale visual evidence: {name}")
    require(_identity(signed["prepared_by"]) != _identity(signed["reviewer"]),
            "independent visual reviewer required")
    require(signed["unresolved"] == [], "unresolved visual findings")
    require(signed["acknowledge"] == run.report["warnings"], "review all text warnings in order")
    require(signed["checked_flags"] == form["flagged"], "review layout flags in order")
    pages, checks = signed["pages"], signed["checks"]
    counts = {p: dict(inspected=True, captions=0, labels=0, cells=0) for p in form["pages"]}
    for r in form["inventory"].values():
        kind = {"caption": "captions", "label": "labels", "table_cell": "cells"}[r["kind"]]
        counts[f"{r['chapter']}:{r['page']}"][kind] += 1
    require(encode(pages) == encode(counts), "inspect all source pages and reconcile observed counts")
    require(isinstance(checks, dict) and checks.keys() == form["checks"].keys(),
            "missing or extra visual checks")

    rows = {r["id"]: r for r in run.segments}
    figures, labels, tables = {}, defaultdict(list), defaultdict(list)
    totals = Counter()
    for key, spec in form["checks"].items():
        row, check = rows[key], checks[key]
        fields(check, " ".join(spec))
        kind = row["kind"]
        _retention(row, key)
        if kind != "label":
            require(check["reflow"] is True and check["original"] is True,
                    f"{key}: both layouts must be checked")
        if kind == "table_cell":
            require(check["role"] in ("header", "cell"), f"{key}: identify table cell")
            tables[row["chapter"], row["table"]].append(row)
            totals["cells"] += 1
            continue
        require("asset" in row, f"{key}: visual without source asset")
        group = (row["chapter"], row["page"], row["asset"])
        if kind == "label":
            require("bbox" in row and check["role"] in ("axis", "legend", "tick", "label", "unit"),
                    f"{key}: label needs source bounds and role")
            labels[group].append(key)
        else:
            require(group not in figures, f"{key}: ambiguous caption")
            figures[group] = key
            ref = check["explanation_segment"]
            if ref is not None:
                segment = rows.get(identifier(ref))
                require(segment and segment["kind"] == "paragraph"
                        and segment["chapter"] == row["chapter"] and segment["page"] == row["page"],
                        f"{key}: explanation must point to a source paragraph on this page")
                totals["with_source_note"] += 1

    for cells in tables.values():
        size = max(c["row"] for c in cells) * max(c["col"] for c in cells)
        require(size == len(cells) and any(checks[c["id"]]["role"] == "header" for c in cells),
                "table needs a complete grid and header; reconcile merged cells manually")
    require(labels.keys() <= figures.keys(), "label without matching caption")
    require(isinstance(rendered, dict) and rendered.keys() == set(figures.values()),
            "layout figure inventory mismatch")
    for group, key in figures.items():
        check, ids = checks[key], labels[group]
        n = check["observed_labels"]
        require(type(n) is int and n == len(ids), f"{key}: source label count differs")
        if check["policy"] == "tier1":
            require(n and check["reason"] == "" and check["intact_300dpi"] is False,
                    f"{key}: separable text requires normalized in-place labels")
            mode = "on_plate"
        else:
            require(check["policy"] in _EXCEPTIONS and check["intact_300dpi"] is True,
                    f"{key}: document a Tier 2 exception and inspect original at 300 dpi")
            plain(check["reason"], "Tier 2 reason", 500)
            totals["preserved_figures"] += 1
            mode = "side_key"
        expected = dict(policy=check["policy"], asset_sha256=rows[key]["asset_sha256"],
                        labels={uid: mode for uid in ids})
        require(rendered[key] == expected, f"{key}: layout policy or labels differ")
        for uid in ids:
            require(checks[uid]["reflow"] == checks[uid]["original"] == mode,
                    f"{uid}: expected {mode} in both layouts")
        totals[mode] += n
    return dict(figures=len(figures), tables=len(tables), **totals)


def visual(project: Path, reflow: Path, original: Path, out: Path,
           audit: Path, review: Path | None = None, expected: str | None = None) -> dict:
    """Prepare an unsigned checklist or verify an independently pinned signed copy."""
    require((review is None) == (expected is None), "supply --review and --expected together")
    run = assess(project)
    require(not run.blocked, "text QA failed")
    form = _form(run, reflow, original)
    rendered = _audit(audit, run, form)
    origin = run.source.project.get("origin", {})
    if origin.get("format") == "gmhs-visual":
        raw = read(project.parent / "gmhs-visual.json")
        require(digest(raw) == origin["input_sha256"], "stale visual sidecar")
        _legacy(decode(raw), rendered, form["inventory"])
    if review is None:
        data = encode(form)
        require(len(data) <= 32 * 1024 * 1024, "split the visual review into smaller batches")
        files = {"visual-review.json": data}
        result = dict(status="needs_visual_review", records=len(form["inventory"]))
    else:
        raw = read(review)
        require(digest(raw) == expected, "visual review SHA mismatch")
        totals = _review(run, form, decode(raw), rendered)
        result = dict(status="visual_evidence_recorded", fingerprint=form["fingerprint"],
                      review_sha256=expected, audit_sha256=form["audit_sha256"],
                      reflow_sha256=form["reflow_sha256"],
                      original_sha256=form["original_sha256"], **totals)
        files = {"visual-evidence.json": encode(result)}
    with publish(out) as temp:
        write_files(temp, files)
    return result
