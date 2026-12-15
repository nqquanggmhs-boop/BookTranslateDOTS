"""Paper-only integration. Never use the synthetic decisions for real projects."""
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from booktranslate.checkpoint import checkpoint, progress, resume
from booktranslate.export import release_files, verify
from booktranslate.import_gmhs import import_batch
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import build, coverage, _readback
from booktranslate.render_proofs import inspect_masks
from booktranslate.storage import decode, digest, encode
from tests.test_render_proofs import _sample_plate, FONT, HAS_PDF


def save(path, data):
    raw = encode(data)
    path.write_bytes(raw)
    return digest(raw)


def sample(root):
    label = dict(text_en="A", bbox=[72, 229, 205, 255], dir=[1, 0])
    head = dict(id="head", kind="chapter_title", bbox=[40, 40, 460, 78])
    cap = dict(id="card", kind="figure_caption", image="assets/card.png",
               graphic_bbox=[40, 200, 280, 296], bbox=[40, 304, 240, 340],
               cont_bbox=[260, 304, 470, 340], en="A blue rectangle.",
               tier1_axis_candidates=[label])
    data = dict(id="size", kind="table", bbox=[40, 96, 460, 190],
                rows_en=[["Side", "Length (cm)"], ["Left", "12 cm"]])
    layout = dict(chapter_slug="paper", pages=[
        dict(page_num_1based=8, book_page=3, width=510, height=690, regions=[head, cap]),
        dict(page_num_1based=9, book_page=4, width=490, height=675, regions=[data])])
    batch = dict(chapter_slug="paper", pages_1based=[8, 9], book_pages=[3, 4], units=[
        dict(page=8, kind="chapter_title", uid="head", en="Paper shape", vi="Mô hình giấy"),
        dict(page=8, kind="figure_caption", uid="card", image=cap["image"], en=cap["en"],
             split_needed=True, split_ratio=0.5, vi="Hình chữ nhật||SPLIT||màu xanh.",
             tier1_axis_candidates=[label]),
        dict(page=9, kind="table_rows", uid="size_rows", rows_en=data["rows_en"],
             rows_vi=[["Cạnh", "Chiều dài (cm)"], ["Trái", "12 cm"]])])
    (root / "assets").mkdir()
    (root / cap["image"]).write_bytes(_sample_plate())
    save(root / "source-map.json", layout)
    save(root / "batch.json", batch)
    save(root / "glossary.json", {"traps": [{"hard_forbidden": ["từ cấm"]}]})


def cli(*args, module="booktranslate", code=0):
    res = subprocess.run([sys.executable, "-B", "-m", module, *args],
                         capture_output=True, timeout=60)
    if res.returncode != code:
        raise AssertionError((args[0], code, res.returncode, res.stdout, res.stderr))
    if code == 0 and res.stdout.startswith(b"{"):
        return decode(res.stdout)


