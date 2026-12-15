"""Offline checks for the literal traps contract and aligned numeric expressions.

These guards surface review tasks, not medical judgement or unit conversions.
Glossary entries are data, never executable regular expressions.
"""

import json
import re
import unicodedata as ud
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path


@dataclass(frozen=True)
class Rules:
    group_count: int
    # Each tuple is (normalized phrase, one-based group number).
    hard: tuple[tuple[str, int], ...]
    context: tuple[tuple[str, int], ...]


def _object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("Duplicate glossary field")
        out[key] = value
    return out


def _bad_number(_):
    raise ValueError("Invalid JSON numeric constant")


def _unsafe(text):
    return any(ud.category(c) in {"Cf", "Cs"} or
               (ud.category(c) == "Cc" and not c.isspace()) for c in text)


def _literal(text):
    if not isinstance(text, str) or not text.strip() or _unsafe(text):
        raise ValueError("Expected non-empty text without hidden controls")
    return " ".join(ud.normalize("NFKC", text).casefold().split())


def load_rules(path: Path) -> Rules:
    """Load a trusted local path; use parse_rules for prevalidated project bytes."""
    try:
        raw = Path(path).read_bytes()
    except (OSError, TypeError) as exc:
        raise ValueError("Cannot read glossary") from exc
    return parse_rules(raw)


def _legacy(value):
    """Legacy scalar only: trailing (notes) are not literals; lists stay literal."""
    text = _literal(value)
    text = re.sub(r"\([^()]*\)(?=\s*(?:[,;/]|$))", "", text)
    if "(" in text or ")" in text:
        raise ValueError("Ambiguous legacy note; use a literal list instead")
    return re.split(r"[,;/]", text)  # Empty tokens are rejected, short tokens kept.


def parse_rules(raw: bytes) -> Rules:
    """Require explicit matcher lists in every group; metadata is not a rule."""
    if not isinstance(raw, bytes):
        raise ValueError("Expected UTF-8 glossary bytes")
    try:
        root = json.loads(raw.decode("utf-8-sig"),
                          object_pairs_hook=_object, parse_constant=_bad_number)
    except (RecursionError, ValueError) as exc:
        raise ValueError("Cannot read valid UTF-8 glossary JSON") from exc
    arrays = {"core_terms", "style_rules", "roots", "inn_and_abbreviations"}
    if (not isinstance(root, dict) or root.keys() - arrays - {"source", "traps"}
            or not isinstance(root.get("source", ""), str)
            or any(not isinstance(root[k], list) for k in arrays & root.keys())):
        raise ValueError("Unknown glossary schema")
    groups = root.get("traps")
    if not isinstance(groups, list) or not groups:
        raise ValueError("Expected a non-empty traps list")

    metadata = {"stt", "en", "forbidden_raw", "required", "specialty", "ref"}
    hard, context = {}, {}
    fields = {"hard_forbidden": hard, "forbidden": hard, "context_warn": context}
    for index, group in enumerate(groups, 1):
        if (not isinstance(group, dict) or group.keys() - metadata - fields.keys()
                or any(not isinstance(group[k], str) for k in metadata & group.keys())):
            raise ValueError(f"Unknown schema in traps group {index}")
        count = 0
        for name, table in fields.items():
            phrases = group.get(name, [])
            if name == "forbidden" and isinstance(phrases, str):
                phrases = _legacy(phrases)
            if not isinstance(phrases, list):
                raise ValueError(f"Expected a list for {name} in traps group {index}")
            for phrase in phrases:
                table.setdefault(_literal(phrase), index)
            count += len(phrases)
        if not count:
            raise ValueError(f"No matchers in traps group {index}")
    for phrase in hard:
        context.pop(phrase, None)  # Hard takes precedence over a contextual duplicate.
    return Rules(len(groups), tuple(hard.items()), tuple(context.items()))


def _finding(severity, code, message):
    return {"severity": severity, "code": code, "message": message}


def check_terms(target: str, rules: Rules) -> list[dict]:
    """Report each literal once per segment, without including private text."""
    if not isinstance(rules, Rules) or not (rules.hard or rules.context):
        raise ValueError("Load a valid glossary first")
    text = _literal(target)
    findings = []
    for entries, severity, code in (
        (rules.hard, "error", "hard_forbidden"),
        (rules.context, "warning", "context_warn"),
    ):
        for index, (phrase, group) in enumerate(entries, 1):
            if re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text):
                findings.append(_finding(severity, code,
                                         f"traps group {group}, {code} #{index}"))
    return findings


