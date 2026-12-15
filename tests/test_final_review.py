"""Neutral paper fixtures. Simulated checklists never represent real review."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from booktranslate.final_review import _attest, _form, _pages, _signals
from booktranslate.import_gmhs import import_batch
from booktranslate.storage import decode, digest
from tests import test_page_compose as table
from tests import test_tier2_pages as tier2
from tests import test_vector_proofs as vector
from tests.test_proof_bundle import cli, save


def decisions(role, form):
    return dict(form, reviewer=role + " Reviewer", checks=dict.fromkeys(form["checks"], True))


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        item = dict(id="sheet", original=1, reflow=2)
        self.scope = dict(prepared_by="Maker", pages=[dict(source_page=8, printed=3, items=[item])],
                          outputs=dict(original="a"*64, reflow="b"*64), glossary_sha256="c"*64)

    def reviews(self, edit=None):
        result = {}
        for role in ("content", "appearance"):
            path = self.root / (role + ".json")
            form = decisions(role, _form(self.scope, role))
            if edit and role == "appearance":
                edit(form)
            result[role] = path, save(path, form)
        return result

    def test_both_scoped_named_reviewers_required(self):
        for bad in ("M A K E R", "ＣＯＮＴＥＮＴ-reviewer", "", "Auto", "--", "1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                _attest(self.scope, self.reviews(lambda f: f.update(reviewer=bad)))
        with self.assertRaises(ValueError):
            _attest(self.scope, {"content": self.reviews()["content"]})
        reviews = self.reviews()
        reviews["content"] = reviews["appearance"]
        with self.assertRaises(ValueError):
            _attest(self.scope, reviews)
        reviews = self.reviews()
        path = reviews["content"][0]
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "SHA"):
            _attest(self.scope, reviews)

    def test_no_scope_replacement_or_partial_attestation_even_with_new_pin(self):
        for edit in (lambda f: f.update(unresolved=["hold"]), lambda f: f.update(approve=True),
                     lambda f: f.update(schema=True), lambda f: f.update(role="content"),
                     lambda f: f.update(scope=dict(f["scope"], glossary_sha256="d"*64)),
                     lambda f: f.update(scope=dict(f["scope"], pages=[])),
                     lambda f: f.update(scope=dict(f["scope"], outputs={})),
                     lambda f: f["checks"].update(signs_and_values=1),
                     lambda f: f["checks"].update(units_and_powers=False),
                     lambda f: f["checks"].pop("source:8"),
                     lambda f: f["checks"].pop("original:page:1"),
                     lambda f: f["checks"].pop("reflow:item:sheet")):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                _attest(self.scope, self.reviews(edit))

    def test_unknown_and_untyped_printed_pages_hold(self):
        for printed in (None, True, 0, 3.0):
            self.scope["pages"][0]["printed"] = printed
            with self.assertRaisesRegex(ValueError, "printed pages"):
                _pages(self.scope, None, None, None, {"original": 1}, None, [])

    def test_normalized_signs_and_unit_anchors(self):
        _signals("−2.5 cm ↑", "-2,5 cm ↑")
        _signals("X ≤ Y", "X <= Y")
        with self.assertRaises(ValueError):
            _signals("X₂", "X2")
        for changed in ("2.5 cm ↑", "−2.5 mm ↑", "−2.5 cm ↓", "↑ −2.5 cm", "−2.5 cm² ↑"):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                _signals("−2.5 cm ↑", changed)


@unittest.skipUnless(table.FONT.is_file() and all(find_spec(k) for k in
                     ("PIL", "pypdf", "reportlab", "pypdfium2")), "local PDF tools and font")
class ActualPairs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def check(self, kind, pair, args, counts, expected_items):
        options = [kind]
        if "project" in args:
            options.append(args.pop("project"))
        for key, value in args.items():
            options.extend(["--" + key.replace("_", "-"), str(value)])
        options.extend(["--proofs", pair])

        def invoke(out, *more, code=0):
            return cli(*options, "--out", self.root/out, *more,
                       module="booktranslate.final_review", code=code)

        self.assertEqual(invoke("forms")["status"], "needs_independent_technical_reviews")
        pins = []
        for role in ("content", "appearance"):
            form = decode((self.root/"forms"/(role + ".json")).read_bytes())
            self.assertFalse(any(form["checks"].values()))
            self.assertEqual(form["scope"]["page_counts"], counts)
            self.assertEqual(sum(len(p["items"]) for p in form["scope"]["pages"]), expected_items)
            signed = self.root / (role + ".json")
            pins.extend(["--"+role, signed, "--"+role+"-pin", save(signed, decisions(role, form))])
        invoke("held", *pins[:4], code=2)
        self.assertEqual(invoke("result", *pins)["status"], "technical_evidence_recorded")
        output, = (self.root/"result").iterdir()
        self.assertEqual(output.name, "technical-receipt.json")
        receipt = decode(output.read_bytes())
        self.assertFalse(any(receipt[k] for k in
                         ("authorizes_v1", "book_approved", "clinical_approval", "identity_authenticated")))
        self.assertTrue(receipt["requires_explicit_private_handoff"])
        folder = pair/"proofs" if kind == "vector" else pair
        for mode in ("original", "reflow"):
            pdf = (folder/(mode + ".pdf")).read_bytes()
            self.assertEqual(receipt["scope"]["outputs"][mode], digest(pdf))
        files = {"table": ["original.pdf", "reflow.pdf", "composition-audit.json"],
                 "tier2": ["tier2-pages-audit.json"], "hybrid": ["hybrid-pages-audit.json"],
                 "vector": ["summary.json"]}
        for name in files[kind]:
            file = pair/name
            old = file.read_bytes()
            file.write_bytes(old+b" ")
            invoke("held", *pins, code=2)
            file.write_bytes(old)
        if kind == "hybrid":
            audit = pair/"hybrid-pages-audit.json"
            scope = receipt["scope"]
            visuals = scope["hybrid_visuals"]
            self.assertEqual(visuals["ordered_figures"], ["model", "plot"])
            self.assertEqual(visuals["side_key_ids"], ["length", "line"])
            for mode in ("original", "reflow"):
                self.assertEqual(set(visuals["placements"][mode]["art"]), {"model", "plot"})
                self.assertEqual(visuals["placements"][mode]["page"], 1)
            self.assertEqual(scope["pages"][0]["printed"], 12)
            self.assertEqual({i["id"] for i in scope["pages"][0]["items"]},
                             {"model", "model-label-1", "model-label-2", "model-label-3",
                              "read", "plot", "length", "line"})
            # Forging a candidate's output hash cannot reuse existing reviews or mint new forms.
            proof = pair/"reflow.pdf"
            old, prior = proof.read_bytes(), audit.read_bytes()
            proof.write_bytes((pair/"original.pdf").read_bytes())
            forged = decode(prior)
            forged["outputs"]["reflow.pdf"] = digest(proof.read_bytes())
            save(audit, forged)
            invoke("held", code=2)
            proof.write_bytes(old)
            audit.write_bytes(prior)
        if kind == "table":
            # Re-pinning a substituted PDF in its own audit cannot mint new forms.
            file, audit = pair/"original.pdf", pair/"composition-audit.json"
            old, prior = file.read_bytes(), audit.read_bytes()
            file.write_bytes((pair/"reflow.pdf").read_bytes())
            altered = decode(prior)
            altered["outputs"]["original.pdf"] = digest(file.read_bytes())
            save(audit, altered)
            invoke("held", code=2)
            file.write_bytes(old)
            audit.write_bytes(prior)
            args["glossary"].write_bytes(b"updated")
        else:
            args["batch"].write_bytes(b"{}")
        invoke("held", *pins, code=2)
        self.assertFalse((self.root/"held").exists())

    def test_rotated_merged_and_true_blanks(self):
        fixture = table.PageComposition()
        self.addCleanup(fixture.doCleanups)
        fixture.setup_case(blank_big=True)
        table.assemble(fixture.paths, 260, fixture.out, fixture.scope, fixture.pin)
        args = dict(fixture.paths, reflow_top=260, scope=fixture.scope, expected=fixture.pin)
        self.check("table", fixture.out, args, dict(original=1, reflow=1), 90)

    def test_tier2_preserved_art_and_key(self):
        args = tier2.prepare(self.root)
        tier2.build(**args)
        pair = args.pop("out")
        self.check("tier2", pair, dict(args, batch=self.root/"batch.json",
                   source_layout=self.root/"layout.json"), dict(original=2, reflow=2), 5)

    def test_hybrid_both_plates_and_full_bilingual_key(self):
        from booktranslate.hybrid_pages import build
        from tests.test_hybrid_pages import neutral

        args = neutral(self.root)
        build(**args)
        pair = args.pop("out")
        self.check("hybrid", pair, dict(args, batch=self.root/"batch.json",
                   source_layout=self.root/"layout.json"), dict(original=1, reflow=1), 8)

    def test_vector_full_pair_and_pinned_summary(self):
        # Re-import the real synthetic source with a known printed locator.
        paper = vector.paper

        def numbered(root, *args):
            project, pdf = paper(root, *args)
            batch, layout = root/"batch.json", root/"layout.json"
            data = decode(layout.read_bytes())
            data["pages"][0]["book_page"] = 1
            save(layout, data)
            save(batch, dict(decode(batch.read_bytes()), book_pages=[1]))
            job = root/"numbered"
            import_batch(batch, layout, root/"images", job, "paper", "c2", "Giấy")
            rules = "glossary_rules.json"
            (job/rules).write_bytes((project.parent/rules).read_bytes())
            return job/"project.json", pdf

        with patch.object(vector, "paper", numbered):
            args = vector.setup_pair(self.root)
        pair = self.root/"pair"
        vector.build(**args, out=pair)
        args.update(coverage=args.pop("scope"), font=args.pop("fonts")["normal"],
                    batch=self.root/"batch.json", source_layout=self.root/"layout.json")
        self.check("vector", pair, args, dict(original=1, reflow=1), 4)