class Intake(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve()
        sample(root)
        self.work = work = root / "job"
        self.project = work / "project.json"
        self.packet = work / "translations.json"
        self.layout = root / "measured.json"
        self.scope = root / "scope.json"
        self.mask = root / "ink.json"
        self.draft = root / "preview"
        self.out = root / "finished"

    def stage(self, via_cli=False):
        root, project = self.root, self.project
        args = root / "batch.json", root / "source-map.json", root / "assets"
        if via_cli:
            cli(args[0], "--layout", args[1], "--assets", args[2], "--out", self.work,
                "--book", "demo", "--chapter", "paper", "--title", "Mẫu giấy",
                module="booktranslate.import_gmhs")
        else:
            import_batch(*args, self.work, "demo", "paper", "Mẫu giấy")
        (self.work / "glossary_rules.json").write_bytes((root / "glossary.json").read_bytes())
        (self.work / "GLOSSARY.md").write_bytes("Paper = giấy\n".encode())
        self.assertEqual(progress(project)["next_uid"], "card-label-1")
        snap = root / "saved"
        info = cli("checkpoint", project, "--out", snap) if via_cli else checkpoint(project, snap)
        self.assertEqual(info["pending"], 1)
        pin = info["checkpoint_sha256"]
        self.packet.rename(root / "pre-restore.json")
        with self.assertRaisesRegex(ValueError, "checkpoint SHA"):
            resume(project, snap, "0"*64)
        self.assertFalse(self.packet.exists())
        if via_cli:
            cli("resume", project, "--from", snap, "--expected", pin)
        else:
            resume(project, snap, pin)
        self.assertEqual(resume(project, snap, pin)["status"], "unchanged")
        self.assertEqual(self.packet.read_bytes(), (root / "pre-restore.json").read_bytes())
        packet = decode(self.packet.read_bytes())
        packet["units"][2]["vi"] = "Điểm A"
        save(self.packet, packet)
        if via_cli:
            self.assertEqual(cli("check", project, "--out", root / "check")["status"],
                             "needs_review")
        run = assess(project)
        self.assertFalse(run.blocked)
        side = decode((self.work / "gmhs-visual.json").read_bytes())
        pages = side["pages"]
        pages[1]["boxes"] = {
            "size_rows-r1c1": [[40, 96, 210, 135]], "size_rows-r1c2": [[210, 96, 460, 135]],
            "size_rows-r2c1": [[40, 135, 210, 190]], "size_rows-r2c2": [[210, 135, 460, 190]]}
        self.plan = dict(schema=1, fingerprint=run.report["fingerprint"], pages=pages)
        save(self.layout, self.plan)
        self.census = coverage(run, project, self.plan)
        self.assertEqual([p["source_page"] for p in self.census["pages"]], [8, 9])
        self.assertEqual([len(p["items"]) for p in self.census["pages"]], [3, 4])
        self.assertEqual(self.census["pages"][0]["items"][1]["fragments"], 2)
        self.assertEqual(self.census["assets"], {"assets/card.png": digest(_sample_plate())})
        self.attested = dict(inventory=self.census, prepared_by="paper", reviewer="intake",
                             checked_against_source=True, checked_glossary=True)
        self.expected = save(self.scope, self.attested)
        return run

    def test_missing_caption_in_manifest(self):
        manifest = self.root / "source-map.json"
        raw = decode(manifest.read_bytes())
        raw["pages"][0]["regions"].pop()
        save(manifest, raw)
        with self.assertRaisesRegex(ValueError, "unmapped"):
            import_batch(self.root / "batch.json", manifest, self.root / "assets", self.work,
                         "demo", "paper", "Mẫu")
        self.assertFalse(self.work.exists())

    def test_caption_continuation_units_glossary(self):
        self.stage()
        for n, value in ((1, "Hình chữ nhật màu xanh."), (2, "từ cấm"),
                         (4, "Chiều dài (mm)"), (6, "12 mm")):
            data = decode(self.packet.read_bytes())
            old = deepcopy(data)
            data["units"][n]["vi"] = value
            save(self.packet, data)
            with self.subTest(n=n), self.assertRaises(ValueError):
                coverage(assess(self.project), self.project, self.plan)
            save(self.packet, old)

    def test_glossary_pin_and_reconciliation(self):
        self.stage()
        attested = dict(self.attested, checked_glossary=False)
        with self.assertRaisesRegex(ValueError, "reconcile"):
            build(self.project, self.layout, {}, self.out, self.scope, save(self.scope, attested))
        save(self.scope, self.attested)
        (self.work / "GLOSSARY.md").write_bytes("Paper = giấy mới\n".encode())
        with self.assertRaisesRegex(ValueError, "census"):
            build(self.project, self.layout, {}, self.out, self.scope, self.expected)
        self.assertFalse(self.out.exists())

    def test_external_coverage_and_table_edges(self):
        run = self.stage()
        cens = deepcopy(self.census)
        cens["pages"].pop()
        sha = save(self.scope, dict(self.attested, inventory=cens))
        with self.assertRaisesRegex(ValueError, "independent SHA"):
            build(self.project, self.layout, {}, self.out, self.scope, self.expected)
        with self.assertRaisesRegex(ValueError, "census"):
            build(self.project, self.layout, {}, self.out, self.scope, sha)
        unsigned = dict(self.attested, checked_against_source=False)
        with self.assertRaisesRegex(ValueError, "reconcile"):
            build(self.project, self.layout, {}, self.out, self.scope, save(self.scope, unsigned))
        self.plan["pages"][1]["boxes"]["size_rows-r1c2"][0][2] += 2
        with self.assertRaisesRegex(ValueError, "outside source table"):
            coverage(run, self.project, self.plan)
        self.assertFalse(self.out.exists())


@unittest.skipUnless(HAS_PDF, "optional local TTF, ReportLab, Pillow and pypdf")
class ProofBundle(unittest.TestCase):
    setUp, stage = Intake.setUp, Intake.stage

    def prepare(self, via_cli=False):
        run = self.stage(via_cli)
        preview = self.root / "masks"
        if via_cli:
            cli(self.project, "--layout", self.layout, "--inspect-masks", "--out", preview,
                module="booktranslate.render_proofs")
        else:
            inspect_masks(self.project, self.layout, preview)
        mask = decode((preview / "mask-reviews.json").read_bytes())
        self.assertFalse(mask["figures"]["card"]["label_ink_only"])
        # Synthetic fixture only. The paper "A" is 10 solid 15x15 blocks.
        self.assertEqual(mask["figures"]["card"]["changed_pixels"], 10 * 15 * 15)
        mask.update(prepared_by="paper", reviewer="crop")
        mask["figures"]["card"]["label_ink_only"] = True
        save(self.mask, mask)
        self.params = dict(project=self.project, layout=self.layout, fonts={"normal": FONT},
                           scope=self.scope, expected=self.expected, masks=self.mask)
        self.command = [self.project, "--layout", self.layout, "--coverage", self.scope,
                        "--expected", self.expected, "--font", FONT, "--mask-reviews", self.mask]
        if via_cli:
            cli(self.project, "--layout", self.layout, "--census-only", "--out", self.root / "inventory",
                module="booktranslate.proof_bundle")
            template = decode((self.root / "inventory/candidate.json").read_bytes())
            self.assertFalse(template["checked_against_source"])
            self.assertEqual(template["inventory"], self.census)
            status = cli(*self.command, "--out", self.draft, module="booktranslate.proof_bundle")
        else:
            status = build(**self.params, out=self.draft)
        self.assertEqual(status["status"], "needs_independent_reviews")
        self.assertEqual(status["pages"], {"original": 2, "reflow": 2})
        self.assertFalse((self.draft / "v1").exists())
        form = decode((self.draft / "visual/visual-review.json").read_bytes())
        self.assertEqual(form["reviewer"], "")
        form.update(prepared_by="paper", reviewer="diagram",
                    checked_flags=form["flagged"], acknowledge=run.report["warnings"])
        form["pages"] = {"paper:8": dict(inspected=True, captions=1, labels=1, cells=0),
                         "paper:9": dict(inspected=True, captions=0, labels=0, cells=4)}
        form["checks"]["card"].update(policy="tier1", reflow=True, original=True, observed_labels=1)
        form["checks"]["card-label-1"].update(role="label", reflow="on_plate", original="on_plate")
        for key, cell in form["checks"].items():
            if key.startswith("size_rows-"):
                cell.update(role="header" if "-r1" in key else "cell", reflow=True, original=True)
        decision = decode((self.draft / "editorial/review.json").read_bytes())
        self.assertEqual(decision["bundle_scope"], form["bundle_scope"])
        self.assertEqual(decision["bundle_scope"]["coverage_sha256"], self.expected)
        self.assertEqual(decision["bundle_scope"]["glossary_sha256"], self.census["glossary_sha256"])
        decision.update(approve_book=True, reviewer="DEMO_ONLY", acknowledge=run.report["warnings"])
        visual_path, text_path = self.root / "visual.json", self.root / "editorial.json"
        self.reviews = dict(editorial=text_path, editorial_pin=save(text_path, decision),
                            review=visual_path, visual_pin=save(visual_path, form))
        return run

    def test_cli_from_intake_to_verified_legacy_output(self):
        run = self.prepare(via_cli=True)
        rev = self.reviews
        summary = cli(*self.command, "--editorial", rev["editorial"], "--editorial-pin", rev["editorial_pin"],
                      "--review", rev["review"], "--visual-pin", rev["visual_pin"], "--out", self.out,
                      module="booktranslate.proof_bundle")
        self.assertEqual(summary["status"], "local_reviews_recorded")
        self.assertEqual(summary["visual_status"], "visual_evidence_recorded")
        cli("verify", self.out / "v1", "--expected", summary["v1_receipt_sha256"])
        core = decode(rev["editorial"].read_bytes())
        core.pop("bundle_scope")
        expected = release_files(run, core)
        evidence = decode((self.out / "visual/visual-evidence.json").read_bytes())
        self.assertEqual(evidence["review_sha256"], digest((self.out / "visual-core.json").read_bytes()))
        self.assertEqual(summary["visual_sha256"], rev["visual_pin"])
        for name, data in expected.items():
            self.assertEqual((self.out / "v1" / name).read_bytes(), data)
        for mode in ("original", "reflow"):
            path = f"proofs/{mode}.pdf"
            self.assertEqual((self.draft / path).read_bytes(), (self.out / path).read_bytes())
        (self.out / "v1/reader.html").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            verify(self.out / "v1", summary["v1_receipt_sha256"])

    def test_renewed_census_rejects_old_reviews(self):
        run = self.prepare()
        (self.work / "GLOSSARY.md").write_bytes("Paper = tờ giấy mới\n".encode())
        renewed = coverage(run, self.project, self.plan)
        self.assertNotEqual(renewed["glossary_sha256"], self.census["glossary_sha256"])
        self.params["expected"] = save(self.scope, dict(self.attested, inventory=renewed))
        with self.assertRaisesRegex(ValueError, "stale bundle"):
            build(**self.params, **self.reviews, out=self.out)
        self.assertFalse(self.out.exists())
        fresh = self.root / "renewed"
        build(**self.params, out=fresh)
        new = dict(self.reviews)
        for key, pin, template in (("editorial", "editorial_pin", "editorial/review.json"),
                                   ("review", "visual_pin", "visual/visual-review.json")):
            data = decode(self.reviews[key].read_bytes())
            data["bundle_scope"] = decode((fresh / template).read_bytes())["bundle_scope"]
            new[key] = self.root / (key + "-renewed.json")
            new[pin] = save(new[key], data)
            mixed = dict(self.reviews, **{key: new[key], pin: new[pin]})
            with self.subTest(only_renewed=key), self.assertRaisesRegex(ValueError, "stale bundle"):
                build(**self.params, **mixed, out=self.out)
            self.assertFalse(self.out.exists())
        self.assertEqual(build(**self.params, **new, out=self.out)["status"], "local_reviews_recorded")

    def test_independent_review_or_hold(self):
        self.prepare()
        for key, field in (("review", "visual_pin"), ("editorial", "editorial_pin")):
            path = self.reviews[key]
            saved = decode(path.read_bytes())
            altered = dict(saved, reviewer="PAPER")
            with self.subTest(key=key):
                pin = save(path, altered)
                with self.assertRaisesRegex(ValueError, "independent"):
                    build(**self.params, **dict(self.reviews, **{field: pin}), out=self.out)
                self.assertFalse(self.out.exists())
                save(path, saved)
        with self.assertRaisesRegex(ValueError, "both reviews"):
            build(**self.params, editorial=self.reviews["editorial"], out=self.out)
        with self.assertRaisesRegex(ValueError, "independent SHA"):
            build(**self.params, **dict(self.reviews, visual_pin="a"*64), out=self.out)
        self.assertFalse(self.out.exists())

    def test_physical_pages_and_stale_masks(self):
        run = self.prepare()
        folder = self.draft / "proofs"
        mask = decode(self.mask.read_bytes())
        audit = decode((folder / "layout-audit.json").read_bytes())
        moved = deepcopy(self.plan)
        moved["pages"][0]["figures"]["card"]["bbox"][0] += 1
        with self.assertRaisesRegex(ValueError, "actual plate geometry differs"):
            _readback(folder, run, moved, mask, audit)
        audit["segments"]["size_rows-r2c2"]["reflow"] = [1]
        with self.assertRaisesRegex(ValueError, "ambiguous source page"):
            _readback(folder, run, self.plan, mask, audit)
        mask["figures"]["card"]["label_ink_only"] = False
        save(self.mask, mask)
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            build(**self.params, out=self.out)
        self.assertFalse(self.out.exists())
        self.assertFalse(any(self.root.glob(".booktranslate-*")))
