"""Compose a measured table region with exact surrounding proofs; never a release."""
from __future__ import annotations

import argparse
from copy import deepcopy
from io import BytesIO
import json
from math import ceil, floor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unicodedata

from .proof_bundle import build as base_proofs
from .proof_layout import _box, _reserve
from .render_proofs import _identity
from .source_crop import capture
from .table_proofs import make_proofs as table_proofs, prepare as prepare_table
from .storage import decode, digest, encode, publish, read, require, fields, write_files


def _sha(value, expected, reason):
    require(digest(value) == expected, reason)
    return value


def partition(batch, layout, geometry):
    """Project only the named measured table out of a GMHS input for the base proof."""
    _sha(batch, geometry["batch_sha256"], "full batch does not match table source")
    _sha(layout, geometry["layout_sha256"], "full layout does not match table source")
    b, l = deepcopy(decode(batch)), deepcopy(decode(layout))
    page, uid = geometry["page"], geometry["table"]
    chosen, = (p for p in l["pages"] if p["page_num_1based"] == page)
    hit, = (r for r in chosen["regions"] if r["id"] == uid)
    require(hit["kind"] == "table" and hit["bbox"] == geometry["bbox"] and
            chosen["book_page"] == geometry["book_page"] and
            [chosen["width"], chosen["height"]] == geometry["size"], "different source table")
    ids = {uid + "_rows", *(r["id"] for r in geometry["parts"].values())}
    removed = [u for u in b["units"] if u["uid"] in ids and u["page"] == page]
    require({u["uid"] for u in removed} == ids and len(removed) == len(ids),
            "wrong source table parts")
    remaining = [u for u in b["units"] if u["page"] == page]
    expected = ([geometry["parts"]["title"]["id"]] if "title" in geometry["parts"] else [])
    expected += [uid+"_rows"]
    if "foot" in geometry["parts"]:
        expected.append(geometry["parts"]["foot"]["id"])
    require([u["uid"] for u in remaining[-len(removed):]] == expected,
            "table parts are reordered or interleaved; hold for measured reflow")
    b["units"] = [u for u in b["units"] if u not in removed]
    b["units_count"] = len(b["units"])
    require(any(u["page"] == page for u in b["units"]), "no surrounding units on this page")
    chosen["regions"].remove(hit)
    return encode(b), encode(l)


def _words(text):
    return "".join(unicodedata.normalize("NFC", text).split())


def _area(box, factor=2):
    return (floor(box[0]*factor), floor(box[1]*factor),
            ceil(box[2]*factor), ceil(box[3]*factor))


def _render(data, page_no):
    import pypdfium2

    try:
        doc = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as exc:
        raise ValueError("could not render pinned proof") from exc
    try:
        page = doc[page_no]
        try:
            w, h = page.get_size()
            require(72 <= w <= 1440 and 72 <= h <= 1440, "page exceeds preview limits")
            bitmap = page.render(scale=2)
            try:
                return bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            page.close()
    except pypdfium2.PdfiumError as exc:
        raise ValueError("could not raster-check pinned proof") from exc
    finally:
        doc.close()


def _assert_color(image, box, color):
    from PIL import Image, ImageChops

    panel = image.crop(box)
    require(ImageChops.difference(panel, Image.new("RGB", panel.size, color)).getbbox() is None,
            "PDF renderer detected ink in reserved or clipped area")


def _reserve_reflow(data, page_index, top):
    """Use real PDF object extents, including white images and unpainted margins."""
    import pypdfium2 as engine
    from pypdfium2 import raw as k

    try:
        doc = engine.PdfDocument(data)
        try:
            page = doc[page_index]
            try:
                chars = page.get_textpage()
                try:
                    w,h = page.get_size()
                    require([w,h] == [595,842], "wrong reflow page size")
                    bottom = 0.
                    for obj in page.get_objects(max_depth=0, textpage=chars):
                        x,y,r,b = obj.get_bounds()
                        _box([x,h-b,r,h-y], [0,0,w,h], "measured reflow object")
                        # The existing footer is outside the content frame.
                        if (obj.type == k.FPDF_PAGEOBJ_TEXT and x >= 540 and
                                20 <= y < b <= 35 and obj.extract().strip() == str(page_index+1)):
                            continue
                        bottom = max(bottom, h-y)
                    require(top >= bottom+2, "cannot reserve table after actual reflow content")
                finally:
                    chars.close()
            finally:
                page.close()
        finally:
            doc.close()
    except engine.PdfiumError as exc:
        raise ValueError("could not measure source proof flow objects") from exc


