"""Neutral, generated paper art. Synthetic decisions exercise no actual editorial gate."""
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from booktranslate.mask_proofs import _RasterSet
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import build, coverage
from booktranslate.render_proofs import _Proof
from booktranslate.storage import decode, digest
from tests.test_proof_bundle import cli, save
from tests.test_vector_labels import FONT, paper


def measured(root, defect="", arrow=("Up↑", "Lên↑")):
    project, pdf = paper(root, defect, arrow)
    (project.parent / "GLOSSARY.md").write_text("Paper = giấy\n", encoding="utf-8")
    run = assess(project)
    meta = decode((project.parent / "gmhs-visual.json").read_bytes())
    plan = dict(schema=1, fingerprint=run.report["fingerprint"], pages=meta["pages"])
    scope = dict(inventory=coverage(run, project, plan), prepared_by="Maker",
                 reviewer="Source", checked_against_source=True, checked_glossary=True)
    save(root / "scope.json", scope)
    save(root / "layout-plan.json", plan)
    return project, pdf


def setup_pair(root):
    project, pdf = measured(root)
    args = dict(project=project, layout=root / "layout-plan.json", fonts={"normal": FONT},
                scope=root / "scope.json", expected=digest((root / "scope.json").read_bytes()),
                vector_source=root / "source.pdf", vector_pin=digest(pdf))
    fig = root / "model"
    trial, review, checked = fig / "preview", fig / "review.json", fig / "checked"
    command = [project, "--source", args["vector_source"], "--expected", args["vector_pin"],
               "--dpi", "360", "--font", FONT, "--figure", "model"]
    cli(*command, "--out", trial, module="booktranslate.vector_labels")
    form = decode((trial / "review.json").read_bytes())
    form.update(prepared_by="Maker", reviewer="Independent")
    for row in form["labels"].values():
        row.update(ink_only=True, direction_and_text_checked=True)
    cli(*command, "--preview", trial, "--review", review, "--review-pin", save(review, form),
        "--out", checked, module="booktranslate.vector_labels")
    manifest = dict(schema=1, coverage_sha256=args["expected"], vector_figures={"model": 360},
                    vector_source_sha256=args["vector_pin"], layout_sha256=digest(args["layout"].read_bytes()),
                    receipts={"model": digest((checked / "mask-receipt.json").read_bytes())})
    index = root / "index.json"
    return dict(args, label_reviews=index, label_pin=save(index, manifest))


class Flags(unittest.TestCase):
    def test_source_is_explicit_and_proof_only(self):
        vector = dict(vector_source=Path("sample"), vector_pin="a"*64)
        for args in (dict(vector_source=Path("sample")), dict(vector_pin="a"*64), vector,
                     dict(vector, label_reviews=Path("labels"), label_pin="b"*64, editorial="review")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "vector"):
                build(None, None, {}, None, None, None, **args)


@unittest.skipUnless(all(find_spec(k) for k in ("PIL", "pypdfium2", "pypdf", "reportlab"))
                     and FONT.is_file(), "install optional PDFium stack and choose a TTF")
