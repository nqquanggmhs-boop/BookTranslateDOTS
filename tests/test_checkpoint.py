"""Exercise draft recovery through the offline CLI using the paper demo only."""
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
from booktranslate.pipeline import load_project
from booktranslate.storage import digest, encode
from tests.test_intake import tiny_png
from tests.test_workflow import DEMO, ROOT, obj


class Checkpoint(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.project = self.root / "book"
        shutil.copytree(DEMO, self.project)
        self.path = self.project / "project.json"
        self.packet = self.project / "translations.json"
        self.save = self.root / "save"
        self.original = self.packet.read_bytes()
        partial = obj(self.packet)
        for i in (2, 5, 8):
            partial["units"][i]["vi"] = ""
        self.partial = encode(partial) + b"\n"
        self.packet.write_bytes(self.partial)

    def cli(self, *args, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                patch("socket.socket", side_effect=AssertionError("network")):
            result = main(list(map(str, args)))
        self.assertEqual(result, code, err.getvalue())
        for secret in ("A paper model", "Thử nghiệm", "Each strip", "PRIVATE"):
            self.assertNotIn(secret, out.getvalue() + err.getvalue())
        if code:
            self.assertFalse(out.getvalue())
            return err.getvalue()
        return json.loads(out.getvalue())

    def backup(self):
        info = self.cli("checkpoint", self.path, "--out", self.save)
        pin = info["checkpoint_sha256"]
        self.assertEqual(pin, digest((self.save / "checkpoint.json").read_bytes()))
        self.assertEqual({f.name for f in self.save.iterdir()}, {"checkpoint.json", "draft.json"})
        return ("resume", self.path, "--from", self.save, "--expected", pin)

    def test_progress_is_read_only_ordered_and_not_an_approval(self):
        before = {f: (f.stat().st_mtime_ns, f.read_bytes()) for f in self.project.iterdir()}
        p = self.cli("progress", self.path)
        self.assertEqual((p["total"], p["filled"], p["pending"], p["next_uid"]), (11, 8, 3, "a3"))
        self.assertEqual(p["chapters"], [
            dict(id="first", total=8, filled=6, pending=2, next_uid="a3"),
            dict(id="second", total=3, filled=2, pending=1, next_uid="b1")])
        self.assertEqual(before, {f: (f.stat().st_mtime_ns, f.read_bytes())
                                  for f in self.project.iterdir()})
        self.cli("check", self.path, "--out", self.root / "proof", code=2)
        self.packet.write_bytes(self.original)
        p = self.cli("progress", self.path)
        self.assertIsNone(p["next_uid"])
        self.assertEqual(p["status"], "needs_check")

    def test_real_cli_partial_recovery_is_byte_exact_and_idempotent(self):
        def run(*args):
            cmd = [sys.executable, "-B", "-S", "-m", "booktranslate", *map(str, args)]
            return json.loads(subprocess.run(cmd, cwd=ROOT, capture_output=True, check=True,
                                             timeout=30).stdout)

        saved = run("checkpoint", self.path, "--out", self.save)
        args = ("resume", self.path, "--from", self.save, "--expected", saved["checkpoint_sha256"])
        self.packet.unlink()
        self.assertEqual(run(*args)["status"], "restored")
        self.assertEqual(self.packet.read_bytes(), self.partial)
        self.assertEqual(run("progress", self.path)["next_uid"], "a3")
        before = self.packet.stat().st_mtime_ns
        self.assertEqual(run(*args)["status"], "unchanged")
        self.assertEqual(self.packet.stat().st_mtime_ns, before)
        self.packet.write_bytes(self.original)
        self.cli(*args, code=2)
        self.assertEqual(self.packet.read_bytes(), self.original)

    def test_stale_reviews_rejected_even_when_content_is_identical(self):
        self.packet.write_bytes(self.original)
        prior = self.project / "review.json"
        baseline = self.root / "baseline"
        self.cli("release", self.path, "--review", prior, "--out", baseline)
        args = self.backup()
        for i in range(2):
            self.packet.unlink()
            self.cli(*args)
            release = self.root / f"release-{i}"
            self.assertIn("stale", self.cli("release", self.path, "--review", prior,
                                            "--out", release, code=2))
            proof = self.root / f"proof-{i}"
            self.cli("check", self.path, "--out", proof)
            prior = proof / "review.json"
            review = obj(prior)
            self.assertFalse(review["approve_book"])
            self.assertFalse(review["approve_study"])
            self.assertFalse(review["acknowledge"])
            review.update(approve_book=True, approve_study=True, reviewer="DEMO_ONLY",
                          acknowledge=obj(proof / "qa.json")["warnings"])
            prior.write_bytes(encode(review))
            info = self.cli("release", self.path, "--review", prior, "--out", release)
            self.cli("verify", release, "--expected", info["receipt_sha256"])
            for name in ("book.json", "study/mcq.json", "study/flashcard.json", "study/cloze.json"):
                a, b = obj(release / name), obj(baseline / name)
                self.assertNotEqual(a.pop("fingerprint"), b.pop("fingerprint"))
                self.assertEqual(a, b)

    def test_incomplete_stale_reordered_and_invalid_packets_never_saved(self):
        packet = obj(self.packet)
        u = packet["units"]
        for bad in [u[1:], u + [u[0]], [u[1], *u[1:]], u[::-1],
                    *[[dict(u[0], **{k: v}), *u[1:]] for k, v in
                      [("en", "PRIVATE"), ("source_sha256", ""), ("uid", "PRIVATE"),
                       ("vi", None), ("vi", False), ("vi", " "), ("vi", "\u200b")]]]:
            self.packet.write_bytes(encode(dict(packet, units=bad)))
            self.cli("progress", self.path, code=2)
            self.cli("checkpoint", self.path, "--out", self.save, code=2)
            self.assertFalse(self.save.exists())

    def test_modified_inputs_inventory_and_pin_rejected_before_restore(self):
        args = self.backup()
        self.packet.unlink()
        self.cli(*args[:-1], "0" * 64, code=2)
        for f in (self.save / "draft.json", self.save / "checkpoint.json",
                  self.project / "source.json", self.project / "rules.json"):
            raw = f.read_bytes()
            f.write_bytes(raw + b" ")
            self.cli(*args, code=2)
            self.assertFalse(self.packet.exists())
            f.write_bytes(raw)
        cfg = self.path.read_bytes()
        self.path.write_bytes(encode(dict(obj(self.path), translations="other.json")))
        self.cli(*args, code=2)
        self.assertFalse((self.project / "other.json").exists())
        self.path.write_bytes(cfg)
        (self.save / "review.json").write_bytes((self.project / "review.json").read_bytes())
        self.cli(*args, code=2)
        self.assertFalse(self.packet.exists())

    def test_asset_drift_blocked(self):
        src = self.project / "source.json"
        source = obj(src)
        source["chapters"][1]["segments"][1]["asset"] = "assets/fig.png"
        src.write_bytes(encode(source))
        image = self.project / "assets/fig.png"
        image.parent.mkdir()
        image.write_bytes(tiny_png())
        self.packet.write_bytes(encode(load_project(self.path).packet()))
        args = self.backup()
        self.packet.unlink()
        image.write_bytes(tiny_png()[:35] + b"other" + tiny_png()[35:])
        self.cli(*args, code=2)
        self.assertFalse(self.packet.exists())

    def test_interruption_no_overwrite_and_retry(self):
        with patch("booktranslate.checkpoint.write_files", side_effect=OSError("abort")):
            self.cli("checkpoint", self.path, "--out", self.save, code=2)
        self.assertFalse(self.save.exists())
        self.assertFalse(list(self.root.glob(".booktranslate-*")))
        args = self.backup()
        self.cli("checkpoint", self.path, "--out", self.save, code=2)
        self.packet.unlink()
        with patch("booktranslate.checkpoint.os.link", side_effect=OSError("abort")):
            self.cli(*args, code=2)
        self.assertFalse(self.packet.exists())
        self.cli(*args)
        self.assertEqual(self.packet.read_bytes(), self.partial)

    def test_reserved_marker_and_linked_files_fail_closed(self):
        args = self.backup()
        self.packet.unlink()
        marker = self.project / ".medloom-review-translations.json"
        marker.write_bytes(b"a" * 64)
        self.cli(*args, code=2)
        self.assertEqual(marker.read_bytes(), b"a" * 64)
        self.assertFalse(self.packet.exists())
        marker.unlink()
        alias = self.root / "alias.json"
        alias.hardlink_to(self.save / "draft.json")
        self.cli(*args, code=2)
        self.assertFalse(self.packet.exists())
        alias.unlink()
        try:
            self.packet.symlink_to(alias)
        except OSError:
            return  # Windows runners may lack symbolic link privileges.
        self.cli(*args, code=2)
        self.assertTrue(self.packet.is_symlink())
        self.assertFalse(alias.exists())

    def test_genuine_repin_cannot_bypass_packet_validation(self):
        args = self.backup()
        self.packet.unlink()
        draft = self.save / "draft.json"
        data = obj(draft)
        data["units"].reverse()
        draft.write_bytes(encode(data))
        receipt = self.save / "checkpoint.json"
        receipt.write_bytes(encode(dict(obj(receipt), draft=digest(draft.read_bytes()))))
        self.cli(*args[:-1], digest(receipt.read_bytes()), code=2)
        self.assertFalse(self.packet.exists())

    def test_process_stop_after_link_recovers_only_our_staged_alias(self):
        args = self.backup()
        self.packet.unlink()
        script = """
import os, sys
from unittest.mock import patch
from booktranslate.__main__ import main
link = os.link
def interrupt(*args):
    link(*args)
    os._exit(91)
with patch("booktranslate.checkpoint.os.link", side_effect=interrupt):
    main(sys.argv[1:])
"""
        cmd = [sys.executable, "-B", "-S", "-c", script, *map(str, args)]
        result = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 91, result.stderr)
        self.assertEqual(self.packet.stat().st_nlink, 2)
        self.cli("progress", self.path, code=2)  # read-only: never repairs links
        self.cli(*args[:-1], "0" * 64, code=2)
        self.assertEqual(self.packet.stat().st_nlink, 2)
        self.packet.write_bytes(b"changed")
        self.cli(*args, code=2)
        self.assertEqual(self.packet.stat().st_nlink, 2)
        self.packet.write_bytes(self.partial)
        self.assertEqual(self.cli(*args)["status"], "unchanged")
        self.assertEqual(self.packet.stat().st_nlink, 1)
        self.assertEqual(self.packet.read_bytes(), self.partial)
        self.assertEqual(self.cli("progress", self.path)["pending"], 3)
        alias = self.root / "unrelated.json"
        alias.hardlink_to(self.packet)
        self.cli(*args, code=2)
        self.assertTrue(alias.samefile(self.packet))

    def test_bad_review_round_blocks_unchanged_packet_and_approval(self):
        self.packet.write_bytes(self.original)
        args = self.backup()
        self.packet.unlink()
        self.cli(*args)
        marker = self.project / ".medloom-review-translations.json"
        token = marker.read_bytes()
        self.assertEqual(self.cli(*args)["status"], "unchanged")
        self.assertEqual(marker.read_bytes(), token)
        marker.write_bytes(b"broken")
        self.cli(*args, code=2)
        self.cli("check", self.path, "--out", self.root / "blocked", code=2)
        self.assertEqual(self.packet.read_bytes(), self.original)
        self.assertEqual(marker.read_bytes(), b"broken")