# Preserve case-sensitive SI prefixes. Only explicit spelling aliases are equal.
_ALIASES = {
    "ml": "mL", "l": "L", "mcg": "μg", "ug": "μg", "μl": "μL",
    "hr": "h", "hrs": "h", "hour": "h", "hours": "h", "giờ": "h",
    "minute": "min", "minutes": "min", "phút": "min", "second": "s",
    "seconds": "s", "sec": "s", "giây": "s", "days": "day", "ngày": "day",
    "mm Hg": "mmHg", "cm H2O": "cmH2O", "° C": "°C", "° F": "°F",
}
_UNITS = set(_ALIASES) | set(_ALIASES.values()) | set(
    "mg g kg ng pg mmol mol μmol nmol mEq Eq IU mIU U K Pa kPa MPa "
    "m bar mbar mm cm km nm μm mL dL cL μL nL °C °F J kJ kcal W Hz kHz "
    "mV V A mA mOsm Osm bpm rpm breaths beats mmHg cmH2O mmH2O L ppm ppb psi".split()
)
_NAMES = "|".join(map(re.escape, sorted(_UNITS, key=lambda s: (-len(s), s))))
_UNIT = re.compile(r"\s*(?P<unit>" + _NAMES + r")(?!\w)(?P<power>\^[+-]?\d+)?")
_PERCENT = re.compile(r"\s*([%‰‱])")
_BASIS = re.compile(r"\s*(\()?\s*(w|v|m|kl|tt)\s*/\s*(w|v|m|kl|tt)(?!\w)(?(1)\s*\))", re.I)
_BASIS_HINT = re.compile(
    r"\s*\(?\s*(?:/|[%‰‱]|[a-z]{1,4}\s*/|(?:w|v|m|kl|tt|wt|vol|wv|vv|ww)\b"
    r"|by\s+(?:mass|volume|weight)\b)", re.I
)
# Only connector words ignore case. SI unit symbols and standalone fractions
# keep their own grammar; U+2044 has already been normalized to ASCII slash.
_PER = re.compile(r"\s*(?:[/∕]|per\b|trên\b)", re.IGNORECASE)
_NUMBER = re.compile(r"(?:\d+(?:[.,]\d+)*|[.,]\d+)(?:[eE][+-]?\d+)?")
INLINE = re.compile(r"</?(?:em|strong|sup|sub|i|b)>")
_SUPER = re.compile(r"[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+")
_RANGE = re.compile(r"(?:-|–|—|to|đến)\s*([+-]?)")
# Only explicit comparisons next to a numeral; not a semantic translation checker.
_COMPARISONS = {
    ">=": ("at least", "no less than", "not less than", "no fewer than", "not fewer than",
           "no lower than", "not lower than", "no smaller than", "not smaller than",
           "ít nhất", "tối thiểu", "không dưới", "không ít hơn", "không thấp hơn", "không nhỏ hơn"),
    "<=": ("at most", "up to", "no more than", "not more than", "no greater than",
           "not greater than", "no higher than", "not higher than", "tối đa", "nhiều nhất",
           "không quá", "không vượt quá", "không lớn hơn", "không cao hơn", "không nhiều hơn"),
    ">": ("greater than", "more than", "higher than", "lớn hơn", "nhiều hơn", "cao hơn", "trên"),
    "<": ("less than", "fewer than", "lower than", "smaller than", "ít hơn", "nhỏ hơn",
          "thấp hơn", "dưới"),
    "~": ("approximately", "about", "xấp xỉ", "khoảng"),
}
_WORDS = {word: op for op, words in _COMPARISONS.items() for word in words}
# Match the complete qualifier (including negation) in both QA and study quotes.
# The latter use the original text and offsets, not QA's normalized whitespace.
_LIMIT_WORDS = "|".join(re.escape(w).replace(r"\ ", r"\s+")
                        for w in sorted(_WORDS, key=len, reverse=True))
_LIMIT = rf"(?:[<>!]=|[<>=≤≥≠≈~±]|(?<!\w)(?:{_LIMIT_WORDS}))"
_PREFIX = re.compile(rf"({_LIMIT})?\s*([+-])?$")
_PRE_UNIT = re.compile(r"(?<!\w)(?:" + _NAMES + r")\s*[:=]?\s*$")
_PLAIN = re.compile(r"\s*(?!(?:and|or|to|và|đến|hoặc|x)\b)[^\W\d_]", re.IGNORECASE)


def inline_tags(text: str) -> tuple[list[str], bool]:
    tokens, stack = INLINE.findall(text), []
    for token in tokens:
        if token.startswith("</"):
            if not stack or stack.pop() != token[2:-1]:
                return tokens, False
        else:
            stack.append(token[1:-1])
    return tokens, not stack


def _number(raw):
    # Never guess whether 1,000 is one or one thousand. Keep complex forms opaque.
    if len(raw) > 100 or raw.count(".") + raw.count(",") > 1:
        return raw, True
    ambiguous = bool(re.match(r"^[1-9]\d{0,2}[,.]\d{3}(?!\d)", raw))
    try:
        return Decimal(raw.replace(",", ".")), ambiguous
    except InvalidOperation:
        return raw, True


