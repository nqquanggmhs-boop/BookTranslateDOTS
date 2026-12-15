"""Neutral paper model. The two byte envelopes test binding, not PDF rendering."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unicodedata
import unittest

from booktranslate.adapters import gmhs_batch
from booktranslate.pipeline import assess, load_project
from booktranslate.storage import decode, digest, encode
from booktranslate.visual import _legacy, visual
from tests.test_adapters import batch
from tests.test_intake import tiny_png


class VisualReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project.json"
        self.project.write_bytes(encode(dict(schema=1, book="paper", title="Mô hình giấy",
                                             source="source.json", translations="vi.json",
                                             rules="rules.json")))
        (self.root / "rules.json").write_bytes(encode({"traps": [{"hard_forbidden": ["tránh"]}]}))
        (self.root / "assets").mkdir()
        (self.root / "assets/fig.png").write_bytes(tiny_png())
        # Manual normalization of the small legacy exchange: one existing caption
        # plus the two separable labels inventoried from the original, not OCR.
        self.doc, self.values = gmhs_batch(encode(batch()), "paper", "Bìa giấy")
        self.rows = self.doc["chapters"][0]["segments"]
        for uid, text, vi, y in [("x", "Length (cm)", "Chiều dài (cm)", 8),
                                 ("key", "Blue: −6.2 cm", "Xanh: −6,2 cm", 20)]:
            self.rows.append(dict(id=uid, page=4, kind="label", text=text,
                                  asset="assets/fig.png", bbox=[0, y, 42, y + 10]))
            self.values[uid] = vi
        self.save()
        self.v1, self.v2 = self.root / "v1.pdf", self.root / "v2b.pdf"
        self.v1.write_bytes(b"%PDF-1.4\n%reflow\n%%EOF\n")
        self.v2.write_bytes(b"%PDF-1.4\n%original\n%%EOF\n")
        self.args = [self.project, self.v1, self.v2]
        self.audit = self.root / "audit.json"
        self.dest = self.root / "checked"
        self.review = self.root / "review.json"
        self.form = self.prepare("draft")

    def save(self):
        (self.root / "source.json").write_bytes(encode(self.doc))
        packet = load_project(self.project).packet(self.values)
        (self.root / "vi.json").write_bytes(encode(packet))

    def report(self, policy="tier1"):
        run = assess(self.project)
        mode = "on_plate" if policy == "tier1" else "side_key"
        labels = {r["id"]: mode for r in self.rows if r["kind"] == "label"}
        proof = dict(policy=policy, asset_sha256=digest(tiny_png()), labels=labels)
        report = dict(schema=1, fingerprint=run.report["fingerprint"],
                      original_sha256=digest(self.v2.read_bytes()), reflow_sha256=digest(self.v1.read_bytes()),
                      figures={"fig": proof}, flagged=["fig"],
                      source_pages=[dict(chapter="paper", page=n) for n in (3, 4)],
                      segments={r["id"]: dict(original=[r["page"] - 2], reflow=[r["page"] - 2])
                                for r in self.rows})
        self.audit.write_bytes(encode(report))
        return report

    def prepare(self, name, policy="tier1"):
        self.report(policy)
        out = self.root / name
        self.assertEqual(visual(*self.args, out, self.audit)["status"], "needs_visual_review")
        form = decode((out / "visual-review.json").read_bytes())
        form.update(prepared_by="Maker", reviewer="Checker",
                    acknowledge=assess(self.project).report["warnings"])
        form["checked_flags"] = ["fig"]
        form["pages"] = {"paper:3": dict(inspected=True, captions=0, labels=0, cells=0),
                         "paper:4": dict(inspected=True, captions=1, cells=4,
                                         labels=sum(r["kind"] == "label" for r in self.rows))}
        for uid, check in form["checks"].items():
            row = form["inventory"][uid]
            check.update(reflow=True, original=True)
            if row["kind"] == "table_cell":
                check["role"] = "header" if row["row"] == 1 else "cell"
            elif row["kind"] == "caption":
                check.update(policy="tier1", observed_labels=2)
            else:
                check.update(role="axis" if uid == "x" else "legend",
                             reflow="on_plate", original="on_plate")
        return form

    def submit(self, form):
        raw = encode(form)
        self.review.write_bytes(raw)
        return visual(*self.args, self.dest, self.audit, self.review, digest(raw))

    def rejects(self, form, message):
        with self.assertRaisesRegex(ValueError, message):
            self.submit(form)
        self.assertFalse(self.dest.exists())

    def test_cli_binds_both_proofs_and_all_rows_without_publishing_text(self):
        base = [sys.executable, "-B", "-S", "-m", "booktranslate", "visual", self.project,
                "--reflow", self.v1, "--original", self.v2, "--audit", self.audit]
        cmd = base + ["--out", self.root / "fresh"]
        result = json.loads(subprocess.check_output(cmd, timeout=20))
        self.assertEqual(result["records"], 7)
        draft = decode((self.root / "fresh/visual-review.json").read_bytes())
        self.assertFalse(draft["checks"]["fig"]["original"])
        self.assertEqual(draft["inventory"]["x"]["bbox"], [0, 8, 42, 18])
        self.assertEqual(draft["inventory"]["fig"]["asset_sha256"], digest(tiny_png()))
        raw = encode(self.form)
        self.review.write_bytes(raw)
        cmd = base + ["--out", self.dest, "--review", self.review, "--expected", digest(raw)]
        result = json.loads(subprocess.check_output(cmd, timeout=20))
        self.assertEqual(result["status"], "visual_evidence_recorded")
        self.assertEqual((result["tables"], result["cells"], result["figures"],
                          result["on_plate"]), (1, 4, 1, 2))
        report = decode((self.dest / "visual-evidence.json").read_bytes())
        self.assertEqual(report["review_sha256"], digest(raw))
        self.assertNotIn("Checker", str(report))
        self.assertNotIn("Blue", str(report))

    def test_no_caption_only_or_side_key_downgrade_of_tier1(self):
        legacy = batch()
        legacy["units"][-1]["tier1_axis_vi"] = [{"text_vi": "Chiều dài", "bbox": [0, 8, 42, 18]}]
        with self.assertRaisesRegex(ValueError, "manual normalization"):
            gmhs_batch(encode(legacy), "paper", "Bìa giấy")
        for mode in ("", "side_key", True):
            item = deepcopy(self.form)
            item["checks"]["x"]["original"] = mode
            self.rejects(item, "on_plate")
        del self.rows[-2:]
        self.save()
        item = self.prepare("caption")
        item["checks"]["fig"]["observed_labels"] = 0
        self.rejects(item, "separable text")

    def test_tier2_preserved_image_is_reported_separately(self):
        self.form = self.prepare("tier2", "overlapping_graph")
        checks = self.form["checks"]
        checks["fig"].update(policy="overlapping_graph", reason="Đường kẻ đè lên chữ.")
        for uid in ("x", "key"):
            checks[uid].update(reflow="side_key", original="side_key")
        self.rejects(self.form, "300 dpi")
        checks["fig"]["intact_300dpi"] = True
        result = self.submit(self.form)
        self.assertEqual((result["preserved_figures"], result["side_key"]), (1, 2))
        self.assertNotIn("on_plate", result)

    def test_binding_and_incomplete_checklist(self):
        for path, value, message in [
            (["checks", "fig", "observed_labels"], 3, "label count"),
            (["checks", "fig", "explanation_segment"], "h1", "source paragraph"),
            (["inventory", "x", "bbox"], [0, 0, 1, 1], "stale"),
            (["checks", "t_rows-r1c1", "original"], 1, "both layouts"),
            (["checks", "key", "role"], "", "bounds and role"),
            (["pages", "paper:4"], False, "inspect all"),
            (["pages", "paper:3", "captions"], 1, "inspect all"),
            (["checked_flags"], [], "layout flags"),
            (["reviewer"], "ＭＡＫＥＲ", "independent"),
            (["unresolved"], ["missing label"], "unresolved"),
            (["schema"], True, "stale"),
        ]:
            item = deepcopy(self.form)
            here = item
            for name in path[:-1]:
                here = here[name]
            here[path[-1]] = value
            self.rejects(item, message)
        for key in ("key", "t_rows-r2c2"):
            item = deepcopy(self.form)
            del item["checks"][key]
            self.rejects(item, "missing or extra")
        with self.assertRaisesRegex(ValueError, "SHA mismatch"):
            visual(*self.args, self.dest, self.audit, self.review, "0" * 64)

    def test_unchanged_partial_unit_sign_and_table_errors(self):
        for index, (uid, vi, msg) in enumerate([
            ("x", "Length (cm)", "retained"), ("x", "Length chiều dài (cm)", "retained"),
            ("x", "Chiều dài (mm)", "unit symbols"), ("x", "(cm)", "missing visual text"),
            ("key", "Xanh: 6,2 cm", "text QA"),
            ("t_rows-r2c2", "6,2 mm", "text QA"),
        ]):
            old = self.values[uid]
            self.values[uid] = vi
            self.save()
            with self.assertRaisesRegex(ValueError, msg):
                if msg == "text QA":
                    visual(*self.args, self.dest, self.audit)
                else:
                    self.submit(self.prepare("trial" + str(index)))
            self.values[uid] = old
            self.assertFalse(self.dest.exists())

    def test_stale_and_identical_layouts_blocked(self):
        self.values["x"] = "Độ dài (cm)"
        self.save()
        self.rejects(self.form, "layout mismatch")
        self.v2.write_bytes(self.v1.read_bytes())
        self.rejects(self.form, "distinct")
        self.v2.write_bytes(b"no proof")
        self.rejects(self.form, "envelope")

    def test_missed_source_page_unmapped_table_and_policy_tamper(self):
        for key, target in [("source_pages", "layout source"), ("segments", "every source")]:
            report = self.report()
            if key == "source_pages":
                report[key].pop()
            else:
                del report[key]["t_rows-r1c1"]
            self.audit.write_bytes(encode(report))
            self.rejects(self.form, target)
        report = self.report()
        report["figures"]["fig"]["labels"]["x"] = "side_key"
        self.audit.write_bytes(encode(report))
        self.form["audit_sha256"] = digest(self.audit.read_bytes())
        self.rejects(self.form, "layout policy")

    def test_gmhs_policy_is_not_determined_by_reviewer(self):
        report = self.report()
        graphic = dict(page=4, asset="assets/fig.png", graphic_bbox=[1, 1, 300, 210],
                       tier=1, labels=["x", "key"])
        sidecar = {"graphics": {"fig": graphic}}
        _legacy(sidecar, report["figures"], self.form["inventory"])
        with self.assertRaisesRegex(ValueError, "downgrade"):
            _legacy(sidecar, self.report("overlapping_graph")["figures"], self.form["inventory"])
        graphic["labels"] = ["x"]
        with self.assertRaisesRegex(ValueError, "legacy label"):
            _legacy(sidecar, report["figures"], self.form["inventory"])

    def test_standalone_temperature_and_compound_units_on_visuals(self):
        pairs = [
            ("Temperature (°C)", "Nhiệt độ (°F)"),
            ("Temperature (° C)", "Nhiệt độ (° F)"),
            ("Volume (mL/kg)", "Thể tích (mL kg)"),
            ("Speed (cm∕s)", "Tốc độ (cm s)"),
            ("Speed (cm PER s)", "Tốc độ (cm)"),
            ("Area (cm²)", "Diện tích (cm)"),
        ]
        for uid in ("x", "t_rows-r1c2"):
            for i, (en, vi) in enumerate(pairs):
                with self.subTest(uid=uid, en=en, vi=vi):
                    row = next(r for r in self.rows if r["id"] == uid)
                    old = row["text"], self.values[uid]
                    row["text"], self.values[uid] = en, vi
                    self.save()
                    try:
                        if assess(self.project).blocked:
                            # Existing text QA may already recognize a power as numeric.
                            with self.assertRaisesRegex(ValueError, "text QA"):
                                visual(*self.args, self.dest, self.audit)
                            self.assertFalse(self.dest.exists())
                        else:
                            self.rejects(self.prepare(f"unit-{uid}-{i}"), "unit symbols")
                    finally:
                        row["text"], self.values[uid] = old
                        self.save()

    def test_correct_unit_typesetting_and_explicit_aliases(self):
        for uid, en, vi in [
            ("x", "Temperature (°C)", "Nhiệt độ (° C)"),
            ("key", "Area (cm²)", "Diện tích (cm^2)"),
            ("t_rows-r1c2", "Volume (mL per kg)", "Thể tích (mL / kg)"),
        ]:
            row = next(r for r in self.rows if r["id"] == uid)
            row["text"], self.values[uid] = en, vi
        self.save()
        self.assertEqual(self.submit(self.prepare("valid-units"))["status"],
                         "visual_evidence_recorded")

    def test_equivalent_rate_labels_and_cells(self):
        for uid, en, vi in [
            ("x", "Speed (cm∕s)", "Tốc độ (cm/s)"),
            ("key", "mL pEr min", "mL/phút"),
            ("t_rows-r1c2", "Speed (cm⁄s)", "Tốc độ (cm TRÊN giây)"),
        ]:
            row = next(r for r in self.rows if r["id"] == uid)
            row["text"], self.values[uid] = en, vi
        self.save()
        self.assertEqual(self.submit(self.prepare("valid-rates"))["status"],
                         "visual_evidence_recorded")

    def test_unit_connector_cannot_replace_visual_prose(self):
        row = next(r for r in self.rows if r["id"] == "x")
        row["text"], self.values["x"] = "Speed (cm/s)", "cm TRÊN s"
        self.save()
        self.rejects(self.prepare("missing-speed"), "missing visual text")

    def test_wrong_page_locators_are_rejected_before_review(self):
        for i, (uid, mode, target) in enumerate([
            ("x", "original", [999]), ("x", "original", [1]), ("fig", "original", [2, 2]),
            ("h1", "original", [2]), ("x", "reflow", [2, 2]), ("x", "reflow", [2, 1]),
            ("x", "reflow", [1]), ("x", "reflow", [999]),
        ]):
            with self.subTest(uid=uid, mode=mode, target=target):
                report = self.report()
                report["segments"][uid][mode] = target
                self.audit.write_bytes(encode(report))
                target_dir = self.root / f"pages-{i}"
                with self.assertRaisesRegex(ValueError, "output page|source page|on-plate"):
                    visual(*self.args, target_dir, self.audit)
                self.assertFalse(target_dir.exists())

    def test_reflow_page_count_is_bound_when_present(self):
        report = self.report()
        report["reflow_page_count"] = 3
        self.audit.write_bytes(encode(report))
        with self.assertRaisesRegex(ValueError, "reflow output page count"):
            visual(*self.args, self.dest, self.audit)
        self.assertFalse(self.dest.exists())
        report["reflow_page_count"] = 2
        self.audit.write_bytes(encode(report))
        self.assertEqual(visual(*self.args, self.dest, self.audit)["status"], "needs_visual_review")

    def test_visual_label_must_keep_subscript_signs(self):
        row = next(r for r in self.rows if r["id"] == "x")
        row["text"] = "This direction₊"
        pristine = self.dest
        for i, bad in enumerate(("Hướng này₋", "Hướng này")):
            with self.subTest(translation=bad):
                self.dest = pristine.with_name(f"subscript-result-{i}")
                self.values["x"] = bad
                self.save()
                self.rejects(self.prepare(f"subscript-{i}"), "changed visual marks")
        self.dest = pristine
        self.values["x"] = "Hướng này₊"
        self.save()
        self.assertEqual(self.submit(self.prepare("subscript-same"))["status"],
                         "visual_evidence_recorded")

    def test_valid_decomposed_standalone_unit_alias(self):
        for uid in ("x", "t_rows-r1c2"):
            row = next(r for r in self.rows if r["id"] == uid)
            row["text"] = "Time (min)"
            self.values[uid] = unicodedata.normalize("NFD", "Thời gian (phút)")
        self.save()
        self.assertEqual(self.submit(self.prepare("normalized-unit"))["status"],
                         "visual_evidence_recorded")
