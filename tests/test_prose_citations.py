"""Synthetic prose only: a sentence stop is not part of an ordered note ID."""
import unittest
from unicodedata import normalize

from booktranslate.guardrails import parse_rules
from booktranslate.pipeline import _qa


class ProseCitations(unittest.TestCase):
    rules = parse_rules(b'{"traps":[{"hard_forbidden":["typo"],"context_warn":["check"]}]}')

    def codes(self, en, vi, kind="paragraph"):
        return [(p["severity"], p["code"])
                for p in _qa(dict(text=en, kind=kind), vi, self.rules)]

    def test_identical_note_after_stop_requires_review_not_decimal_repair(self):
        for en, vi in [
            ("Paper.<sup>7</sup>", "Bài báo<sup>7</sup>"),
            ("Alpha et al.<sup>27</sup> found", "Alpha và cộng sự<sup>27</sup> ghi nhận"),
            ("Study.<sup>7</sup> reported paper.<sup>9</sup>",
             normalize("NFD", "Nghiên cứu<sup>7</sup> báo cáo bài báo<sup>9</sup>")),
        ]:
            with self.subTest(en=en):
                self.assertEqual(self.codes(en, vi), [("warning", "citation_boundary")])

    def test_no_relaxation_outside_clear_prose_pair(self):
        for en, vi in [
            ("Paper.<sup>7</sup> A sample", "Bài báo<sup>7</sup> một mẫu"),
            ("Paper.<sup>7</sup> mg", "Bài báo<sup>7</sup> mg"),
            ("Paper.<sup>7</sup> or more", "Bài báo<sup>7</sup>"),
            ("Paper.<sup>7</sup>", "Bài báo<sup>7</sup> thêm"),
            ("5 cm.<sup>7</sup>", "5 cm<sup>7</sup>"),
            ("Label.<sup>7</sup>", "trên<sup>7</sup>"),
            ("At least.<sup>7</sup>", "Bài báo<sup>7</sup>"),
            ("Label.<sup>7</sup>", "X<sup>7</sup>"),
            ("Paper.<sup>7</sup>", "Bài báo<sup>7</sup>+"),
            ("Paper.<sup>7</sup>", "Bài báo<sup>7</sup>/s"),
            ("Paper.<sup>7</sup>", "Bài báo<sup>7</sup> 8"),
            ("Paper.<sup>7,8</sup>", "Bài báo<sup>7,8</sup>"),
            ("Paper.<sub>7</sub>", "Giấy<sub>7</sub>"),
            ("X<sup>Paper.<sup>7</sup></sup>", "X<sup>Bài báo<sup>7</sup></sup>"),
        ]:
            with self.subTest(en=en, vi=vi):
                findings = self.codes(en, vi)
                self.assertNotIn(("warning", "citation_boundary"), findings)
                self.assertTrue(any(level == "error" for level, _ in findings))
        for kind in ("caption", "label", "table_cell", "heading", "reference"):
            self.assertTrue(any(level == "error" for level, _ in
                                self.codes("Paper.<sup>7</sup>", "Bài báo<sup>7</sup>", kind)))

    def test_sign_unit_and_script_checks_survive_matching_notes(self):
        for en, vi in [
            ("7", "8"), ("1.2e-3 µg", "1,2e3 μg"), ("−3 mV", "3 mV"),
            ("3 mg", "3 kg"), ("3 µg", "3 mg"), ("3 µg/kg/min", "3 μg/kg/giờ"),
            ("5 cm<sup>2</sup>/s", "5 cm<sup>2</sup>/min"),
            ("up to 4 g", "4 g"), ("less than 5 mL", "≤5 mL"),
            ("2 to 4 mm", "2 và 4 mm"), ("≈8 mm", "8 mm"), ("5%", "5‰"),
        ]:
            with self.subTest(en=en, vi=vi):
                codes = self.codes(f"{en} paper.<sup>7</sup>", f"{vi} bài báo<sup>7</sup>")
                self.assertIn(("error", "numeric_mismatch"), codes)
        for vi in ("Bài báo<sup>8</sup>", "Bài báo<sup>07</sup>", "Bài báo<sup>−7</sup>",
                   "Giấy<sub>7</sub>", "Bài báo<sup></sup>7", "Giấy"):
            with self.subTest(vi=vi):
                self.assertTrue(any(level == "error" for level, _ in
                                    self.codes("Paper.<sup>7</sup>", vi)))
        self.assertIn(("error", "numeric_script"), self.codes(
            "Paper.<sup>7</sup> then fold.<sup>9</sup>", "Bài báo<sup>9</sup> rồi gấp<sup>7</sup>"))

    def test_matching_script_does_not_mislabel_actual_baseline_differences(self):
        for en, vi in [
            ("Length 8 mm.", "Chiều dài 9 mm."),
            ("Error −8 mV.", "Sai số 8 mV."),
            ("Flow 3 L/min.", "Lưu lượng 3 L/s."),
            ("Length 2 to 4 mm.", "Chiều dài 2 và 4 mm."),
        ]:
            with self.subTest(en=en, vi=vi):
                codes = self.codes(f"{en} Tile.<sup>12</sup>", f"{vi} Ô gạch.<sup>12</sup>")
                self.assertEqual([code for level, code in codes if level == "error"],
                                 ["numeric_mismatch"])

    def test_numeric_scope_still_blocks_unchanged_totals_around_a_note(self):
        codes = self.codes(
            "Length 8 mm. Tile.<sup>12</sup> Width 9 mm.",
            "Chiều dài 9 mm. Ô gạch.<sup>12</sup> Chiều rộng 8 mm.")
        self.assertEqual([code for level, code in codes if level == "error"], ["numeric_scope"])

    def test_mixed_quantities_are_never_rescued_by_matching_a_note(self):
        for en, vi in [
            ("At least 1,000 mg paper.", "Ít nhất 1 mg bài báo"),
            ("Use 2 million.", "Dùng 2 billion"),
            ("Length: 2.4 millimeters.", "Độ dài: 2,4 centimet"),
            ("2 dozen.", "2 hundred"),
            ("Use 1.2e-3 µg paper.", "Dùng 0,0012 μg bài báo"),
            ("Use .5 mL paper.", "Dùng 0,5 mL bài báo"),
            ("A ⅓ study.", "Thử ⅔ nghiên cứu"),
            ("One study.", "Hai nghiên cứu"),
            ("Single study.", "Đôi nghiên cứu"),
            ("Ｏｎｅ study.", "Thử nghiên cứu"),
            ("Alpha et al.", "Beta và cộng sự"),
            ("At least 1,000 mg paper.", "Ít nhất 1 mg giấy"),
            ("Long study.", "Một nghiên cứu"),
            ("≥ study.", "≤ nghiên cứu"),
            ("% paper.", "‰ bài báo"),
            ("µg study.", "mg nghiên cứu"),
            ("DoseAlpha.", "DoseBeta"),
            ("CODEα.", "CODEβ"),
            ("XIV study.", "VI nghiên cứu"),
            ("Two hundred papers in this study.", "Nhiều bài trong nghiên cứu"),
        ]:
            with self.subTest(en=en, vi=vi):
                codes = self.codes(en + "<sup>7</sup>", vi + "<sup>7</sup>")
                self.assertNotIn(("warning", "citation_boundary"), codes)
                self.assertIn(("error", "numeric_mismatch"), codes)

    def test_raw_terms_and_terms_at_the_new_boundary_both_count(self):
        pair = dict(kind="paragraph", text="Paper.<sup>7</sup>")
        for phrase, gate in [("báo", "hard_forbidden"), ("báo7", "hard_forbidden"),
                             ("báo", "context_warn")]:
            with self.subTest(phrase=phrase, gate=gate):
                rules = parse_rules(('{"traps":[{"%s":["%s"]}]}' % (gate, phrase)).encode())
                codes = [f["code"] for f in _qa(pair, "Bài báo<sup>7</sup>", rules)]
                self.assertCountEqual(codes, ["citation_boundary", gate])

    def test_emphasis_cannot_manufacture_extra_script_slots(self):
        findings = self.codes(
            "Paper.<sup>7</sup> <su<b></b>p>8</su<b></b>p>",
            "Bài báo<sup>7</sup> rồi <b></b> gấp <b></b>")
        self.assertTrue(any(level == "error" for level, _ in findings))
