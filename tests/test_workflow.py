"""Regression tests through the same CLI boundary documented in the README."""
from __future__ import annotations

import contextlib
from copy import deepcopy
from importlib.util import find_spec
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unicodedata import normalize
from unittest.mock import patch

from booktranslate.__main__ import main
from booktranslate.export import release_files
from booktranslate.guardrails import parse_rules
from booktranslate.pipeline import _qa, assess, load_project
from booktranslate.storage import digest, encode, publish
from booktranslate.study import _whole_quote
from tests.test_intake import tiny_png

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo"


def obj(path):
    return json.loads(path.read_bytes())


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.directory = self.temp / "project"
        shutil.copytree(DEMO, self.directory)
        self.path = self.directory / "project.json"
        self.approval = self.directory / "review.json"
        self.drafts = self.directory / "drafts.json"
        self.translations = self.directory / "translations.json"
        self.out = self.temp / "out"

    def cli(self, *args, code=0):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = main(list(map(str, args)))
        self.assertEqual(rc, code, f"{args}: {stderr.getvalue()}")
        if code == 2:
            self.assertIn("booktranslate:", stderr.getvalue())
            return stderr.getvalue()
        return json.loads(stdout.getvalue())

    def decide(self):
        run = assess(self.path)
        result = run.decision()
        result.update(approve_book=True, approve_study=bool(run.items),
                      reviewer="TEST_ONLY", acknowledge=run.report["warnings"])
        return result

    def test_enter_through_module_then_verify_pinned_release(self):
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "booktranslate", "release", str(self.path),
             "--review", str(self.approval), "--out", str(self.out)],
            capture_output=True, check=True, cwd=ROOT, timeout=30)
        info = json.loads(result.stdout)
        self.assertEqual((info["chapters"], info["pages"], info["segments"], info["study_items"]),
                         (2, 4, 11, 3))
        sha = info["receipt_sha256"]
        self.cli("verify", self.out, "--expected", sha)
        self.cli("verify", self.out, "--expected", "0" * 64, code=2)
        self.assertNotIn("rules.json", obj(self.out / "receipt.json")["files"])
        for kind in ("mcq", "flashcard", "cloze"):
            card = obj(self.out / f"study/{kind}.json")["items"][0]
            self.assertEqual(card["source"]["chapter"], "first")
            self.assertEqual(card["source"]["page"], 1)
            self.assertEqual(card["source"]["id"], "a2")
            self.assertEqual(len(card["source"]["source_sha256"]), 64)
            if kind == "cloze":
                self.assertIn("{{c1::bên trái}}", card["text"])
            if kind == "flashcard":
                self.assertEqual(card["back"], card["evidence"])
        book = obj(self.out / "book.json")
        self.assertIn("||SPLIT||", book["segments"][3]["vi"])
        self.assertNotIn("||SPLIT||", book["segments"][3]["translation"])
        self.assertEqual(book["segments"][7]["col"], 2)
        self.assertEqual(book["segments"][7]["row"], 2)

    def test_deterministic_no_network_no_silent_approval(self):
        with patch("socket.socket", side_effect=AssertionError("network attempted")):
            other = self.temp / "other"
            self.cli("release", self.path, "--review", self.approval, "--out", self.out)
            self.cli("release", self.path, "--review", self.approval, "--out", other)
            self.assertEqual(obj(self.out / "receipt.json"), obj(other / "receipt.json"))
            self.cli("check", self.path, "--out", self.temp / "proof")
        self.assertFalse(obj(self.temp / "proof/review.json")["approve_book"])

    def test_prepare_without_rules_returns_blank_targets_except_references(self):
        for file in (self.translations, self.directory / "rules.json", self.drafts):
            file.unlink()
        self.cli("prepare", self.path, "--out", self.out)
        units = obj(self.out / "translations.json")["units"]
        self.assertEqual([u["vi"] for u in units[:-1]], [""] * 10)
        self.assertEqual(units[-1]["vi"], units[-1]["en"])
        self.assertEqual(sorted(p.name for p in self.out.iterdir()),
                         ["segments.json", "translations.json"])
        self.cli("check", self.path, "--out", self.temp / "proof", code=2)

    def test_check_pending_and_warning_gate(self):
        meta = self.cli("check", self.path, "--out", self.out)
        self.assertEqual(meta["status"], "needs_review")
        self.assertTrue(meta["warnings"])
        self.assertIn("F00001", (self.out / "proof.html").read_text(encoding="utf8"))
        run = assess(self.path)
        good = obj(self.approval)
        for key, bad in [
            ("reviewer", ""), ("reviewer", "  "), ("reviewer", "\u200b"),
            ("reviewer", "."), ("fingerprint", "fake"),
            ("approve_study", False), ("approve_book", 1), ("approve_book", False),
            ("acknowledge", []), ("acknowledge", ["F00001", "F00001"]),
            ("acknowledge", ["wrong"]), ("schema", True), ("unrecognized", True),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                run.require_approval({**good, key: bad})
        for key in good:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                run.require_approval({k: v for k, v in good.items() if k != key})

    def test_stale_decision_after_rules_or_drafts_or_translation_edit(self):
        for path in [self.drafts, self.translations, self.directory / "rules.json"]:
            raw = path.read_bytes()
            path.write_bytes(raw + b"\n")
            self.cli("release", self.path, "--review", self.approval, "--out", self.out, code=2)
            self.assertFalse(self.out.exists())
            path.write_bytes(raw)
        cfg = obj(self.path)
        cfg.update(expected_rule_groups=99)
        self.path.write_bytes(encode(cfg))
        self.cli("check", self.path, "--out", self.out, code=2)

    def test_hard_findings_cannot_be_waived(self):
        original = obj(self.translations)
        for index, replacement, code in [
            (2, "<em>Mỗi dải</em> dài 12,5 kg.", "numeric_mismatch"),
            (2, "Mỗi dải dài 12,5 cm.", "inline_tags"),
            (2, "<em>Mỗi dải</sub> dài 12,5 cm.", "inline_tags"),
            (2, "<em>Mỗi dải dài 12,5 cm.", "inline_tags"),
            (3, "Đã xóa ngắt cột.", "split"),
            (3, "Đã ngắt.||SPLIT||", "split"),
            (4, "Thuật ngữ cấm thử nghiệm", "hard_forbidden"),
            (4, "Ký hiệu cũ thử nghiệm", "hard_forbidden"),
            (7, "120,5 cm", "numeric_mismatch"),
            (10, "Changed citation", "changed_reference"),
        ]:
            mutated = deepcopy(original)
            mutated["units"][index]["vi"] = replacement
            self.translations.write_bytes(encode(mutated))
            run = assess(self.path)
            with self.subTest(code=code):
                self.assertTrue(run.blocked)
                self.assertIn(code, [f["code"] for f in run.report["findings"]])
                with self.assertRaisesRegex(ValueError, "QA failed"):
                    release_files(run, self.decide())
        meta = self.cli("check", self.path, "--out", self.out, code=1)
        self.assertEqual(meta["status"], "blocked")
        self.assertFalse((self.out / "book.json").exists())

    def test_script_numbers_preserve_order_role_and_sign(self):
        for original, changed in [
            ("10<sup>3</sup> cm", "10<sup></sup>3 cm"),
            ("10<sup>3</sup> cm", "1<sup>03</sup> cm"),
            ("10<sup>3</sup> cm", "10<sup>−3</sup> cm"),
            ("X<sup>2+</sup>", "X<sup>2</sup>+"),
            ("X<sup>2+</sup>", "X+<sup>2</sup>"),
            ("X<sup>2</sup>+", "X<sup>2+</sup>"),
            ("X<sub>2+</sub>", "X<sub>2</sub>"),
            ("X<sup>2−</sup>", "X<sup>2+</sup>"),
            ("X<sup>2±</sup>", "X<sup>±2</sup>"),
            ("X<sub>2<em>+</em></sub>", "X<sub>2<em></em></sub>+"),
            ("X<sup>2<sub>3</sub>+</sup>", "X<sup>2<sub>3</sub></sup>+"),
            ("2<sup>+</sup>", "2<sup></sup>+"),
            ("10<sup>−3</sup> cm", "10−<sup>3</sup> cm"),
            ("X<sub>2</sub>", "X<sub></sub>2"),
            ("X<sub>0</sub>0", "X<sub>00</sub>"),
            ("X<sub>2</sub> Y<sub>3</sub>", "X<sub>3</sub> Y<sub>2</sub>"),
            ("X<sub>2</sub> Y<sup>3</sup>", "X<sub>3</sub> Y<sup>2</sup>"),
            ("10<sup><em>3</em></sup> cm", "10<sup><em></em></sup>3 cm"),
            ("10<sup>2<sub>3</sub></sup>", "10<sup>23<sub></sub></sup>"),
        ]:
            with self.subTest(original=original, changed=changed):
                self.assertIn("numeric_script", self.script_errors(original, changed))

    def script_errors(self, original, target, **options):
        unit = dict(kind="paragraph", text=f"Paper: {original}.", **options)
        rules = parse_rules((self.directory / "rules.json").read_bytes())
        return [p["code"] for p in _qa(unit, f"Giấy: {target}.", rules)
                if p["severity"] == "error"]

    def test_script_numbers_keep_other_checks_and_allow_translation(self):
        for original, target in [
            ("10<sup>3</sup> cm", "10 <sup> 3 </sup> cm"),
            ("1.5<sup>−3</sup> cm", "1,5<sup>- 3</sup> cm"),
            ("A<sub>+1.5</sub>", "A<sub> +1,5 </sub>"),
            ("X<sup>2−</sup>", "X<sup> 2 - </sup>"),
            ("X<sub>2<em>+</em></sub>", "X<sub> 2 +<em></em></sub>"),
            ("2<sup>+</sup>", "2<sup> + </sup>"),
            ("X<sup>See end-note</sup>", "X<sup>Xem ghi chú</sup>"),
            ("10<sup><b>−3</b></sup> cm", "10<sup><b>-3</b></sup> cm"),
            ("2.5 cm<sup>2</sup>", "2,5 cm<sup>2</sup>"),
            ("X<sup>See note</sup> 1 cm", "1 cm X<sup>Xem ghi chú</sup>"),
            ("<em>12</em> cm", "1<em>2</em> cm"),
        ]:
            with self.subTest(original=original, target=target):
                self.assertEqual(self.script_errors(original, target), [])
        self.assertIn("numeric_mismatch",
                      self.script_errors("10<sup>3</sup> cm", "10<sup>3</sup> mm"))
        self.assertIn("numeric_mismatch", self.script_errors(
            "3 cm<sup>2</sup>/s", "3 cm<sup>2</sup>/min"))
        self.assertIn("numeric_mismatch", self.script_errors(
            "3cm<sup>2</sup>/s", "3cm<sup>2</sup>/min"))
        self.assertIn("hard_forbidden", self.script_errors(
            "Paper <sup>2</sup>", "Thuật ngữ cấm thử nghiệm <sup>2</sup>"))
        self.assertIn("inline_tags", self.script_errors("10<sup>3</sup>", "10<sub>3</sub>"))
        self.assertIn("numeric_script", self.script_errors(
            "10<sup>3</sup> cm", "10<sup>3||SPLIT||</sup> cm", split_count=1))
        self.assertIn("numeric_script", self.script_errors(
            "10<sup>3</sup> cm", "10||SPLIT||<sup>3</sup> cm", split_count=1))
        self.assertEqual(self.script_errors(
            "Read 10<sup>3</sup> cm", "Đọc||SPLIT||10<sup>3</sup> cm", split_count=1), [])

    def test_script_numbers_only_pin_the_attached_base_within_a_region(self):
        rules = parse_rules((self.directory / "rules.json").read_bytes())
        for en, vi in [
            ("Use 5 cm and 10 cm. Tile X<sup>2</sup>.", "Dùng 10 cm và 5 cm. Ô X<sup>2</sup>."),
            ("A<sup>1</sup> then 2 cm and 3 cm.", "A<sup>1</sup> rồi 3 cm và 2 cm."),
        ]:
            with self.subTest(en=en):
                issues = _qa(dict(kind="paragraph", text=en), vi, rules)
                self.assertFalse(any(p["severity"] == "error" for p in issues))
                self.assertIn("number_order", [p["code"] for p in issues])
        self.assertIn("numeric_scope", self.script_errors("2<sup>3</sup> 3", "2 3<sup>3</sup>"))
        self.assertIn("numeric_scope", self.script_errors("X<sub>0</sub>0", "X0<sub>0</sub>"))
        self.assertIn("numeric_mismatch", self.script_errors(
            "2 cm and 3 cm<sup>2</sup>", "3 cm và 2 cm<sup>2</sup>"))

    def test_cli_refuses_changed_grouped_amount_even_after_acknowledging_note(self):
        path = self.directory / "source.json"
        source = obj(path)
        source["chapters"][0]["segments"][2]["text"] = "At least 1,000 mg paper.<sup>7</sup>"
        path.write_bytes(encode(source))
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values["a3"] = "Ít nhất 1 mg bài báo<sup>7</sup>"
        self.translations.write_bytes(encode(load_project(self.path).packet(values)))
        proof = self.temp / "proof"
        meta = self.cli("check", self.path, "--out", proof, code=1)
        self.assertEqual(meta["status"], "blocked")
        findings = obj(proof / "qa.json")["findings"]
        codes = [p["code"] for p in findings if p["id"] == "a3"]
        self.assertIn("numeric_mismatch", codes)
        self.assertNotIn("numeric_script", codes)
        self.approval.write_bytes(encode(self.decide()))
        self.assertIn("QA failed", self.cli("release", self.path, "--review", self.approval,
                                            "--out", self.out, code=2))
        self.assertFalse(self.out.exists())

    def test_cli_requires_review_of_identical_note_after_sentence_stop(self):
        path = self.directory / "source.json"
        source = obj(path)
        source["chapters"][0]["segments"][2]["text"] = "Paper.<sup>7</sup>"
        path.write_bytes(encode(source))
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values["a3"] = "Bài báo<sup>7</sup>"
        self.translations.write_bytes(encode(load_project(self.path).packet(values)))
        proof = self.temp / "proof"
        meta = self.cli("check", self.path, "--out", proof)
        self.assertEqual(meta["status"], "needs_review")
        notes = [p for p in obj(proof / "qa.json")["findings"] if p["id"] == "a3"]
        self.assertEqual([p["code"] for p in notes], ["citation_boundary"])
        decision = self.decide()
        decision["acknowledge"].remove(notes[0]["finding_id"])
        self.approval.write_bytes(encode(decision))
        self.assertIn("acknowledge", self.cli("release", self.path, "--review", self.approval,
                                              "--out", self.out, code=2))
        self.assertFalse(self.out.exists())
        self.approval.write_bytes(encode(self.decide()))
        info = self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        self.cli("verify", self.out, "--expected", info["receipt_sha256"])
        segment = obj(self.out / "book.json")["segments"][2]
        self.assertEqual((segment["text"], segment["vi"]), ("Paper.<sup>7</sup>", values["a3"]))

    def test_cli_prose_year_and_terminal_note_retains_manual_review(self):
        original = "A paper was published in 1842.<sup>7</sup>"
        translated = "Vào năm 1842, bài này được in.<sup>7</sup>"
        source = self.directory / "source.json"
        data = obj(source)
        data["chapters"][0]["segments"][2]["text"] = original
        source.write_bytes(encode(data))
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values["a3"] = translated
        self.translations.write_bytes(encode(load_project(self.path).packet(values)))
        prior = source.read_bytes(), self.translations.read_bytes()
        proof = self.temp / "proof"
        self.assertEqual(self.cli("check", self.path, "--out", proof)["status"], "needs_review")
        issues = [p for p in obj(proof / "qa.json")["findings"] if p["id"] == "a3"]
        self.assertFalse(any(p["severity"] == "error" for p in issues))
        self.assertIn("citation_boundary", [p["code"] for p in issues])
        self.assertEqual((source.read_bytes(), self.translations.read_bytes()), prior)

    def test_terminal_year_note_does_not_relax_unmatched_numbers_or_scripts(self):
        rules = parse_rules((self.directory / "rules.json").read_bytes())
        for en, vi in [
            ("Printed in 1842.<sup>7</sup>", "Năm 1843, tập này được in.<sup>7</sup>"),
            ("Printed in 1842.<sup>7</sup>", "Năm 1842, tập này được in.<sup>8</sup>"),
            ("Printed in 1842.<sup>7</sup>", "Năm 1842, tập này được in.<sub>7</sub>"),
            ("Printed in 1842.<sup>7</sup>", "Năm 1842, tập này được in.<sup>7</sup> Bản sao."),
            ("Printed in 1842.<sup>7</sup>", "Năm 1842 có một bản. Tập này được in.<sup>7</sup>"),
            ("Printed in 1842.<sup>7</sup>", "Tập này được in 1842.<sup>−7</sup>"),
            ("Size 1.<sup>25</sup>", "Cỡ 1,<sup>26</sup>"),
            ("Code A1842.<sup>7</sup>", "Mã A1842 được in.<sup>7</sup>"),
        ]:
            with self.subTest(en=en, vi=vi):
                issues = _qa(dict(kind="paragraph", text=en), vi, rules)
                self.assertTrue(any(x["severity"] == "error" for x in issues))
                self.assertNotIn("citation_boundary", [x["code"] for x in issues])
        for en, vi in [
            ("Size 1.<sup>25</sup>", "Cỡ 1,<sup>25</sup>"),
            ("In 1842.<sup>7</sup> cm", "Năm 1842,<sup>7</sup> cm"),
        ]:
            issues = _qa(dict(kind="paragraph", text=en), vi, rules)
            self.assertFalse(any(x["severity"] == "error" for x in issues))
            self.assertNotIn("citation_boundary", [x["code"] for x in issues])

    def test_cli_blocks_moved_exponent_even_after_manual_decision(self):
        self.check_script_gate("Length: 10<sup>3</sup> cm.", "Chiều dài: 10<sup></sup>3 cm.",
                               "Chiều dài: 10<sup>3</sup> cm.")

    def test_cli_blocks_moved_suffix_even_after_manual_decision(self):
        self.check_script_gate("Paper: Label <sup>2+</sup>.", "Giấy: Nhãn <sup>2</sup>+.",
                               "Giấy: Nhãn <sup>2+</sup>.")

    def test_cli_blocks_unchanged_total_moved_across_note_region(self):
        self.check_script_gate(
            "Length 8 mm. Tile.<sup>12</sup> Width 9 mm.",
            "Chiều dài 9 mm. Ô gạch.<sup>12</sup> Chiều rộng 8 mm.",
            "Chiều dài 8 mm. Ô gạch.<sup>12</sup> Chiều rộng 9 mm.",
            expected_code="numeric_scope")

    def check_script_gate(self, original, misplaced, corrected, expected_code="numeric_script"):
        path = self.directory / "source.json"
        source = obj(path)
        source["chapters"][0]["segments"][2]["text"] = original
        path.write_bytes(encode(source))
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values["a3"] = misplaced
        packet = load_project(self.path)
        self.translations.write_bytes(encode(packet.packet(values)))
        proof = self.temp / "proof"
        self.cli("check", self.path, "--out", proof, code=1)
        self.assertIn(expected_code, [p["code"] for p in obj(proof / "qa.json")["findings"]])
        self.approval.write_bytes(encode(self.decide()))
        self.assertIn("QA failed", self.cli("release", self.path, "--review", self.approval,
                                            "--out", self.out, code=2))
        self.assertFalse(self.out.exists())

        values["a3"] = corrected
        self.translations.write_bytes(encode(packet.packet(values)))
        self.cli("check", self.path, "--out", self.temp / "corrected")
        self.cli("release", self.path, "--review", self.approval, "--out", self.out, code=2)
        self.approval.write_bytes(encode(self.decide()))
        info = self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        self.cli("verify", self.out, "--expected", info["receipt_sha256"])
        self.assertEqual(obj(self.out / "book.json")["segments"][2]["vi"], values["a3"])

    def test_missing_extra_duplicate_reordered_stale_units_fail(self):
        raw = obj(self.translations)
        units = raw["units"]
        for replacement in [units[1:], [*units, units[-1]], list(reversed(units)),
                            [units[0], *units[:-1]],
                            *[[{**units[0], k: v}, *units[1:]] for k, v in
                              [("source_sha256", ""), ("en", "stale"), ("vi", " "),
                               ("uid", "x"), ("vi", None), ("vi", True)]]]:
            self.translations.write_bytes(encode({**raw, "units": replacement}))
            with self.assertRaises(ValueError):
                assess(self.path)
        self.translations.write_bytes(encode(raw))
        path = self.directory / "source.json"
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "regenerate"):
            assess(self.path)

    def test_refuse_malformed_or_ungrounded_study_data(self):
        data = obj(self.drafts)
        question, flash, cloze = data["items"]
        for items in [
            [], [question, question], [flash, {**flash, "id": "F2"}],
            [{**flash, "evidence": "Not in source"}],
            [{**question, "answer": True}], [{**question, "answer": 1}],
            [{**question, "options": question["options"][:-1]}],
            [{**question, "options": question["options"][:2] * 2}],
            [{**cloze, "hide": "unknown"}], [{**cloze, "hide": cloze["evidence"]}],
            [{**cloze, "type": "ai"}], [{**flash, "segment_id": "missing"}],
            [{**flash, "back": "unverified"}],
            [{**flash, "segment_id": "b3", "evidence": "Synthetic"}],
        ]:
            self.drafts.write_bytes(encode({**data, "items": items}))
            with self.subTest(items=items), self.assertRaises(ValueError):
                assess(self.path)
        question["options"][0]["rationale"] = "Thuật ngữ cấm thử nghiệm"
        self.drafts.write_bytes(encode(data))
        self.assertTrue(assess(self.path).blocked)

    def test_duplicate_choices_and_same_kind_prompts_block_cli(self):
        question, flash, cloze = obj(self.drafts)["items"]
        # Both cloze citations are exact; their *display keys* must still collide.
        hidden = "BÊN\u00a0" + normalize("NFD", "trái")
        other = f"DẤU  xanh chỉ về {hidden}."
        packet = obj(self.translations)
        next(u for u in packet["units"] if u["uid"] == "a2")["vi"] += " " + other
        self.translations.write_bytes(encode(packet))

        cases = [
            ([question, dict(question, id="Q2", stem=normalize("NFD", question["stem"]))],
             "Q2: duplicate prompt"),
            ([flash, dict(flash, id="F2", front="DẤU\t xanh chỉ " + normalize("NFD", "HƯỚNG NÀO?"))],
             "F2: duplicate prompt"),
            ([cloze, dict(cloze, id="C2", evidence=other, hide=hidden)], "C2: duplicate prompt"),
        ]
        for label in [normalize("NFD", "bên trái"), " " + hidden + "\n",
                      "<strong>bên trái</strong>", "b<i>e</i>\u0302n  TRÁI"]:
            changed = deepcopy(question)
            changed["options"][0]["text"] = label
            cases.append(([changed], "Q1: duplicate options"))
        for index, (items, expected) in enumerate(cases):
            self.drafts.write_bytes(encode({"schema": 1, "items": items}))
            for args in (("check", self.path), ("release", self.path, "--review", self.approval)):
                with self.subTest(case=index, action=args[0]):
                    out = self.temp / f"{args[0]}-{index}"
                    self.assertIn(expected, self.cli(*args, "--out", out, code=2))
                    self.assertFalse(out.exists())

    def test_caseless_unicode_and_latin_optional_marks_block_cli(self):
        question = obj(self.drafts)["items"][0]
        for index, (left, right) in enumerate([
            # Greek iota subscript changes into a letter under case folding.
            ("Ký hiệu \u1fb3\u0323", "Ký hiệu \u03b1\u0323\u0345"),
            ("bên trái\u034f", "phía trên"),
            ("bên trái\ufe0f", "phía trên"),
            ("bên tra<i></i>\u034f\u0301i", "phía trên"),
            ("bên trái\U000e0100", "phía trên"),
            ("\u034fbên trái", "phía trên"),
            ("Ký hiệu K\ufe0f", "Ký hiệu K"),
        ]):
            question["options"][0]["text"], question["options"][2]["text"] = left, right
            self.drafts.write_bytes(encode({"schema": 1, "items": [question]}))
            for args in (("check", self.path), ("release", self.path, "--review", self.approval)):
                with self.subTest(index=index, action=args[0]):
                    out = self.temp / f"{args[0]}-{index}"
                    self.assertIn("Q1: duplicate options", self.cli(*args, "--out", out, code=2))
                    self.assertFalse(out.exists())

    def test_empty_study_text_after_projection_is_not_an_option_or_prompt(self):
        question, flash, _ = obj(self.drafts)["items"]
        for index, empty in enumerate(("<i></i>", "\u034f\ufe0f", "<sup>\ufe0f </sup>", "<B>\u034f</b>")):
            with_empty_option = deepcopy(question)
            with_empty_option["options"][0]["text"] = empty
            for item, error in [(with_empty_option, "Q1: empty option after comparison"),
                                (dict(question, stem=empty), "Q1: empty prompt after comparison"),
                                (dict(flash, front=empty), "F1: empty prompt after comparison")]:
                self.drafts.write_bytes(encode({"schema": 1, "items": [item]}))
                with self.subTest(empty=empty, kind=item["type"], error=error):
                    out = self.temp / f"{index}-{item['type']}-{'option' if item is with_empty_option else 'prompt'}"
                    self.assertIn(error, self.cli("check", self.path, "--out", out, code=2))
                    self.assertFalse(out.exists())

    def test_duplicate_keys_do_not_relax_quotes(self):
        question, flash, cloze = obj(self.drafts)["items"]
        question["options"][1]["text"] = normalize("NFD", "bên trái")
        flash["evidence"] = normalize("NFD", flash["evidence"])
        cloze["hide"] = normalize("NFD", cloze["hide"])
        for item, error in [(question, "correct option must quote"),
                            (flash, "evidence must quote"), (cloze, "cloze span")]:
            self.drafts.write_bytes(encode({"schema": 1, "items": [item]}))
            with self.subTest(kind=item["type"]), self.assertRaisesRegex(ValueError, error):
                assess(self.path)

    def test_distinct_study_items_keep_spelling_order_and_source(self):
        data = obj(self.drafts)
        question, flash, cloze = data["items"]
        # Shared wording across kinds is allowed. Different accents and blanks matter.
        flash["front"] = normalize("NFD", question["stem"])
        data["items"].extend([dict(flash, id="F2", front="Dầu xanh chỉ về đâu?"),
                              dict(cloze, id="C2", hide="Dấu xanh")])
        original = assess(self.path).items[0]["source"]
        for index, labels in enumerate([
            [normalize("NFD", "bên trải"), "bên trái", "−5 cm", "+5 cm"],
            ["X2", "bên trái", "X<sup>2</sup>", "X<sub>2</sub>"],
            ["2 cm²", "bên trái", "2 cm2", "2 mm²"],
            ["†", "bên trái", "\u271d\ufe0e", "\u271d\ufe0f"],
            ["✈\ufe0e", "bên trái", "✈\ufe0f", "✈"],
            ["\u4fae\ufe00", "bên trái", "\u4fae\ufe01", "\u4fae"],
        ]):
            with self.subTest(labels=labels):
                for option, label in zip(question["options"], labels, strict=True):
                    option["text"] = label
                self.drafts.write_bytes(encode(data))
                self.approval.write_bytes(encode(self.decide()))
                out = self.temp / f"distinct-{index}"
                result = self.cli("release", self.path, "--review", self.approval, "--out", out)
                self.cli("verify", out, "--expected", result["receipt_sha256"])
                exported = obj(out / "study/mcq.json")["items"][0]
                self.assertEqual(exported, dict(question, source=original))
                self.assertEqual(obj(out / "study/flashcard.json")["items"][0]["front"],
                                 flash["front"])

    def test_book_only_no_study_file_or_claim_of_study_approval(self):
        cfg = obj(self.path)
        del cfg["study"]
        self.path.write_bytes(encode(cfg))
        self.approval.write_bytes(encode(self.decide()))
        self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        self.assertFalse((self.out / "study").exists())
        self.assertFalse(obj(self.approval)["approve_study"])

    def test_output_directory_immutable_and_partial_write_rollback(self):
        self.out.mkdir()
        sentinel = self.out / "do-not-replace"
        sentinel.write_bytes(b"prior")
        self.cli("release", self.path, "--review", self.approval, "--out", self.out, code=2)
        self.assertEqual([sentinel], list(self.out.iterdir()))
        with self.assertRaisesRegex(OSError, "disk"):
            with publish(self.temp / "aborted") as temp:
                (temp / "partial").write_bytes(b"x")
                raise OSError("disk")
        self.assertFalse((self.temp / "aborted").exists())
        self.assertFalse(list(self.temp.glob(".booktranslate-*")))

    def test_receipt_blocks_changed_missing_and_spurious_files(self):
        self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        extra = self.out / "unexpected.txt"
        extra.write_bytes(b"x")
        self.cli("verify", self.out, code=2)
        extra.unlink()
        reader = self.out / "reader.html"
        reader.write_bytes(b"changed")
        self.cli("verify", self.out, code=2)
        reader.unlink()
        self.cli("verify", self.out, code=2)

    def test_unknown_fields_unsafe_paths_duplicate_keys_nonfinite_fail(self):
        valid = obj(self.path)
        for bad in ["../rules.json", "X:/rules.json", r"C:\data\rules.json",
                    "/tmp/rules.json", "COM1.json", "NUL.json", "source.json",
                    "https://host/rules.json", "rules.json:secret", None, []]:
            self.path.write_bytes(encode({**valid, "rules": bad}))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_project(self.path)
        for raw in [b'{"schema":1,"schema":2}', b'{"val":1e1000}', b'{"val":NaN}',
                    b'[]', b'{"book":"\\ud800"}', encode({**valid, "api_url": "example"}),
                    encode({**valid, "translations": "segments.json"})]:
            self.path.write_bytes(raw)
            self.cli("check", self.path, "--out", self.out, code=2)
            self.assertFalse(self.out.exists())

    def test_html_inert_and_original_asset_required_for_review(self):
        p = self.directory / "source.json"
        data = obj(p)
        s = data["chapters"][1]["segments"][1]
        s["asset"] = "assets/figure.png"
        p.write_bytes(encode(data))
        assets = self.directory / "assets"
        assets.mkdir()
        png = assets / "figure.png"
        png.write_bytes(tiny_png())
        old = obj(self.translations)["units"]
        vals = {u["uid"]: u["vi"] for u in old}
        vals["b2"] = '<script>alert("test")</script><img src="https://example.invalid/">'
        self.translations.write_bytes(encode(load_project(self.path).packet(vals)))
        self.approval.write_bytes(encode(self.decide()))
        self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        html = (self.out / "reader.html").read_text(encoding="utf8")
        self.assertNotIn("<script>", html)
        self.assertNotIn('<img src="https', html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn('src="assets/figure.png"', html)
        self.assertEqual(digest((self.out / s["asset"]).read_bytes()), digest(png.read_bytes()))
        # Byte change preserving the minimal signature is enough to invalidate the packet.
        png.write_bytes(tiny_png().replace(b"IDAT", b"idat"))
        with self.assertRaisesRegex(ValueError, "regenerate"):
            assess(self.path)

    def test_partial_numeric_quotes_are_not_provenance(self):
        data = obj(self.drafts)
        question, flash, cloze = data["items"]
        question["options"][1]["text"] = "2,5 cm"
        for candidate in [{**question, "evidence": "12,5 cm"},
                          {**flash, "evidence": "2,5 cm"},
                          {**flash, "evidence": "5 cm"},
                          {**flash, "evidence": "12"},
                          {**cloze, "evidence": "12,5 cm", "hide": "2,5 cm"}]:
            candidate["segment_id"] = "a8"
            self.drafts.write_bytes(encode({"schema": 1, "items": [candidate]}))
            with self.subTest(kind=candidate["type"]), self.assertRaises(ValueError):
                assess(self.path)

    def test_numeric_evidence_cannot_truncate_compound_units_or_ranges(self):
        for whole, excerpt in [
            ("10 mg/kg/min", "10 mg/kg"), ("12 cm/kg", "12 cm"),
            ("20–30 mg", "30 mg"), ("12,5 cm", "12,5 cm "), ("20–30 mg", "20"), ("5 mg%", "5 mg"),
            ("1.25 cm", ".25 cm"), ("≤26", "26"), ("5 – 6 cm", "6 cm"),
        ]:
            with self.subTest(whole=whole, excerpt=excerpt):
                self.assertFalse(_whole_quote(whole, excerpt))
                self.assertTrue(_whole_quote(whole, whole))

    def test_qualified_numeric_evidence_is_indivisible(self):
        for whole, excerpt in [
            ("20 đến 30 cm", "30 cm"), ("20 ĐẾN 30 cm", "20"),
            ("20 tới 30 cm", "30 cm"), ("20 tới 30 cm", "20"),
            ("20 cm to 30 cm", "30 cm"), ("20 cm TO 30 cm", "20 cm"),
            ("20–30 cm", "30 cm"), ("20 — 30 cm", "20"),
            ("20 đến −5 cm", "−5 cm"), ("20 đến −5 cm", "20"),
            ("tối đa 30 cm", "30 cm"), ("TỐI\u00a0THIỂU 30 cm", "30 cm"),
            ("không ít hơn 30 cm", "ít hơn 30 cm"), ("không quá 30 cm", "30 cm"),
            ("no less than 30 cm", "less than 30 cm"), ("at most 30 cm", "30 cm"),
            ("NO\u00a0GREATER THAN 30 cm", "GREATER THAN 30 cm"),
            ("not higher than −30 cm", "higher than −30 cm"),
            ("không nhỏ hơn +30 cm", "nhỏ hơn +30 cm"),
            ("KHÔNG  CAO\nHƠN 30 cm", "CAO\nHƠN 30 cm"),
            ("không lớn hơn – 30 cm", "lớn hơn – 30 cm"),
            ("khoảng 30 cm", "30 cm"), ("approximately 30 cm", "30 cm"),
            ("= 30 cm", "30 cm"), ("~30 cm", "30 cm"), ("up to 30 cm", "30 cm"),
            ("≤30 cm", "30 cm"), (">= 30 cm", "30 cm"), ("≈30 cm", "30 cm"),
            ("10 cm trên giờ", "10 cm"), ("10 cm PER hour", "10 cm"),
            ("10 cm/kg trên phút", "10 cm/kg"), ("10 cm trên giờ", "10"),
        ]:
            with self.subTest(whole=whole, excerpt=excerpt):
                sentence = f"Chiều dài: {whole}."
                self.assertFalse(_whole_quote(sentence, excerpt))
                self.assertTrue(_whole_quote(sentence, whole))

        for text, quote in [
            ("10 cm trên mặt giấy.", "10 cm"), ("10 cm trên hình vuông.", "10 cm"),
            ("10 cm trên bàn.", "10 cm"), ("Move 10 cm to the right.", "10 cm"),
            ("Đo 10 cm và 30 cm.", "30 cm"), ("Tối đa 30 cm. Mẫu khác: 30 cm.", "30 cm"),
            ("Hai dải 20 đến 30 cm, một dải 40 cm.", "40 cm"),
            ("Mẫu 4 có chiều dài 20 đến 30 cm.", "Mẫu 4"),
        ]:
            with self.subTest(text=text, quote=quote):
                self.assertTrue(_whole_quote(text, quote))

    def test_exact_quotes_keep_unicode_fractions_and_inline_boundaries(self):
        for whole, cut in [
            ("<em>không</em> lớn hơn 30 cm", "lớn hơn 30 cm"),
            ("kh<b>o</b>\u0302ng lớn hơn 30 cm", "lớn hơn 30 cm"),
            ("t<i>o</i>\u0302\u0301i đa 30 cm", "30 cm"),
            ("không l<i>ơ</i>\u0301n hơn 30 cm", "30 cm"),
            ("không lớn hơn <b>30 cm</b>", "30 cm"),
            ("<b>20</b> đến 30 cm", "30 cm"),
            ("20 đến <i>30</i> cm", "20"),
            ("20 <strong>tới</strong> 30 cm", "30 cm"),
            ("20 <strong>tới</strong> 30 cm", "20"),
            ("3,<b>8</b> cm", "3,"), ("3.<i>8</i> cm", "3."),
            ("3<em>,</em>8 cm", "3<em>,</em>"), ("3,8 cm", "3,"),
            ("−,<i>8</i> cm", ",<i>8</i> cm"), ("-<i>.8</i> cm", "<i>.8</i> cm"),
            ("+ .8 cm", ".8 cm"), ("<em>−</em> ,8e−2 cm", ",8e−2 cm"),
            ("−0,8 cm", "0,8 cm"), ("−,8 cm", "8 cm"),
            ("3.8e+2 cm", "3.8e+"), ("0.25e-4 cm", "0.25e-"),
            ("0.25e−4 cm", "0.25e−"), ("0.25e−4 cm", "−4"),
            ("1/2 cm", "2 cm"), ("1⁄2 cm", "2 cm"), ("1⁄2 cm", "1"),
            ("1 ⁄ 2 cm", "2 cm"), ("1 / 2 cm", "2 cm"), ("1 ∕ 2 cm", "2 cm"),
            ("10<sup>3</sup> cm", "3"), ("10<sup>3</sup> cm", "10"),
            ("10<sup>−3</sup> cm", "−3"), ("10³ cm", "10"),
            ("30 cm<sup>2</sup>/s", "30 cm"),
            ("10 cm <i>trên</i> giờ", "10 cm"),
            ("X<sub>0</sub>", "0"), ("X<sup>2</sup>", "2"), ("X²", "²"),
            ("<sup>2+</sup>", "2"), ("<sup>2+</sup>", "2+"),
            ("<sub>2−</sub>", "2"), ("2<sub>+</sub>", "2"),
            ("X<sup><sub>2</sub></sup>", "2"),
            ("10<sup>3</sup>", "10<sup>3"), ("<b>20</b> đến 30 cm", "20</b> đến 30 cm"),
            ("1.2 × 10⁵ cm", "10⁵ cm"), ("1.2 × 10⁵ cm", "1.2"),
            ("1 1⁄2 cm", "1⁄2 cm"),
        ]:
            text = f"Dải giấy: {whole}."
            with self.subTest(whole=whole, cut=cut):
                self.assertFalse(_whole_quote(text, cut))
                self.assertTrue(_whole_quote(text, whole))

        for text, valid in [
            ("Dải <em>giấy</em> màu: 30 cm", "30 cm"),
            ("Dải <b>20</b> đến 30 cm; bìa 30 cm.", "30 cm"),
            ("Dải 1⁄2 cm; thẻ 2 cm.", "2 cm"),
            ("<b>30 cm</b> trên mặt giấy.", "30 cm"),
            ("Vị trí 1 và 2.", "1"),
            ("Dải 3,<b>8</b> cm.", "3,<b>8</b>"),
            ("Dải 3<em>,</em>8 cm.", "3<em>,</em>8"),
            ("Dải 3,8 cm.", "3,8"), ("Mục 3. Mục 4.", "3."),
            ("Dịch −,<i>8</i> cm.", "−,<i>8</i>"),
            ("Mép trái −,8 cm; mép phải ,8 cm.", ",8 cm"),
            ("Mép trái +.8 cm; mép phải .8 cm.", ".8 cm"),
            ("Dải 3,8 cm; mục 3, mục 4.", "3,"),
            ("Dải 0.25e−4 cm.", "0.25e−4"), ("Nhãn 3, 4, 5.", "3, 4, 5."),
        ]:
            with self.subTest(text=text, valid=valid):
                self.assertTrue(_whole_quote(text, valid))

        repeated = "330 cm. " * 1000
        self.assertFalse(_whole_quote(repeated, "30 cm"))
        self.assertTrue(_whole_quote(repeated + "30 cm.", "30 cm"))

        # Canonical equivalence helps detect a bound but cannot invent a citation.
        nfd = normalize("NFD", "không lớn hơn 30 cm")
        self.assertTrue(_whole_quote(f"Dải: {nfd}.", nfd))
        self.assertFalse(_whole_quote(f"Dải: {nfd}.", "không lớn hơn 30 cm"))
        self.assertFalse(_whole_quote("<b>20</b> đến 30 cm", "20 đến 30 cm"))

    def test_numeric_boundaries_apply_to_all_three_study_formats(self):
        source_path = self.directory / "source.json"
        source = obj(source_path)
        row = next(s for c in source["chapters"] for s in c["segments"] if s["id"] == "a2")
        originals = obj(self.translations)
        question, flash, cloze = obj(self.drafts)["items"]
        for en, vi, cut in [
            ("20 to 30 cm", "20 đến 30 cm", "30 cm"),
            ("at most 30 cm", "tối đa 30 cm", "30 cm"),
            ("not greater than 30 cm", "không lớn hơn 30 cm", "lớn hơn 30 cm"),
            ("no lower than 30 cm", "không thấp hơn 30 cm", "thấp hơn 30 cm"),
            ("no greater than 30 cm", normalize("NFD", "không lớn hơn 30 cm"),
             normalize("NFD", "lớn hơn 30 cm")),
            ("<b>20</b> to 30 cm", "<b>20</b> đến 30 cm", "30 cm"),
            ("n<b>o</b> greater than 30 cm", "kh<b>o</b>\u0302ng lớn hơn 30 cm", "lớn hơn 30 cm"),
            ("3.<b>8</b> cm", "3,<b>8</b> cm", "3,"),
            ("-.<i>8</i> cm", "−,<i>8</i> cm", ",<i>8</i> cm"),
            ("-<i>.8</i> cm", "-<i>.8</i> cm", "<i>.8</i> cm"),
            ("1⁄2 cm", "1⁄2 cm", "2 cm"),
            ("10<sup>3</sup> cm", "10<sup>3</sup> cm", "10"),
            ("<sup>2+</sup>", "<sup>2+</sup>", "2"),
            ("10 cm per hour", "10 cm trên giờ", "10 cm"),
        ]:
            row["text"] = f"Length: {en}."
            source_path.write_bytes(encode(source))
            values = {r["uid"]: r["vi"] for r in originals["units"]}
            sentence = values["a2"] = f"Chiều dài: {vi}."
            self.translations.write_bytes(encode(load_project(self.path).packet(values)))
            for excerpt in (cut, vi):
                question["options"][question["answer"] - 1]["text"] = excerpt
                for candidate in [{**question, "evidence": sentence},
                                  {**flash, "evidence": excerpt},
                                  {**cloze, "evidence": sentence, "hide": excerpt}]:
                    self.drafts.write_bytes(encode({"schema": 1, "items": [candidate]}))
                    with self.subTest(vi=vi, kind=candidate["type"], excerpt=excerpt):
                        if excerpt == cut:
                            out = self.temp / (candidate["type"] + digest(vi.encode())[:12])
                            for args in (("check", self.path),
                                         ("release", self.path, "--review", self.approval)):
                                error = self.cli(*args, "--out", out, code=2)
                                self.assertRegex(error, "quote|cloze span")
                                self.assertFalse(out.exists())
                        else:
                            self.assertFalse(assess(self.path).blocked)

    def test_unicode_rate_boundaries_keep_exact_raw_occurrences(self):
        for slash in ("/", "⁄", "∕"):
            for whole, cut in [
                (f"6 cm{slash}s", "6 cm"),
                (f"6 cm {slash} s", f"6 cm {slash}"),
                (f"6 <i>cm</i>{slash}s", "6 <i>cm</i>"),
                (f"6 cm{slash}s{slash}h", f"6 cm{slash}s"),
                (f"6 cm{slash}year", "6 cm"),
                (f"6 cm{slash}s{slash}year", f"6 cm{slash}s"),
                (f"6 cm{slash}{normalize('NFD', 'giây')}", "6 cm"),
            ]:
                with self.subTest(whole=whole, cut=cut):
                    text = f"Vận tốc: {whole}."
                    self.assertFalse(_whole_quote(text, cut))
                    self.assertTrue(_whole_quote(text, whole))
            whole = f"6 cm{slash}s"
            self.assertTrue(_whole_quote(f"Tốc độ: {whole}; độ dài: 6 cm.", "6 cm"))
            if slash != "/":
                self.assertFalse(_whole_quote(f"Vận tốc: {whole}.", "6 cm/s"))

    def test_unicode_rates_are_indivisible_in_study_cli(self):
        source_path = self.directory / "source.json"
        source = obj(source_path)
        row = next(s for c in source["chapters"] for s in c["segments"] if s["id"] == "a2")
        values = {r["uid"]: r["vi"] for r in obj(self.translations)["units"]}
        question, flash, cloze = obj(self.drafts)["items"]
        variants = (
            ("6 cm⁄s", "6 cm", "6 cm/s"),
            ("6 cm∕s", "6 cm", "6 cm/s"),
            ("6 <em>cm</em> ⁄ s", "6 <em>cm</em>", "6 <em>cm</em>/s"),
            (f"6 cm∕{normalize('NFD', 'giây')}∕h",
             f"6 cm∕{normalize('NFD', 'giây')}", "6 cm/s/h"),
            ("6 cm/s/year", "6 cm/s", "6 cm/s/year"),
            ("6 cm⁄s⁄year", "6 cm⁄s", "6 cm/s/year"),
            ("6 cm∕s∕year", "6 cm∕s", "6 cm/s/year"),
        )
        for i, (whole, cut, equivalent_en) in enumerate(variants):
            row["text"] = f"Speed: {equivalent_en}."
            sentence = values["a2"] = f"Vận tốc: {whole}."
            source_path.write_bytes(encode(source))
            self.translations.write_bytes(encode(load_project(self.path).packet(values)))
            expected_text = obj(self.translations)["units"]
            expected_source = next(u["source_sha256"] for u in expected_text if u["uid"] == "a2")
            original_bytes = [p.read_bytes() for p in (source_path, self.translations)]
            for part in (cut, whole):
                question["options"][question["answer"] - 1]["text"] = part
                for item in [{**question, "evidence": sentence},
                             {**flash, "evidence": part},
                             {**cloze, "evidence": sentence, "hide": part}]:
                    kind = item["type"]
                    with self.subTest(whole=whole, part=part, kind=kind):
                        self.drafts.write_bytes(encode({"schema": 1, "items": [item]}))
                        result_label = "partial" if part == cut else "complete"
                        out = self.temp / f"release-{i}-{kind}-{result_label}"
                        if part == cut:
                            self.assertRegex(self.cli("check", self.path, "--out", out, code=2),
                                             "quote|cloze span")
                            self.assertRegex(
                                self.cli("release", self.path, "--review", self.approval,
                                         "--out", out, code=2), "quote|cloze span")
                            self.assertFalse(out.exists())
                            continue
                        self.cli("check", self.path, "--out", self.temp / f"proof-{i}-{kind}")
                        self.approval.write_bytes(encode(self.decide()))
                        result = self.cli("release", self.path, "--review", self.approval, "--out", out)
                        self.cli("verify", out, "--expected", result["receipt_sha256"])
                        exported = obj(out / "study" / f"{kind}.json")["items"][0]
                        self.assertEqual(exported["evidence"], item["evidence"])
                        self.assertEqual(exported["source"]["source_sha256"], expected_source)
                        self.assertEqual(exported["source"]["translation_sha256"],
                                         digest(sentence.encode()))
                        if kind == "mcq":
                            self.assertEqual(exported["options"][item["answer"] - 1]["text"], whole)
                        elif kind == "cloze":
                            self.assertEqual(exported["hide"], whole)
                            self.assertIn("{{c1::" + whole + "}}", exported["text"])
                        else:
                            self.assertEqual(exported["back"], whole)
            self.assertEqual([p.read_bytes() for p in (source_path, self.translations)],
                             original_bytes)

    def test_cli_blocks_dropped_or_inverted_limit_even_with_a_decision(self):
        path = self.directory / "source.json"
        source = obj(path)
        rows = {s["id"]: s for s in source["chapters"][0]["segments"]}
        rows["a3"]["text"] = "Length not greater than 30 cm."
        rows["a8"]["text"] = "Up to 30 cm"
        path.write_bytes(encode(source))
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values.update(a3="Chiều dài lớn hơn 30 cm.", a8="30 cm")
        self.translations.write_bytes(encode(load_project(self.path).packet(values)))
        proof = self.temp / "proof"
        self.cli("check", self.path, "--out", proof, code=1)
        findings = obj(proof / "qa.json")["findings"]
        self.assertEqual([f["id"] for f in findings if f["code"] == "numeric_mismatch"],
                         ["a3", "a8"])
        self.approval.write_bytes(encode(self.decide()))
        self.assertIn("QA failed", self.cli("release", self.path, "--review", self.approval,
                                            "--out", self.out, code=2))
        self.assertFalse(self.out.exists())

        values.update(a3="Chiều dài không lớn hơn 30 cm.", a8="Tối đa 30 cm")
        self.translations.write_bytes(encode(load_project(self.path).packet(values)))
        self.cli("check", self.path, "--out", self.temp / "corrected")
        self.approval.write_bytes(encode(self.decide()))
        info = self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        self.cli("verify", self.out, "--expected", info["receipt_sha256"])

    def test_cli_requires_complete_rate_and_preserves_original_strings(self):
        path = self.directory / "source.json"
        source = obj(path)
        en, vi = "Paper speed: 6 cm∕s.", "Tốc độ giấy: 6 cm TRÊN s."
        source["chapters"][0]["segments"][2]["text"] = en
        path.write_bytes(encode(source))
        packet = load_project(self.path)
        values = {u["uid"]: u["vi"] for u in obj(self.translations)["units"]}
        values["a3"] = "Tốc độ giấy: 6 cm."
        self.translations.write_bytes(encode(packet.packet(values)))
        proof = self.temp / "proof"
        self.cli("check", self.path, "--out", proof, code=1)
        findings = obj(proof / "qa.json")["findings"]
        self.assertEqual([f["id"] for f in findings if f["code"] == "numeric_mismatch"], ["a3"])
        self.approval.write_bytes(encode(self.decide()))
        self.assertIn("QA failed", self.cli("release", self.path, "--review", self.approval,
                                            "--out", self.out, code=2))
        self.assertFalse(self.out.exists())

        values["a3"] = vi
        self.translations.write_bytes(encode(packet.packet(values)))
        self.cli("check", self.path, "--out", self.temp / "corrected")
        self.approval.write_bytes(encode(self.decide()))
        info = self.cli("release", self.path, "--review", self.approval, "--out", self.out)
        self.cli("verify", self.out, "--expected", info["receipt_sha256"])
        row = obj(self.out / "book.json")["segments"][2]
        self.assertEqual((row["id"], row["text"], row["vi"]), ("a3", en, vi))
        self.assertEqual(row["source_sha256"], digest(en.encode()))
        self.assertEqual(row["translation_sha256"], digest(vi.encode()))

    def test_pdf_marker_gate_rechecks_even_without_local_pdf(self):
        # Simulate the normalized output, not a claim that the PDF was OCR'd.
        src = self.temp / "paper.pdf"
        src.write_bytes(b"synthetic-input")
        text = ["Short title", "Page 2", "3 / 12", "4 cm", "Page 5 notes", "— 6 —"]
        rows = [dict(id=f"s{i}", page=i, kind="paragraph", text=t)
                for i, t in enumerate(text, 1)]
        data = dict(schema=1, chapters=[dict(id="paper", title="Paper", segments=rows)])
        root = self.temp / "paper"
        with patch("booktranslate.adapters.extract_pdf", return_value=data):
            meta = self.cli("init", src, "--format", "pdf", "--first", 1, "--last", 6,
                            "--book", "paper", "--chapter", "paper", "--title", "Paper",
                            "--out", root)
        self.assertEqual(meta["pdf_page_marker_only"], [2, 3, 6])
        self.assertNotIn("Short title", json.dumps(meta))
        src.unlink()  # subsequent checks must not reopen or need the PDF
        (root / "glossary_rules.json").write_bytes(encode({"traps": [{"forbidden": ["test"]}]}))
        translations = root / "translations.json"
        packet = obj(translations)
        targets = ["Tiêu đề", "Trang 2", "3 / 12", "4 cm", "Ghi chú trang 5", "— 6 —"]
        for unit, target in zip(packet["units"], targets, strict=True):
            unit["vi"] = target
        translations.write_bytes(encode(packet))
        project = root / "project.json"
        proof = self.temp / "proof"
        self.cli("check", project, "--out", proof)
        qa = obj(proof / "qa.json")
        cases = [x for x in qa["findings"] if x["code"] == "pdf_page_marker_only"]
        self.assertEqual([x["id"] for x in cases], ["s2", "s3", "s6"])
        self.assertTrue(all(x["severity"] == "warning" for x in cases))
        self.assertIn("Trang PDF 2", (proof / "proof.html").read_text(encoding="utf-8"))
        review = proof / "review.json"
        approval = obj(review)
        approval.update(reviewer="PAPER_TEST_ONLY", approve_book=True,
                        acknowledge=[i for i in qa["warnings"] if i != cases[0]["finding_id"]])
        review.write_bytes(encode(approval))
        self.assertIn("acknowledge", self.cli("release", project, "--review", review,
                                             "--out", self.out, code=2))
        self.assertFalse(self.out.exists())
        # Only in this paper fixture, the listed folios are intentionally empty.
        approval.update(acknowledge=qa["warnings"])
        review.write_bytes(encode(approval))
        info = self.cli("release", project, "--review", review, "--out", self.out)
        self.cli("verify", self.out, "--expected", info["receipt_sha256"])

    def test_pdf_marker_scope_is_one_paragraph_per_pdf_page(self):
        root = self.directory
        cfg = obj(self.path)
        cfg.pop("study")
        pages = [(1, "Page 1"), (1, "Content"), (2, "P. 2"), (3, "Page 3 of 9"),
                 (4, "4"), (5, "-5"), (6, "Page 6\n7 cm"), (7, "TRANG\u00a07"),
                 (8, "Title"), (9, "9 cm")]
        rows = [dict(id=f"s{i}", page=n, kind="paragraph", text=t)
                for i, (n, t) in enumerate(pages)]
        rows.append(dict(id="cell", page=10, kind="table_cell", table="a", row=1, col=1,
                         text="10"))
        (root / "source.json").write_bytes(encode(
            dict(schema=1, chapters=[dict(id="paper", title="Paper", segments=rows)])))
        for fmt in (None, "luka", "gmhs", "pdf"):
            if fmt:
                cfg["origin"] = dict(format=fmt, input_sha256="a" * 64)
            self.path.write_bytes(encode(cfg))
            packet = load_project(self.path).packet({row["id"]: row["text"] for row in rows})
            self.translations.write_bytes(encode(packet))
            cases = [x for x in assess(self.path).report["findings"]
                     if x["code"] == "pdf_page_marker_only"]
            with self.subTest(fmt=fmt):
                self.assertEqual([x["id"] for x in cases],
                                 ["s2", "s3", "s4", "s7"] if fmt == "pdf" else [])

    @unittest.skipUnless(find_spec("pypdf"), "Optional PDF adapter")
    def test_pdf_mixed_pages_warn_but_image_only_still_blocks(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject as N

        pdf = self.temp / "paper.pdf"
        writer = PdfWriter()
        font = DictionaryObject({N("/Type"): N("/Font"), N("/Subtype"): N("/Type1"),
                                 N("/BaseFont"): N("/Helvetica")})
        # A solid tile is drawn as an inline image, not a text object.
        tile = b"q 100 0 0 60 50 50 cm BI /W 1 /H 1 /CS /RGB /BPC 8 /F /AHx ID 007080> EI Q\n"
        for text, image in [("Short title", False), ("Page 2", True), ("", True)]:
            page = writer.add_blank_page(width=300, height=180)
            page[N("/Resources")] = DictionaryObject({N("/Font"): DictionaryObject({N("/F1"): font})})
            stream = DecodedStreamObject()
            commands = tile if image else b""
            if text:
                commands += f"BT /F1 12 Tf 30 20 Td ({text}) Tj ET".encode()
            stream.set_data(commands)
            page.replace_contents(stream)
        writer.write(str(pdf))
        base = ["init", pdf, "--format", "pdf", "--book", "paper", "--chapter", "paper",
                "--title", "Paper", "--first", 1]
        clean = self.cli(*base, "--last", 1, "--out", self.temp / "clean")
        self.assertNotIn("pdf_page_marker_only", clean)
        mixed = self.cli(*base, "--last", 2, "--out", self.temp / "mixed")
        self.assertEqual(mixed["pdf_page_marker_only"], [2])
        self.assertIn("OCR", self.cli(*base, "--last", 3, "--out", self.out, code=2))
        self.assertFalse(self.out.exists())

    def test_cli_init_luka_and_full_manifest_digest(self):
        md = self.temp / "chapter.md"
        md.write_text("<!-- p:1 -->Hello<!-- /p:1 -->", encoding="utf-8")
        self.cli("init", md, "--format", "luka", "--book", "demo", "--chapter", "ch",
                 "--title", "One", "--out", self.out)
        project = self.out / "project.json"
        source = self.out / "source.json"
        data = obj(source)
        data["luka_manifest"] = "assets/manifest.json"
        data["chapters"][0]["segments"].append(
            dict(id="f1", page=1, kind="caption", figure="fig_p1_1.png"))
        source.write_bytes(encode(data))
        assets = self.out / "assets"
        assets.mkdir()
        (assets / "fig_p1_1.png").write_bytes(tiny_png())
        manifest = assets / "manifest.json"
        manifest.write_bytes(encode(dict(total_pages=1, figures=[
            dict(file="fig_p1_1.png", page=1, box=[0, 0, 1, 1], caption="A blue tile")])))
        (self.out / "glossary_rules.json").write_bytes((DEMO / "rules.json").read_bytes())
        packet = load_project(project).packet({"ch-p1": "Hello", "f1": "Ô xanh"})
        (self.out / "translations.json").write_bytes(encode(packet))
        run = assess(project)
        self.assertIn("unchanged", [i["code"] for i in run.report["findings"]])
        self.assertEqual(run.segments[1]["bbox_space"], "normalized")
        manifest.write_bytes(manifest.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "regenerate"):
            assess(project)
