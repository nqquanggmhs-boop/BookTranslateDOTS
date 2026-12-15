"""Check a pinned, single-batch chapter against its source before a paired preview."""
from __future__ import annotations

import argparse
from io import BytesIO
import json
from pathlib import Path
import sys

from .adapters import _HEADINGS, _PROSE, _rows
from .import_gmhs import _english, _records, _table_geometry
from .page_compose import _near_size, _pdf
from .pipeline import assess
from .proof_bundle import _check_placement, _pinned, build, coverage
from .storage import (decode, digest, encode, fields, identifier, publish, read, require,
                      version, write_files)

PDF_LIMIT = 256 * 1024 * 1024


def _regions(regions, rows, measured, *, detached=()):
    """Every region must expand to the exact ordered source records, not a subset."""
    expected = []
    for region in _records(regions):
        uid, kind = identifier(region["id"]), region["kind"]
        if kind == "table":
            fields(region, "id kind rows_en bbox",
                   "title_en title_bbox footnote_en footnote_bbox rotated cell_colspans cell_rowspans")
            _table_geometry(region, ("rows_en",))
            if region.get("title_en"):
                expected.append((uid + "_title", "heading", region["title_en"]))
            for cell, _ in _rows(region, uid + "_rows", 1):
                expected.append((cell["id"], "table_cell", cell["text"]))
            if region.get("footnote_en"):
                expected.append((uid + "_foot", "paragraph", region["footnote_en"]))
        elif kind == "figure_caption":
            fields(region, "id kind en image graphic_bbox bbox",
                   "cont_bbox fig_num tier1_axis_candidates")
            labels = _records(region.get("tier1_axis_candidates", []))
            require(bool(labels) != (uid in detached), "wrong figure route or unclassified plate")
            expected.append((uid, "caption", region["en"]))
            for n, label in enumerate(labels, 1):
                fields(label, "bbox", "text_en en dir")
                require(encode(label.get("dir", [1, 0])) == encode([1, 0]), "rotated label")
                expected.append((f"{uid}-label-{n}", "label", _english(label)))
        else:
            require(kind in _HEADINGS | _PROSE, "unhandled source region")
            fields(region, "id kind", "bbox en")
            if "bbox" in region:
                require(region["bbox"] == measured["boxes"][uid][0], "changed source text box")
            expected.append((uid, "heading" if kind in _HEADINGS else "paragraph", region.get("en")))
    for (uid, kind, text), row in zip(expected, rows, strict=True):
        require((uid, kind) == (row["id"], row["kind"]) and
                (text is None or text == row["text"]), "unrepresented or changed source region")


def reconcile(run, plan, inventory, source, request, chapter, first, last, expected):
    """Compare the assignment, independent request, entire source map and intake."""
    fields(request, "schema chapter coverage_sha256 source_pdf_sha256 pages")
    version(request)
    fields(source, "chapter_slug pages")
    pages = _records(request["pages"])
    require(identifier(chapter) == source["chapter_slug"] == request["chapter"]
            and request["coverage_sha256"] == expected, "wrong chapter or coverage")
    require(type(first) is type(last) is int and 1 <= first <= last and
            last - first + 1 == len(pages), "partial chapter request")
    groups = {}
    for row in run.segments:
        groups.setdefault(row["page"], []).append(row)
    for number, wanted, mapped, loaded, measured in zip(
            range(first, last + 1), pages, _records(source["pages"]), inventory["pages"],
            plan["pages"], strict=True):
        fields(wanted, "source_page printed route ids")
        fields(mapped, "page_num_1based book_page width height regions", "page_index")
        require(wanted["route"] == "standard", "specialist route needs separate review")
        require(loaded["chapter"] == chapter and type(loaded["printed"]) is int and
                encode([wanted["source_page"], mapped["page_num_1based"], loaded["source_page"],
                        mapped.get("page_index", number - 1), wanted["printed"], mapped["book_page"]])
                == encode([number, number, number, number - 1, loaded["printed"], loaded["printed"]]),
                "page or folio differs")
        require(measured["size"] == [mapped["width"], mapped["height"]] and
                wanted["ids"] == [item["id"] for item in loaded["items"]],
                "size or independent item census differs")
        _regions(mapped["regions"], groups[number], measured)
    return groups


