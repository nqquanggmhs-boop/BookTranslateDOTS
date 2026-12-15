"""Neutral generated page only. Mock signatures are not real reviewer decisions."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

from booktranslate.import_gmhs import import_batch
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import coverage
from booktranslate.source_crop import capture
from booktranslate.storage import decode, digest, encode
from booktranslate.tier2_key import build as region
from tests.test_proof_bundle import cli, save
from tests.test_tier2_key import FONT, RULES


def neutral(root, white=False, collision=False, flip=False):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    root.mkdir(exist_ok=True)
    pdfmetrics.registerFont(TTFont("NeutralPair", str(FONT)))
    packet = BytesIO()
    c = Canvas(packet, pagesize=(300, 570), invariant=1)
    c.setLineWidth(.5)
    c.line(17, 458, 17, 556)
    c.saveState()
    c.setFillColorRGB(0, .35, .7)
    c.circle(133, 544, 12, fill=1, stroke=0)
    c.restoreState()
    if collision:
        c.line(70, 507, 135, 507)
    labels = [("Up↑", "Lên↑", 90, [0, -1], [24, 57, 40, 91], 35, 483),
              ("Back", "Mặt sau", 270, [0, 1], [215, 26, 228, 65], 218, 536),
              ("Paper", "Giấy", 0, [1, 0], [84, 57, 117, 72], 87, 503)]
    for en, _, angle, _, _, x, y in labels:
        c.saveState()
        c.translate(x, y)
        c.rotate(angle)
        c.setFont("NeutralPair" if angle == 90 else "Helvetica", 10)
        c.drawString(0, 0, en)
        c.restoreState()
    c.drawString(12, 415, "Paper.")
    c.drawString(12, 381, "Read the graph.")
    c.setStrokeColorRGB(.1, .4, .8)
    c.setLineWidth(2)
    c.line(20, 322, 190, 263)
    c.drawString(26, 314, "Length -5 mm")
    c.setFont("NeutralPair", 12)
    c.drawString(78, 300, "Blue line ↑ ↓")
    c.drawString(12, 205, "Graph of lines.")
    if white:
        c.setFillColorRGB(1,1,1)
        c.rect(70, 115, 85, 22, fill=1, stroke=0)
    c.save()
    pdf = packet.getvalue()
    pin = digest(pdf)
    (root/"source.pdf").write_bytes(pdf)
    assets = root/"images"
    assets.mkdir()
    vector_box = [10, 10, 250, 130]
    plot_box = [10, 220, 250, 340]
    for name, box in (("paper", vector_box), ("plot", plot_box)):
        png, crop = capture(pdf, pin, 1, box, 360)
        (assets/(name+".png")).write_bytes(png)
    candidates = [dict(text_en=en, dir=d, bbox=box, size=10)
                  for en, vi, angle, d, box, _, _ in labels]
    targets = [dict(text_vi=vi, dir=d, bbox=box, pad=0, size_vi=8)
               for en, vi, angle, d, box, _, _ in labels]
    vector = dict(image="assets/paper.png", kind="figure_caption", en="Paper.",
                  tier1_axis_candidates=candidates)
    plot = dict(image="assets/plot.png", kind="figure_caption", en="Graph of lines.")
    rows = [dict(vector, uid="model", page=1, vi="Giấy.", tier1_axis_vi=targets),
            dict(uid="read", kind="paragraph", en="Read the graph.", vi="Đọc đồ thị.", page=1),
            dict(plot, uid="plot", vi="Đồ thị đường.", page=1)]
    if flip:
        rows[1:] = rows[1:][::-1]
    save(root/"batch.json", dict(pages_1based=[1], units=rows))
    spec = [dict(vector, id="model", bbox=[10, 140, 250, 169], graphic_bbox=vector_box),
            dict(plot, id="plot", bbox=[10, 350, 250, 382], graphic_bbox=plot_box)]
    save(root/"layout.json", dict(pages=[dict(page_num_1based=1, width=300, height=570,
                                               regions=spec, book_page=12)]))
    job = root/"job"
    import_batch(root/"batch.json", root/"layout.json", assets, job, "paper", "c1", "Mẫu")
    (job/"glossary_rules.json").write_bytes(RULES)
    glossary = "line: đường".encode()
    (job/"GLOSSARY.md").write_bytes(glossary)
    project = job/"project.json"
    run = assess(project)
    data = dict(schema=1, figure="plot", labels=[
        dict(id="length", text_en="Length -5 mm", text_vi="Chiều dài -5 mm"),
        dict(id="line", text_en="Blue line ↑ ↓", text_vi="Đường xanh ↑ ↓")])
    src = dict(schema=1, figure="plot", tier=2, policy="overlapping_graph", crop=crop,
               reason="Blue line crosses source glyphs.", observed_labels=2, unresolved=[],
               key_bbox=[10, 395, 260, 530], prepared_by="Maker", reviewer="Source",
               checked_inseparable=True, checked_inventory=True, checked_glossary=True,
               checked_key_space=True, assessment_sha256=run.report["fingerprint"],
               glossary_sha256=digest(glossary), key_sha256=save(root/"key.json", data),
               labels=[dict(id="length", role="axis", text_en="Length -5 mm", bbox=[25,243,113,263]),
                       dict(id="line", role="legend", text_en="Blue line ↑ ↓", bbox=[77,258,180,279])])
    args = dict(project=project, source_pdf=root/"source.pdf", scope=root/"scope.json",
                expected=save(root/"scope.json", src), key=root/"key.json", font=FONT, out=root/"region")
    region(**args)
    form = decode((args["out"]/"tier2-review.json").read_bytes())
    for mode in ("original", "reflow"):
        form["checked"][mode] = dict(plot=True, line=True, length=True)
        form["checked_unchanged_art"][mode] = True
    form.update(reviewer="Mock appearance", checked_warnings=True)
    args.update(review=args["out"]/"checked.json", out=root/"combined", layout=root/"plan.json",
                coverage=root/"census.json")
    args["review_pin"] = save(args["review"], form)
    plan = dict(schema=1, fingerprint=run.report["fingerprint"],
                pages=decode((job/"gmhs-visual.json").read_bytes())["pages"])
    plan["pages"][0]["boxes"]["read"] = [[8, 174, 290, 207]]
    plan["pages"][0]["figures"]["plot"]["policy"] = src["policy"]
    plan_pin = save(args["layout"], plan)
    args["coverage_pin"] = save(args["coverage"], dict(inventory=coverage(run, project, plan),
        prepared_by="Maker", reviewer="Census", checked_against_source=True, checked_glossary=True))
    fig = root / "model"
    trial, review, checked = fig / "preview", fig / "review.json", fig / "checked"
    command = [project, "--source", args["source_pdf"], "--expected", pin,
               "--dpi", "360", "--font", FONT, "--figure", "model"]
    cli(*command, "--out", trial, module="booktranslate.vector_labels", code=2 if collision else 0)
    if collision:
        return
    form = decode((trial / "review.json").read_bytes())
    form.update(prepared_by="Maker", reviewer="Independent")
    for row in form["labels"].values():
        row.update(ink_only=True, direction_and_text_checked=True)
    cli(*command, "--preview", trial, "--review", review, "--review-pin", save(review, form),
        "--out", checked, module="booktranslate.vector_labels")
    manifest = dict(schema=1, coverage_sha256=args["coverage_pin"], vector_figures={"model": 360},
                    vector_source_sha256=pin, layout_sha256=plan_pin,
                    receipts={"model": digest((checked / "mask-receipt.json").read_bytes())})
    index = root / "index.json"
    return dict(args, label_reviews=index, label_pin=save(index, manifest))


@unittest.skipUnless(FONT.is_file() and all(find_spec(k) for k in
    ("PIL", "pypdf", "pypdfium2", "reportlab")), "optional proof stack")
class HybridPair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.source = Path(tmp.name).resolve()
        cls.tpl = neutral(cls.source)

    def setUp(self):
        from shutil import copytree
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = copytree(self.source, Path(tmp.name).resolve()/"copy")
        self.opts = {k: self.root / v.relative_to(self.source) if isinstance(v, Path) and v != FONT else v
                     for k, v in self.tpl.items()}

    def test_cli_and_replay(self):
        from booktranslate.hybrid_pages import build
        from booktranslate.label_masks import _pixels
        from PIL import Image, ImageChops
        from pypdf import PdfReader
        args = self.opts
        cmd = [args["project"]]
        for k, v in args.items():
            if k != "project":
                cmd.extend(("--"+k.replace("_","-"), str(v)))
        cli(*cmd, module="booktranslate.hybrid_pages")
        result = decode((args["out"]/"hybrid-pages-audit.json").read_bytes())
        self.assertEqual(result, build(**dict(args, out=self.root/"replay")))
        scope = result["scope"]
        self.assertEqual(result["scope_sha256"], digest(encode(scope)))
        self.assertEqual(result["status"], "needs_combined_visual_review")
        for key in ("book_approved", "clinical_approval", "reviewed", "authorizes_v1"):
            self.assertIs(result[key], False)
        self.assertEqual(scope["order"], ["model","plot"])
        self.assertEqual(scope["region"]["label_ids"], ["length", "line"])
        self.assertEqual(scope["region"]["visual_review_sha256"], args["review_pin"])
        self.assertEqual(scope["source_pages"][0]["printed"], 12)
        self.assertEqual(scope["base"]["label_reviews_sha256"], args["label_pin"])
        proof = scope["base"]["vector_proofs"]["figures"]["model"]
        self.assertEqual([row["ccw"] for row in proof["labels"].values()], [90,270,0])
        self.assertEqual(scope["placements"]["original"]["key"], [10,395,260,530])
        for mode in ("original","reflow"):
            raw = (args["out"]/(mode+".pdf")).read_bytes()
            self.assertEqual(digest(raw), result["outputs"][mode+".pdf"])
            doc = PdfReader(BytesIO(raw), strict=True)
            self.assertEqual(doc.metadata.subject, result["scope_sha256"])
            page, = doc.pages
            text = page.extract_text()
            ordered = ("Giấy.", "Đọc đồ thị.", "Đồ thị đường.", "Length -5 mm : Chiều dài -5 mm",
                       "Blue line ↑ ↓ : Đường xanh ↑ ↓")
            self.assertTrue(all(text.count(x)==1 for x in ordered))
            self.assertEqual([text.index(x) for x in ordered], sorted(text.index(x) for x in ordered))
            self.assertNotIn("Mặt sau", text)
            vector, plot = [image.image for image in page.images]
            self.assertEqual(_pixels(vector), proof["candidate_pixels_sha256"])
            self.assertEqual(digest(plot.tobytes()), scope["region"]["crop"]["rgb_sha256"])
            self.assertEqual(vector.size, (1200,600))
            self.assertEqual(plot.size, (1200,600))
            with Image.open(self.root/"images/paper.png") as source, \
                    Image.open(self.root/"model/preview/edit-mask.png") as mask:
                delta = ImageChops.difference(vector, source)
                self.assertIsNotNone(delta.getbbox())
                delta.paste((0,0,0), (0,0), mask)
                self.assertIsNone(delta.getbbox())
            slot = scope["placements"][mode]
            self.assertGreater(slot["key"][1], slot["art"]["plot"][3])
            self.assertGreater(slot["art"]["plot"][1], slot["art"]["model"][3])

    def test_source_collision_and_interleaving(self):
        from booktranslate.hybrid_pages import build
        for reason, kw in (("source key space", dict(white=True)), ("interleaved", dict(flip=True))):
            opts = neutral(self.root/next(iter(kw)), **kw)
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                build(**opts)
            self.assertFalse(opts["out"].exists())
        neutral(self.root/"collision", collision=True)
        self.assertFalse((self.root/"collision/model/preview").exists())

    def test_stale_receipts_and_missing_key(self):
        from booktranslate.hybrid_pages import build
        for pin in ("expected", "coverage_pin", "label_pin", "review_pin"):
            with self.subTest(pin=pin), self.assertRaises(ValueError):
                build(**dict(self.opts, **{pin: "a"*64}))
            self.assertFalse(self.opts["out"].exists())
        key = decode(self.opts["key"].read_bytes())
        src = decode(self.opts["scope"].read_bytes())
        for rows in (key["labels"][:-1], key["labels"][::-1],
                     [dict(key["labels"][0], text_vi="Chiều dài +5 mm"), key["labels"][1]],
                     [key["labels"][0], dict(key["labels"][1], text_vi="Đường xanh ↓ ↑")]):
            src["key_sha256"] = save(self.opts["key"], dict(key, labels=rows))
            self.opts["expected"] = save(self.opts["scope"], src)
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                build(**self.opts)
            self.assertFalse(self.opts["out"].exists())

    def test_final_image_readback(self):
        from copy import deepcopy
        from booktranslate.hybrid_pages import build, _check_result
        result = build(**self.opts)
        for mode in ("original","reflow"):
            raw = (self.opts["out"]/(mode+".pdf")).read_bytes()
            for uid in ("model", "plot"):
                scope = deepcopy(result["scope"])
                scope["placements"][mode]["art"][uid][0] += 1
                with self.subTest(mode=mode,uid=uid), self.assertRaisesRegex(ValueError, "geometry"):
                    _check_result(raw,result["scope_sha256"],scope,mode,[],0)
                scope = deepcopy(result["scope"])
                if uid == "model":
                    fact = scope["base"]["vector_proofs"]["figures"]["model"]
                    fact["candidate_pixels_sha256"] = "a"*64
                else:
                    scope["region"]["crop"]["rgb_sha256"] = "a"*64
                with self.subTest(mode=mode,uid=uid), self.assertRaisesRegex(ValueError, "RGB"):
                    _check_result(raw,result["scope_sha256"],scope,mode,[],0)

    def test_no_room_for_full_key(self):
        from booktranslate.hybrid_pages import _slots
        from reportlab.pdfgen.canvas import Canvas
        from PIL import Image
        buf = BytesIO()
        c = Canvas(buf, pagesize=(595,842), invariant=1)
        for y in (470, 68):
            c.drawInlineImage(Image.new("RGB", (20,20), "white"), 150, y, 180, 240)
        c.save()
        with self.assertRaisesRegex(ValueError, "remaining reflow space"):
            _slots(buf.getvalue(), 0, "reflow", [44,210,551,255], {}, {})


class Inventory(unittest.TestCase):
    """Keep the exact-mode guard active even without the optional PDF stack."""
    def case(self):
        from tests.test_tier2_pages import Contract
        inv, plan, audit, checked = Contract().args()
        checked["crop"]["source_pdf_sha256"] = "pdf"
        inv["assets"]["model.png"] = "model"
        page = inv["pages"][1]
        page["items"][:0] = [dict(id="model"), dict(id="label")]
        audit["segments"].update(model=audit["segments"]["plot"], label=audit["segments"]["plot"])
        audit["figures"]["model"] = dict(asset_sha256="model", policy="tier1",
                                         labels=dict(label="on_plate"))
        rect = [10, 325, 250, 385]
        plan["pages"][1]["figures"]["model"] = dict(bbox=rect)
        facts = dict(png_sha256={"original.png": "model"}, labels=dict(label={}),
                     pdf_page=2, bbox_pt=rect)
        summary = dict(fingerprint=audit["fingerprint"], vector_proofs=dict(
            source_pdf_sha256="pdf", figures={"model": facts}))
        return inv, plan, audit, checked, summary

    def test_exact_policy_page_assets_and_order(self):
        from booktranslate.hybrid_pages import _inventory
        self.assertEqual(_inventory(*self.case()), (("model","plot"), {"original":2, "reflow":3}))
        for variant in ("source", "other_page", "fallback", "unpaired", "asset", "split", "overlap"):
            inv, plan, audit, checked, summary = self.case()
            proof = summary["vector_proofs"]
            if variant == "source":
                proof["source_pdf_sha256"] = "other"
            elif variant == "other_page":
                proof["figures"]["model"]["pdf_page"] = 1
            elif variant == "fallback":
                audit["figures"]["model"]["policy"] = "overlapping_graph"
            elif variant == "unpaired":
                proof["figures"].clear()
            elif variant == "asset":
                inv["assets"]["extra.png"] = "extra"
            elif variant == "split":
                audit["segments"]["model"] = dict(original=[2], reflow=[1])
            else:
                checked["proofs"]["original"]["key"] = [15,190,250,328]
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                _inventory(inv, plan, audit, checked, summary)