class VectorProofs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.seed = Path(tmp.name).resolve()
        cls.template = setup_pair(cls.seed)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = copytree(self.seed, Path(tmp.name).resolve() / "current")
        self.args = {k: self.root / v.relative_to(self.seed) if isinstance(v, Path) else v
                     for k, v in self.template.items()}
        self.out = self.root / "pair"
        self.index = self.args["label_reviews"]
        self.manifest = decode(self.index.read_bytes())
        self.folder = self.root / "model"
        self.review = self.folder / "review.json"

    def test_cli_two_actual_pdfs_exact_source_and_glyphs(self):
        from PIL import Image, ImageChops
        from pypdf import PdfReader

        args = self.args
        summary = cli(args["project"], "--layout", args["layout"], "--font", FONT,
                      "--coverage", args["scope"], "--expected", args["expected"],
                      "--label-reviews", self.index, "--label-pin", args["label_pin"],
                      "--vector-source", args["vector_source"], "--vector-pin", args["vector_pin"],
                      "--out", self.out, module="booktranslate.proof_bundle")
        self.assertEqual(summary["status"], "needs_independent_reviews")
        self.assertFalse((self.out / "v1").exists())
        evidence = summary["vector_proofs"]
        self.assertEqual(evidence["source_pdf_sha256"], digest(args["vector_source"].read_bytes()))
        fact = evidence["figures"]["model"]
        self.assertEqual(fact["review_file_sha256"], digest(self.review.read_bytes()))
        self.assertEqual(fact["receipt_sha256"], self.manifest["receipts"]["model"])
        self.assertEqual([r["ccw"] for r in fact["labels"].values()], [90, 270, 0])
        self.assertEqual((fact["pdf_page"], fact["dpi"]), (2, 360))
        for review in ("visual/visual-review.json", "editorial/review.json"):
            binding = decode((self.out / review).read_bytes())["bundle_scope"]
            self.assertEqual(binding["vector_proofs"], evidence)
        replay = self.root / "replay"
        self.assertEqual(summary, build(**args, out=replay))
        for name, expected in (("original", (240, 0, 0, 120, 10, 270)),
                               ("reflow", (240, 0, 0, 120, 177.5, 672))):
            data = (self.out / "proofs" / f"{name}.pdf").read_bytes()
            self.assertEqual(data, (replay / "proofs" / f"{name}.pdf").read_bytes())
            doc = PdfReader(BytesIO(data), strict=True)
            page, = doc.pages
            self.assertIn("Giấy.", page.extract_text())
            self.assertNotIn("Lên", page.extract_text())  # on-plate only
            self.assertIn(expected, [tuple(map(float, a)) for a, op in
                                     page.get_contents().operations if op == b"cm"])
            plate, = page.images
            preview = self.folder / "preview"
            with Image.open(preview / "original.png") as src, Image.open(preview / "edit-mask.png") as mask, \
                    Image.open(preview / "candidate.png") as candidate:
                self.assertEqual(plate.image.size, (1200, 600))
                self.assertEqual(plate.image.tobytes(), candidate.tobytes())
                delta = ImageChops.difference(src, plate.image)
                self.assertTrue(delta.getbbox())
                delta.paste((0, 0, 0), (0, 0), mask)
                self.assertIsNone(delta.getbbox())

    def held(self, reason=".", **updates):
        with self.assertRaisesRegex(ValueError, reason):
            build(**dict(self.args, **updates), out=self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(any(self.root.glob(".booktranslate-*")))

    def test_missing_opt_in_stale_source_unknown_figure_or_unmeasured_dpi(self):
        self.held("fields", vector_source=None, vector_pin=None)
        self.held("vector source PDF", vector_pin="f"*64)
        self.held("index SHA", label_pin="d"*64)
        for figures in ({}, {"model": True}, {"model": 360.0}, {"model": 72},
                        {"other": 360}, {"model": 300}):
            with self.subTest(figures=figures):
                pin = save(self.index, dict(self.manifest, vector_figures=figures))
                self.held("DPI|pixel-aligned", label_pin=pin)
        save(self.index, self.manifest)
        self.args["vector_source"].write_bytes(self.args["vector_source"].read_bytes() + b"\n")
        self.held("vector source PDF")

    def test_unchanged_receipt_never_covers_a_stale_review_or_changed_witness(self):
        form = decode(self.review.read_bytes())
        altered = deepcopy(form)
        altered["labels"]["model-label-2"]["direction_and_text_checked"] = False
        for changed, reason in ((dict(form, reviewer="ＭA-KER"), "independent"),
                                (altered, "per-label review"),
                                (dict(form, reviewer="Someone else"), "stale receipt")):
            save(self.review, changed)
            self.held(reason)
        save(self.review, form)
        self.review.write_bytes(self.review.read_bytes() + b"\n")
        self.held("stale receipt")
        save(self.review, form)
        for filename in ("glyphs", "edit-mask", "candidate", "underlay", "original"):
            path = self.folder / "preview" / (filename + ".png")
            data = path.read_bytes()
            path.write_bytes(data + b"!")
            self.held("preview changed")
            path.write_bytes(data)
        receipt = self.folder / "checked/mask-receipt.json"
        value = decode(receipt.read_bytes())
        del value["review_file_sha256"]
        pin = save(self.index, dict(self.manifest, receipts={"model": save(receipt, value)}))
        self.held("stale receipt", label_pin=pin)

    def test_freshly_pinned_inputs_cannot_skip_object_and_arrow_checks(self):
        for i, (defect, arrow, reason) in enumerate((
                ("line", ("Up↑", "Lên↑"), "protected graphic"),
                ("changed", ("Up↑", "Lên↑"), "crop does not match"),
                ("reversed", ("Up↑", "Lên↑"), "wrong direction"),
                ("", ("Up↑", "Lên↓"), "direction marks"),
                ("", ("Up↑≥", "Lên≥↑"), "direction marks"),
                ("", ("Up↑1", "Lên1↑"), "direction marks"),
                ("", ("Up▲", "Lên▼"), "direction marks"))):
            with self.subTest(defect=defect, arrow=arrow):
                case = self.root / f"case-{i}"
                project, pdf = measured(case, defect, arrow)
                layout, scope = case / "layout-plan.json", case / "scope.json"
                scoped = dict(self.manifest, vector_source_sha256=digest(pdf),
                              layout_sha256=digest(layout.read_bytes()),
                              coverage_sha256=digest(scope.read_bytes()))
                self.held(reason, project=project, layout=layout, scope=scope,
                          expected=scoped["coverage_sha256"], vector_source=case / "source.pdf",
                          vector_pin=digest(pdf), label_pin=save(self.index, scoped))

    def test_damage_to_one_pdf_aborts_pair_even_in_label_whitespace(self):
        from PIL import Image

        with Image.open(self.folder / "preview/edit-mask.png") as mask:
            ink = next((i % mask.width, i // mask.width)
                       for i, value in enumerate(mask.tobytes()) if value)
            self.assertEqual(mask.getpixel((70, 235)), 0)  # first label box, not its glyphs
        draw = _Proof.image
        for mode in ("original", "reflow"):
            for xy, reason in (((35, 120), "outside approved glyphs"),  # fine black line
                               ((70, 235), "outside approved glyphs"), (ink, "PDF label differs"),
                               (None, "actual plate geometry differs")):
                def damaged(proof, image, spec, labels, x, y, scale, raster=False):
                    if proof.mode == mode:
                        if xy is None:
                            y += 20
                        else:
                            image = image.copy()
                            r, g, b = image.getpixel(xy)
                            image.putpixel(xy, (r, g, b ^ 1))
                    return draw(proof, image, spec, labels, x, y, scale, raster)
                with self.subTest(mode=mode, xy=xy), patch.object(_Proof, "image", damaged):
                    self.held(reason)

    def test_changed_mask_after_object_replay_stops_both_pdfs(self):
        render = _RasterSet.image

        def changed(obj, uid):
            plate = render(obj, uid)
            (self.folder / "preview/edit-mask.png").write_bytes(b"stale mask")
            return plate

        with patch.object(_RasterSet, "image", changed):
            self.held("changed glyph witness")
