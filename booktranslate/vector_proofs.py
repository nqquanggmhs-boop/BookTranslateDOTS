"""Replay the opt-in PDF text-object witness for a proof_bundle Tier 1 plate."""
from __future__ import annotations

from io import BytesIO

from . import label_masks, vector_labels
from .storage import decode, digest, encode, read, require


def load(source, pin, manifest, direct):
    """Never resolve a source path, trust anchor or fallback from the manifest."""
    selected = manifest["vector_figures"]
    require(isinstance(selected, dict) and selected and selected.keys() <= direct.keys()
            and all(type(dpi) is int and 300 <= dpi <= 600 for dpi in selected.values()),
            "expected measured vector Tier 1 figures and integer DPI")
    raw = read(source, 256 * 1024 * 1024)
    require(digest(raw) == pin == manifest["vector_source_sha256"],
            "vector source PDF SHA differs")
    return raw


def replay(project, uid, font, pdf, pin, dpi, plan, trial, review):
    """Regenerate the crop, isolated objects, exact glyph union and replacement."""
    images, facts = vector_labels.preview(project, uid, font, pdf, pin, dpi)
    source = facts["source_layer"]
    page, = (p for p in plan["pages"] if uid in p["figures"])
    require(facts["purpose"] == "vector_mask_preview_only" and
            source["pdf_sha256"] == pin and source["dpi"] == dpi and
            source["page"] == page["page"] and facts["chapter"] == page["chapter"] and
            encode(source["size_pt"]) == encode(page["size"]) and
            encode(facts["bbox_pt"]) == encode(page["figures"][uid]["bbox"]),
            f"{uid}: vector witness differs from planned source")
    signed = read(review)
    checked = label_masks.check(images, facts, trial, review)
    require(checked["review_sha256"] == digest(encode(decode(signed))),
            f"{uid}: vector review changed")
    return facts, dict(checked, review_file_sha256=digest(signed))


def verify(uid, directory, facts, original, actual):
    """Keep even the whitespace *inside* label rectangles immutable in both PDFs."""
    from PIL import Image, ImageChops

    raw = read(directory / "edit-mask.png", 64 * 1024 * 1024)
    require(digest(raw) == facts["source_layer"]["evidence"]["edit-mask.png"] and
            label_masks._pixels(original) == facts["source_pixels_sha256"],
            f"{uid}: changed glyph witness or source pixels")
    with Image.open(BytesIO(raw), formats=("PNG",)) as mask:
        require(mask.mode == "L" and mask.size == original.size,
                f"{uid}: invalid glyph mask")
        # Compare all three channels, never luminance (one-channel edits can round to zero).
        delta = ImageChops.difference(original, actual)
        delta.paste((0, 0, 0), (0, 0), mask)
        require(not delta.getbbox(), f"{uid}: changed pixel outside approved glyphs")


def evidence(facts, fresh, receipt_pin):
    """Compact anchors to the reviewer file, object identities and known rendering."""
    layer = facts["source_layer"]
    return dict(pdf_page=layer["page"], dpi=layer["dpi"], bbox_pt=facts["bbox_pt"],
                engine=layer["engine"], bindings=layer["bindings"],
                review_file_sha256=fresh["review_file_sha256"], receipt_sha256=receipt_pin,
                png_sha256=layer["evidence"], candidate_pixels_sha256=facts["candidate_pixels_sha256"],
                labels={uid: {k: row[k] for k in ("pdf_object_index", "ccw", "glyph_mask_sha256",
                                                  "translation_sha256")}
                        for uid, row in facts["labels"].items()})
