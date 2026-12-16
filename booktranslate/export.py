"""Built-in, script-free local HTML and integrity receipts for reviewed releases."""
from __future__ import annotations

from collections import defaultdict
from html import escape
from itertools import groupby
from pathlib import Path
import re

from .pipeline import Assessment, INLINE, _prose_only
from .storage import (decode, digest, encode, fields, no_links, read, require,
                      safe_child, version)

_CSS = """
:root {color-scheme:light;--ink:#192e33;--muted:#53696c;--line:#dce3e0;--accent:#0a635d}
*{box-sizing:border-box} body{margin:auto;max-width:72rem;padding:2rem;color:var(--ink);
font:17px/1.6 system-ui,sans-serif;background:#fbfcf8;overflow-wrap:anywhere}
header{border-top:.35rem solid var(--accent);padding-top:1rem}
small,.tag{font:600 .84rem/1.6 system-ui;color:var(--muted)}
h1,h2,h3{line-height:1.25}h1{font-size:clamp(1.65rem,5vw,2.8rem)} h2{margin-top:2.2rem}
h1,h3,b{color:var(--accent)}a{color:var(--accent);text-underline-offset:3px}
article{padding:1rem 0;border-top:1px solid var(--line)}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:1.7rem}
p{white-space:pre-wrap;margin:.42rem 0;font-family:Georgia,serif;font-size:1.16rem}
.english{color:var(--muted)}.issue{color:#85290e;background:#fff1e9;padding:.6rem}
table{width:100%;border-collapse:collapse}td,th{text-align:left;vertical-align:top;
padding:.6rem;border:1px solid var(--line);overflow-wrap:anywhere}
img{display:block;max-width:min(100%,38rem);max-height:28rem;margin:.7rem auto}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.86rem;padding:1rem;background:#edf3f1}
@media(max-width:44rem){body{padding:1rem}.pair{grid-template-columns:1fr;gap:.3rem}}
@media print{body{padding:0;color:black}article,img{break-inside:avoid}}
"""


_PROOF_CSS = """
nav{margin:1.5rem 0;border-block:1px solid var(--line);padding:.25rem 0 1rem}
nav h2{margin-top:.65rem;font-size:1.35rem}
nav ol{margin:0;padding-left:1.7rem}nav li{padding:.32rem 0}
nav a,.back{display:inline-block;max-width:100%;padding:.18rem 0}
:target,:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
[id]{scroll-margin-block:1rem}.issue{margin:.6rem 0}.back{font-size:.92rem}
"""


def _safe_span(text: str) -> str:
    # Only exact, attribute-free formatting markers are interpreted.
    out, start = [], 0
    for tag in INLINE.finditer(text):
        out.extend((escape(text[start:tag.start()]), tag.group()))
        start = tag.end()
    return "".join(out) + escape(text[start:])


def _study_html(item: dict) -> str:
    if item["type"] == "mcq":
        details = f'<h3>{escape(item["stem"])}</h3><ol>'
        for i, option in enumerate(item["options"], 1):
            marker = " ✓" if i == item["answer"] else ""
            details += f'<li><b>{escape(option["text"])}{marker}</b><br>{escape(option["rationale"])}</li>'
        details += "</ol>"
    elif item["type"] == "flashcard":
        details = f'<h3>{escape(item["front"])}</h3><p>{escape(item["back"])}</p>'
    else:
        details = f'<p>{escape(item["text"])}</p>'
    return (details + f'<small>Trích dẫn: {escape(item["evidence"])}</small>'
            f'<details><summary>Dữ liệu xuất</summary><pre>{escape(encode(item).decode())}</pre></details>')


def _reader_tables(records: list[dict]) -> dict[str, str]:
    """Rectangular runs render as a grid. Sparse runs keep explicit cell coordinates."""
    rendered = {}
    for key, cells in groupby(records, key=lambda r: (r.get("table"), r["page"])):
        table, page = key
        if not table:
            continue
        rows = list(cells)
        height, width = max(c["row"] for c in rows), max(c["col"] for c in rows)
        if height * width != len(rows):
            continue
        grid = {(c["row"], c["col"]): c for c in rows}
        html = [f'<table><caption>Bảng {table} · tr. {page}</caption><tbody>']
        for i in range(1, height + 1):
            html.append("<tr>")
            for j in range(1, width + 1):
                cell = grid[i, j]
                rendered[cell["id"]] = ""
                html.append(f'<td id="seg-{cell["id"]}">{_safe_span(cell["translation"])}</td>')
            html.append("</tr>")
        rendered[rows[0]["id"]] = "".join(html + ["</tbody></table>"])
    return rendered


_SEVERITY = {"error": "Lỗi chặn", "warning": "Cảnh báo"}
_STUDY_KIND = {"mcq": "Câu trắc nghiệm", "flashcard": "Thẻ ôn tập", "cloze": "Thẻ điền khuyết"}


