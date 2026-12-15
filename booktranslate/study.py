"""Validate human-authored drafts. This module is not a clinical content generator."""
from __future__ import annotations

import re

from .guardrails import Rules, _NAMES, _NUMBER, _WORDS, check_terms
from .storage import fields, identifier, plain, require, version


# Reuse the translator's comparison vocabulary and units. Unlike normalizing
# quantities for translation, these offsets must refer to the original string.
_LIMIT_WORDS = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in _WORDS)
_UNIT_NAME = rf"(?:{_NAMES})(?!\w)(?:\^[+-]?\d+)?"
_VALUE = rf"[+−-]?{_NUMBER.pattern}(?:\s*{_UNIT_NAME})?(?:\s*[%‰‱])?"
_RATE = rf"(?:\s*(?:/|per\b|trên\b)\s*{_UNIT_NAME})+"
_QUANTITY = re.compile(
    rf"(?P<limit>(?<!\w)(?:{_LIMIT_WORDS}|up\s+to)\s+|(?:[<>!]=|[<>=≤≥≠≈~±])\s*)?"
    rf"{_VALUE}(?P<rate>{_RATE})?"
    rf"(?P<interval>\s*(?:[–—−±-]|(?:to|đến|tới)\b)\s*{_VALUE}(?:{_RATE})?)?",
    re.IGNORECASE,
)


def _interior_cuts(text: str) -> bytearray:
    """Mark only cuts inside a limit, range or rate, not ordinary standalone values."""
    cuts = bytearray(len(text) + 1)
    for m in _QUANTITY.finditer(text):
        if any(m.group("limit", "rate", "interval")):
            cuts[m.start() + 1:m.end()] = b"\1" * (m.end() - m.start() - 1)
    return cuts


def _whole_quote(text: str, quote: str) -> bool:
    """Never accept part of a word or the trailing digits of a different value."""
    if not quote or quote != quote.strip():
        return False
    numeric = any(c.isdigit() for c in quote)
    cuts = _interior_cuts(text) if numeric else None
    for match in re.finditer(re.escape(quote), text):
        if cuts is not None and (cuts[match.start()] or cuts[match.end()]):
            continue
        left, right = text[:match.start()], text[match.end():]
        if (quote[0].isalnum() and left and left[-1].isalnum()
                or quote[-1].isalnum() and right and right[0].isalnum()):
            continue
        if quote[0].isdigit() and re.search(r"(?:\d[.,:/]|[<>≤≥±+−–—-])\s*$", left):
            continue
        if quote[:1] in (".", ",") and left[-1:].isdigit():
            continue
        if numeric and re.match(
                r"\s*(?:[/·⋅%‰^]|[–—−±-]\s*\d|(?:to|đến)\s*\d)", right):
            continue
        if quote[-1].isdigit() and re.match(r"(?:[.,:/]\d|[%‰])", right):
            continue
        return True
    return False


def validate(drafts: dict, by_id: dict, rules: Rules) -> tuple[list[dict], list[dict]]:
    fields(drafts, "schema items")
    version(drafts)
    items = drafts["items"]
    require(isinstance(items, list) and items, "omit study from project if no drafts")
    seen, seen_prompts, records, findings = set(), set(), [], []
    for item in items:
        require(isinstance(item, dict), "a draft must be an object")
        kind = item.get("type")
        extra = {"mcq": "stem options answer", "flashcard": "front", "cloze": "hide"}
        require(isinstance(kind, str) and kind in extra, "unknown study type")
        fields(item, "id type segment_id evidence " + extra[kind])
        key = identifier(item["id"])
        require(key not in seen, f"duplicate study id: {key}")
        seen.add(key)
        segment = by_id.get(identifier(item["segment_id"]))
        require(segment is not None and segment["kind"] != "reference",
                f"{key}: unknown or ineligible segment")
        evidence = plain(item["evidence"], "evidence", 8_000)
        require(_whole_quote(segment["translation"], evidence), f"{key}: evidence must quote target")
        record = dict(item)
        texts = [evidence]
        if kind == "mcq":
            options, answer = item["options"], item["answer"]
            prompt = plain(item["stem"], "stem", 4000)
            require(isinstance(options, list) and len(options) == 4 and
                    type(answer) is int and 1 <= answer <= 4,
                    f"{key}: four options and one 1-based answer required")
            labels = set()
            for opt in options:
                fields(opt, "text rationale")
                name = plain(opt["text"], "option text", 2000)
                why = plain(opt["rationale"], "rationale", 4000)
                labels.add(" ".join(name.casefold().split()))
                texts.extend([name, why])
            require(len(labels) == 4, f"{key}: duplicate options")
            require(_whole_quote(evidence, options[answer - 1]["text"]),
                    f"{key}: correct option must quote the evidence")
        elif kind == "flashcard":
            prompt = plain(item["front"], "card front", 4000)
            record["back"] = evidence
        else:
            hidden = plain(item["hide"], "cloze span", 2000)
            require(evidence.count(hidden) == 1 and _whole_quote(evidence, hidden)
                    and hidden.strip() != evidence.strip()
                    and "{" not in evidence and "}" not in evidence,
                    f"{key}: use exactly one unambiguous cloze span")
            prompt = evidence.replace(hidden, "{{c1::" + hidden + "}}")
            record["text"] = prompt
        identity = (kind, " ".join(prompt.casefold().split()))
        require(identity not in seen_prompts, f"{key}: duplicate prompt")
        seen_prompts.add(identity)
        for value in [*texts, prompt]:
            for issue in check_terms(value, rules):
                findings.append(dict(issue, scope="study", id=key))
        record["source"] = {k: segment[k] for k in
                            ("book", "chapter", "page", "id", "source_sha256",
                             "translation_sha256", "table", "row", "col", "asset",
                             "asset_sha256", "bbox", "bbox_space") if k in segment}
        records.append(record)
    return records, findings