def _pdf(data):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        doc = PdfReader(BytesIO(data), strict=True)
        require(not doc.is_encrypted and doc.pages, "encrypted or empty PDF")
        return doc
    except PyPdfError as exc:
        raise ValueError("cannot read pinned PDF; verify the source and proofs") from exc


def _near_size(page, size):
    require(not page.rotation and page.user_unit == 1 and page.mediabox == page.cropbox and
            all(abs(float(a)-b) < .01 for a, b in zip(page.mediabox, [0, 0, *size], strict=True)),
            "wrong size, rotated page, or unmeasured crop")


def _compose(base, table, base_sha, table_sha, source_page, table_clip, target,
             size, binding):
    from PIL import ImageChops
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject

    _sha(base, base_sha, "stale surrounding PDF")
    _sha(table, table_sha, "stale table PDF")
    reader = _pdf(base)
    overlay = _pdf(table)
    require(0 <= source_page < len(reader.pages) <= 32 and len(overlay.pages) == 1,
            "wrong PDF coverage or too many proof pages")
    page, plate = reader.pages[source_page], overlay.pages[0]
    _near_size(page, size)
    _near_size(plate, [float(plate.mediabox.width), float(plate.mediabox.height)])
    x, y, r, b = table_clip
    dx, dy = target[0] - x, target[1] - y
    require(target == [x+dx, y+dy, r+dx, b+dy], "do not scale reviewed table")
    _box(target, [0, 0, *size], "composed table")
    h = float(plate.mediabox.height)
    original = _render(base, source_page)
    graphic = _render(table, 0)
    try:
        src_px, dest_px = _area(table_clip), _area(target)
        graphic_rect = graphic.crop(src_px)
        bounds = ImageChops.invert(graphic).getbbox()
        require(bounds and all(a >= z for a,z in zip(bounds[:2], src_px[:2])) and
                all(a <= z for a,z in zip(bounds[2:], src_px[2:])),
                "table has ink outside the reviewed clip")
        _assert_color(original, dest_px, "white")
        plate.cropbox = RectangleObject([x, h-b, r, h-y])
        writer = PdfWriter(clone_from=reader)
        writer.add_metadata({"/Title": "MedLoom | Combined proof | not approved",
                             "/Subject": binding})
        writer.pages[source_page].merge_translated_page(plate, dx, size[1] - h - dy)
        packet = BytesIO()
        writer.write(packet)
        data = packet.getvalue()
        check = _pdf(data)
        require(len(check.pages) == len(reader.pages) and check.metadata.subject == binding,
                "wrong composed PDF scope")
        for j, (start, end) in enumerate(zip(reader.pages, check.pages, strict=True)):
            _near_size(end, [float(start.mediabox.width), float(start.mediabox.height)])
            add = plate.extract_text() if j == source_page else ""
            require(_words(end.extract_text()) == _words(start.extract_text() + add),
                    "extracted text was lost, reordered or duplicated")
            after = _render(data, j)
            before = original if j == source_page else _render(base, j)
            try:
                if j == source_page:
                    require(ImageChops.difference(after.crop(dest_px), graphic_rect).getbbox() is None,
                            "table pixels or scale changed on composition")
                    diff = ImageChops.difference(after, before)
                    diff.paste((0, 0, 0), dest_px)
                    require(diff.getbbox() is None, "surrounding artwork was changed")
                else:
                    require(ImageChops.difference(after, before).getbbox() is None,
                            "unrelated proof page was changed")
            finally:
                after.close()
                if j != source_page:
                    before.close()
        return data
    finally:
        original.close()
        graphic.close()


