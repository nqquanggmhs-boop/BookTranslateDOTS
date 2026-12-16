"""A single source snapshot feeds a local bilingual proof, reader and study exports."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
import re
import unicodedata

from . import __version__, study
from .guardrails import (INLINE, Rules, _NAMES, _UNITS, _WORDS, _numbers, check_terms,
                         check_text, inline_tags, parse_rules)
from .intake import load_source
from .storage import (decode, digest, encode, fields, filename, fingerprint,
                      identifier, no_links, plain, read, require, version)

SPLIT = "||SPLIT||"
SCRIPT_TAGS = {"<sup>", "</sup>", "<sub>", "</sub>"}
SCRIPT_UNIT = re.compile(rf"(?<![^\W\d_])(?:{_NAMES})$")
_PAGE_ONLY = re.compile(r"(?:(?:page|p\.|trang|tr\.)\s*)?\d{1,7}(?:\s*(?:/|of)\s*\d{1,7})?",
                        re.IGNORECASE)
WIRE_VERSION = "booktranslate:" + __version__


def _script_parts(text: str) -> list[str]:
    # Only after checking balanced matching tags. Emphasis can split a number.
    # Split first so removing emphasis cannot synthesize extra script tags.
    parts = re.split(r"(</?su[bp]>)", text)
    return [part if i % 2 else INLINE.sub("", part) for i, part in enumerate(parts)]


# This is not a classifier for arbitrary words, names, or reference IDs.
# Require an explicit bilingual citation anchor, not merely adjacent letters.
_CITATION = (("et al.", "và cộng sự"), ("study.", "nghiên cứu"), ("paper.", "bài báo"))
_REPORT = (("found", "ghi nhận"), ("reported", "báo cáo"), ("showed", "cho thấy"))
_NOT_PROSE = {word.casefold() for phrase in (*_UNITS, *_WORDS) for word in phrase.split()}
_NOT_PROSE.update("""
    to đến tới per minimum maximum zero one two three four five six seven eight nine ten eleven
    twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty
    fifty sixty seventy eighty ninety hundred thousand million billion trillion dozen half quarter
    single double triple twice percent gram grams milligram milligrams microgram micrograms liters
    milliliters millimeters centimeters units không một mốt hai ba bốn tư năm lăm sáu bảy tám chín
    mười mươi trăm nghìn ngàn triệu tỷ tỉ chục tá nửa rưỡi gấp lần phần liều mét lít
