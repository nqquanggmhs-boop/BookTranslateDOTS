"""Add one measured Tier 2 bilingual key to both full GMHS proofs. Never export."""
from __future__ import annotations

import argparse
from io import BytesIO
from math import ceil, floor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .page_compose import _area, _compose, _near_size, _pdf, _render, _reserve_reflow
from .proof_bundle import _check_placement, _pinned, build as preview
from .proof_layout import _reserve
from .render_proofs import _font_names
from .source_crop import capture
from .storage import decode, digest, encode, fingerprint, publish, read, require, write_files
from .table_proofs import _lines, _near
from .tier2_key import build as region
from .visual import _identity

_MODES = ("original", "reflow")
_PDF_LIMIT = 256 * 1024 * 1024


def _inventory(inv, plan, audit, checked):
    """This adapter only inserts a key after the terminal figure of its page."""
    uid, crop = checked["figure"], checked["crop"]
    require(checked["purpose"] == "tier2_region_only" and checked["status"] == "region_checked"
            and checked["visual_review_sha256"] and checked["label_ids"] and
            checked["source"] == inv["source_fingerprint"] and
            checked["assessment_sha256"] == audit["fingerprint"] and
            checked["glossary_sha256"] == inv["glossary_sha256"] and
            checked["rules_sha256"] == inv["rules_sha256"] and
            checked["font_sha256"] == audit["fonts"]["normal"], "different source or review")
    require(audit["figures"] == {uid: dict(policy=checked["policy"], labels={},
            asset_sha256=crop["png_sha256"])} and list(inv["assets"].values()) == [crop["png_sha256"]],
            "expect exactly one source-classified Tier 2 figure")
    for key in ("source_page", "printed"):
        pages = [p[key] for p in inv["pages"]]
        require(all(type(n) is int and n > 0 for n in pages) and pages == sorted(set(pages)),
                "missing or unordered page identifiers")
    match, = ((i, p) for i, p in enumerate(inv["pages"]) if p["source_page"] == crop["pdf_page"])
    i, loc = match
    page = plan["pages"][i]
    require(loc["chapter"] == page["chapter"] == checked["chapter"] and
            loc["printed"] == checked["printed"] and page["page"] == crop["pdf_page"] and
            page["size"] == crop["page_size_pt"] and
            page["figures"][uid]["bbox"] == crop["bbox_pt"] and
            page["boxes"][uid] == [checked["proofs"]["original"]["caption"]],
            "different source page, plate or caption")
    require(loc["items"][-1]["id"] == uid, "hold: interleaved key changes reading order")
    target = audit["segments"][uid]
    require(target["original"] == [i+1] and len(target["reflow"]) == 1 and
            all(audit["segments"][r["id"]] == target for r in loc["items"]),
            "hold: source spans several output pages")
    reserved = checked["proofs"]["original"]["key"]
    occupied = [b for boxes in page["boxes"].values() for b in boxes] + [crop["bbox_pt"]]
    _reserve(reserved, [0, 0, *page["size"]], occupied, "original key")
    return {m: target[m][0] for m in _MODES}


def _objects(raw, index):
    """Physical bounds, including white art. Do not infer object extents from ink."""
    import pypdfium2 as engine
    from pypdfium2 import raw as pdf

    try:
        doc = engine.PdfDocument(raw)
        try:
            page = doc[index]
            try:
                height = page.get_height()
                for obj in page.get_objects(max_depth=0):
                    x, y, r, b = obj.get_bounds()
                    yield obj.type == pdf.FPDF_PAGEOBJ_IMAGE, [x, height-b, r, height-y]
            finally:
                page.close()
        finally:
            doc.close()
    except engine.PdfiumError as exc:
        raise ValueError("cannot measure protected objects") from exc


