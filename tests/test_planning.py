"""Study planning with the synthetic paper model; no provider or private input."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from booktranslate.__main__ import main
from booktranslate.export import verify
from booktranslate.pipeline import assess
from booktranslate.storage import digest, encode
from tests.test_workflow import DEMO, ROOT, obj


class Planning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.demo = self.root / "demo"
        shutil.copytree(DEMO, self.demo)
        self.project = self.demo / "project.json"
        self.request = self.demo / "request.json"
        self.release = self.root / "release"
        self.out = self.root / "allocation"

    def cli(self, *args, code=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = main(list(map(str, args)))
        self.assertEqual(rc, code, stderr.getvalue())
        if code:
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("booktranslate:", stderr.getvalue())
            self.assertFalse(self.out.exists())
            return stderr.getvalue()
        return json.loads(stdout.getvalue())

    def publish(self):
        return self.cli("release", self.project, "--review", self.demo / "review.json",
                        "--out", self.release)["receipt_sha256"]

    def args(self, pin, out=None):
        return ["plan", self.project, "--release", self.release, "--expected", pin,
                "--request", self.request, "--out", out or self.out]

    def test_real_cli_private_locators_and_repeatable_totals(self):
        pin = self.publish()
        result = subprocess.run([sys.executable, "-B", "-S", "-m", "booktranslate",
                                 *self.args(pin)], check=True, cwd=ROOT,
                                capture_output=True, timeout=30)
        info = json.loads(result.stdout)
        path = self.out / "plan.json"
        self.assertEqual(list(self.out.iterdir()), [path])
        plan = obj(path)
        self.assertEqual(info, dict(action="plan", status="planned", segments=4,
                                    totals=dict(mcq=1, flashcard=3, cloze=2),
                                    plan_sha256=digest(path.read_bytes())))
        self.assertEqual(plan["totals"], info["totals"])
        self.assertEqual(plan["receipt_sha256"], pin)
        self.assertEqual(plan["rules_sha256"], digest((self.demo / "rules.json").read_bytes()))
        self.assertEqual(plan["fingerprint"], obj(self.request)["fingerprint"])
        locators = [a["source"] for a in plan["allocations"]]
        self.assertEqual([x["id"] for x in locators], ["a2", "a4", "a8", "b2"])
        self.assertEqual(locators[0], obj(self.release / "study/mcq.json")["items"][0]["source"])
        self.assertEqual(locators[1]["translation_sha256"], digest(
            obj(self.release / "book.json")["segments"][3]["vi"].encode()))
        self.assertEqual((locators[2]["table"], locators[2]["row"], locators[2]["col"]),
                         ("legend", 2, 2))
        self.assertEqual((locators[3]["chapter"], locators[3]["page"]), ("second", 3))
        for field in ("text", "vi", "translation", "answer", "reviewer", "approve_study"):
            self.assertNotIn(f'"{field}":', path.read_text(encoding="utf-8"))
        spec = obj(self.request)
        spec["targets"] = dict(reversed(spec["targets"].items()))
        self.request.write_text(json.dumps(spec), encoding="utf-8")
        with patch("socket.socket", side_effect=AssertionError("network attempted")):
            self.assertEqual(self.cli(*self.args(pin, self.root / "repeat")), info)
        self.assertEqual(verify(self.release, pin), pin)

    def test_book_only_does_not_grant_study_approval(self):
        cfg = obj(self.project)
        del cfg["study"]
        self.project.write_bytes(encode(cfg))
        run = assess(self.project)
        decision = run.decision()
        decision.update(approve_book=True, reviewer="TEST_ONLY", acknowledge=run.report["warnings"])
        (self.demo / "review.json").write_bytes(encode(decision))
        pin = self.publish()
        self.cli(*self.args(pin), code=2)  # same IDs, request for a different release
        self.request.write_bytes(encode(dict(schema=1, fingerprint=decision["fingerprint"],
                                             targets={"a3": {"cloze": 7}})))
        info = self.cli(*self.args(pin))
        self.assertEqual(info["totals"], dict(mcq=0, flashcard=0, cloze=7))
        self.assertFalse(obj(self.release / "review.json")["approve_study"])
        self.assertFalse((self.release / "study").exists())

    def test_wrong_sha_changed_project_and_damaged_release(self):
        pin = self.publish()
        self.cli(*self.args("0" * 64), code=2)
        for name in ("rules.json", "translations.json", "drafts.json", "source.json"):
            with self.subTest(name=name):
                path = self.demo / name
                raw = path.read_bytes()
                path.write_bytes(raw + b"\n")
                self.cli(*self.args(pin), code=2)
                path.write_bytes(raw)
        (self.release / "reader.html").write_bytes(b"changed")
        self.cli(*self.args(pin), code=2)

    def test_even_repinned_unapproved_or_mismatched_release_is_rejected(self):
        self.publish()
        for name, key, value in (("review.json", "approve_book", False),
                                 ("book.json", "segments", [])):
            with self.subTest(name=name):
                child, receipt = self.release / name, self.release / "receipt.json"
                before, manifest = child.read_bytes(), receipt.read_bytes()
                child.write_bytes(encode({**obj(child), key: value}))
                data = obj(receipt)
                data["files"][name] = digest(child.read_bytes())
                receipt.write_bytes(encode(data))
                self.cli(*self.args(verify(self.release)), code=2)
                child.write_bytes(before)
                receipt.write_bytes(manifest)

    def test_invalid_requests_fail_as_a_whole(self):
        pin, spec = self.publish(), obj(self.request)
        for bad in [{}, [], {"a2": {}}, {"a2": {"unknown": 1}},
                    {"a2": {"mcq": 1}, "b3": {"cloze": 1}}, {"missing": {"flashcard": 1}},
                    *({"a2": {"mcq": x}} for x in (0, -1, True, 1.5, "1", None, 1_000_001))]:
            with self.subTest(bad=bad):
                self.request.write_bytes(encode({**spec, "targets": bad}))
                self.cli(*self.args(pin), code=2)
        duplicate = encode(spec).replace(b'"mcq": 1', b'"mcq": 1, "mcq": 2')
        self.request.write_bytes(duplicate)
        self.cli(*self.args(pin), code=2)

    def test_cannot_pollute_release_or_overwrite_existing_output(self):
        pin = self.publish()
        for destination in (self.release / "new", self.root / "existing"):
            if destination.name == "existing":
                destination.mkdir()
            self.cli(*self.args(pin, destination), code=2)
            self.assertFalse((destination / "plan.json").exists())
        self.assertEqual(verify(self.release, pin), pin)