def _index_link(target: str, label: str, source: dict, action: str) -> str:
    location = f'Chương {escape(source["chapter"])} · trang {source["page"]}'
    return (f'<li><a id="idx-{target}" href="#{target}">'
            f'<strong>{label}</strong> · {location} · {action}</a></li>')


def _back(target: str, name: str) -> str:
    return f'<a class="back" href="#idx-{target}">Về danh sách · {name}</a>'


def _review_index(run: Assessment) -> str:
    """Group only the links by priority; leave QA order and decisions untouched."""
    if not run.report["findings"] and not run.items:
        return '<p>Không có mục cần tra cứu. Bản dịch vẫn cần người duyệt.</p>'
    sources = {("translation", row["id"]): row for row in run.segments}
    sources.update({("study", item["id"]): item["source"] for item in run.items})
    rows = []
    for severity, label in _SEVERITY.items():
        for finding in run.report["findings"]:
            if finding["severity"] != severity:
                continue
            fid = finding["finding_id"]
            source = sources[finding["scope"], finding["id"]]
            action = "Xem lỗi cần sửa" if severity == "error" else "Đối chiếu cảnh báo"
            subject = "học liệu" if finding["scope"] == "study" else "đoạn"
            rows.append(_index_link(f"finding-{fid}", f"{label} {fid}", source,
                                    f'{action}: {subject} {finding["id"]}'))
    for item in run.items:
        key = item["id"]
        kind = _STUDY_KIND[item["type"]]
        rows.append(_index_link(f"study-{key}", f"Học liệu {key}", item["source"],
                                f"Xem lại: {kind}"))
    return ('<nav aria-label="Danh sách đối chiếu"><h2>Danh sách đối chiếu</h2>'
            '<small>Mở liên kết không thay cho việc duyệt.</small><ol>'
            + "\n".join(rows) + '</ol></nav>')


_NOTE_EDGE = re.compile(
    r"(?P<sentence>[^\W\d_]+(?: [^\W\d_]+)*\.)(?P<space> ?)"
    r"<sup>(?P<note>[1-9][0-9]{0,3})</sup>(?P<next>(?: [^\W\d_]+)+\.)?"
)
# A stand-alone "A" can also mean ampere. Only recognize a complete, plain
# follow-up sentence with an unmistakable study/report noun on each side.
_EN_FOLLOWUP = re.compile(r" A (?:(?:separate|related|later|subsequent) )?"
                          r"(?:study|report|paper|review)\.")
_VI_FOLLOWUP = re.compile(r" Một (?:nghiên cứu|báo cáo|bài báo|bài tổng quan)"
                          r"(?: khác| riêng| tiếp theo)?\.")
_NOTE_EDGE_HINT = (
    '<br><span class="note-boundary-hint">Cần đối chiếu trang gốc: kiểm tra dấu câu, '
    'vị trí số mũ và ranh giới câu. Chưa xác nhận số mũ là trích dẫn; '
    'lỗi vẫn chặn xuất.</span>'
)


def _suggest_note_boundary(row: dict) -> bool:
    """Suggest a visual check only; this does not classify a number as a note."""
    if row["kind"] != "paragraph" or row.get("split_count", 0):
        return False
    en, vi = (_NOTE_EDGE.fullmatch(row[key]) for key in ("text", "vi"))
    if (not en or not vi or en["note"] != vi["note"]
            or not all(_prose_only(side["sentence"]) for side in (en, vi))):
        return False
    if not en["next"] and not vi["next"]:
        return en["space"] != vi["space"]
    return bool(not en["space"] and not vi["space"]
                and _EN_FOLLOWUP.fullmatch(en["next"] or "")
                and _VI_FOLLOWUP.fullmatch(vi["next"] or ""))



