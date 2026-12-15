"""Small semantic goldens: text, source links and option rationales must stay aligned."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import shutil
import tempfile
import unittest

from booktranslate.export import proof_files, release_files, _reader_tables
from booktranslate.pipeline import assess
from booktranslate.storage import decode, digest, encode

DEMO = Path(__file__).resolve().parents[1] / "examples/demo"


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.hrefs, self.external = [], [], []
        self.scripts = 0
        self.targets = []
        self.index = []

    def handle_starttag(self, tag, attrs):
        self.scripts += int(tag == "script")
        attr = dict(attrs)
        if attr.get("tabindex") == "-1":
            self.targets.append(attr["id"])
        if attr.get("id", "").startswith("idx-"):
            self.index.append((attr["id"], attr["href"]))
        for key, value in attrs:
            if key == "id":
                self.ids.append(value)
            if key == "href":
                self.hrefs.append(value)
            if key in ("src", "href") and not value.startswith(("#", "assets/")):
                self.external.append(value)


class RenderTests(unittest.TestCase):
    def assert_navigation(self, proof, run, targets):
        audit = Audit()
        audit.feed(proof)
        self.assertEqual((audit.external, audit.scripts), ([], 0))
        self.assertEqual(len(set(audit.ids)), len(audit.ids))
        self.assertEqual([i for i in audit.ids if i.startswith("seg-")],
                         ["seg-" + s["id"] for s in run.segments])
        self.assertEqual(audit.index, [("idx-" + t, "#" + t) for t in targets])
        self.assertCountEqual(audit.targets, targets)
        self.assertCountEqual(audit.hrefs, ["#" + t for t in targets] +
                              ["#idx-" + t for t in targets] +
                              ["#seg-" + item["segment_id"] for item in run.items])
        for href in audit.hrefs:
            self.assertIn(href[1:], audit.ids)
        self.assertIn("default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                      "base-uri 'none'; form-action 'none'", proof)

    def test_bilingual_evidence_and_card_golden(self):
        run = assess(DEMO / "project.json")
        proof = proof_files(run)["proof.html"].decode()
        self.assert_navigation(proof, run,
                               ["finding-F00001", "study-Q1", "study-F1", "study-C1"])
        self.assertIn("Học liệu Q1</strong> · Chương first · trang 1 · Xem lại:", proof)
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

    def test_priority_and_colliding_source_and_study_ids(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            shutil.copytree(DEMO, root)
            drafts = decode((root / "drafts.json").read_bytes())
            drafts["items"][0]["id"] = "b2"  # Study points to first / 1, segment to second / 3.
            (root / "drafts.json").write_bytes(encode(drafts))
            (root / "rules.json").write_bytes(encode({"traps": [
                {"context_warn": ["điểm mốc", "mảnh tròn"]},
                {"hard_forbidden": ["hướng ngược lại"]}]}))
            run = assess(root / "project.json")
        before = encode(run.report)
        files = proof_files(run)
        proof = files["proof.html"].decode()
        self.assert_navigation(proof, run, ["finding-F00003", "finding-F00001", "finding-F00002",
                                            "study-b2", "study-F1", "study-C1"])
        index, body = proof.split("</nav>")
        self.assertIn("Lỗi chặn F00003</strong> · Chương first · trang 1 · Xem lỗi cần sửa: học liệu b2", index)
        self.assertIn("Cảnh báo F00001</strong> · Chương second · trang 3 · Đối chiếu cảnh báo: đoạn b2", index)
        segment = body.split('id="seg-b2"')[1].split("</article>")[0]
        study = body.split('id="study-b2"')[1].split("</article>")[0]
        for fid in ("F00001", "F00002"):
            self.assertIn(f'id="finding-{fid}"', segment)
            self.assertIn(f'href="#idx-finding-{fid}"', segment)
            self.assertNotIn(fid, study)
        self.assertIn('id="finding-F00003"', study)
        self.assertNotIn("F00003", segment)
        self.assertEqual(files["qa.json"], before)
        self.assertEqual(files["review.json"], encode(run.decision()))
        self.assertFalse(decode(files["review.json"])["approve_book"])
        self.assertTrue(run.blocked)

    def test_no_findings_with_and_without_study(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "demo"
            shutil.copytree(DEMO, root)
            rules = decode((root / "rules.json").read_bytes())
            del rules["traps"][0]["context_warn"]
            (root / "rules.json").write_bytes(encode(rules))
            path = root / "project.json"
            run = assess(path)
            self.assert_navigation(proof_files(run)["proof.html"].decode(), run,
                                   ["study-Q1", "study-F1", "study-C1"])
            project = decode(path.read_bytes())
            del project["study"]
            path.write_bytes(encode(project))
            run = assess(path)
            proof = proof_files(run)["proof.html"].decode()
            self.assert_navigation(proof, run, [])
            self.assertIn("Bản dịch vẫn cần người duyệt.", proof)
            self.assertNotIn("<nav", proof)

    def test_reader_grid_and_no_answer_leakage(self):
        run = assess(DEMO / "project.json")
        decision = decode((DEMO / "review.json").read_bytes())
        files = release_files(run, decision)
        html = files["reader.html"].decode()
        # Demo reader before the proof-only index; keep the published bytes stable.
        self.assertEqual(digest(files["reader.html"]),
                         "552b842740438eede999f91970e69360ceb81da8f87abbd23ef958b0da01fb92")
        self.assertIn("BẢN MẪU · DỮ LIỆU GIẢ", html)
        self.assertIn('<td id="seg-a8">12,5 cm</td>', html)
        self.assertEqual(html.count("<td "), 4)
        self.assertNotIn("||SPLIT||", html)
        self.assertNotIn("Đây là hướng ngược lại.", html)
        self.assertNotIn("c1::", html)
        self.assertEqual(_reader_tables(run.segments[5:8]), {})  # incomplete grid
