"""Validate human-authored drafts. This module is not a clinical content generator."""
from __future__ import annotations

from array import array
import re
import unicodedata as ud

from .guardrails import INLINE, Rules, _LIMIT, _NAMES, _NUMBER, _SUPER, check_terms, inline_tags
from .storage import fields, identifier, plain, require, version


# Reuse the translator's comparison vocabulary and units. Unlike normalizing
# quantities for translation, these offsets must refer to the original string.
_UNIT_NAME = rf"(?:{_NAMES})(?!\w)(?:\s*\^\s*[+−-]?\s*\d+)?"
_JOIN = re.compile(r"[/⁄∕^_]")
_SCALAR = rf"(?:[+−–—-]\s*)?{_NUMBER.pattern}"
# Simple fractions, mixed fractions, indices and scientific notation.
_LINK = rf"(?:{_JOIN.pattern}|(?<=\s)\d+\s*[/⁄∕]|[×x*]\s*10\s*\^)"
_VALUE = rf"{_SCALAR}(?:\s*{_LINK}\s*{_SCALAR})?(?:\s*{_UNIT_NAME})?(?:\s*[%‰‱])?"
_INDEX = re.compile(r"(?:[^\W\d_]\s*)?[\^_]\s*(?:[+−±∓-]\s*)?\d+")
_RATE = rf"(?:\s*(?:[/⁄∕]|per\b|trên\b)\s*{_UNIT_NAME})+"
_QUANTITY = re.compile(
    rf"(?P<limit>{_LIMIT}\s*)?"
    rf"{_VALUE}(?P<rate>{_RATE})?"
    rf"(?P<interval>\s*(?:[–—−±-]|(?:to|đến|tới)\b)\s*{_VALUE}(?:{_RATE})?)?",
    re.IGNORECASE,
)