def _replay_base(inputs, raw, summary, audit):
    """Regenerate the existing proof producer, with no editorial/visual release."""
    project = inputs["base_project"]
    label_index, masks = inputs.get("base_label_index"), inputs.get("base_masks")
    pin = summary.get("label_reviews_sha256")
    require(project is not None and bool(pin) == bool(label_index) and not (masks and label_index),
            "need exact base project and mask inputs")
    fonts = {"normal": inputs["font"]}
    for key, role in (("base_italic", "italic"), ("base_bold", "bold"),
                      ("base_bold_italic", "boldItalic")):
        if inputs.get(key):
            fonts[role] = inputs[key]
    require(audit["fonts"] == {k: digest(read(p,16*1024*1024)) for k,p in fonts.items()},
            "base proof font roles or bytes differ")
    require(summary["status"] == "needs_independent_reviews",
            "use the replayable surrounding preview, not a finalized reader")
    with TemporaryDirectory(prefix="medloom-surrounding-replay-") as tmp:
        target = Path(tmp).resolve() / "proof"
        base_proofs(project, inputs["base_plan"], fonts, target, inputs["base_scope"],
                    summary["coverage_sha256"], masks, label_reviews=label_index, label_pin=pin)
        require(read(target/"summary.json") == raw["base_summary"] and
                read(target/"proofs"/"layout-audit.json") == raw["base_audit"] and
                all(read(target/"proofs"/(mode+".pdf"),256*1024*1024) == raw["base_"+mode]
                    for mode in ("original", "reflow")),
                "surrounding proof differs from reproducible base producer")


def _load(inputs):
    raw = {k: read(v, 256*1024*1024 if k in ("source_pdf", "base_original", "base_reflow",
                                             "table_original", "table_reflow") else 32*1024*1024)
           for k, v in inputs.items() if k in _KEYS}
    g, ba, bs, scope, bp, ta, tr = (decode(raw[k]) for k in (
        "geometry", "base_audit", "base_summary", "base_scope", "base_plan", "table_audit", "table_review"))
    projected_batch, projected_layout = partition(raw["batch"], raw["layout"], g)
    inv = scope["inventory"]
    require(inv["batch_sha256"] == digest(projected_batch) and
            inv["source_layout_sha256"] == digest(projected_layout),
            "surrounding proof is not the exact remaining source projection")
    require(bs["coverage_sha256"] == digest(raw["base_scope"]) and
            bs["audit_sha256"] == digest(raw["base_audit"]) and
            ba["layout_sha256"] == digest(raw["base_plan"]) and
            inv["measured_layout_sha256"] == digest(encode(bp)) and
            ba["fingerprint"] == bs["fingerprint"] == bp["fingerprint"] and
            bs["glossary_sha256"] == inv["glossary_sha256"] and
            digest(raw["glossary"]) == inv["glossary_sha256"] and
            digest(raw["rules"]) == inv["rules_sha256"],
            "wrong surrounding proof scope")
    require(scope["checked_against_source"] is True and scope["checked_glossary"] is True and
            _identity(scope["prepared_by"]) != _identity(scope["reviewer"]),
            "surrounding source census was not independently checked")
    require(bs["pages"] == {"original":len(ba["source_pages"]), "reflow":ba["reflow_page_count"]},
            "surrounding audit has a different page count")
    for mode in ("original", "reflow"):
        k = mode+"_sha256"
        require(ba[k] == bs[k] == digest(raw["base_"+mode]), "stale surrounding proof or audit")
        doc = _pdf(raw["base_"+mode])
        marker = "medloom-mask-review-sha256:"
        expected = bs.get("label_reviews_sha256") or bs.get("mask_reviews_sha256")
        require(doc.metadata is not None and doc.metadata.title == "MedLoom | "+mode+" | UNREVIEWED" and
                doc.metadata.subject == ba["fingerprint"] and len(doc.pages) == bs["pages"][mode],
                "wrong surrounding proof type, page count or subject")
        if expected:
            require(doc.metadata.keywords == marker+expected, "wrong figure approval in PDF")
    require(ta["purpose"] == "table_region_only" and ta["status"] == "needs_visual_review" and
            ta["geometry_sha256"] == digest(raw["geometry"]) and
            ta["review_sha256"] == digest(raw["table_review"]) and
            tr["geometry_sha256"] == ta["geometry_sha256"] and
            g["rules_sha256"] == inv["rules_sha256"] and
            tr["glossary_sha256"] == inv["glossary_sha256"],
            "different table, evidence or glossary")
    require(_identity(scope["prepared_by"]) == _identity(tr["prepared_by"]) and
            _identity(tr["prepared_by"]) != _identity(tr["reviewer"]) and
            tr["checked_source_and_glossary"] is True and
            tr["checked"] and all(checked is True for checked in tr["checked"].values()),
            "table review does not match preparation or is incomplete")
    _replay_base(inputs, raw, bs, ba)
    request = prepare_table(*(inputs[k] for k in (
        "batch", "layout", "grid", "rules", "glossary", "geometry", "table_parts", "font")))
    replay = table_proofs(request, inputs["table_review"], ta["review_sha256"])
    require(replay["table-audit.json"] == raw["table_audit"] and
            all(replay["table-"+mode+".pdf"] == raw["table_"+mode]
                for mode in ("original", "reflow")), "stale table proof or audit")
    require(all(read(inputs[k]) == raw[k] for k in ("batch", "layout", "grid", "rules",
            "glossary", "geometry", "table_parts", "font", "table_review")),
            "table source changed during verification")
    require([ta[k] for k in ("page", "book_page", "table", "slots")] ==
            [g[k] for k in ("page", "book_page", "table", "slots")], "different table inventory")
    match, = ((i, p) for i, p in enumerate(bp["pages"]) if p["page"] == g["page"])
    ix, page = match
    require(ix < len(ba["source_pages"]) and ba["source_pages"][ix] ==
            {"page": page["page"], "chapter": page["chapter"]}, "bad source proof mapping")
    loc, = (p for p in inv["pages"] if p["source_page"] == g["page"])
    require(loc["chapter"] == page["chapter"] and loc["printed"] == g["book_page"],
            "bad printed source mapping")
    return raw, g, ba, bs, inv, ta, tr, ix, page, loc