def _source_space(raw, plan, checked):
    from PIL import Image

    crop = checked["crop"]
    require("outside_links" not in crop, "linked crop is region-only; hold full page for link review")
    document = _pdf(raw)
    for page in plan["pages"]:
        require(page["page"] <= len(document.pages), "missing source PDF page")
        _near_size(document.pages[page["page"]-1], page["size"])
    box = checked["proofs"]["original"]["key"]
    page = crop["pdf_page"]
    _reserve(box, [0, 0, *crop["page_size_pt"]], [b for _, b in _objects(raw, page-1)],
             "source key space")
    panel, receipt = capture(raw, crop["source_pdf_sha256"], page, box, crop["dpi"])
    with Image.open(BytesIO(panel), formats=("PNG",)) as image:
        require(image.getextrema() == ((255, 255),)*3, "source key space contains ink")
    return receipt["rgb_sha256"]


def _key_panel(labels, fonts, proof, mode, reviewed):
    """Replay only the key, never overlay the plate or caption a second time."""
    from PIL import ImageChops
    from reportlab.pdfgen.canvas import Canvas

    size = proof["page_size"]
    x, y, r, b = proof["key"]
    packet = BytesIO()
    canvas = Canvas(packet, pagesize=size, invariant=1, pageCompression=1)
    lines = []
    for label in labels:
        value = label["text_en"] + " : " + label["text_vi"]
        row = dict(id=label["id"], role="cell", translation=value)
        pt, parts = _lines(row, fonts, r-x, b-y)
        canvas.setFont(fonts["normal"], pt)
        y += 2
        for part in parts:
            baseline = size[1]-y-pt*1.15
            lines.append((part, x+3, baseline, pt))
            canvas.drawString(x+3, baseline, part)
            y += pt*1.6
        y += 2
    canvas.save()
    data = packet.getvalue()
    clip = list(proof["key"])
    if mode == "reflow":
        clip[3] = min(b, ceil(y))
    with _render(reviewed, 0) as signed, _render(data, 0) as layer:
        require(ImageChops.difference(signed.crop(_area(proof["key"])),
                                      layer.crop(_area(proof["key"]))).getbbox() is None,
                "key does not match reviewed appearance")
        for _, _, baseline, pt in lines:
            top = size[1] - baseline - pt*1.15
            strip = layer.crop(_area([x, top, r, top+pt*1.6]))
            require(ImageChops.invert(strip).getbbox(), "missing key ink")
    return data, lines, clip


def _placement(base, page_no, mode, clip, proof):
    """Measure the *replayed* baseline, not a coordinate reported by the final writer."""
    boxes = list(_objects(base, page_no-1))
    plate, = (box for is_image, box in boxes if is_image)
    if mode == "original":
        require(_near(plate, proof["art"]), "moved original plate")
        return proof["art"], list(clip)
    # One physical footer belongs to the page, outside the body. The composer
    # rechecks the footer identity and all other object bounds independently.
    bottom = max(b for _, (x, y, r, b) in boxes if not (x >= 540 and 807 <= y < b <= 822))
    top = ceil(bottom)+8
    _reserve_reflow(base, page_no-1, top)
    dy = top - floor(clip[1])  # integer translation preserves the reviewed pixel phase
    target = [clip[0], clip[1]+dy, clip[2], clip[3]+dy]
    require(target[3] <= 792, "hold: no remaining reflow space for a complete key")
    return plate, target


def _check_result(data, pin, index, size, art, crop, lines, shift):
    doc = _pdf(data)
    page = doc.pages[index]
    require(doc.metadata.subject == pin, "wrong combined scope")
    _near_size(page, size)
    _check_placement(page, {"size": size, "figures": {"plate": {"bbox": art}}},
                     [{"id": "plate"}], "original", index+1, None)
    image, = list(page.images)
    pixels = image.image
    require(pixels.mode == "RGB" and list(pixels.size) == crop["size_px"] and
            digest(pixels.tobytes()) == crop["rgb_sha256"], "changed plate RGB")
    actual = []

    def inspect(text, cm, tm, _font, pt):
        if text.strip():
            actual.append((text.rstrip("\n"), cm, tm, pt))

    page.extract_text(visitor_text=inspect)
    for (text, cm, tm, size_pt), (line, x, y, pt) in zip(actual[-len(lines):], lines, strict=True):
        require(text == line and size_pt == pt and _near(cm, [1, 0, 0, 1, 0, -shift]) and
                _near(tm, [1, 0, 0, 1, x, y]), "key order, size or position differs")


