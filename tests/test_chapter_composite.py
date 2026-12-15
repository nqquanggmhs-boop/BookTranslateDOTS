"""Paper-only chapter: an in-place rectangle and one detached archive key."""
from copy import deepcopy
from importlib.util import find_spec
from io import BytesIO
from unittest.mock import patch
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from booktranslate import proof_bundle, tier2_companion
from booktranslate.chapter_composite import _tally, main
from booktranslate.import_gmhs import import_batch
from booktranslate.pipeline import assess
from booktranslate.render_proofs import inspect_masks
from booktranslate.source_crop import capture
from booktranslate.storage import decode, digest
from tests import test_proof_bundle as paper


class Inventory(unittest.TestCase):
    def test_detect_unsupported_language_before_optional_engines(self):
        row = dict(id="archive", kind="caption", page=1)
        run = SimpleNamespace(segments=[row])
        inv = dict(pages=[dict(chapter="paper", source_page=1, printed=2, items=[row])],
                   glossary_sha256="0" * 64, rules_sha256="1" * 64)
        mapped = dict(page_num_1based=1, book_page=2, width=5, height=5, regions=[])
        source = dict(chapter_slug="paper", pages=[mapped])
        plan = dict(pages=[dict(size=[5, 5])])
        request = dict(schema=1, chapter="paper", coverage_sha256="c" * 64,
                       source_pdf_sha256="a" * 64, glossary_sha256=inv["glossary_sha256"],
                       rules_sha256=inv["rules_sha256"], prepared_by="Maker",
                       reviewer="Other", checked_against_source=True, unresolved=[],
                       pages=[dict(source_page=1, printed=2, route="detached", ids=["archive"],
                                   figures=[dict(id="archive", source_language="de")])])
        with self.assertRaisesRegex(ValueError, "source language"):
            _tally(run, plan, source, inv, request, dict(prepared_by="Maker"), "c" * 64, "paper", 1, 1)


