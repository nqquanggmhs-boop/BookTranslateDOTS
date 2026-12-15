"""Synthetic page, mock review fields only. Never sign a real book in tests."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from booktranslate.import_gmhs import import_batch
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import coverage
from booktranslate.storage import decode, digest, encode
from booktranslate.tier2_key import build as region
from booktranslate.tier2_pages import _check_result, _inventory, _placement, build
from tests.test_tier2_key import ART, FONT, RULES, fixture


def save(path, obj):
    raw = encode(obj)
    path.write_bytes(raw)
    return digest(raw)


def prepare(root, *, before=True, extra_ink=False):
    from pypdf import PdfReader, PdfWriter
    from reportlab.pdfgen.canvas import Canvas
    from booktranslate.source_crop import capture
    opts = fixture(root, signals=("↑ ↓", "↑ ↓"))
    # Add two real paragraphs: a preceding page and a line above the graph.
    raw = opts["source_pdf"].read_bytes()
    extra = BytesIO()
    c = Canvas(extra, pagesize=(300, 400), invariant=1)
    c.drawString(10, 380, "Paper and pencil.")
    c.showPage()
    c.setFont("Helvetica", 10)
    c.drawString(10, 380, "Read the graph.")
    if extra_ink:
        c.setFillColorRGB(1, 1, 1)
        c.rect(70, 138, 90, 27, fill=1, stroke=0)
    c.save()
    before_pdf = PdfReader(extra)
    writer = PdfWriter()
    writer.add_page(before_pdf.pages[0])
    page = writer.add_page(before_pdf.pages[1])
    page.merge_translated_page(PdfReader(BytesIO(raw)).pages[0], 0, -36)
    writer.write(opts["source_pdf"])
    raw = opts["source_pdf"].read_bytes()

    def shift(box):
        return [x+36 if i%2 else x for i, x in enumerate(box)]

    png, crop = capture(raw, digest(raw), 2, shift(ART), 360)
    (root/"images"/"plot.png").write_bytes(png)
    batch = decode((root/"batch.json").read_bytes())
    page = decode((root/"layout.json").read_bytes())["pages"][0]
    page["page_num_1based"] = 2
    region_data = page["regions"][0]
    for field in ("bbox", "graphic_bbox"):
        region_data[field] = shift(region_data[field])
    text = dict(uid="read", kind="paragraph", en="Read the graph.", vi="Đọc đồ thị.", page=2)
    fig = dict(batch["units"][0], page=2)
    units = [dict(uid="first", kind="paragraph", en="Paper and pencil.",
                  vi="Giấy và bút chì.", page=1)]
    units.extend([text, fig] if before else [fig, text])
    save(root/"batch.json", dict(units=units, pages_1based=[1, 2]))
    save(root/"layout.json", dict(pages=[dict(page_num_1based=1, width=300, height=400,
                                              regions=[], book_page=1), page]))
    job = root/"job"
    import_batch(root/"batch.json", root/"layout.json", root/"images", job, "paper", "c1", "Mẫu")
    (job/"glossary_rules.json").write_bytes(RULES)
    (job/"GLOSSARY.md").write_bytes(b"line: duong")
    project = opts["project"] = job/"project.json"
    run = assess(project)
    src = decode(opts["scope"].read_bytes())
    src.update(crop=crop, assessment_sha256=run.report["fingerprint"])
    for label in src["labels"]:
        label["bbox"] = shift(label["bbox"])
    src["key_bbox"] = shift(src["key_bbox"])
    opts["expected"] = save(opts["scope"], src)
    region(**opts)
    form = decode((opts["out"]/"tier2-review.json").read_bytes())
    for mode in ("original", "reflow"):
        form["checked"][mode] = dict(plot=True, line=True, length=True)
        form["checked_unchanged_art"][mode] = True
    form.update(reviewer="Appearance checker", checked_warnings=True)
    opts.update(review=opts["out"]/"checked.json", out=root/"combined", layout=root/"plan.json",
                coverage=root/"census.json")
    opts["review_pin"] = save(opts["review"], form)
    plan = dict(schema=1, fingerprint=run.report["fingerprint"],
                pages=decode((job/"gmhs-visual.json").read_bytes())["pages"])
    plan["pages"][0]["boxes"]["first"] = [[8, 5, 290, 37]]
    plan["pages"][1]["boxes"]["read"] = [[8, 5, 280, 36]]
    plan["pages"][1]["figures"]["plot"]["policy"] = src["policy"]
    save(opts["layout"], plan)
    opts["coverage_pin"] = save(opts["coverage"], dict(
        inventory=coverage(run, project, plan), prepared_by=src["prepared_by"],
        reviewer="Census", checked_against_source=True, checked_glossary=True))
    return opts


class Contract(unittest.TestCase):
    def args(self):
        crop = dict(pdf_page=2, png_sha256="png", page_size_pt=[300, 400], bbox_pt=ART)
        proof = dict(caption=[10, 140, 250, 172], key=[10, 185, 260, 320])
        checked = dict(figure="plot", crop=crop, status="region_checked", source="src",
                       purpose="tier2_region_only", visual_review_sha256="checked",
                       assessment_sha256="assessment", glossary_sha256="terms", label_ids=["x"],
                       rules_sha256="rules", font_sha256="font", policy="overlapping_graph",
                       chapter="c1", printed=5, proofs={"original": proof})
        inv = dict(source_fingerprint="src", glossary_sha256="terms", rules_sha256="rules",
                   pages=[dict(source_page=1, printed=4), dict(source_page=2, printed=5,
                          chapter="c1", items=[dict(id="text"), dict(id="plot")])],
                   assets={"a.png": "png"})
        plan = dict(pages=[{}, dict(chapter="c1", page=2, size=crop["page_size_pt"],
                    figures=dict(plot=dict(bbox=ART)),
                    boxes=dict(plot=[proof["caption"]], text=[[255, 15, 295, 80]]))])
        audit = dict(fingerprint="assessment", fonts=dict(normal="font"),
                     segments={id_: dict(reflow=[3], original=[2]) for id_ in ("text", "plot")},
                     figures=dict(plot=dict(policy="overlapping_graph", labels={},
                                            asset_sha256="png")))
        return inv, plan, audit, checked

    def test_scope_and_terminal_order(self):
        inv, plan, audit, checked = self.args()
        self.assertEqual(_inventory(inv, plan, audit, checked), dict(original=2, reflow=3))
        for edit in (dict(status="needs_visual_review"), dict(visual_review_sha256=None),
                     dict(source="other"), dict(label_ids=[]), dict(printed=6), dict(figure="z"),
                     dict(policy="tier1"), dict(font_sha256="font2"), dict(rules_sha256="x")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                _inventory(inv, plan, audit, dict(checked, **edit))
        inv["pages"][1]["items"].reverse()
        with self.assertRaisesRegex(ValueError, "interleaved"):
            _inventory(inv, plan, audit, checked)

    def test_source_order_space_and_coverage(self):
        for page in (0, True, 2, None, 3):
            inv, plan, audit, checked = self.args()
            inv["pages"][0]["source_page"] = page
            with self.subTest(page=page), self.assertRaises(ValueError):
                _inventory(inv, plan, audit, checked)
        inv, plan, audit, checked = self.args()
        audit["segments"]["text"]["reflow"] = [2]
        with self.assertRaisesRegex(ValueError, "spans"):
            _inventory(inv, plan, audit, checked)
        inv, plan, audit, checked = self.args()
        plan["pages"][1]["boxes"]["text"] = [[255, 180, 295, 250]]
        with self.assertRaisesRegex(ValueError, "overlap"):
            _inventory(inv, plan, audit, checked)
        inv, plan, audit, checked = self.args()
        inv["assets"]["other.png"] = "unreviewed"
        with self.assertRaisesRegex(ValueError, "exactly one"):
            _inventory(inv, plan, audit, checked)


@unittest.skipUnless(FONT.is_file() and all(find_spec(k) for k in
    ("PIL", "reportlab", "pypdf", "pypdfium2")), "optional PDF dependencies and TTF")
class Pages(unittest.TestCase):
    def case(self, **kw):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return prepare(Path(tmp.name).resolve(), **kw)

    def cli(self, opts):
        cmd = [sys.executable, "-B", "-m", "booktranslate.tier2_pages", str(opts["project"])]
        for name, value in opts.items():
            if name != "project":
                cmd.extend(["--"+name.replace("_", "-"), str(value)])
        return subprocess.run(cmd, capture_output=True, timeout=60)

    def test_real_pair_through_cli(self):
        from pypdf import PdfReader
        opts = self.case()
        result = self.cli(opts)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = opts["out"]
        receipt = decode((out/"tier2-pages-audit.json").read_bytes())
        self.assertEqual(receipt["status"], "needs_combined_visual_review")
        for k in ("reviewed", "authorizes_v1", "book_approved", "clinical_approval"):
            self.assertIs(receipt[k], False)
        facts = receipt["scope"]
        self.assertEqual(receipt["scope_sha256"], digest(encode(facts)))
        self.assertEqual(facts["region"]["visual_review_sha256"], opts["review_pin"])
        self.assertEqual(facts["region"]["label_ids"], ["length", "line"])
        self.assertEqual(facts["placements"]["original"]["art"], [10, 46, 250, 166])
        self.assertEqual(facts["placements"]["original"]["key"], [10, 221, 260, 356])
        for mode in ("original", "reflow"):
            raw = (out/(mode+".pdf")).read_bytes()
            self.assertEqual(digest(raw), receipt["outputs"][mode+".pdf"])
            doc = PdfReader(BytesIO(raw), strict=True)
            self.assertEqual(doc.metadata.subject, receipt["scope_sha256"])
            self.assertEqual(len(doc.pages), 2)
            self.assertEqual(len(doc.pages[0].images), 0)
            self.assertIn("Giấy và bút chì.", doc.pages[0].extract_text())
            page = doc.pages[1]
            self.assertEqual(len(page.images), 1)
            self.assertEqual(digest(page.images[0].image.tobytes()),
                             facts["region"]["crop"]["rgb_sha256"])
            text = page.extract_text()
            rows = ["Đọc đồ thị.", "Đồ thị đường.", "Length -5 mm : Chiều dài -5 mm",
                    "Blue line ↑ ↓ : Đường xanh ↑ ↓"]
            self.assertTrue(all(text.count(r) == 1 for r in rows))
            self.assertEqual([text.index(r) for r in rows], sorted(text.index(r) for r in rows))
            # A vertical drift inside the page is not an acceptable preservation.
            slot = facts["placements"][mode]["art"]
            size = facts["region"]["proofs"][mode]["page_size"]
            crop = facts["region"]["crop"]
            drift = [v+1 if i%2 else v for i, v in enumerate(slot)]
            with self.assertRaisesRegex(ValueError, "plate geometry"):
                _check_result(raw, receipt["scope_sha256"], 1, size, drift, crop, [], 0)
            with self.assertRaisesRegex(ValueError, "plate RGB"):
                _check_result(raw, receipt["scope_sha256"], 1, size, slot,
                              dict(crop, rgb_sha256="a"*64), [], 0)

    def test_original_or_reflow_failure_does_not_overwrite(self):
        opts = self.case()
        opts["out"].mkdir()
        old = opts["out"]/"original.pdf"
        old.write_bytes(b"prior proof")
        with self.assertRaisesRegex(ValueError, "output exists"):
            build(**opts)
        self.assertEqual(old.read_bytes(), b"prior proof")
        self.assertFalse((opts["out"]/"reflow.pdf").exists())

    def test_missing_stale_or_partial_evidence_no_output(self):
        opts = self.case()
        for edit in (dict(review_pin=None), dict(coverage_pin="0"*64), dict(expected="0"*64),
                     dict(source_pdf=opts["out"]/"missing.pdf")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                build(**dict(opts, **edit))
            self.assertFalse(opts["out"].exists())
        signed = decode(opts["review"].read_bytes())
        signed["checked"]["reflow"]["line"] = False
        opts["review_pin"] = save(opts["review"], signed)
        with self.assertRaisesRegex(ValueError, "appearance review"):
            build(**opts)
        self.assertFalse(opts["out"].exists())

    def test_no_white_source_object_or_interleaved_key(self):
        for kw, reason in ((dict(extra_ink=True), "source key space"),
                           (dict(before=False), "interleaved")):
            opts = self.case(**kw)
            with self.subTest(kw=kw), self.assertRaisesRegex(ValueError, reason):
                build(**opts)
            self.assertFalse(opts["out"].exists())

    def test_bad_key_even_after_repin(self):
        opts = self.case()
        src = decode(opts["scope"].read_bytes())
        key = decode(opts["key"].read_bytes())
        for i, vi in ((0, "Chiều dài +5 mm"), (0, "Chiều dài -5 cm"),
                      (1, "Đường xanh ↓ ↑"), (1, "Đường xanh ↑̸ ↓")):
            bad = dict(key, labels=[dict(v) for v in key["labels"]])
            bad["labels"][i]["text_vi"] = vi
            src["key_sha256"] = save(opts["key"], bad)
            opts["expected"] = save(opts["scope"], src)
            with self.subTest(vi=vi), self.assertRaisesRegex(ValueError, "changed|unit|numeric"):
                build(**opts)
            self.assertFalse(opts["out"].exists())
        src["key_sha256"] = save(opts["key"], dict(key, labels=key["labels"][:-1]))
        opts["expected"] = save(opts["scope"], src)
        result = self.cli(opts)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"ordered bilingual inventory", result.stderr)
        self.assertFalse(opts["out"].exists())

    def test_reflow_requires_real_room(self):
        from reportlab.pdfgen.canvas import Canvas
        from PIL import Image
        buffer = BytesIO()
        c = Canvas(buffer, pagesize=(595, 842), invariant=1)
        c.drawInlineImage(Image.new("RGB", (10, 10), "white"), 100, 68, 220, 170)
        c.save()
        with self.assertRaisesRegex(ValueError, "remaining reflow space"):
            _placement(buffer.getvalue(), 1, "reflow", [44, 210, 551, 255], {})