def build(project, source_pdf, scope, expected, key, font, out, review, review_pin,
          layout, coverage, coverage_pin):
    """Both producer replays and both independent reviews are mandatory."""
    require(review and review_pin and coverage and coverage_pin, "need region and census reviews")
    source = _pinned(scope, expected)
    census = _pinned(coverage, coverage_pin)
    require(_identity(source["prepared_by"]) == _identity(census["prepared_by"]),
            "different preparers for source and coverage")
    labels = _pinned(key, source["key_sha256"])["labels"]
    with TemporaryDirectory(prefix="medloom-tier2-pages-") as tmp:
        root = Path(tmp).resolve()
        checked = region(project, source_pdf, scope, expected, key, font, root/"region",
                         review, review_pin)
        summary = preview(project, layout, {"normal": font}, root/"base", coverage, coverage_pin)
        plan = decode(read(layout))
        audit = decode(read(root/"base"/"proofs"/"layout-audit.json"))
        inv = census["inventory"]
        require(fingerprint(plan) == inv["measured_layout_sha256"] and
                checked["label_ids"] == [row["id"] for row in labels], "stale plan or key")
        pages = _inventory(inv, plan, audit, checked)
        blank = _source_space(read(source_pdf, _PDF_LIMIT), plan, checked)
        font_raw = read(font, 16*1024*1024)
        require(digest(font_raw) == checked["font_sha256"], "different key font")
        fonts = _font_names({"normal": font_raw})
        audit_data = dict(schema=1, purpose="tier2_full_page_preview", region=checked,
                          asset=next(iter(inv["assets"])),
                          coverage_sha256=coverage_pin, source_pages=inv["pages"], base=summary,
                          source_key_space_rgb_sha256=blank, placements={})
        pending = {}
        for mode in _MODES:
            proof = checked["proofs"][mode]
            reviewed = read(root/"region"/f"tier2-{mode}.pdf", _PDF_LIMIT)
            require(digest(reviewed) == proof["sha256"], "changed reviewed region")
            layer, lines, clip = _key_panel(labels, fonts, proof, mode, reviewed)
            base = read(root/"base"/"proofs"/(mode+".pdf"), _PDF_LIMIT)
            art, target = _placement(base, pages[mode], mode, clip, proof)
            audit_data["placements"][mode] = dict(page=pages[mode], art=art, key=target,
                                                   lines=len(lines), layer_sha256=digest(layer))
            pending[mode] = base, layer, clip, target, lines, art
        binding = fingerprint(audit_data)
        files = {}
        for mode, (base, layer, clip, target, lines, art) in pending.items():
            size = checked["proofs"][mode]["page_size"]
            idx = pages[mode]-1
            data = _compose(base, layer, summary[mode+"_sha256"], digest(layer), idx,
                            clip, target, size, binding)
            _check_result(data, binding, idx, size, art, checked["crop"], lines, target[1]-clip[1])
            files[mode+".pdf"] = data
        receipt = dict(scope=audit_data, scope_sha256=binding, status="needs_combined_visual_review",
                       outputs={k:digest(v) for k,v in files.items()}, reviewed=False,
                       authorizes_v1=False, clinical_approval=False, book_approved=False)
        files["tier2-pages-audit.json"] = encode(receipt)
        with publish(out) as stage:
            write_files(stage, files)
        return receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    for name in ("source-pdf", "scope", "key", "font", "out", "review", "layout", "coverage"):
        cli.add_argument("--"+name, type=Path, required=True)
    for name in ("expected", "review-pin", "coverage-pin"):
        cli.add_argument("--"+name, required=True)
    try:
        result = build(**vars(cli.parse_args(argv)))
    except (ValueError, OSError, ImportError, KeyError, TypeError, IndexError,
            RecursionError, OverflowError) as exc:
        print("tier2_pages: held:", exc, file=sys.stderr)
        return 2
    print(result["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