""".split())


def _prose_only(text):
    # Reject any non-note quantity, even if a generic tokenizer could be
    # tricked by a grouped decimal, scale word, code or unsupported unit.
    if (unicodedata.normalize("NFKC", text) != text
            or any(c.isnumeric() or not (c.isalpha() or c.isspace() or c in ".,;") for c in text)):
        return False
    return all(len(word) > 1 and (word.islower() or word.istitle())
               and word.casefold() not in _NOT_PROSE
               for word in re.findall(r"\w+", text))


def _citation_slots(en, vi):
    """Opt in only a whole note-only paragraph. Otherwise retain the old gate."""
    if en[1::2] != ["<sup>", "</sup>"] * (len(en) // 4):
        return set()
    slots = set(range(2, len(en), 4))
    for i in slots:
        if en[i] != vi[i] or not re.fullmatch(r"[1-9][0-9]{0,3}", en[i]):
            return set()
    for i in range(0, len(en), 4):
        left, right = (unicodedata.normalize("NFC", parts[i]) for parts in (en, vi))
        if not (_prose_only(left) and _prose_only(right)):
            return set()
        if i and not (i == len(en) - 1 and not left and not right):
            for a, b in _REPORT:
                if (re.match(r" " + a + r"\b", left.casefold())
                        and re.match(r" " + b + r"\b", right.casefold())):
                    left, right = left[len(a) + 1:], right[len(b) + 1:]
                    break
            else:
                return set()
        if i < len(en) - 1:
            for a, b in _CITATION:
                if ((" " + left.casefold()).endswith(" " + a)
                        and (" " + right.casefold()).endswith(" " + b)):
                    left, right = left[:-len(a)], right[:-len(b)]
                    break
            else:
                return set()
        # Unknown context, including author names, must match exactly.
        if left != right:
            return set()
    return slots


# Narrow boundary for an unchanged terminal note after a prose date.
_YEAR_CUE = re.compile(
    r"(?<!\w)(?:in|year|năm)\s+((?:1[0-9]|20)[0-9]{2})(?!(?:\w|[.,]\d))", re.I
)


def _terminal_year_note(en, vi):
    """Do not read sentence punctuation and an exact raised note ID as a decimal."""
    if any(len(parts) < 5 or parts[-4] != "<sup>" or parts[-2] != "</sup>"
           or parts[-1].strip() or not re.fullmatch(r"[1-9][0-9]{0,3}", parts[-3])
           for parts in (en, vi)) or en[-3] != vi[-3]:
        return set()
    tails = []
    for parts in (en, vi):
        prose = parts[-5].rstrip()
        if SPLIT in prose or not re.search(r"[^\W_]\.$", prose):
            return set()
        # A year in a previous sentence cannot explain the current note boundary.
        tails.append(re.split(r"(?<=[.!?])\s+", prose)[-1])
    for terminal, peer in (tails, tails[::-1]):
        for year in _YEAR_CUE.finditer(terminal):
            if terminal[year.end():] == "." and any(
                hit[1] == year[1] for hit in _YEAR_CUE.finditer(peer)
            ):
                return {len(en) - 3}
    return set()


def _script_view(text: str | list[str], citations=frozenset()) -> tuple[list, str]:
    """Keep positional numeric evidence for each ordered sup/sub region."""
    parts = _script_parts(text) if isinstance(text, str) else text
    profile, view = [], []
    depth, active = 0, False
    for i in range(0, len(parts), 2):
        if i:
            depth += -1 if parts[i - 1].startswith("</") else 1
        region = parts[i].replace(SPLIT, " ")
        numbers, _ = _numbers(region)
        if depth:
            # The numeric tokenizer associates signs with the next number;
            # pin suffixes too, including a sign isolated by a nested tag.
            compact = "".join(region.replace("−", "-").split())
            marks = "".join(c for c in compact if c.isdigit() or c in "+-±∓⁺⁻₊₋")
            if not numbers and marks != compact:  # e.g. a hyphen in a note
                marks = ""
            active |= bool(numbers or marks)
            split = SPLIT in parts[i] or parts[i - 2].rstrip().endswith(SPLIT)
            profile.append((numbers, marks, split))
        else:
            # Reordering unrelated quantities in one region remains a warning.
            tail = region.rstrip()
            attached = i + 1 < len(parts) and (tail[-1:].isdigit() or SCRIPT_UNIT.search(tail))
            profile.append((Counter(numbers), numbers[-1] if numbers and attached else None))

        # Don't fuse adjacent digits. Retain unit powers in rates (cm^2/s)
        # and other unit names that span a subscript boundary.
        previous = parts[i - 2].rstrip() if i else ""
        if i in citations:
            # Bound the unchanged note ID in the numeric view only, after
            # checking its actual digits, script position and signs above.
            region = "[" + region + "]"
        elif i and parts[i - 1] == "<sup>" and SCRIPT_UNIT.search(previous) and (
                power := re.fullmatch(r"([+−-]?)\s*(\d+)", region.strip())):
            view[-1] = view[-1].rstrip()
            region = "^" + power[1] + power[2]
        elif previous[-1:].isdigit() and region.lstrip()[:1].isdigit():
            view.append(" ")
        view.append(region)
    return (profile if active else []), "".join(view)


def _qa(unit: dict, vi: str, rules: Rules) -> list[dict]:
    source = unit["text"]
    problems = []

    def error(code: str, message: str) -> None:
        problems.append({"severity": "error", "code": code, "message": message})

    if unit["kind"] == "reference":
        if vi != source:
            error("changed_reference", "Keep reference segments verbatim.")
        return problems
    if vi.count(SPLIT) != unit.get("split_count", 0) or any(
            not INLINE.sub("", part).strip() for part in vi.split(SPLIT)):
        error("split", "Wrong number of split markers or empty fragment.")
    original, good_original = inline_tags(source)
    translated, good_translation = inline_tags(vi)
    numeric_text = boundary_text = None
    region_mismatch = False
    if original != translated or not good_original or not good_translation:
        error("inline_tags", "Restore balanced inline tags and their original order.")
    elif any(tag in SCRIPT_TAGS for tag in original):
        en_parts, vi_parts = _script_parts(source), _script_parts(vi)
        citations = set()
        if unit["kind"] == "paragraph":
            citations = _citation_slots(en_parts, vi_parts) | _terminal_year_note(en_parts, vi_parts)
        if citations:
            problems.append({"severity": "warning", "code": "citation_boundary",
                             "message": f"Check note placement and punctuation ({len(citations)})."})
            # A terminal word must not escape a literal trap by joining its
            # note ID. Check this boundary in addition to the raw glossary.
            boundary_text = "".join((" " if i in citations else "") + vi_parts[i]
                                    for i in range(0, len(vi_parts), 2)).replace(SPLIT, " ")
        before, en_view = _script_view(en_parts, citations)
        after, vi_view = _script_view(vi_parts, citations)
        if before != after:
            # Script entries have (numbers, signs, split); baseline entries
            # have (number counts, attached base). Only the first is a change
            # inside a sup/sub region, but both must remain blocking.
            if [part for part in before if len(part) == 3] != [
                    part for part in after if len(part) == 3]:
                error("numeric_script", "Restore numbers and signs in their original sup/sub regions.")
            else:
                region_mismatch = True
        if before or after:
            numeric_text = en_view, vi_view
    clean_en = INLINE.sub("", source).strip()
    clean_vi = INLINE.sub("", vi.replace(SPLIT, " ")).strip()
    require(clean_en and clean_vi, "segment without usable text")
    text_findings = check_text(clean_en, clean_vi, rules, numeric_text=numeric_text)
    if region_mismatch and not any(item["severity"] == "error" and item["code"] == "numeric_mismatch"
                                   for item in text_findings):
        error("numeric_scope", "Restore numbers and signs to their original regions around inline scripts.")
    problems.extend(text_findings)
    if boundary_text is not None:
        for finding in check_terms(boundary_text, rules):
            if finding not in problems:
                problems.append(finding)
    if clean_en.casefold() == clean_vi.casefold() and re.search("[a-zA-Z]", clean_en):
        problems.append({"severity": "warning", "code": "unchanged",
                         "message": "Confirm intentional retention of source text."})
    return problems


@dataclass(frozen=True)
class Source:
    project: dict
    records: list[dict]
    assets: dict[str, bytes]
    fingerprint: str

    def pdf_page_markers(self) -> dict[str, int]:
        """A lone folio can be the only text layer on an otherwise scanned page.

        Check the entire normalized page, not every short string or table cell.
        This is a review signal, not an image detector or proof of coverage.
        """
        if self.project.get("origin", {}).get("format") != "pdf":
            return {}
        markers = {}
        for _, group in groupby(self.records, key=lambda r: (r["chapter"], r["page"])):
            row = next(group)
            if row["kind"] != "paragraph" or next(group, None) is not None:
                continue
            text = row["text"].strip()
            if len(text) > 2 and text[0] in "-–—" and text[0] == text[-1]:
                text = text[1:-1].strip()
            if _PAGE_ONLY.fullmatch(text):
                markers[row["id"]] = row["page"]
        return markers

    def packet(self, values: dict[str, str] | None = None) -> dict:
        """Deterministic local translation-provider boundary. No implicit fallback."""
        values = values or {}
        return {"schema": 1, "source_fingerprint": self.fingerprint, "units": [
            {"uid": r["id"], "source_sha256": r["source_sha256"], "en": r["text"],
             "vi": values.get(r["id"], r["text"] if r["kind"] == "reference" else "")}
            for r in self.records
        ]}


def load_project(path: Path) -> Source:
    project = decode(read(path, 1024 * 1024))
    fields(project, "schema book title source rules translations", "study origin expected_rule_groups")
    version(project)
    identifier(project["book"])
    plain(project["title"], "book title", 500)
    if "expected_rule_groups" in project:
        n = project["expected_rule_groups"]
        require(type(n) is int and n > 0, "invalid expected_rule_groups")
    if "origin" in project:
        origin = project["origin"]
        fields(origin, "format input_sha256")
        require(origin["format"] in ("pdf", "luka", "gmhs", "gmhs-visual") and
                isinstance(origin["input_sha256"], str) and
                re.fullmatch("[0-9a-f]{64}", origin["input_sha256"]), "invalid origin")
    used = {path.name.casefold()}
    if project.get("origin", {}).get("format") == "gmhs-visual":
        used.add("gmhs-visual.json")
    for key in ("source", "rules", "translations", "study"):
        if key in project:
            name = filename(project[key])
            require(name.endswith(".json") and name.casefold() not in used,
                    f"invalid or repeated project path: {key}")
            used.add(name.casefold())
    require(project["translations"].casefold() != "segments.json", "reserved packet name")
    source_path = path.parent / project["source"]
    raw = read(source_path)
    if project.get("origin", {}).get("format") == "gmhs-visual":
        sidecar = read(path.parent / "gmhs-visual.json")
        require(digest(sidecar) == origin["input_sha256"], "changed GMHS visual metadata")
        metadata = decode(sidecar)
        require(isinstance(metadata, dict) and metadata.get("source_sha256") == digest(raw),
                "GMHS visual metadata does not match source")
        version(metadata)
    records, assets = load_source(source_path)
    require(read(source_path) == raw, "source changed while loading")
    raw_index = decode(raw)
    inputs = {"book": project["book"], "title": project["title"],
              "origin": project.get("origin"), "source": digest(raw),
              "segments": records, "assets": {k: digest(v) for k, v in assets.items()}}
    if "luka_manifest" in raw_index:
        inputs["figure_manifest"] = digest(read(path.parent / "assets/manifest.json"))
    return Source(project, records, assets, fingerprint(inputs))


def prepare(path: Path) -> dict[str, bytes]:
    """Do not include private rules or draft study material in a translator packet."""
    source = load_project(path)
    return {source.project["translations"]: encode(source.packet()),
            "segments.json": encode(source.records), **source.assets}


def _translations(raw: bytes, source: Source, *, allow_pending: bool = False) -> dict[str, str]:
    data = decode(raw)
    fields(data, "schema source_fingerprint units")
    version(data)
    require(data["source_fingerprint"] == source.fingerprint,
            "source or asset changed; regenerate translation packet")
    units = data["units"]
    require(isinstance(units, list) and len(units) == len(source.records),
            "missing or extra translation units")
    translated = {}
    for record, result in zip(source.records, units, strict=True):
        fields(result, "uid source_sha256 en vi")
        key = record["id"]
        require(result["uid"] == key and result["source_sha256"] == record["source_sha256"]
                and result["en"] == record["text"], f"{key}: stale or reordered unit")
        vi = result["vi"]
        translated[key] = "" if allow_pending and vi == "" else plain(vi, f"{key} translation")
    return translated


@dataclass(frozen=True)
class Assessment:
    source: Source
    segments: list[dict]
    items: list[dict]
    report: dict

    @property
    def blocked(self) -> bool:
        return bool(self.report["errors"])

    def decision(self) -> dict:
        return {"schema": 1, "fingerprint": self.report["fingerprint"], "reviewer": "",
                "approve_book": False, "approve_study": False, "acknowledge": []}

    def require_approval(self, decision: dict) -> None:
        require(not self.blocked, "QA failed; release blocked")
        fields(decision, " ".join(self.decision()))
        version(decision)
        require(decision["fingerprint"] == self.report["fingerprint"],
                "approval is stale; check and review again")
        name = plain(decision["reviewer"], "reviewer", 120)
        require(any(c.isalnum() for c in name), "reviewer must include a visible name")
        require(decision["approve_book"] is True and
                decision["approve_study"] is bool(self.items),
                "explicit book/study decision required")
        ack = decision["acknowledge"]
        require(isinstance(ack, list) and all(isinstance(i, str) for i in ack)
                and sorted(ack) == sorted(self.report["warnings"]),
                "acknowledge every warning exactly once")


def review_marker(packet: Path) -> tuple[Path, str | None]:
    """Reserve a per-packet approval round, without altering v1 packets or previous reviews."""
    marker = packet.with_name(".medloom-review-" + packet.name)
    no_links(marker)
    try:
        marker.lstat()
    except FileNotFoundError:
        return marker, None
    token = read(marker, 96)
    require(re.fullmatch(rb"medloom-review-v1:[0-9a-f]{64}", token),
            "invalid local review round")
    return marker, digest(token)


def load_rules(root: Path, cfg: dict) -> tuple[Rules, str]:
    rules_path = root / cfg["rules"]
    glossary = read(rules_path)
    decode(glossary)  # validates finite numbers, Unicode and duplicate keys
    rules = parse_rules(glossary)
    require(cfg.get("expected_rule_groups", rules.group_count) == rules.group_count,
            "rule group count mismatch")
    return rules, digest(glossary)


def assess(path: Path) -> Assessment:
    source = load_project(path)
    root, cfg = path.parent, source.project
    rules, rules_sha = load_rules(root, cfg)
    packet = root / cfg["translations"]
    responses = read(packet)
    targets = _translations(responses, source)
    segments, issues = [], []
    markers = source.pdf_page_markers()
    for row in source.records:
        uid = row["id"]
        vi = targets[uid]
        if uid in markers:
            issues.append(dict(severity="warning", scope="translation", id=uid,
                               code="pdf_page_marker_only",
                               message=f"Trang PDF {markers[uid]} chỉ có dấu hiệu số trang. "
                                       "Đối chiếu PDF gốc; nếu thiếu nội dung, nhập lại trước khi duyệt."))
        for issue in _qa(row, vi, rules):
            issues.append(dict(issue, scope="translation", id=uid))
        merged = dict(row, book=cfg["book"], vi=vi,
                      translation=vi.replace(SPLIT, " "), translation_sha256=digest(vi.encode()))
        if "asset" in merged:
            merged["asset_sha256"] = digest(source.assets[row["asset"]])
        segments.append(merged)

    drafts, items = b"", []
    if "study" in cfg:
        drafts = read(root / cfg["study"])
        items, extra = study.validate(decode(drafts), {s["id"]: s for s in segments}, rules)
        issues.extend(extra)
    for n, issue in enumerate(issues, 1):
        require(issue["severity"] in ("warning", "error"), "unrecognized QA severity")
        issue["finding_id"] = f"F{n:05d}"
    inputs = {"pipeline": WIRE_VERSION, "project": fingerprint(cfg),
              "source": source.fingerprint, "rules": rules_sha,
              "translations": digest(responses), "study": digest(drafts) if drafts else None}
    _, review_round = review_marker(packet)
    if review_round is not None:
        inputs["review_round"] = review_round
    report = {
        "schema": 1, "book": cfg["book"], "inputs": inputs,
        "fingerprint": fingerprint([inputs, segments, items, issues]),
        "chapters": len({s["chapter"] for s in segments}),
        "pages": len({(s["chapter"], s["page"]) for s in segments}),
        "segments": len(segments), "assets": len(source.assets),
        "study_items": len(items), "rule_groups": rules.group_count,
        "errors": [x["finding_id"] for x in issues if x["severity"] == "error"],
        "warnings": [x["finding_id"] for x in issues if x["severity"] == "warning"],
        "findings": issues,
    }
    return Assessment(source, segments, items, report)