def _recipe(inputs, reflow_top):
    raw, g, ba, bs, inv, ta, tr, ix, page, loc = _load(inputs)
    source = _pdf(raw["source_pdf"])
    _near_size(source.pages[g["page"]-1], g["size"])
    require(page["size"] == g["size"], "source and proof page size differ")
    plates = decode(raw["plate_sources"])
    fields(plates, "schema figures")
    require(type(plates["schema"]) is int and plates["schema"] == 1 and
            isinstance(plates["figures"], dict) and plates["figures"].keys() == page["figures"].keys(),
            "need one source crop receipt per figure on this page")
    for uid, receipt in plates["figures"].items():
        require(receipt["bbox_pt"] == page["figures"][uid]["bbox"], "changed figure crop")
        _, fresh = capture(raw["source_pdf"], receipt["source_pdf_sha256"], g["page"],
                           receipt["bbox_pt"], receipt["dpi"])
        require(fresh == receipt and fresh["png_sha256"] == ba["figures"][uid]["asset_sha256"],
                "figure crop missing, changed, or from another source page")
    placed = [box for spans in page["boxes"].values() for box in spans] + [
        figure["bbox"] for figure in page["figures"].values()]
    cells = {c["id"]: c for c in g["cells"]}
    originals = ta["original"]["positions"]
    all_ids = {**cells, **{p["id"]: p for p in g["parts"].values()}}
    require(originals.keys() == tr["checked"].keys() == all_ids.keys() ==
            ta["reflow"]["positions"].keys(), "table item inventory does not agree")
    for uid, item in cells.items():
        require(originals[uid]["bbox"] == item["bbox"] and
                originals[uid]["rotated"] == g["rotated"] and
                ta["reflow"]["positions"][uid]["rotated"] == 0, "table placement differs")
        for pos in (originals[uid], ta["reflow"]["positions"][uid]):
            if item.get("blank") is True:
                require(pos["font_pt"] is None and pos["lines"] == 0,
                        "declared blank anchor has text")
            else:
                require(type(pos["font_pt"]) is int and 7 <= pos["font_pt"] <= 14 and
                        type(pos["lines"]) is int and pos["lines"] > 0,
                        "nonblank table anchor lost text")
    require(all(set(item["id"] for item in p["items"]).isdisjoint(all_ids)
                for p in inv["pages"]), "table appears in surrounding proof")
    gbox = [floor(g["bbox"][0])-1, floor(g["bbox"][1])-1,
            ceil(g["bbox"][2])+1, ceil(g["bbox"][3])+1]
    _reserve(gbox, [0, 0, *g["size"]], placed, "table overlaps surrounding source")
    flow = {n for unit in loc["items"] for n in ba["segments"][unit["id"]]["reflow"]}
    require(len(flow) == 1, "table source spans multiple reflow pages; hold for manual review")
    where = [row["bbox"] for row in ta["reflow"]["positions"].values()]
    x, y = (floor(min(r[i] for r in where))-1 for i in (0, 1))
    r, b = (ceil(max(t[i] for t in where))+1 for i in (2, 3))
    require(type(reflow_top) is int and reflow_top >= 50 and reflow_top + b-y <= 792,
            "no room for unscaled reflow region; hold for new page")
    _reserve_reflow(raw["base_reflow"], next(iter(flow))-1, reflow_top)
    ref = dict(schema=1, source_pdf_page=g["page"], printed=g["book_page"], table=g["table"],
               original_page=ix+1, original_clip=gbox, reflow_page=next(iter(flow)),
               reflow_clip=[x,y,r,b], reflow_target=[x,reflow_top,r,reflow_top+b-y],
               physical_rotation=g["rotated"], glossary_sha256=inv["glossary_sha256"],
               files={k: digest(v) for k, v in raw.items()})
    return raw, g, bs, ta, tr, ref


