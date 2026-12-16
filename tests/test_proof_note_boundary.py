"""Proof-only citation boundary guidance, exercised through the offline CLI."""
from __future__ import annotations

import contextlib
from html import escape
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from booktranslate.__main__ import main
from booktranslate.pipeline import assess, load_project
from booktranslate.storage import encode


class ProofNoteBoundary(unittest.TestCase):
    def cli(self, *args, code=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = main(list(map(str, args)))
        self.assertEqual(rc, code, stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def project(self, directory, cases):
        project = directory / "project.json"
        project.write_bytes(encode({
            "schema": 1, "book": "proof-test", "title": "Test <angle>",
            "source": "source.json", "rules": "rules.json", "translations": "translations.json",
        }))
        records, values = [], {}
        for name, en, vi, fields in cases:
            records.append(dict(id=name, page=1, kind="paragraph", text=en) | fields)
            values[name] = vi
        (directory / "source.json").write_bytes(encode({
            "schema": 1, "chapters": [{"id": "first", "title": "Synthetic", "segments": records}],
        }))
        (directory / "rules.json").write_bytes(encode({
            "traps": [{"hard_forbidden": ["sai"], "context_warn": ["xem"]}],
        }))
        (directory / "translations.json").write_bytes(encode(load_project(project).packet(values)))
        return project

    def test_two_edges_keep_existing_errors_actions_and_anchors(self):
        cases = [
            ("middle", "Note.<sup>42</sup> A separate study.",
             "Ghi chú.<sup>42</sup> Một nghiên cứu khác.", {}),
            ("end", "Text.<sup>17</sup>", "Bài. <sup>17</sup>", {}),
            ("escaped", "<angle> Sample.", "<angle> Ví dụ.", {}),
        ]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            project = self.project(directory, cases)
            out = directory / "proof"
            run = assess(project)
            with patch("socket.socket", side_effect=AssertionError("network attempted")):
                status, _ = self.cli("check", project, "--out", out, code=1)
            self.assertEqual(json.loads(status)["status"], "blocked")
            qa = (out / "qa.json").read_bytes()
            self.assertEqual(qa, encode(run.report))
            self.assertEqual((out / "review.json").read_bytes(), encode(run.decision()))
            self.assertEqual(json.loads(status)["errors"], run.report["errors"])
            errors = [f for f in json.loads(qa)["findings"] if f["severity"] == "error"]
            self.assertEqual([(f["id"], f["code"]) for f in errors],
                             [("middle", "numeric_mismatch"), ("end", "numeric_mismatch")])
            doc = (out / "proof.html").read_text(encoding="utf-8")
            self.assertEqual(doc.count('class="note-boundary-hint"'), 2)
            self.assertIn("kiểm tra dấu câu, vị trí số mũ và ranh giới câu.", doc)
            self.assertIn("lỗi vẫn chặn xuất.", doc)
            self.assertIn(escape(cases[0][1]), doc)
            self.assertIn("&lt;angle&gt;", doc)
            self.assertNotIn("<angle>", doc)
            self.assertIn("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                          "base-uri 'none'; form-action 'none'", doc)
            for f in errors:
                anchor = "finding-" + f["finding_id"]
                section = doc.split(f'<div class="issue" id="{anchor}"', 1)[1].split("</div>", 1)[0]
                self.assertIn('class="note-boundary-hint"', section)
                self.assertIn(f'href="#idx-{anchor}"', section)
                self.assertIn(f'id="idx-{anchor}" href="#{anchor}"', doc)
            decision = directory / "approved.json"
            decision.write_bytes(encode(dict(run.decision(), approve_book=True,
                                             reviewer="TEST_ONLY", acknowledge=run.report["warnings"])))
            released = directory / "release"
            _, err = self.cli("release", project, "--review", decision, "--out", released, code=2)
            self.assertIn("QA failed; release blocked", err)
            self.assertFalse(released.exists())

    def test_other_errors_never_get_the_hint(self):
        cases = [
            ("ampere", "Current.<sup>42</sup> A", "Dòng điện.<sup>42</sup>", {}),
            ("minus", "Reading −3 V. Note.<sup>4</sup>", "Số đo 3 V. Ghi chú. <sup>4</sup>", {}),
            ("limit", "At least 5 V. Note.<sup>4</sup>", "Dưới 5 V. Ghi chú. <sup>4</sup>", {}),
            ("changed", "Text.<sup>17</sup>", "Bài. <sup>18</sup>", {}),
            ("nested", "Text.<sup><em>17</em></sup>", "Bài. <sup><em>17</em></sup>", {}),
            ("split", "Text.<sup>17</sup>", "Bài. ||SPLIT||<sup>17</sup>", {"split_count": 1}),
            ("missing", "Text.<sup>17</sup>", "Bài. <sup>17", {}),
            ("heading", "Text.<sup>17</sup>", "Bài. <sup>17</sup>", {"kind": "heading"}),
            ("caption", "Text.<sup>17</sup>", "Bài. <sup>17</sup>", {"kind": "caption"}),
            ("glossary", "Text.<sup>17</sup>", "Câu sai. <sup>17</sup>", {}),
            ("ambiguous", "Note.<sup>42</sup> A separate current.",
             "Ghi chú.<sup>42</sup> Một nghiên cứu khác.", {}),
        ]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp).resolve()
            project = self.project(directory, cases)
            out = directory / "proof"
            self.cli("check", project, "--out", out, code=1)
            findings = json.loads((out / "qa.json").read_bytes())["findings"]
            error_ids = {f["id"] for f in findings if f["severity"] == "error"}
            self.assertEqual(error_ids, {name for name, *_ in cases})
            self.assertNotIn('class="note-boundary-hint"', (out / "proof.html").read_text("utf-8"))