def _unit(text, start):
    pos, parts = start, []
    while match := _UNIT.match(text, pos):
        name = match["unit"]
        parts.append(_ALIASES.get(name, name) + (match["power"] or ""))
        pos = match.end()
        per = _PER.match(text, pos)
        if not per:
            break
        if not _UNIT.match(text, per.end()):
            return "/".join(parts), pos, True
        pos = per.end()
    if percent := _PERCENT.match(text, pos):
        pos = percent.end()
        suffix = percent[1]
        if basis := _BASIS.match(text, pos):
            pos = basis.end()
            suffix += f"[{basis[2].casefold()}/{basis[3].casefold()}]"
        # 5 mg% and 5 mg, or 0.01% w/v and 0.01% w/w, are not interchangeable.
        return "/".join(parts) + suffix, pos, bool(_BASIS_HINT.match(text, pos))
    unknown = not parts and _PLAIN.match(text, start)
    unsupported = re.match(r"\s*(?:[·⋅^]|[A-Za-zμ]+\^)", text[pos:pos + 20])
    return "/".join(parts), pos, bool(unknown or unsupported)


def _relation(between, first):
    """Recognize signs, comparisons, fractions, ranges and simple operators."""
    gap = between.strip().casefold()
    if not first:
        if match := _RANGE.fullmatch(gap):
            return "range" + match[1]
        if gap in {"/", ":", "±", "+", "^"}:
            return gap
        if gap in {"×", "x", "*"}:
            return "×"
    prefix = _PREFIX.search(gap.replace("–", "-").replace("—", "-"))
    comparison, sign = prefix.groups("")
    return _WORDS.get(comparison, comparison) + sign


# In English prose, only the literal hyphen of a standalone mid-ordinal is
# lexical. Do this before folding genuine Unicode minus into ASCII signs.
_MID_ORDINAL = re.compile(
    r"(?<![\w+−-])mid-(?P<n>[1-9][0-9]{0,2})(?P<suffix>st|nd|rd|th)(?!\w)", re.I
)


def _mid_ordinal(match):
    value = int(match["n"])
    suffix = "th" if 11 <= value % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(value % 10, "th")
    raw = match[0]
    return raw.replace("-", " ", 1) if match["suffix"].casefold() == suffix else raw


def _numbers(text):
    text = _MID_ORDINAL.sub(_mid_ordinal, text)
    # Preserve unit powers through NFKC; convert only explicit scientific notation.
    text = re.sub(r"(?<=\d)([¼½¾⅐-⅞])", r" \1", text)
    text = _SUPER.sub(lambda m: "^" + ud.normalize("NFKC", m[0]), text)
    text = " ".join(ud.normalize("NFKC", text).split()).translate(
        str.maketrans({"≤": "<=", "≥": ">=", "≠": "!=", "−": "-", "⁄": "/", "≈": "~"})
    )
    text = re.sub(r"(\d)\s*[×x*]\s*10\s*\^\s*([+-]?\d+)", r"\1e\2", text)
    tokens, pos, ambiguous = [], 0, False
    while match := _NUMBER.search(text, pos):
        gap = text[pos:match.start()]
        value, uncertain = _number(match[0])
        unit, pos, unknown = _unit(text, match.end())
        relation = _relation(gap, not tokens)
        # Separated digit groups, unparsed words and embedded identifiers need review.
        embedded = gap and gap[-1].isalpha() and not relation
        unit_first = not unit and _PRE_UNIT.search(gap)
        ambiguous |= bool(uncertain or unknown or embedded or unit_first
                          or (tokens and not gap.strip()))
        tokens.append((relation, value, unit))
    return tokens, ambiguous


def check_text(source: str, target: str, rules: Rules, *,
               numeric_text: tuple[str, str] | None = None) -> list[dict]:
    """Check one aligned source/target segment. Warnings require reviewer action."""
    _literal(source)
    findings = check_terms(target, rules)
    # Keep the glossary on literal text, even if adjacent script digits
    # need a distinct view to avoid fusing an exponent with its base.
    if numeric_text is not None:
        source, target = numeric_text
    before, ambiguous_in = _numbers(source)
    after, ambiguous_out = _numbers(target)
    if before != after:
        if Counter(before) == Counter(after):
            findings.append(_finding("warning", "number_order", "Numeric expressions reordered"))
        else:
            findings.append(_finding("error", "numeric_mismatch",
                                     "Numeric value, operator, count or unit differs"))
    if ambiguous_in or ambiguous_out:
        findings.append(_finding("warning", "numeric_ambiguous",
                                 "Verify separator, identifier or unsupported unit manually"))
    return findings