# Only project for *checking* boundaries. Never normalize the stored words, the
# quoted evidence, or its hash. Each offset maps a raw character boundary to
# its matching position; an interior cut in a tag/combining cluster is invalid.
_DECORATION = re.compile(INLINE.pattern + "|" + _SUPER.pattern)
_CLUSTER = re.compile(r"[^\u0300-\u036f][\u0300-\u036f]+")
_SCRIPT_MARKER = {"<sup>": "^", "<sub>": "_"}
_CONTINUATION = re.compile(r"\s*(?:[/⁄∕·⋅%‰^_]|[–—−±-]\s*\d|(?:to|đến)\s*\d)")
_NUMBER_SUFFIX = re.compile(r"(?:[.,:/]\d|[%‰])")
_EMPHASIS = re.compile(r"</?(?:em|strong|i|b)>", re.I | re.ASCII)
# Combining Grapheme Joiner and the Unicode Variation_Selector property.
_STUDY_HINT = re.compile(r"[\u034f\u180b-\u180d\u180f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_EMPTY_STUDY_KEY = re.compile(rf"(?:\s|{INLINE.pattern}|{_STUDY_HINT.pattern})*")


def _project(text: str, pattern: re.Pattern[str]) -> tuple[str, array | None]:
    pieces, offsets = [], array("i")
    cursor = size = 0
    for token in pattern.finditer(text):
        untouched = text[cursor:token.start()]
        pieces.append(untouched)
        offsets.extend(range(size, size + len(untouched)))
        size += len(untouched)
        raw = token[0]
        if INLINE.fullmatch(raw):
            visible = _SCRIPT_MARKER.get(raw, "")
        elif _SUPER.fullmatch(raw):
            visible = "^" + ud.normalize("NFKC", raw)
        else:
            visible = ud.normalize("NFC", raw)
        offsets.append(size)
        offsets.extend([-1] * (len(raw) - 1))
        pieces.append(visible)
        size += len(visible)
        cursor = token.end()
    if not pieces:
        return text, None
    pieces.append(text[cursor:])
    offsets.extend(range(size, size + len(text) - cursor + 1))
    return "".join(pieces), offsets


def _quantity_view(text: str) -> tuple[str, array | None]:
    # A formatting tag can sit between a base letter and its combining mark.
    # Project the tags first, then compose clusters on visible text. A cut
    # inside either remains invalid when mapping back to the raw evidence.
    visible, raw = _project(text, _DECORATION)
    view, clusters = _project(visible, _CLUSTER)
    if raw is None:
        return view, clusters
    if clusters is not None:
        for i, offset in enumerate(raw):
            if offset >= 0:
                raw[i] = clusters[offset]
    return view, raw


def _interior_cuts(text: str) -> bytearray:
    """Protect qualified and compound quantities without merging standalone values."""
    # A one-for-one sign mapping keeps offsets valid for scientific notation.
    text = text.replace("−", "-")
    cuts = bytearray(len(text) + 1)
    # A quote can end on the decimal separator itself, even when a tag
    # separates it from the next digit. Do not bind ordinary punctuation
    # or the units of every standalone value to the preceding number.
    # Include the sign even for a leading decimal separator (e.g. −,8).
    for m in re.finditer(_SCALAR, text):
        width = m.end() - m.start() - 1
        if width:
            cuts[m.start() + 1:m.end()] = b"\1" * width
    for m in _QUANTITY.finditer(text):
        if (any(m.group("limit", "rate", "interval"))
                or _JOIN.search(text, m.start(), m.end())):
            cuts[m.start() + 1:m.end()] = b"\1" * (m.end() - m.start() - 1)
    if "^" in text or "_" in text:
        for m in _INDEX.finditer(text):
            cuts[m.start() + 1:m.end()] = b"\1" * (m.end() - m.start() - 1)
    return cuts


def _whole_quote(text: str, quote: str) -> bool:
    """Never accept part of a word or the trailing digits of a different value."""
    if not quote or quote != quote.strip():
        return False
    numeric = any(c.isdigit() for c in quote)
    if numeric and "<" in quote and not inline_tags(quote)[1]:
        return False
    view, offsets = _quantity_view(text) if numeric else (text, None)
    cuts = _interior_cuts(view) if numeric else None
    for match in re.finditer(re.escape(quote), text):
        start, end = match.span()
        if offsets is not None:
            start, end = offsets[start], offsets[end]
            if start < 0 or end <= start:
                continue
        if cuts is not None and (cuts[start] or cuts[end]):
            continue
        # No prefix/suffix copies per occurrence: a short answer may be a
        # substring of thousands of other measurements on a single page.
        first, last = view[start], view[end - 1]
        prev = view[start - 1] if start else ""
        following = view[end:end + 1]
        if first.isalnum() and prev.isalnum() or last.isalnum() and following.isalnum():
            continue
        if first.isdigit():
            pos = start
            while pos and view[pos - 1].isspace():
                pos -= 1
            if pos and (view[pos - 1] in "<>≤≥±+−–—-" or
                        pos >= 2 and view[pos - 2].isdigit() and view[pos - 1] in ".,:/"):
                continue
        if first in ".," and prev.isdigit():
            continue
        if numeric and _CONTINUATION.match(view, end):
            continue
        if last.isdigit() and _NUMBER_SUFFIX.match(view, end):
            continue
        return True
    return False


def _duplicate_key(text: str) -> str:
    """Compare study text only; never use this projection to establish a quote."""
    if "<" in text and inline_tags(text.lower())[1]:
        # Emphasis can split a Vietnamese letter from its tone mark.
        text = _EMPHASIS.sub("", text)
    text = ud.normalize("NFD", text)
    if _STUDY_HINT.search(text):
        pieces, base = [], ""
        for char in text:
            if not ud.category(char).startswith("M"):
                base = char
            elif _STUDY_HINT.fullmatch(char) and (
                    not base or base.isspace()
                    or base.isalpha() and ud.name(base, "").startswith("LATIN ")):
                # Ignore CGJ/variation selectors without a base or within Latin
                # letters. Preserve other marks and selectors on emoji/ideographs.
                continue
            pieces.append(char)
        text = ud.normalize("NFD", "".join(pieces))
    # Unicode canonical caseless matching (D145). Decompose before folding:
    # folding Greek U+0345 too early turns it into a letter before reordering.
    return " ".join(ud.normalize("NFC", text.casefold()).split())


def source_locator(segment: dict) -> dict:
    """Keep the same coordinates and raw EN/VI hashes for planning and export."""
    keys = ("book", "chapter", "page", "id", "source_sha256", "translation_sha256",
            "table", "row", "col", "asset", "asset_sha256", "bbox", "bbox_space")
    return {k: segment[k] for k in keys if k in segment}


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
                label = _duplicate_key(name)
                require(not _EMPTY_STUDY_KEY.fullmatch(label),
                        f"{key}: empty option after comparison")
                labels.add(label)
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
        prompt_key = _duplicate_key(prompt)
        require(not _EMPTY_STUDY_KEY.fullmatch(prompt_key), f"{key}: empty prompt after comparison")
        identity = (kind, prompt_key)
        require(identity not in seen_prompts, f"{key}: duplicate prompt")
        seen_prompts.add(identity)
        for value in [*texts, prompt]:
            for issue in check_terms(value, rules):
                findings.append(dict(issue, scope="study", id=key))
        record["source"] = source_locator(segment)
        records.append(record)
    return records, findings