@unittest.skipUnless(paper.HAS_PDF and find_spec("pypdfium2"), "optional local PDF engines and TTF")
class Mixed(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def fixture(self, *, printed=4):
        from PIL import Image
        from reportlab.pdfgen.canvas import Canvas

        root = self.root
        paper.sample(root)
        box, cap_box = [40, 200, 280, 296], [40, 305, 460, 360]
        plan_file = root / "source-map.json"
        mapping = decode(plan_file.read_bytes())
        mapping["pages"][1]["book_page"] = printed
        batch_file = root / "batch.json"
        batch = decode(batch_file.read_bytes())
        batch["book_pages"][-1] = printed
        arc = dict(en="Archived rectangle.", kind="figure_caption", image="assets/old.png")
        mapping["pages"][1]["regions"] = [dict(arc, id="archive", bbox=cap_box, graphic_bbox=box)]
        batch["units"][-1] = dict(arc, uid="archive", page=9, vi="Hình chữ nhật lưu trữ.")
        paper.save(plan_file, mapping)
        paper.save(batch_file, batch)
        buf = BytesIO()
        can = Canvas(buf, pagesize=(510, 690), invariant=1)
        for _ in range(7):
            can.showPage()
        can.drawString(40, 630, "Paper shape")
        with Image.open(root / "assets/card.png") as plate:
            can.drawInlineImage(plate, 40, 394, 240, 96)
            can.drawString(40, 365, "A blue rectangle.")
            can.showPage()
            can.setPageSize((490, 675))
            can.drawInlineImage(plate, 40, 379, 240, 96)
            can.drawString(40, 345, arc["en"])
        can.save()
        raw = buf.getvalue()
        self.source = root / "source.pdf"
        self.source.write_bytes(raw)
        png, facts = capture(raw, digest(raw), 9, box, 360)
        (root / "assets/old.png").write_bytes(png)
        dest = root / "job"
        import_batch(batch_file, plan_file, root / "assets", dest, "demo", "paper", "Mẫu giấy")
        self.project = dest / "project.json"
        (dest / "glossary_rules.json").write_bytes((root / "glossary.json").read_bytes())
        glossary = b"Paper = giay"
        (dest / "GLOSSARY.md").write_bytes(glossary)
        packet = decode((dest / "translations.json").read_bytes())
        packet["units"][2]["vi"] = "Điểm A"
        paper.save(dest / "translations.json", packet)
        run = assess(self.project)
        side = decode((dest / "gmhs-visual.json").read_bytes())
        plan = dict(schema=1, fingerprint=run.report["fingerprint"], pages=side["pages"])
        plan["pages"][1]["figures"]["archive"]["policy"] = "overlapping_graph"
        self.plan = root / "measured.json"
        paper.save(self.plan, plan)
        inventory = proof_bundle.coverage(run, self.project, plan)
        self.coverage = root / "coverage.json"
        self.pin = paper.save(self.coverage, dict(inventory=inventory, prepared_by="Maker",
                              reviewer="Source census", checked_against_source=True, checked_glossary=True))
        self.ink = root / "masks.json"
        form = inspect_masks(self.project, self.plan, root / "ink-preview")
        form.update(prepared_by="Maker", reviewer="Ink verifier")
        form["figures"]["card"]["label_ink_only"] = True
        paper.save(self.ink, form)

        self.companions = root / "companions"
        here = self.companions / "archive"
        here.mkdir(parents=True)
        key = here / "key.json"
        source_review = here / "source-review.json"
        key_sha = paper.save(key, dict(schema=1, figure="archive",
                           labels=[dict(id="lookup-a", text_en="A", text_vi="Điểm A")]))
        source_sha = paper.save(source_review, dict(
            schema=1, tier=2, figure="archive", policy="overlapping_graph", crop=facts,
            reason="Paper sample requiring separate legend.", checked_no_key_space=True,
            labels=[dict(id="lookup-a", role="label", bbox=[72, 229, 205, 255], text_en="A")],
            observed_labels=1, prepared_by="Maker", reviewer="Archive inspector",
            checked_inseparable=True, checked_inventory=True, checked_glossary=True,
            unresolved=[], assessment_sha256=run.report["fingerprint"],
            glossary_sha256=digest(glossary), key_sha256=key_sha))
        proofs = here / "proofs"
        tier2_companion.build(self.project, self.source, source_review, source_sha, key, paper.FONT, proofs)
        proofs_pins = {}
        for role in ("content", "appearance"):
            sheet = decode((proofs / (role + ".json")).read_bytes())
            sheet.update(reviewer=role + " reviewer", checks=dict.fromkeys(sheet["checks"], True))
            proofs_pins[role + "_sha256"] = paper.save(here / (role + ".json"), sheet)
        self.request = dict(schema=1, chapter="paper", coverage_sha256=self.pin,
                            source_pdf_sha256=digest(raw), glossary_sha256=digest(glossary),
                            rules_sha256=inventory["rules_sha256"], prepared_by="Maker",
                            reviewer="Chapter examiner", checked_against_source=True, unresolved=[],
                            pages=[dict(source_page=8, printed=3, route="standard",
                                        ids=["head", "card", "card-label-1"], figures=[
                                            dict(id="card", route="tier1", source_language="en",
                                                 label_ids=["card-label-1"])]),
                                   dict(source_page=9, printed=printed, route="detached",
                                        ids=["archive"], figures=[
                                            dict(id="archive", route="detached", source_language="en",
                                                 label_ids=["lookup-a"], source_review_sha256=source_sha,
                                                 key_sha256=key_sha, **proofs_pins)])])
        self.out = root / "ledger"

    def arguments(self, request, *, appendix=False):
        path = self.root / "request.json"
        sha = paper.save(path, request)
        args = [
            self.project, "--chapter", "paper", "--first", "8", "--last", "9",
            "--layout", self.plan, "--coverage", self.coverage, "--expected", self.pin,
            "--source-map", self.root / "source-map.json", "--source-pdf", self.source,
            "--request", path, "--request-pin", sha, "--font", paper.FONT,
            "--mask-reviews", self.ink, "--companions", self.companions, "--out", self.out]
        return list(map(str, args)) + (["--appendix-preview"] if appendix else [])

    def invoke(self, request, *, appendix=False):
        return subprocess.run([sys.executable, "-B", "-m", "booktranslate.chapter_composite",
                               *self.arguments(request, appendix=appendix)],
                              capture_output=True, timeout=60)

    def test_complete_replayed_mixed_ledger_only(self):
        self.fixture()
        result = self.invoke(self.request)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p.name for p in self.out.iterdir()], ["chapter-ledger.json"])
        raw = (self.out / "chapter-ledger.json").read_bytes()
        ledger = decode(raw)
        self.assertEqual(decode(result.stdout),
                         dict(status="composite_review_required", ledger_sha256=digest(raw)))
        self.assertFalse(ledger["full_chapter_proofs"])
        self.assertFalse(ledger["clinical_approval"])
        self.assertFalse(ledger["authorizes_v1"])
        witness = ledger["detached"]["archive"]
        self.assertEqual(witness["reference"]["pdf_page"], 9)
        self.assertEqual(witness["baseline_caption"], {"original": [2], "reflow": [2]})
        self.assertEqual([i["id"] for i in witness["items"]],
                         ["plate:archive", "archive", "lookup-a"])
        for name, pin in witness["outputs"].items():
            self.assertEqual(pin, digest((self.companions / "archive/proofs" / name).read_bytes()))

    def test_hold_unknown_language_gap_duplicate_or_modified_companion(self):
        self.fixture()
        for change in (lambda p: p.pop(), lambda p: p[1]["figures"].clear(),
                       lambda p: p[1]["figures"][0].update(source_language="de"),
                       lambda p: p[1]["figures"][0].update(label_ids=["lookup-a", "LOOKUP-A"]),
                       lambda p: p[1]["figures"][0].update(label_ids=["card-label-1"])):
            request = deepcopy(self.request)
            change(request["pages"])
            result = self.invoke(request)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr.strip(), b"chapter_composite: HOLD: inventory")
            self.assertFalse(self.out.exists())
        path = self.companions / "archive/proofs/companion.pdf"
        path.write_bytes(path.read_bytes() + b"\n")
        result = self.invoke(self.request)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), b"chapter_composite: HOLD: detached_replay")
        self.assertFalse(self.out.exists())

    def test_duplicate_printed_locator_holds_even_if_all_pins_match(self):
        self.fixture(printed=3)
        result = self.invoke(self.request)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), b"chapter_composite: HOLD: inventory")
        self.assertFalse(self.out.exists())

    def test_preview_receipt_change_after_replay_never_publishes(self):
        self.fixture()
        request = self.root / "request.json"
        sha = paper.save(request, self.request)
        original = tier2_companion.build

        def change_after_replay(*args, **kwargs):
            receipt = original(*args, **kwargs)
            pin_input = kwargs["proofs"] / "companion-receipt.json"
            pin_input.write_bytes(pin_input.read_bytes() + b"\n")
            return receipt

        with patch.object(tier2_companion, "build", change_after_replay):
            self.assertEqual(main(list(map(str, [
                self.project, "--chapter", "paper", "--first", "8", "--last", "9",
                "--layout", self.plan, "--coverage", self.coverage, "--expected", self.pin,
                "--source-map", self.root / "source-map.json", "--source-pdf", self.source,
                "--request", request, "--request-pin", sha, "--font", paper.FONT,
                "--mask-reviews", self.ink, "--companions", self.companions, "--out", self.out]))), 2)
        self.assertFalse(self.out.exists())


    def test_appendix_cli_replays_both_keys_and_preserves_legacy_ledger(self):
        from pypdf import PdfReader

        self.fixture()
        result = self.invoke(self.request)
        self.assertEqual(result.returncode, 0, result.stderr)
        legacy = (self.out / "chapter-ledger.json").read_bytes()
        self.out = self.root / "appendix"
        result = self.invoke(self.request, appendix=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        raw = (self.out / "chapter-ledger.json").read_bytes()
        self.assertEqual(raw, legacy)
        self.assertEqual(decode(result.stdout),
                         dict(status="needs_combined_independent_review", ledger_sha256=digest(raw)))
        receipt = decode((self.out / "appendix-proof.json").read_bytes())
        self.assertEqual(receipt["ledger_sha256"], digest(raw))
        self.assertFalse(receipt["same_page_vi"])
        self.assertFalse(receipt["clinical_approval"])
        self.assertFalse(receipt["authorizes_v1"])
        key = self.companions / "archive/proofs/companion.pdf"
        expected = PdfReader(key, strict=True)
        for name, record in receipt["outputs"].items():
            data = (self.out / name).read_bytes()
            pdf = PdfReader(BytesIO(data), strict=True)
            self.assertEqual(record["sha256"], digest(data))
            self.assertEqual(len(pdf.pages), record["base_pages"] + len(expected.pages))
            self.assertEqual(record["total_pages"], len(pdf.pages))
            self.assertEqual([pdf.get_destination_page_number(x) for x in pdf.outline], [0, 2])
            self.assertEqual(record["detached_keys"], [
                dict(figure="archive", source_page=9, printed=4, baseline_caption_pages=[2],
                     key_pages=[3, len(pdf.pages)], key_pdf_sha256=digest(key.read_bytes()))
            ])
            self.assertEqual([p.extract_text() for p in pdf.pages[2:]],
                             [p.extract_text() for p in expected.pages])

    def test_appendix_cli_cannot_bypass_failed_component_replay(self):
        self.fixture()
        key = self.companions / "archive/proofs/companion.pdf"
        key.write_bytes(key.read_bytes() + b"\n")
        result = self.invoke(self.request, appendix=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr.strip(), b"chapter_composite: HOLD: detached_replay")
        self.assertFalse(self.out.exists())

    def test_second_preview_failure_does_not_publish_even_the_ledger(self):
        from booktranslate import chapter_appendix

        self.fixture()
        unmodified = chapter_appendix._write

        def damaged(inputs, outline, title, subject):
            if title.startswith("Reflow"):
                changed = [inputs[-1], *inputs[:-1]]
                return unmodified(changed, outline, title, subject)
            return unmodified(inputs, outline, title, subject)

        with patch.object(chapter_appendix, "_write", damaged):
            self.assertEqual(main(self.arguments(self.request, appendix=True)), 2)
        self.assertFalse(self.out.exists())

    def test_unmodeled_outline_action_metadata_holds_even_with_valid_local_destinations(self):
        from pypdf import PdfReader, PdfWriter
        from pypdf.generic import NameObject
        from booktranslate import chapter_appendix

        self.fixture()
        unmodified = chapter_appendix._write

        def marked(inputs, outline, title, subject):
            raw = unmodified(inputs, outline, title, subject)
            writer = PdfWriter(clone_from=PdfReader(BytesIO(raw), strict=True))
            action = writer.root_object["/Outlines"]["/First"]["/A"]
            # An inert private key, not a second destination or executable action.
            action[NameObject("/MedLoomTestMarker")] = NameObject("/Neutral")
            packet = BytesIO()
            writer.write(packet)
            reopened = PdfReader(BytesIO(packet.getvalue()), strict=True)
            self.assertEqual([(entry.title, reopened.get_destination_page_number(entry))
                              for entry in reopened.outline], outline)
            return packet.getvalue()

        with patch.object(chapter_appendix, "_write", marked):
            self.assertEqual(main(self.arguments(self.request, appendix=True)), 2)
        self.assertFalse(self.out.exists())