def assemble(inputs, reflow_top, out, scope=None, expected=None):
    """Create a reconciliation form, or produce two still-unreviewed full proofs."""
    require((scope is None) == (expected is None), "supply scope and independent SHA together")
    raw, g, bs, ta, tr, ref = _recipe(inputs, reflow_top)
    form = dict(scope=ref, prepared_by="", reviewer="", checked_against_full_source=False)
    if scope is None:
        files = {"composition-scope.json": encode(form)}
        status = "needs_source_reconciliation"
    else:
        pinned = _sha(read(scope), expected, "composition scope SHA differs")
        signed = decode(pinned)
        fields(signed, "scope prepared_by reviewer checked_against_full_source")
        author, editor = _identity(signed["prepared_by"]), _identity(signed["reviewer"])
        require(signed["scope"] == ref and signed["checked_against_full_source"] is True
                and author == _identity(tr["prepared_by"]) and author != editor,
                "composition source and coverage not independently reconciled")
        files = {}
        for mode, size in (("original", g["size"]), ("reflow", [595,842])):
            clip = ref[mode+"_clip"]
            target = clip if mode == "original" else ref["reflow_target"]
            key = mode + "_sha256"
            files[mode+".pdf"] = _compose(raw["base_"+mode], raw["table_"+mode],
                                          bs[key], ta[mode]["pdf_sha256"], ref[mode+"_page"]-1,
                                          clip, target, size, expected)
        status = "needs_combined_visual_review"
        files["composition-audit.json"] = encode(dict(status=status, scope_sha256=expected,
            source=ref, outputs={k:digest(v) for k,v in files.items()},
            reviewed=False, authorizes_v1=False, clinical_approval=False))
    with publish(out) as stage:
        write_files(stage, files)
    return status


_KEYS = ("source_pdf", "batch", "layout", "geometry", "base_plan", "base_audit", "base_summary",
         "base_scope", "base_original", "base_reflow", "table_audit", "table_review",
         "table_original", "table_reflow", "plate_sources", "grid", "rules",
         "glossary", "table_parts", "font")
_MORE = ("base_project", "base_label_index", "base_masks", "base_italic", "base_bold",
         "base_bold_italic")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--partition-only", action="store_true")
    for key in _KEYS + _MORE + ("scope",):
        cli.add_argument("--"+key.replace("_","-"), type=Path)
    cli.add_argument("--expected")
    cli.add_argument("--reflow-top", type=int)
    args = cli.parse_args(argv)
    try:
        if args.partition_only:
            assert_no = set(_KEYS + _MORE) - {"batch", "layout", "geometry"}
            require(args.batch and args.layout and args.geometry and
                    not any(getattr(args,k) is not None for k in assert_no|{"scope","expected","reflow_top"}),
                    "partition needs only batch, layout, geometry and out")
            b, l = partition(read(args.batch), read(args.layout), decode(read(args.geometry)))
            with publish(args.out) as stage:
                write_files(stage, {"surrounding-batch.json":b,"surrounding-layout.json":l})
            result = "partition_only_no_release"
        else:
            inputs = {k:getattr(args,k) for k in _KEYS}
            require(all(inputs.values()) and args.base_project and args.reflow_top is not None,
                    "need all sources, base project and reflow top")
            inputs.update({k:getattr(args,k) for k in _MORE if getattr(args,k) is not None})
            result = assemble(inputs, args.reflow_top, args.out, args.scope, args.expected)
    except (ValueError, TypeError, OSError, KeyError, IndexError, ImportError, OverflowError, RecursionError) as exc:
        print("page_compose: held: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(dict(status=result)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
