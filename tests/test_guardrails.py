"""Synthetic glossary and numeric regression cases. No private dictionary."""

import json
import tempfile
import unittest
import unicodedata
from pathlib import Path

from booktranslate.guardrails import check_terms, check_text, load_rules, parse_rules


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode()


def pairs(findings):
    return [(f["severity"], f["code"]) for f in findings]


class GlossaryTests(unittest.TestCase):
    def test_full_schema_with_context_only_and_legacy_groups(self):
        data = {
            "source": "synthetic", "core_terms": [], "style_rules": [],
            "roots": [], "inn_and_abbreviations": [],
            "traps": [
                {"stt": "1", "en": "box", "specialty": "demo", "ref": "demo",
                 "required": "new", "forbidden_raw": "metadata",
                 "hard_forbidden": ["old"], "context_warn": []},
                {"hard_forbidden": [], "context_warn": ["check"]},
                {"forbidden": ["legacy"]},
            ],
        }
        raw = b"\xef\xbb\xbf" + encode(data)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rules.json"
            path.write_bytes(raw)
            rules = load_rules(path)
            self.assertEqual(rules, parse_rules(raw))
        self.assertEqual(rules.group_count, 3)
        self.assertEqual(pairs(check_terms("old legacy check", rules)), [
            ("error", "hard_forbidden"), ("error", "hard_forbidden"),
            ("warning", "context_warn"),
        ])
        self.assertEqual(check_terms("metadata", rules), [])

    def test_legacy_scalar_delimiters_notes_and_short_literals(self):
        rules = parse_rules(encode({"traps": [
            {"forbidden": "one (annotation, not a rule), TWO; abc / xy (note)"},
            {"forbidden": ["w/v"]},
        ]}))
        self.assertEqual(len(rules.hard), 5)
        self.assertEqual(len(check_terms("one two abc xy w/v", rules)), 5)
        self.assertEqual(check_terms("annotation not a rule note w v", rules), [])
        for value in ["", " ", "alpha,", "alpha;;beta", "(note)", "word (unfinished",
                      "a (note) b", "alpha/(empty)", "bad (nested (note))"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_rules(encode({"traps": [{"forbidden": value}]}))

    def test_fail_closed_per_group_not_just_per_file(self):
        valid = {"context_warn": ["flag"]}
        invalid = [
            None, [], {}, {"forbidden_raw": "not executable"}, {"hard_forbidden": []},
            {"hard_forbidden": "x"}, {"forbidden": [None]}, {"hard_forbidden": ["  "]}, {"context_warn": "foo"},
            {"forbidden": [42]}, {"hard_forbidden": ["ok", "\u200b"]},
            {"context_warn": ["ok"], "hard_forbiden": ["typo"]},
            {"context_warn": ["ok"], "hard_forbidden": None},
            {"context_warn": ["ok"], "en": 1},
        ]
        for item in invalid:
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse_rules(encode({"traps": [valid, item]}))

    def test_invalid_document_raises(self):
        for value in [None, [], {}, {"traps": []}, {"traps": {}},
                      {"traps": [{"forbidden": ["x"]}], "trap": []},
                      {"traps": [{"forbidden": ["x"]}], "roots": "bad"}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_rules(encode(value))
        for bad in (b"\xff", b"not JSON", b'{"traps":[],"traps":[{"forbidden":["x"]}]}',
                    b'{"traps":[{"context_warn":["x"],"context_warn":["y"]}]}',
                    b'{"roots":[NaN],"traps":[{"forbidden":["x"]}]}', "str"):
            with self.subTest(raw=bad), self.assertRaises(ValueError):
                parse_rules(bad)
        with self.assertRaises(ValueError):
            load_rules(Path("nonexistent-glossary-for-unit-test.json"))

    def test_normalization_case_boundary_and_literal_escape(self):
        rules = parse_rules(encode({"traps": [{"hard_forbidden": ["mã lỗi", "a+b", "demo"]}]}))
        text = unicodedata.normalize("NFD", "MÃ\nLỖI; a+b. ＤＥＭＯ")
        self.assertEqual(len(check_terms(text, rules)), 3)
        self.assertEqual(check_terms("mã lỗix aaab demo2 predemo", rules), [])
        self.assertNotIn("mã lỗi", str(check_terms(text, rules)))

    def test_hard_wins_deduped_across_legacy_and_current_fields(self):
        rules = parse_rules(encode({"traps": [
            {"forbidden": ["ALPHA"], "context_warn": ["alpha", "ALPHA"]},
            {"hard_forbidden": ["alpha"], "context_warn": ["beta", "Beta"]},
        ]}))
        self.assertEqual(pairs(check_terms("Alpha alpha beta beta", rules)),
                         [("error", "hard_forbidden"), ("warning", "context_warn")])

    def test_no_empty_or_hidden_text(self):
        rules = parse_rules(encode({"traps": [{"forbidden": ["demo"]}]}))
        for bad in [" ", "de\u200bmo", "\ufeff", "\u202e", "x\x00y", None, 1]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    check_text("ok", bad, rules)
                with self.assertRaises(ValueError):
                    check_text(bad, "ok", rules)
        with self.assertRaises(ValueError):
            check_terms("ok", None)


class NumberTests(unittest.TestCase):
    def setUp(self):
        self.rules = parse_rules(encode({"traps": [{"forbidden": ["typo"]}]}))

    def test_valid_normalizations(self):
        examples = [
            ("Label", "Nhãn"), ("Item 5.", "Mục 5."),
            ("0.25 mL", "0,25 ml"), (".5 g", "0,5 g"),
            ("1,5 mL/hr", "1.5 mL/giờ"), ("1.30 µg/kg/min", "1,3 mcg/kg/phút"),
            ("20 ° C", "20°C"), ("5 mm Hg", "5 mmHg"), ("8 cmH₂O", "8 cmH2O"),
            ("2 µL", "2 μl"), ("8 kg/m²", "8 kg/m^2"), ("5 ㎎", "5 mg"),
            ("1/2 kg", "½ kg"), ("1:3", "1 : 3"), ("2 × 5 g", "2 x 5 g"),
            ("5 to 10 mg", "5–10 mg"), ("5-10%", "5 đến 10 %"),
            ("1.25 ± 0.1 kg", "1,25±0,1 kg"), ("−2 °C", "-2°C"),
            ("≤0.01 s", "<=0,01 giây"), ("≥−2 mV", ">= -2 mV"), ("≠5", "!=5"),
            ("1.2e-3 g", "1,2 × 10⁻³ g"), ("1.2×10^-3 g", "0,0012 g"),
            ("1e+2 mg", "100 mg"), ("12 beats/min", "12 beats/phút"),
            ("at least 2 mg", "≥ 2 mg"), ("at most 2 mg", "tối đa 2 mg"),
            ("less than 2 mg", "dưới 2 mg"), ("more than 2 mg", "lớn hơn 2 mg"),
            ("no more than −3 mV", "không quá -3 mV"), ("−5 to −3 mV", "-5–-3 mV"),
            ("approximately 2 ppm", "≈ 2 ppm"), ("–5 cm", "-5 cm"),
            ("0.01% w/v", "0,01 % (W / V)"), ("4%v/v", "4% V/V"),
            ("5 mg%", "5 mg %"), ("5% KL/TT", "5 % (kl/tt)"),
        ]
        for source, target in examples:
            with self.subTest(source=source, target=target):
                self.assertEqual(check_text(source, target, self.rules), [])

    def test_mid_ordinal_has_a_lexical_hyphen_only(self):
        for word, year in [("mid-17th", 17), ("Mid-21st", 21), ("mid-22nd", 22),
                           ("mid-23rd", 23), ("mid-111th", 111)]:
            with self.subTest(word=word):
                issues = pairs(check_text(f"By the {word} century", f"Giữa thế kỷ {year}", self.rules))
                self.assertNotIn(("error", "numeric_mismatch"), issues)
                self.assertIn(("warning", "numeric_ambiguous"), issues)
        for source, target in [
            ("mid-17th century", "Giữa thế kỷ 18"),
            ("mid--17th", "17"), ("mid−17th", "17"), ("mid-11st", "11"),
            ("mid-17 mg", "17 mg"), ("xmid-17th", "17"), ("−17 mV", "17 mV"),
            ("−5 to −3 mV", "5 to −3 mV"),
        ]:
            with self.subTest(source=source):
                self.assertIn(("error", "numeric_mismatch"),
                              pairs(check_text(source, target, self.rules)))

    def test_value_count_operator_or_unit_mismatch(self):
        examples = [
            ("2 mg", "12 mg"), ("12 mg", "2 mg"), ("1.25 mg", "125 mg"),
            ("0.01 mg", "0,1 mg"), ("1 mg and 1 mg", "1 mg"), ("A", "A 2"),
            ("2 mg and 4 mL", "2 mL và 4 mg"), ("3 µg", "3 mg"), ("1", "1 kg"),
            ("4 mL/kg/min", "4 mL/kg/h"), ("4 mL/kg/min", "4 mL/min"),
            ("4 mg", "4 MG"), ("20 mmHg", "20 kPa"), ("5%", "5‰"),
            ("2 kg/m²", "2 kg/m³"), ("1 mg", "0.001 g"), ("4 °C", "4 °F"),
            ("1e-2 mg", "1e-3 mg"), ("2 × 10⁻³ mg", "2 × 10³ mg"),
            ("1/2 g", "1–2 g"), ("1:2 g", "1+2 g"), ("1/2 g", "12 g"),
            ("1-2 mg", "1 and 2 mg"), ("1 ± 2 mg", "1 + 2 mg"),
            ("−5 mV", "5 mV"), ("≤ 2 mg", "< 2 mg"), ("< 2", "> 2"),
            ("2 × 5 g", "2 + 5 g"), ("2¼ kg", "21/4 kg"),
            ("at most 5 mg", "ít nhất 5 mg"), ("less than 5 mg", "5 mg"),
            ("no less than 5 mg", "dưới 5 mg"), ("–5 cm", "5 cm"),
            ("-5 to -3 mV", "-5 and -3 mV"), ("2 ppm", "2 ppb"),
            ("0.01% w/v", "0,01% w/w"), ("0.01% w/v", "0,01%"),
            ("5 mg%", "5 mg"), ("1%v/v", "1%w/w"), ("5‰", "5‱"),
        ]
        for source, target in examples:
            with self.subTest(source=source, target=target):
                self.assertIn(("error", "numeric_mismatch"),
                              pairs(check_text(source, target, self.rules)))

    def test_rate_denominators_survive_pdf_aliases(self):
        for join in ("/", "⁄", "∕", " PER ", " Per ", " TRÊN ", " tRêN "):
            rate = f"6 cm{join}s"
            with self.subTest(join=join):
                for valid in ("6 cm/s", "6 cm trên giây"):
                    self.assertEqual(check_text(rate, valid, self.rules), [])
                    self.assertEqual(check_text(valid, rate, self.rules), [])
                for wrong in ("6 cm", "6 cm/h", "6 cm/S", "6 cm s", "−6 cm/s"):
                    self.assertIn(("error", "numeric_mismatch"), pairs(check_text(rate, wrong, self.rules)))
                    self.assertIn(("error", "numeric_mismatch"), pairs(check_text(wrong, rate, self.rules)))
        self.assertEqual(check_text("6 mL∕kg PER min", "6 mL/kg/phút", self.rules), [])
        self.assertEqual(check_text("6 cm perimeter", "6 cm chu vi", self.rules), [])
        for original, changed in [("6 mL∕kg PER min", "6 mL/phút"),
                                  ("6 cm TRÊN s", "6 CM/s")]:
            self.assertIn(("error", "numeric_mismatch"), pairs(check_text(original, changed, self.rules)))

    def test_comparison_words_keep_the_full_limit(self):
        # Expected mappings are deliberately independent of the implementation.
        for symbol, inverse, en, vi in [
            ("≤", ">", "up to", "tối đa"),
            ("≤", ">", "no greater than", "không lớn hơn"),
            ("≤", ">", "not greater than", "không lớn hơn"),
            ("≤", ">", "no higher than", "không cao hơn"),
            ("≤", ">", "not higher than", "không cao hơn"),
            ("≥", "<", "no lower than", "không thấp hơn"),
            ("≥", "<", "not lower than", "không thấp hơn"),
            ("≥", "<", "no fewer than", "không ít hơn"),
            ("≥", "<", "not fewer than", "không ít hơn"),
            ("≥", "<", "no smaller than", "không nhỏ hơn"),
            ("≥", "<", "not smaller than", "không nhỏ hơn"),
            ("≤", ">", "not more than", "không nhiều hơn"),
            (">", "≤", "higher than", "cao hơn"),
            ("<", "≥", "lower than", "thấp hơn"),
            ("<", "≥", "smaller than", "nhỏ hơn"),
        ]:
            with self.subTest(en=en, vi=vi):
                source = f"Length {en} 30 cm."
                for valid in (f"{symbol}30 cm.", f"Chiều dài {vi} 30 cm."):
                    self.assertEqual(check_text(source, valid, self.rules), [])
                for invalid in (f"{inverse}30 cm.", "30 cm."):
                    self.assertIn(("error", "numeric_mismatch"),
                                  pairs(check_text(source, invalid, self.rules)))

    def test_comparison_boundaries_spacing_and_sign(self):
        for source, target in [
            ("NOT\u00a0GREATER  THAN −30 cm", "KHÔNG LỚN\nHƠN -30 cm"),
            ("No fewer than +30 cm", "≥ +30 cm"),
            ("Up to − 30 cm", "tối đa – 30 cm"),
            ("Move up to the desk 30 cm away.", "Bàn cách 30 cm."),
            ("Setup to 30 cm.", "Thiết lập 30 cm."),
        ]:
            with self.subTest(source=source):
                self.assertEqual(check_text(source, target, self.rules), [])
        self.assertIn(("error", "numeric_mismatch"),
                      pairs(check_text("UP TO −30 cm", "tối đa 30 cm", self.rules)))

    def test_order_change_requires_review(self):
        self.assertEqual(pairs(check_text("2 mg and 4 mL", "4 mL và 2 mg", self.rules)),
                         [("warning", "number_order")])

    def test_uncertain_forms_must_not_silently_pass(self):
        for text in ["1,000 mL", "1.000 mL", "1.234,56 mL", "1,234,567",
                     "1 000 mL", "2 widgets", "3 mg/xyz", "4 mg·kg⁻¹", "A2",
                     "1e9999999999999999999999 kg", "2 mL h⁻¹", "mg 5", "kg: 5", "9" * 110,
                     "0.1% (w/v", "0.1%w/x", "2% by volume", "1%/h", "2% v/v/v"]:
            with self.subTest(text=text):
                self.assertIn(("warning", "numeric_ambiguous"),
                              pairs(check_text(text, text, self.rules)))

    def test_findings_accumulate_instead_of_short_circuit(self):
        result = check_text("1 mg", "typo 2 kg", self.rules)
        self.assertEqual(pairs(result), [
            ("error", "hard_forbidden"), ("error", "numeric_mismatch"),
        ])
        for finding in result:
            self.assertTrue(finding["message"])


if __name__ == "__main__":
    unittest.main()
