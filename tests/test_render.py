"""Small semantic goldens: text, source links and option rationales must stay aligned."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import unittest

from booktranslate.export import proof_files, release_files, _reader_tables
from booktranslate.pipeline import assess
from booktranslate.storage import decode

DEMO = Path(__file__).resolve().parents[1] / "examples/demo"


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.hrefs, self.external = [], [], []
        self.scripts = 0

    def handle_starttag(self, tag, attrs):
        self.scripts += int(tag == "script")
        for key, value in attrs:
            if key == "id":
                self.ids.append(value)
            if key == "href":
                self.hrefs.append(value)
            if key in ("src", "href") and not value.startswith(("#", "assets/")):
                self.external.append(value)


class RenderTests(unittest.TestCase):
    def test_bilingual_evidence_and_card_golden(self):
        run = assess(DEMO / "project.json")
        proof = proof_files(run)["proof.html"].decode()
        audit = Audit()
        audit.feed(proof)
        self.assertEqual(audit.hrefs, ["#seg-a2"] * 3)
        self.assertEqual(audit.ids, ["seg-" + s["id"] for s in run.segments])
        self.assertEqual((audit.external, audit.scripts), ([], 0))
        self.assertIn('<article id="seg-a2"><small>first · tr. 1 · a2</small>', proof)
        self.assertIn('<p lang="en" class="english">The blue marker points to the left.</p>', proof)
        self.assertIn('<b>VI</b><p>Dấu xanh chỉ về bên trái.</p>', proof)
        self.assertIn('<h3>Dấu xanh chỉ về đâu?</h3><ol>'
                      '<li><b>bên phải</b><br>Đây là hướng ngược lại.</li>'
                      '<li><b>bên trái ✓</b><br>Đoạn mô tả hướng của dấu xanh ghi rõ bên trái.</li>'
                      '<li><b>phía trên</b><br>Đoạn mô tả không nói dấu xanh chỉ lên.</li>'
                      '<li><b>phía dưới</b><br>Đoạn mô tả không nói dấu xanh chỉ xuống.</li>'
                      '</ol><small>Trích dẫn: Dấu xanh chỉ về bên trái.</small>', proof)
        self.assertIn('<h3>Dấu xanh chỉ hướng nào?</h3><p>Dấu xanh chỉ về bên trái.</p>', proof)
        self.assertIn('<p>Dấu xanh chỉ về {{c1::bên trái}}.</p>', proof)

    def test_reader_grid_and_no_answer_leakage(self):
        run = assess(DEMO / "project.json")
        decision = decode((DEMO / "review.json").read_bytes())
        html = release_files(run, decision)["reader.html"].decode()
        self.assertIn("BẢN MẪU · DỮ LIỆU GIẢ", html)
        self.assertIn('<td id="seg-a8">12,5 cm</td>', html)
        self.assertEqual(html.count("<td "), 4)
        self.assertNotIn("||SPLIT||", html)
        self.assertNotIn("Đây là hướng ngược lại.", html)
        self.assertNotIn("c1::", html)
        self.assertEqual(_reader_tables(run.segments[5:8]), {})  # incomplete grid