def _text(page, layout, rows):
    # One plain, horizontal source run per non-label record. Vector paths, clipping,
    # hidden text, external objects and unmodelled source operators need review.
    operations = page.get_contents().operations
    allowed = {b"BT", b"ET", b"Tf", b"TL", b"T*", b"Tm", b"Tj", b"q", b"Q", b"cm",
               b"INLINE IMAGE"}
    require(all(op in allowed for _, op in operations), "unsupported source content")
    observed = []

    def collect(text, cm, tm, font, size):
        if text.strip():
            require(cm == [1, 0, 0, 1, 0, 0] and tm[:4] == [1, 0, 0, 1] and size > 0,
                    "unsupported source text transform")
            observed.append((text.split(), tm[4], layout["size"][1] - tm[5]))

    page.extract_text(visitor_text=collect)
    require(len(observed) == sum(op == b"Tj" for _, op in operations), "ambiguous source runs")
    records = (row for row in rows if row["kind"] != "label")
    for row, (tokens, x, y) in zip(records, observed, strict=True):
        left, top, right, bottom = layout["boxes"][row["id"]][0]
        require(row["text"].split() == tokens and left <= x < right and top <= y < bottom,
                "source tokens or text origin differ")


def check_source(raw, plan, groups, assets, *, detached=()):
    """Conservative route: plain text in reading order and lossless inline plates."""
    from PIL import Image

    doc = _pdf(raw)
    for layout in plan["pages"]:
        n = layout["page"]
        require(n <= len(doc.pages), "missing source page")
        page, rows = doc.pages[n - 1], groups[n]
        _near_size(page, layout["size"])
        require(not page.get("/Annots"), "annotated page")
        _text(page, layout, rows)
        plates = [row for row in rows if row["kind"] == "caption"]
        _check_placement(page, layout, plates, "original", n, None)
        for item, image in zip(plates, page.images, strict=True):
            if item["id"] in detached:
                # Composition reconciles a fresh pinned crop for this exact rectangle.
                continue
            with Image.open(BytesIO(assets[item["asset"]])) as original:
                require(image.image.mode == original.mode == "RGB" and
                        image.image.size == original.size and
                        image.image.tobytes() == original.tobytes(), "source pixels differ")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("project", type=Path)
    for key in ("layout", "coverage", "source-map", "source-pdf", "request", "font", "out"):
        cli.add_argument("--" + key, type=Path, required=True)
    for key in ("chapter", "expected", "request-pin"):
        cli.add_argument("--" + key, required=True)
    for key in ("first", "last"):
        cli.add_argument("--" + key, type=int, required=True)
    for key in ("mask-reviews", "bold", "italic", "bold-italic"):
        cli.add_argument("--" + key, type=Path)
    args = cli.parse_args(argv)
    phase = "pinned_inputs"
    try:
        request = _pinned(args.request, args.request_pin)
        scope = _pinned(args.coverage, args.expected)
        run = assess(args.project)
        plan = decode(read(args.layout))
        inventory = coverage(run, args.project, plan)
        raw_map = read(args.source_map)
        require(encode(inventory) == encode(scope["inventory"]) and
                digest(raw_map) == inventory["source_layout_sha256"], "wrong inventory or map")
        phase = "incomplete_or_unsupported_chapter"
        groups = reconcile(run, plan, inventory, decode(raw_map), request, args.chapter,
                           args.first, args.last, args.expected)
        phase = "source_pdf"
        raw = read(args.source_pdf, PDF_LIMIT)
        require(digest(raw) == request["source_pdf_sha256"], "source pin differs")
        check_source(raw, plan, groups, run.source.assets)
        del raw
        phase = "paired_preview"
        fonts = {"normal": args.font, "italic": args.italic,
                 "bold": args.bold, "boldItalic": args.bold_italic}
        with publish(args.out) as stage:
            result = build(args.project, args.layout, {k: v for k, v in fonts.items() if v},
                           stage / "preview", args.coverage, args.expected, args.mask_reviews)
            phase = "snapshot_changed"
            require(result["fingerprint"] == run.report["fingerprint"] and
                    result["status"] == "needs_independent_reviews" and
                    result["original_sha256"] != result["reflow_sha256"] and
                    digest(read(args.source_pdf, PDF_LIMIT)) == request["source_pdf_sha256"] and
                    digest(read(args.source_map)) == inventory["source_layout_sha256"] and
                    digest(read(args.request)) == args.request_pin and
                    digest(read(args.coverage)) == args.expected, "stale preview")
            receipt = dict(schema=1, request_sha256=args.request_pin, first=args.first,
                           last=args.last, source_pdf_sha256=request["source_pdf_sha256"],
                           summary_sha256=digest(read(stage / "preview/summary.json")),
                           **{key: result[key] for key in ("status", "coverage_sha256",
                                                          "original_sha256", "reflow_sha256")})
            write_files(stage, {"chapter.json": encode(receipt)})
    except Exception:
        # Keep paths, document text, identifiers and third-party parser errors local.
        print("chapter_preflight: HOLD: " + phase, file=sys.stderr)
        return 2
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
