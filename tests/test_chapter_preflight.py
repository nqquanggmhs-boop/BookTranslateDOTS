"""Neutral paper only; never a real book or a review decision."""
from copy import deepcopy
import subprocess
import sys
import unittest

from booktranslate.chapter_preflight import reconcile
from booktranslate.storage import decode, digest
from tests import test_proof_bundle as paper


def order(expected, source="a" * 64):
    # Independent from the imported segment list.
    return dict(schema=1, source_pdf_sha256=source, chapter="paper", coverage_sha256=expected,
                pages=[dict(source_page=8, printed=3, route="standard",
                            ids=["head", "card", "card-label-1"]),
                       dict(source_page=9, printed=4, route="standard",
                            ids=["size_rows-r1c1", "size_rows-r1c2",
                                 "size_rows-r2c1", "size_rows-r2c2"])])


class Boundaries(unittest.TestCase):
    setUp = paper.Intake.setUp

    def test_whole_source_map_and_independent_items(self):
        run = paper.Intake.stage(self)
        original = decode((self.root / "source-map.json").read_bytes())
        request = order(self.expected)

        def check(source, wanted, first=8, last=9):
            return reconcile(run, self.plan, self.census, source, wanted, "paper",
                             first, last, self.expected)

        self.assertEqual(list(check(original, request)), [8, 9])
        for first, last in ((7, 9), (8, 10), (9, 8), (8.0, 9)):
            with self.subTest(bounds=(first, last)), self.assertRaises(ValueError):
                check(original, request, first, last)
        for change in (
            lambda p: p.pop(),
            lambda p: p.reverse(),
            lambda p: p[0].update(printed=3.0),
            lambda p: p[0].update(route="specialist"),
            lambda p: p[0]["ids"].pop(),
            lambda p: p[1]["ids"].reverse(),
            lambda p: p[1]["ids"].append("size_rows-r2c2"),
        ):
            bad = deepcopy(request)
            change(bad["pages"])
            with self.subTest(request=bad), self.assertRaises(ValueError):
                check(original, bad)
        for change in (
            lambda p: p.append(dict(p[1], page_num_1based=10)),
            lambda p: p.pop(),
            lambda p: p[0]["regions"].append(dict(id="gap", kind="unhandled", en="Cut paper")),
            lambda p: p[0]["regions"].append(dict(id="gap", kind="body", en="Cut paper")),
            lambda p: p[0]["regions"][1]["tier1_axis_candidates"][0].update(dir=[0, 1]),
            lambda p: p[1]["regions"][0].update(rotated=90),
            lambda p: p[1]["regions"][0].update(cell_colspans=[[2]]),
            lambda p: p[1]["regions"][0]["rows_en"][1].pop(),
        ):
            bad = deepcopy(original)
            change(bad["pages"])
            with self.subTest(source=bad), self.assertRaises(ValueError):
                check(bad, request)


@unittest.skipUnless(paper.HAS_PDF, "optional local TTF, ReportLab, Pillow and pypdf")
class PreflightCLI(unittest.TestCase):
    setUp, stage = paper.Intake.setUp, paper.Intake.stage

    def source(self, number="12 cm", change_image=False, vector=False, heading_x=40):
        from PIL import Image
        from reportlab.pdfgen.canvas import Canvas

        pdf = self.root / "source.pdf"
        doc = Canvas(str(pdf), pagesize=(510, 690), invariant=1)
        for _ in range(7):
            doc.showPage()
        doc.drawString(heading_x, 630, "Paper shape")
        if vector:
            doc.rect(50, 30, 80, 70)
        with Image.open(self.root / "assets/card.png") as plate:
            if change_image:
                plate.putpixel((111, 111), (1, 2, 3))
            doc.drawInlineImage(plate, 40, 394, 240, 96)
        doc.drawString(40, 365, "A blue rectangle.")
        doc.showPage()
        doc.setPageSize((490, 675))
        doc.drawString(40, 560, "Side")
        doc.drawString(210, 560, "Length (cm)")
        doc.drawString(40, 510, "Left")
        doc.drawString(210, 510, number)
        doc.save()
        return digest(pdf.read_bytes())

    def invoke(self, request, hold=None, pin=None):
        path = self.root / "request.json"
        sha = paper.save(path, request)
        cmd = [sys.executable, "-B", "-m", "booktranslate.chapter_preflight", *self.command,
               "--chapter", "paper", "--first", "8", "--last", "9", "--request", path,
               "--request-pin", pin or sha, "--source-map", self.root / "source-map.json",
               "--source-pdf", self.root / "source.pdf", "--out", self.out]
        proc = subprocess.run(cmd, capture_output=True, timeout=60)
        if hold:
            self.assertEqual(proc.returncode, 2, proc.stdout)
            self.assertEqual(proc.stderr.strip(), b"chapter_preflight: HOLD: " + hold)
            self.assertFalse(self.out.exists())
            self.assertFalse(list(self.root.glob(".booktranslate-*")))
        else:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            receipt = decode(proc.stdout)
            self.assertEqual(receipt, decode((self.out / "chapter.json").read_bytes()))
            self.assertEqual(receipt["status"], "needs_independent_reviews")
            self.assertEqual(receipt["request_sha256"], sha)
            preview = self.out / "preview"
            self.assertFalse((preview / "v1").exists())
            self.assertEqual(receipt["summary_sha256"], digest((preview / "summary.json").read_bytes()))
            for mode in ("original", "reflow"):
                raw = (preview / "proofs" / (mode + ".pdf")).read_bytes()
                self.assertEqual(receipt[mode + "_sha256"], digest(raw))
            self.assertNotEqual(receipt["original_sha256"], receipt["reflow_sha256"])

    def test_actual_cli_two_proofs_or_nothing(self):
        paper.ProofBundle.prepare(self)
        request = order(self.expected, self.source())
        self.invoke(request, b"pinned_inputs", pin="0" * 64)
        mixed = deepcopy(request)
        mixed["pages"][1]["route"] = "table_overlay"
        self.invoke(mixed, b"incomplete_or_unsupported_chapter")
        self.invoke(dict(request, source_pdf_sha256="0" * 64), b"source_pdf")
        self.invoke(order(self.expected, self.source("1 2 cm")), b"source_pdf")
        self.invoke(order(self.expected, self.source(vector=True)), b"source_pdf")
        self.invoke(order(self.expected, self.source(heading_x=5)), b"source_pdf")
        self.invoke(order(self.expected, self.source(change_image=True)), b"source_pdf")
        self.invoke(order(self.expected, self.source()))