def _html(run: Assessment, proof: bool, demo: bool = False) -> bytes:
    cfg = run.source.project
    title = escape(cfg["title"])
    stamp = "ĐỐI CHIẾU · CHƯA DUYỆT" if proof else "BẢN ĐỌC · ĐÃ DUYỆT CỤC BỘ"
    if not proof and demo:
        stamp = "BẢN MẪU · DỮ LIỆU GIẢ"
    lines = [
        '<!doctype html><html lang="vi"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        'img-src \'self\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">',
        f"<title>{title}</title><style>{_CSS + _PROOF_CSS if proof else _CSS}</style></head><body>",
        f"<header><small>{stamp}</small><h1>{title}</h1>",
        f'<small>{run.report["chapters"]} chương · {run.report["segments"]} đoạn · '
        f'{run.report["assets"]} hình · {run.report["fingerprint"][:12]}</small></header>',
    ]
    annotated = defaultdict(list)
    if proof:
        lines.append(f'<p>{len(run.report["errors"])} lỗi · '
                     f'{len(run.report["warnings"])} cảnh báo · '
                     f'{len(run.items)} học liệu cần đọc lại</p>')
        lines.append(_review_index(run))
        findings = run.report["findings"]
        rows = {row["id"]: row for row in run.segments}
        other_errors = {f["id"] for f in findings if f["scope"] == "translation"
                        and f["severity"] == "error" and f["code"] != "numeric_mismatch"}
        for f in findings:
            fid = f["finding_id"]
            target = f"finding-{fid}"
            hint = ""
            if (f["scope"] == "translation" and f["severity"] == "error"
                    and f["code"] == "numeric_mismatch" and f["id"] not in other_errors
                    and _suggest_note_boundary(rows[f["id"]])):
                hint = _NOTE_EDGE_HINT
            annotated[f["scope"], f["id"]].append(
                f'<div class="issue" id="{target}" tabindex="-1">'
                f'<strong>{_SEVERITY[f["severity"]]} {fid}</strong> · {escape(f["code"])}: '
                f'{escape(f["message"])}{hint}<br>{_back(target, fid)}</div>')
    chapters = groupby(run.segments, key=lambda row: row["chapter"])
    for cid, group in chapters:
        segments = list(group)
        lines.append(f'<h2>{escape(segments[0]["chapter_title"])}</h2>')
        tables = {} if proof else _reader_tables(segments)
        for row in segments:
            if row["id"] in tables:
                lines.append(tables[row["id"]])
                continue
            loc = f'{cid} · tr. {row["page"]} · {row["id"]}'
            if "table" in row:
                loc += f' · bảng {row["table"]} · hàng {row["row"]}, cột {row["col"]}'
            lines.append(f'<article id="seg-{row["id"]}"><small>{escape(loc)}</small>')
            if "asset" in row:
                lines.append(f'<img src="{escape(row["asset"])}" alt="{escape(row["translation"])}">')
            if proof:
                lines.extend(annotated["translation", row["id"]])
                lines.append('<div class="pair"><div><b>EN</b>'
                             f'<p lang="en" class="english">{escape(row["text"])}</p></div>'
                             f'<div><b>VI</b><p>{escape(row["vi"])}</p></div></div>')
            else:
                tag = "h3" if row["kind"] == "heading" else "p"
                lines.append(f'<{tag}>{_safe_span(row["translation"])}</{tag}>')
            lines.append("</article>")
    if proof and run.items:
        lines.append("<h2>Học liệu cần duyệt cùng bản dịch</h2>")
        for item in run.items:
            target = f'study-{item["id"]}'
            lines.append(f'<article id="{target}" tabindex="-1">'
                         f'{_back(target, item["id"])}<br>'
                         f'<a href="#seg-{item["segment_id"]}">{item["id"]} '
                         f'· {item["type"]} · xem đoạn gốc</a>')
            lines.extend(annotated["study", item["id"]])
            lines.append(_study_html(item) + "</article>")
    lines.append("</body></html>")
    return "\n".join(lines).encode("utf-8")


def proof_files(run: Assessment) -> dict[str, bytes]:
    return {"proof.html": _html(run, True), "qa.json": encode(run.report),
            "review.json": encode(run.decision()), **run.source.assets}


def release_files(run: Assessment, decision: dict) -> dict[str, bytes]:
    run.require_approval(decision)
    cfg, report = run.source.project, run.report
    book = {"schema": 1, "book": cfg["book"], "title": cfg["title"],
            "fingerprint": report["fingerprint"], "segments": run.segments}
    if "origin" in cfg:
        book["origin"] = cfg["origin"]
    files = {"book.json": encode(book),
             "reader.html": _html(run, False, decision["reviewer"] == "DEMO_ONLY"),
             "qa.json": encode(report), "review.json": encode(decision), **run.source.assets}
    for kind in ("mcq", "flashcard", "cloze"):
        items = [r for r in run.items if r["type"] == kind]
        if items:
            files[f"study/{kind}.json"] = encode({
                "schema": 1, "fingerprint": report["fingerprint"], "items": items})
    files["receipt.json"] = encode({"schema": 1, "fingerprint": report["fingerprint"],
                                    "files": {k: digest(v) for k, v in files.items()}})
    return files


def verify(root: Path, expected: str | None = None) -> str:
    """Verify integrity, not signer identity; pin the receipt SHA separately for trust."""
    raw = read(root / "receipt.json")
    sha = digest(raw)
    require(expected is None or expected == sha, "receipt hash differs from trusted SHA")
    receipt = decode(raw)
    fields(receipt, "schema fingerprint files")
    version(receipt)
    files = receipt["files"]
    require(isinstance(files, dict) and
            {"book.json", "qa.json", "review.json", "reader.html"} <= files.keys() and
            "receipt.json" not in files, "incomplete receipt")
    actual = set()
    for item in root.rglob("*"):
        no_links(item)
        if not item.is_dir():
            actual.add(item.relative_to(root).as_posix())
    require(actual == set(files) | {"receipt.json"}, "unexpected or missing output files")
    for name, wanted in files.items():
        data = read(safe_child(root, name), 256 * 1024 * 1024)
        require(digest(data) == wanted, f"hash mismatch: {name}")
        if name.endswith(".json"):
            obj = decode(data)
            require(isinstance(obj, dict) and obj.get("fingerprint") == receipt["fingerprint"],
                    f"inconsistent fingerprint: {name}")
    return sha
