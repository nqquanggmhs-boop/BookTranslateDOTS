"""All identities and decisions here are paper-fixture simulations; no clinical approval."""
from __future__ import annotations

import unittest

from booktranslate.chapter_gate import _actor, _engine, _form, _record
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import coverage
from booktranslate.storage import decode, digest, encode
from tests import test_proof_bundle as paper
from tests.test_proof_bundle import cli, save
from tests.test_render_proofs import HAS_PDF


def gate(*args, code=0):
    return cli(*args, module="booktranslate.chapter_gate", code=code)


def load(p):
    return decode(p.read_bytes())


class Core(unittest.TestCase):
    def test_each_warning_and_flag_must_be_checked(self):
        scope = dict(pages=[], warnings=["F00001", "F00002"], flags=["box"])
        for role in ("appearance", "content"):
            checks = _form(scope, role)["checks"]
            for key in ("warnings:F00001", "warnings:F00002", "flags:box"):
                self.assertIs(checks[key], False)

    def test_engine_and_fixture_names(self):
        self.assertEqual(gate("engine")["engine_sha256"], _engine())
        for alias in ("DEMO_ONLY", "Fixture-author", "Auto", "ＴＥＳＴ", "--", "Sample"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                _actor(alias)


@unittest.skipUnless(HAS_PDF, "optional paper PDF suite")
class Fresh(unittest.TestCase):
    setUp, prepare = paper.Intake.setUp, paper.ProofBundle.prepare

    def setup_en(self, legacy=False):
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.lib.utils import ImageReader

        root = self.root
        batch = root / "batch.json"
        data = load(batch)
        if not legacy:
            for unit in data["units"]:
                unit.pop("vi", None)
                unit.pop("rows_vi", None)
            save(batch, data)
        pdf = root / "english.pdf"
        c = Canvas(str(pdf), pagesize=(510, 690), invariant=1)
        for n in range(7):
            c.drawString(42, 625, "Context " + str(n))
            c.showPage()
        c.drawString(42, 625, data["units"][0]["en"])
        c.drawImage(ImageReader(str(root / "assets/card.png")), 40, 394, width=240, height=96)
        c.drawString(42, 365, data["units"][1]["en"])
        c.showPage()
        c.setPageSize((490, 675))
        for i, row in enumerate(data["units"][2]["rows_en"]):
            for j, value in enumerate(row):
                c.drawString((42, 212)[j], (552, 515)[i], value)
        c.showPage()
        c.save()
        layout = root / "source-map.json"
        cli(batch, "--layout", layout, "--assets", root / "assets", "--out", self.work,
            "--book", "paper", "--chapter", "paper", "--title", "Paper",
            module="booktranslate.import_gmhs")
        (self.work / "glossary_rules.json").write_bytes((root / "glossary.json").read_bytes())
        (self.work / "GLOSSARY.md").write_bytes(b"Paper - unit glossary\n")
        self.common = [self.project, "--batch", batch, "--source-layout", layout,
                       "--source-pdf", pdf, "--pdf-pin", digest(pdf.read_bytes()),
                       "--engine-pin", _engine(), "--commit", "3"*40, "--first", "8", "--last", "9"]

    def stage(self, via_cli=False):
        self.setup_en()
        self.assertEqual(cli("progress", self.project)["pending"], 7)
        first = gate("begin", *self.common, "--out", self.root / "start")
        self.second = gate("begin", *self.common, "--out", self.root / "second")
        self.assertNotEqual(first, self.second)
        self.run_args = ["--run", self.root / "start/generation.json", "--run-pin", first["run_sha256"]]
        data = load(self.packet)
        translations = ["Mô hình giấy", "Hình chữ nhật||SPLIT||màu xanh.", "Điểm A",
                        "Cạnh", "Chiều dài (cm)", "Trái", "12 cm"]
        for unit, vi in zip(data["units"], translations, strict=True):
            self.assertEqual(unit["vi"], "")
            unit["vi"] = vi
        save(self.packet, data)
        run = assess(self.project)
        pages = load(self.work / "gmhs-visual.json")["pages"]
        pages[1]["boxes"] = {
            "size_rows-r1c1": [[40, 96, 210, 135]], "size_rows-r1c2": [[210, 96, 460, 135]],
            "size_rows-r2c1": [[40, 135, 210, 190]], "size_rows-r2c2": [[210, 135, 460, 190]]}
        self.plan = dict(schema=1, fingerprint=run.report["fingerprint"], pages=pages)
        save(self.layout, self.plan)
        self.census = coverage(run, self.project, self.plan)
        self.expected = save(self.scope, dict(inventory=self.census, prepared_by="paper",
                            reviewer="intake", checked_against_source=True, checked_glossary=True))
        return run

    def arguments(self):
        self.prepare()
        self.options = [*self.common, *self.command[1:], "--preview", self.draft]
        forms = self.root / "forms"
        self.assertEqual(gate("review", *self.options, *self.run_args, "--out", forms)["status"],
                         "needs_fresh_technical_reviews")
        self.records, self.signed = {}, []
        for role, name in zip(("producer", "source", "content", "appearance"),
                              ("paper", "intake", "editor", "diagram"), strict=True):
            form = load(forms / (role + ".json"))
            self.assertFalse(any(form["checks"].values()))
            form.update(reviewer=name, checks=dict.fromkeys(form["checks"], True))
            path = self.root / ("paper-" + role + ".json")
            pin = save(path, form)
            self.records[role] = (path, pin)
            self.signed.extend(["--" + role, path, "--" + role + "-pin", pin])

    def test_fresh_cli_replay_refuses_prior_generation_and_wrong_layout(self):
        self.arguments()
        args = ["review", *self.options, *self.run_args, *self.signed]
        receipt = gate(*args, "--out", self.out)
        actual = self.out / "chapter-receipt.json"
        self.assertEqual(receipt["receipt_sha256"], digest(actual.read_bytes()))
        result = load(actual)
        self.assertFalse(any(result[k] for k in ("clinical_approval", "book_approved",
                                               "authorizes_v1", "authorizes_upload")))
        self.assertEqual(result["physician_review"], "required")
        self.assertEqual(result["outputs"]["original"], digest((self.draft / "proofs/original.pdf").read_bytes()))
        self.assertEqual(result["outputs"]["reflow"], digest((self.draft / "proofs/reflow.pdf").read_bytes()))
        self.assertNotIn("Mô hình giấy", actual.read_text("utf8"))
        refused = self.root / "held"
        gate("review", *self.options, "--run", self.root / "second/generation.json",
             "--run-pin", self.second["run_sha256"], *self.signed, "--out", refused, code=2)
        gate(*args[:-4], "--out", refused, code=2)
        gate("begin", *self.common, "--out", refused, code=2)
        for path in (self.root / "english.pdf", self.work / "GLOSSARY.md",
                     self.work / "glossary_rules.json", self.root / "batch.json",
                     self.root / "source-map.json", self.layout, self.mask,
                     self.draft / "proofs/original.pdf", self.draft / "proofs/reflow.pdf",
                     self.draft / "editorial/proof.html", self.draft / "editorial/qa.json"):
            original = path.read_bytes()
            with self.subTest(path=path.name):
                path.write_bytes(original + b" ")
                gate(*args, "--out", refused, code=2)
                path.write_bytes(original)
        for option in ("--commit", "--engine-pin", "--run-pin"):
            bad = args.copy()
            bad[bad.index(option)+1] = "4" * (40 if option == "--commit" else 64)
            gate(*bad, "--out", refused, code=2)
        extra = self.draft / "proofs/companion.pdf"
        extra.write_bytes((self.draft / "proofs/original.pdf").read_bytes())
        gate(*args, "--out", refused, code=2)
        extra.unlink()
        (self.draft / "proofs/original.pdf").rename(self.draft / "proofs/companion.pdf")
        gate(*args, "--out", refused, code=2)
        self.assertFalse(refused.exists())

    def test_unlocalized_plate_cannot_count_as_same_page_vietnamese(self):
        for filename, keys in (("batch.json", ("units", 1)),
                               ("source-map.json", ("pages", 0, "regions", 1))):
            data = row = load(self.root / filename)
            for key in keys:
                row = row[key]
            del row["tier1_axis_candidates"]
            save(self.root / filename, data)
        self.setup_en()
        self.assertIsNone(load(self.work / "gmhs-visual.json")["graphics"]["card"]["tier"])
        gate("begin", *self.common, "--out", self.out, code=2)
        self.assertFalse(self.out.exists())

    def test_legacy_packet_stays_held_even_after_blanking(self):
        self.setup_en(legacy=True)
        proposed = self.root / "start"
        gate("begin", *self.common, "--out", proposed, code=2)
        cli("prepare", self.project, "--out", self.root / "blank")
        self.packet.write_bytes((self.root / "blank/translations.json").read_bytes())
        gate("begin", *self.common, "--out", proposed, code=2)
        self.assertFalse(proposed.exists())

    def test_repin_does_not_convert_legacy_or_partial_forms(self):
        self.arguments()
        path = self.records["content"][0]
        original = load(path)
        scope = original["scope"]
        for edit in (lambda f: f.update(reviewer="P A P E R"), lambda f: f.update(reviewer="intake"),
                     lambda f: f.update(reviewer="demo_only"), lambda f: f.update(approve_book=True),
                     lambda f: f.update(unresolved=["source conflict"]),
                     lambda f: f["scope"].update(layout="detached_key"),
                     lambda f: f["scope"]["generation"].update(commit="a"*40),
                     lambda f: f["checks"].update(translation=1),
                     lambda f: f["checks"].pop("source:8")):
            form = decode(encode(original))
            edit(form)
            reviews = dict(self.records, content=(path, save(path, form)))
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                _record(scope, reviews)
        self.assertFalse(self.out.exists())
