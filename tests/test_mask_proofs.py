"""Generated paper plate only. The approvals below exist solely as test fixtures."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from booktranslate import label_masks
from booktranslate.mask_proofs import _RasterSet
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import build, coverage
from booktranslate.storage import decode, digest, encode
from tests.test_label_masks import make_project
from tests.test_proof_bundle import cli, save
from tests.test_render_proofs import FONT, HAS_PDF


class Arguments(unittest.TestCase):
    def test_missing_or_conflicting_flags_hold_before_inputs(self):
        for args in ({"label_pin": "0"*64}, {"label_reviews": Path("index")},
                     {"masks": Path("old"), "label_pin": "0"*64, "label_reviews": Path("index")}):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "pair --label"):
                build(None, None, {}, None, None, None, **args)


@unittest.skipUnless(HAS_PDF, "choose local TTF, install the optional PDF stack")
class RasterProofs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()
        self.project = project = make_project(root)
        (project.parent / "GLOSSARY.md").write_bytes("Paper = giấy\n".encode())
        self.run = run = assess(project)
        self.source = (project.parent / "assets/model.png").read_bytes()
        self.plan = dict(schema=1, fingerprint=run.report["fingerprint"],
                         pages=decode((project.parent / "gmhs-visual.json").read_bytes())["pages"])
        self.layout = root / "plan.json"
        measured = save(self.layout, self.plan)
        self.scope = root / "scope.json"
        self.cover = dict(inventory=coverage(run, project, self.plan), prepared_by="maker",
                          reviewer="source", checked_against_source=True, checked_glossary=True)
        self.expected = save(self.scope, self.cover)
        self.figure = folder = root / "model"
        trial = folder / "preview"
        trial.mkdir(parents=True)
        images, form = label_masks.preview(project, "model", FONT)
        for name, data in images.items():
            (trial / name).write_bytes(data)
        self.review = folder / "review.json"
        form.update(prepared_by="Maker", reviewer="Legend reviewer")
        for label in form["labels"].values():
            label.update(ink_only=True, direction_and_text_checked=True)
        save(self.review, form)
        (folder / "checked").mkdir()
        receipt = label_masks.check(images, form, trial, self.review)
        self.receipt = folder / "checked/mask-receipt.json"
        self.index = root / "index.json"
        self.manifest = dict(schema=1, coverage_sha256=self.expected, layout_sha256=measured,
                             receipts={"model": save(self.receipt, receipt)})
        self.pin = save(self.index, self.manifest)
        self.args = dict(project=project, layout=self.layout, fonts={"normal": FONT},
                         scope=self.scope, expected=self.expected, label_reviews=self.index,
                         label_pin=self.pin)
        self.out = root / "result"

    def test_dual_cli_signed_readback(self):
        from PIL import Image, ImageChops
        from pypdf import PdfReader
        demo = self.root / "draft"
        cmd = [self.project, "--layout", self.layout, "--font", FONT, "--coverage", self.scope,
               "--expected", self.expected, "--label-reviews", self.index, "--label-pin", self.pin]
        module = "booktranslate.proof_bundle"
        draft = cli(*cmd, "--out", demo, module=module)
        self.assertEqual(draft["status"], "needs_independent_reviews")
        self.assertFalse((demo / "v1").exists())
        proof = demo / "proofs"
        self.assertEqual((proof / "label-reviews.json").read_bytes(), self.index.read_bytes())
        layout = decode((proof / "layout-audit.json").read_bytes())
        form = decode((demo / "visual/visual-review.json").read_bytes())
        book = decode((demo / "editorial/review.json").read_bytes())
        self.assertEqual(form["bundle_scope"], book["bundle_scope"])
        self.assertEqual(form["bundle_scope"]["label_reviews_sha256"], self.pin)
        self.assertEqual(len(layout["segments"]), 4)
        for uid, loc in layout["segments"].items():
            self.assertEqual(loc, {"reflow": [1], "original": [1]})
        form.update(prepared_by="maker", reviewer="visual", checked_flags=form["flagged"],
                    acknowledge=self.run.report["warnings"])
        form["pages"]["c8:8"].update(inspected=True, captions=1, labels=3, cells=0)
        form["checks"]["model"].update(policy="tier1", observed_labels=3,
                                        original=True, reflow=True)
        for n in (1, 2, 3):
            form["checks"][f"model-label-{n}"].update(role="label", original="on_plate",
                                                     reflow="on_plate")
        book.update(reviewer="editor", approve_book=True, acknowledge=self.run.report["warnings"])
        v, e = self.root / "visual.json", self.root / "editorial.json"
        done = cli(*cmd, "--out", self.out, "--review", v, "--visual-pin", save(v, form),
                   "--editorial", e, "--editorial-pin", save(e, book), module=module)
        self.assertEqual(done["status"], "local_reviews_recorded")
        cli("verify", self.out / "v1", "--expected", done["v1_receipt_sha256"])
        signed = decode(self.review.read_bytes())
        self.assertEqual([row["ccw"] for row in signed["labels"].values()], [90, 270, 0])
        for mode in ("original", "reflow"):
            pdf = (proof / f"{mode}.pdf").read_bytes()
            self.assertEqual(pdf, (self.out / "proofs" / f"{mode}.pdf").read_bytes())
            doc = PdfReader(BytesIO(pdf), strict=True)
            page, = doc.pages
            self.assertIn("Mô hình giấy.", page.extract_text())
            self.assertNotIn("Mặt", page.extract_text())  # no duplicate label paint
            if mode == "reflow":
                # A 240 × 120 pt plate centered 50 pt below the top of an 842 pt sheet.
                transforms = [tuple(map(float, args)) for args, op in page.get_contents().operations
                              if op == b"cm"]
                self.assertIn((240, 0, 0, 120, 177.5, 672), transforms)
            embedded, = page.images
            with Image.open(self.figure / "preview/candidate.png") as exact:
                self.assertEqual(embedded.image.size, (1200, 600))
                self.assertEqual(embedded.image.tobytes(), exact.tobytes())
            with Image.open(BytesIO(self.source)) as original:
                diff = ImageChops.difference(original, embedded.image)
            for row in signed["labels"].values():
                box = tuple(row["mask_px"])
                self.assertTrue(diff.crop(box).getbbox())
                diff.paste((0, 0, 0), box)
            self.assertIsNone(diff.getbbox())
        self.assertEqual((self.project.parent / "assets/model.png").read_bytes(), self.source)
        # Even a newly pinned index invalidates prior decisions on the pair.
        other = encode(self.manifest) + b"\n"
        self.index.write_bytes(other)
        with self.assertRaisesRegex(ValueError, "stale bundle review scope"):
            build(**dict(self.args, label_pin=digest(other)), out=self.root / "stale",
                  review=v, visual_pin=digest(v.read_bytes()), editorial=e,
                  editorial_pin=digest(e.read_bytes()))
        self.assertFalse((self.root / "stale").exists())

    def test_receipt_pin_scope_and_missing_object(self):
        for changed in (dict(receipts={}), dict(receipts={"model": "a"*64}),
                        dict(layout_sha256="0"*64), dict(coverage_sha256="2"*64),
                        dict(receipts=dict(self.manifest["receipts"], other="0"*64))):
            pin = save(self.index, dict(self.manifest, **changed))
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                build(**dict(self.args, label_pin=pin), out=self.out)
            self.assertFalse(self.out.exists())
        save(self.index, self.manifest)
        with self.assertRaisesRegex(ValueError, "index SHA"):
            build(**dict(self.args, label_pin="1"*64), out=self.out)
        renewed = save(self.scope, dict(self.cover, prepared_by="someone else"))
        pin = save(self.index, dict(self.manifest, coverage_sha256=renewed))
        with self.assertRaisesRegex(ValueError, "preparer"):
            build(**dict(self.args, expected=renewed, label_pin=pin), out=self.out)
        self.assertFalse(self.out.exists())

    def test_unchanged_receipt_cannot_cover_altered_png_or_signoff(self):
        signed = decode(self.review.read_bytes())
        for value in (False, 1):
            invalid = deepcopy(signed)
            invalid["labels"]["model-label-2"]["ink_only"] = value
            save(self.review, invalid)
            with self.assertRaisesRegex(ValueError, "per-label review"):
                build(**self.args, out=self.out)
        save(self.review, dict(signed, reviewer="MA-ker"))
        with self.assertRaisesRegex(ValueError, "independent"):
            build(**self.args, out=self.out)
        save(self.review, signed)
        (self.figure / "preview/candidate.png").write_bytes(self.source)
        with self.assertRaisesRegex(ValueError, "preview changed"):
            build(**self.args, out=self.out)
        self.assertFalse(self.out.exists())

    def test_repinning_a_receipt_does_not_replace_current_preflight(self):
        receipt = decode(self.receipt.read_bytes())
        sha = save(self.receipt, dict(receipt, review_sha256="e"*64))
        pin = save(self.index, dict(self.manifest, receipts={"model": sha}))
        with self.assertRaisesRegex(ValueError, "stale receipt"):
            build(**dict(self.args, label_pin=pin), out=self.out)
        self.assertFalse(self.out.exists())

    def test_valid_index_and_cached_receipt_cannot_bypass_changed_comparator(self):
        project_root = self.root / "bad-label"
        project_root.mkdir()
        project = make_project(project_root, source_text="Length ≥ (cm)",
                               edit=lambda target: target.update(text_vi="Chiều dài\n≤ (cm)"))
        (project.parent / "GLOSSARY.md").write_bytes("Paper = giấy\n".encode())
        run = assess(project)
        measured = deepcopy(self.plan)
        measured["fingerprint"] = run.report["fingerprint"]
        layout_sha = save(self.layout, measured)
        expected = save(self.scope, dict(self.cover, inventory=coverage(run, project, measured)))
        pin = save(self.index, dict(self.manifest, layout_sha256=layout_sha, coverage_sha256=expected))
        with self.assertRaisesRegex(ValueError, "changed visual symbols or signs"):
            build(**dict(self.args, project=project, expected=expected, label_pin=pin), out=self.out)
        self.assertFalse(self.out.exists())

    def test_rendered_damage_blocks_both_outputs(self):
        original = _RasterSet.image
        for xy, reason in (((210, 50), "outside reviewed"), ((40, 40), "PDF label differs")):
            def damaged(obj, uid):
                plate = original(obj, uid)
                plate.putpixel(xy, (32, 128, 128))
                return plate
            with self.subTest(pixel=xy), patch.object(_RasterSet, "image", damaged):
                with self.assertRaisesRegex(ValueError, reason):
                    build(**self.args, out=self.out)
                self.assertFalse(self.out.exists())

    def test_in_bounds_reflow_shift_aborts_both_outputs(self):
        from booktranslate.render_proofs import _Proof
        draw = _Proof.image

        def shifted(proof, image, spec, labels, x, y, scale, raster=False):
            if proof.mode == "reflow":
                y += 20  # Still inside the content area, but crosses the caption.
            return draw(proof, image, spec, labels, x, y, scale, raster)

        with patch.object(_Proof, "image", shifted):
            with self.assertRaisesRegex(ValueError, "actual plate geometry differs"):
                build(**self.args, out=self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(any(self.root.glob(".booktranslate-*")))

    def test_default_renderer_does_not_fall_back(self):
        cmd = [self.project, "--layout", self.layout, "--out", self.out]
        cli(*cmd, "--inspect-masks", module="booktranslate.render_proofs", code=2)
        cli(*cmd, "--census-only", "--label-reviews", self.index,
            module="booktranslate.proof_bundle", code=2)
        self.assertFalse(self.out.exists())
