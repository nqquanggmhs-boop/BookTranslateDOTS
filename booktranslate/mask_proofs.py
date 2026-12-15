"""Optional GMHS Tier 1 raster path for proof_bundle. No implicit approval."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from . import label_masks
from .proof_layout import pinned_pages, validate
from .render_proofs import _identity, _pair
from .storage import (decode, digest, encode, fields, identifier, read, require,
                      safe_child, version)


@dataclass(frozen=True)
class _RasterSet:
    pin: str
    font_sha256: str
    figures: dict
    vectors: dict | None = None

    def image(self, uid):
        """Open the exact reviewed raster, never a filename supplied by an index."""
        from PIL import Image

        directory, facts = self.figures[uid]
        data = read(directory / "candidate.png", 64 * 1024 * 1024)
        require(digest(data) == facts["candidate_sha256"], f"{uid}: changed raster")
        with Image.open(BytesIO(data), formats=("PNG",)) as image:
            require(image.mode == "RGB" and list(image.size) == facts["size"],
                    f"{uid}: wrong PNG size")
            return image.copy()

    def verify(self, uid, original, actual):
        """Compare every embedded pixel, including artwork just outside a label."""
        from PIL import ImageChops

        directory, facts = self.figures[uid]
        require(original.mode == actual.mode == "RGB" and
                list(actual.size) == list(original.size) == facts["size"],
                f"{uid}: wrong raster dimensions")
        if self.vectors and uid in self.vectors:
            from .vector_proofs import verify
            verify(uid, directory, facts, original, actual)
        change = ImageChops.difference(original, actual)
        for key, label in facts["labels"].items():
            rect = tuple(label["mask_px"])
            require(change.crop(rect).getbbox() and label_masks._pixels(actual.crop(rect)) ==
                    label["preview_pixels_sha256"], f"{key}: PDF label differs")
            change.paste((0, 0, 0), rect)
        require(not change.getbbox(), f"{uid}: changed artwork outside reviewed labels")
        require(label_masks._pixels(actual) == facts["candidate_pixels_sha256"],
                f"{uid}: wrong PDF raster")


def render_reviewed(project: Path, run, plan, layout_sha, fonts, out, scope_pin,
                    author, index: Path, pin: str, *, reflow_slots=None,
                    vector_source=None, vector_pin=None):
    """Replay each independent mask decision, then bind its index to both PDFs."""
    raw = read(index)
    require(digest(raw) == pin, "wrong label index SHA")
    manifest = decode(raw)
    require((vector_source is None) == (vector_pin is None), "pair vector source and pin")
    extra = " vector_source_sha256 vector_figures" if vector_source is not None else ""
    fields(manifest, "schema coverage_sha256 layout_sha256 receipts" + extra)
    version(manifest)
    require(manifest["coverage_sha256"] == scope_pin and manifest["layout_sha256"] == layout_sha,
            "stale label index scope or layout")
    receipts = manifest["receipts"]
    figures, plates = validate(run, plan)
    side = read(project.parent / "gmhs-visual.json")
    require(digest(side) == run.source.project["origin"]["input_sha256"], "stale GMHS source")
    meta = decode(side)
    pinned_pages(meta, plan)
    direct = {key: fig for key, fig in figures.items() if fig["policy"] == "tier1"}
    require(direct and isinstance(receipts, dict) and receipts.keys() == direct.keys(),
            "need one reviewed raster for every Tier 1 figure")
    ids = {label for fig in direct.values() for label in fig["labels"]}
    for key in ("tier1_axis_candidates", "tier1_axis_vi"):
        require(isinstance(meta.get(key), dict) and meta[key].keys() == ids,
                "incomplete GMHS raster labels")
    font_sha = digest(read(fonts["normal"], 16 * 1024 * 1024))
    verified, vectors = {}, {}
    if vector_source is not None:
        from . import vector_proofs
        pdf = vector_proofs.load(vector_source, vector_pin, manifest, direct)
    for uid, figure in direct.items():
        root = safe_child(index.parent, identifier(uid))
        trial, review = root / "preview", root / "review.json"
        receipt = read(root / "checked" / "mask-receipt.json")
        require(digest(receipt) == receipts[uid], f"{uid}: wrong receipt SHA")
        # Recompute against the current source, measurements, text and font.
        # Do not trust candidate pixels, receipt summaries or edit status alone.
        if uid in manifest.get("vector_figures", {}):
            facts, fresh = vector_proofs.replay(
                project, uid, fonts["normal"], pdf, vector_pin, manifest["vector_figures"][uid],
                plan, trial, review)
            vectors[uid] = vector_proofs.evidence(facts, fresh, receipts[uid])
        else:
            images, facts = label_masks.preview(project, uid, fonts["normal"])
            fresh = label_masks.check(images, facts, trial, review)
        require(encode(fresh) == receipt, f"{uid}: stale receipt")
        signed_bytes = read(review)
        if uid in vectors:
            require(digest(signed_bytes) == fresh["review_file_sha256"],
                    f"{uid}: changed vector review bytes")
        signed = decode(signed_bytes)
        require(digest(encode(signed)) == fresh["review_sha256"] and
                _identity(signed["prepared_by"]) == author,
                f"{uid}: review or preparer differs")
        require(facts["fingerprint"] == run.report["fingerprint"] and
                facts["asset_sha256"] == figure["asset_sha256"] and
                facts["font_sha256"] == font_sha and
                facts["labels"].keys() == figure["labels"].keys(),
                f"{uid}: mismatched project, asset, font or labels")
        # The reflow engine shrinks wider plates. Don't silently shrink raster
        # labels below the checked size; require a new measured layout instead.
        left, _, right, _ = facts["bbox_pt"]
        require(right - left <= 507, f"{uid}: would shrink raster labels in reflow")
        verified[uid] = trial, facts
    raster = _RasterSet(pin, font_sha, verified, vectors)
    audit = _pair(run, plan, figures, plates, layout_sha, fonts, out, raw, raster,
                  reflow_slots=reflow_slots)
    return audit, raster
