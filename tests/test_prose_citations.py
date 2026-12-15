"""Synthetic prose only: a sentence stop is not part of an ordered note ID."""
import unittest
from unicodedata import normalize

from booktranslate.guardrails import parse_rules
from booktranslate.pipeline import _qa


class ProseCitations(unittest.TestCase):
    rules = parse_rules(b'{"traps":[{"hard_forbidden":["typo", "paper7"],"context_warn":["check"]}]}')

    def codes(self, en, vi, kind="paragraph"):
        return [(p["severity"], p["code"])
                for p in _qa(dict(text=en, kind=kind), vi, self.rules)]

    def test_identical_note_after_stop_requires_review_not_decimal_repair(self):
        for en, vi in [
            ("Paper.<sup>7</sup>", "Giấy<sup>7</sup>"),
            ("Fold.<sup>27</sup> then mark.", "Gấp<sup>27</sup> rồi đánh dấu."),
            ("Paper.<sup>7</sup> then fold.<sup>9</sup>",
             normalize("NFD", "Giấy<sup>7</sup> rồi gấp<sup>9</sup>")),
            ("Use 1.2e-3 µg paper.<sup>7</sup>", "Dùng 0,0012 μg giấy<sup>7</sup>"),
            ("Use .5 mL paper.<sup>7</sup>", "Dùng 0,5 mL giấy<sup>7</sup>"),
        ]:
            with self.subTest(en=en):
                self.assertEqual(self.codes(en, vi), [("warning", "citation_boundary")])

    def test_no_relaxation_outside_clear_prose_pair(self):
        for en, vi in [
            ("Paper.<sup>7</sup> A sample", "Giấy<sup>7</sup> một mẫu"),
            ("Paper.<sup>7</sup> mg", "Giấy<sup>7</sup> mg"),
            ("Paper.<sup>7</sup> or more", "Giấy<sup>7</sup>"),
            ("Paper.<sup>7</sup>", "Giấy<sup>7</sup> thêm"),
            ("5 cm.<sup>7</sup>", "5 cm<sup>7</sup>"),
            ("Label.<sup>7</sup>", "trên<sup>7</sup>"),
            ("At least.<sup>7</sup>", "Giấy<sup>7</sup>"),
            ("Label.<sup>7</sup>", "X<sup>7</sup>"),
            ("Paper.<sup>7</sup>", "Giấy<sup>7</sup>+"),
            ("Paper.<sup>7</sup>", "Giấy<sup>7</sup>/s"),
            ("Paper.<sup>7</sup>", "Giấy<sup>7</sup> 8"),
            ("Paper.<sup>7,8</sup>", "Giấy<sup>7,8</sup>"),
            ("Paper.<sub>7</sub>", "Giấy<sub>7</sub>"),
            ("X<sup>Paper.<sup>7</sup></sup>", "X<sup>Giấy<sup>7</sup></sup>"),
        ]:
            with self.subTest(en=en, vi=vi):
                findings = self.codes(en, vi)
                self.assertNotIn(("warning", "citation_boundary"), findings)
                self.assertTrue(any(level == "error" for level, _ in findings))
        for kind in ("caption", "label", "table_cell", "heading", "reference"):
            self.assertTrue(any(level == "error" for level, _ in
                                self.codes("Paper.<sup>7</sup>", "Giấy<sup>7</sup>", kind)))

    def test_sign_unit_and_script_checks_survive_matching_notes(self):
        for en, vi in [
            ("7", "8"), ("1.2e-3 µg", "1,2e3 μg"), ("−3 mV", "3 mV"),
            ("3 mg", "3 kg"), ("3 µg", "3 mg"), ("3 µg/kg/min", "3 μg/kg/giờ"),
            ("5 cm<sup>2</sup>/s", "5 cm<sup>2</sup>/min"),
            ("up to 4 g", "4 g"), ("less than 5 mL", "≤5 mL"),
            ("2 to 4 mm", "2 và 4 mm"), ("≈8 mm", "8 mm"), ("5%", "5‰"),
        ]:
            with self.subTest(en=en, vi=vi):
                codes = self.codes(f"{en} paper.<sup>7</sup>", f"{vi} giấy<sup>7</sup>")
                self.assertIn(("error", "numeric_mismatch"), codes)
        for vi in ("Giấy<sup>8</sup>", "Giấy<sup>07</sup>", "Giấy<sup>−7</sup>",
                   "Giấy<sub>7</sub>", "Giấy<sup></sup>7", "Giấy"):
            with self.subTest(vi=vi):
                self.assertTrue(any(level == "error" for level, _ in
                                    self.codes("Paper.<sup>7</sup>", vi)))
        self.assertIn(("error", "numeric_script"), self.codes(
            "Paper.<sup>7</sup> then fold.<sup>9</sup>", "Giấy<sup>9</sup> rồi gấp<sup>7</sup>"))

    def test_does_not_hide_other_warnings_or_glossary(self):
        codes = self.codes("1,000 mg paper.<sup>7</sup>", "typo check 1.000 mg giấy<sup>7</sup>")
        self.assertCountEqual(codes, [("warning", "citation_boundary"),
                                     ("warning", "numeric_ambiguous"),
                                     ("warning", "context_warn"), ("error", "hard_forbidden")])

    def test_raw_terms_and_terms_at_the_new_boundary_both_count(self):
        for word, expected in [
            ("typo", ("error", "hard_forbidden")),
            ("paper", ("error", "hard_forbidden")),
            ("check", ("warning", "context_warn")),
        ]:
            with self.subTest(word=word):
                self.assertIn(expected, self.codes("Fold.<sup>7</sup>", word + "<sup>7</sup>"))

    def test_emphasis_cannot_manufacture_extra_script_slots(self):
        findings = self.codes(
            "Paper.<sup>7</sup> <su<b></b>p>8</su<b></b>p>",
            "Giấy<sup>7</sup> rồi <b></b> gấp <b></b>")
        self.assertTrue(any(level == "error" for level, _ in findings))
