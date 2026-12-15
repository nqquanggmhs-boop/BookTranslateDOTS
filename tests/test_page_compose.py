"""Combine only generated paper fixtures, through the actual offline proof producers."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from booktranslate import label_masks
from booktranslate.import_gmhs import import_batch
from booktranslate.page_compose import assemble, main, partition
from booktranslate.pipeline import assess
from booktranslate.proof_bundle import build, coverage
from booktranslate.storage import decode, digest, encode
from booktranslate.source_crop import capture
from booktranslate.table_geometry import inspect_table
from booktranslate.table_proofs import prepare, make_proofs
from tests.test_label_masks import make_project, objects, FONT
from tests.test_table_geometry import paper
from tests.test_proof_bundle import save


class PartitionOnly(unittest.TestCase):
    """Standard-library checks for the CLI's exact original-source partition."""

    def inputs(self, order=("caption","title","rows","foot")):
        b,l,grid = paper()
        page = l["pages"][0]
        old = b["units"]
        ids = {k:v for k,v in zip(("title","rows","foot"),old,strict=True)}
        ids["caption"] = dict(uid="heading",kind="paragraph",page=3,en="Paper shape",
                               vi="Hình giấy")
        b["units"] = [ids[k] for k in order]
        b["units_count"] = len(b["units"])
        page["regions"].insert(0,dict(id="heading",kind="paragraph",bbox=[30,10,340,28]))
        br,lr = encode(b),encode(l)
        grid.update(batch_sha256=digest(br),layout_sha256=digest(lr))
        return br,lr,inspect_table(br,lr,encode(grid),b'{"traps":[{"hard_forbidden":["unexpected content"]}]}')

    def test_leaves_non_table_source_and_folio_exactly_once(self):
        b,l = map(decode, partition(*self.inputs()))
        self.assertEqual([v["uid"] for v in b["units"]],["heading"])
        self.assertEqual([v["id"] for v in l["pages"][0]["regions"]],["heading"])
        self.assertEqual((b["pages_1based"],b["book_pages"],b["units_count"]),([3],[8],1))
        self.assertEqual(l["pages"][0]["book_page"],8)

    def test_out_of_order_table_or_changed_source_is_held(self):
        for order in [("caption","rows","title","foot"),("title","rows","caption","foot")]:
            # The first case puts the title and rows in the wrong reading order.
            with self.subTest(order=order), self.assertRaisesRegex(ValueError,"reordered or interleaved"):
                partition(*self.inputs(order))
        batch,layout,g = self.inputs()
        with self.assertRaisesRegex(ValueError,"full layout"):
            partition(batch,layout+b"\n",g)


@unittest.skipUnless(FONT.is_file() and all(find_spec(k) for k in
    ("PIL", "reportlab", "pypdf", "pypdfium2")), "local PDF and image dependencies")
class PageComposition(unittest.TestCase):
    def setup_case(self, tall=False, blank_big=False):
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name).resolve()
        neutral = root / "figure-fixture"
        neutral.mkdir()
        source = make_project(neutral)
        batch, layout = objects()
        if blank_big:
            from tests.test_table_blank_anchors import PARTS, long_grid
            b,l,grid = long_grid()
            width, baseline = 620, 1020
        else:
            b,l,grid = paper()
            PARTS = {"title":{"bbox":[30,30,340,49],"rotated":0},
                     "foot":{"bbox":[30,355,340,379],"rotated":0}}
            width, baseline = 400, 580
        p = layout["pages"][0]
        extra = 400 if tall else 0
        height = baseline + extra
        p["regions"][0].update(bbox=[10,140+extra,250,166+extra],
                               graphic_bbox=[10,10,250,130+extra])
        p.update(book_page=8, width=width, height=height)
        layout.update(chapter_slug=b["chapter_slug"], chapter_number=b["chapter_number"])
        batch.update(chapter_slug=b["chapter_slug"], chapter_number=b["chapter_number"],
                     book_pages=[8], units_count=4, units=batch["units"] + b["units"])
        for part in batch["units"]:
            part["page"] = 8
        region = l["pages"][0]["regions"][0]
        def shift(box):
            return [v + (180+extra if i%2 else 0) for i, v in enumerate(box)]
        region["bbox"], region["body_bbox"] = (shift(region[k]) for k in ("bbox", "body_bbox"))
        p["regions"].append(region)
        grid.update(page=8, batch_sha256=digest(encode(batch)), layout_sha256=digest(encode(layout)))
        rules = (source.parent / "glossary_rules.json").read_bytes()
        g = inspect_table(encode(batch), encode(layout), encode(grid), rules)
        paths = {}
        for k, v in dict(batch=encode(batch), layout=encode(layout), geometry=encode(g),
                         grid=encode(grid), rules=rules, glossary=b"Paper = giay\n",
                         parts=encode({k:dict(bbox=shift(v["bbox"]),rotated=v["rotated"])
                                       for k,v in PARTS.items()})).items():
            paths[k] = root / k
            paths[k].write_bytes(v)
        paths["source_pdf"] = root / "source.pdf"
        canvas = Canvas(str(paths["source_pdf"]), pagesize=(width,height), invariant=1)
        for _ in range(7):
            canvas.showPage()
        # Source really has the surrounding caption and art on the declared eighth
        # page, plus all table parts and measured grid. Nothing private in the source.
        canvas.drawImage(ImageReader(neutral/"images/model.png"), 10, height-130, 240, 120)
        canvas.drawString(10,height-155-extra, "A paper model.")
        for item in g["cells"]:
            x,y,r,btm = item["bbox"]
            canvas.rect(x, height-btm, r-x, btm-y)
            canvas.saveState()
            canvas.translate(r-7, height-btm+3)
            canvas.rotate(90)
            if not item.get("blank"):
                canvas.drawString(0,0,item["text"])
            canvas.restoreState()
        for role,text in (("title","Paper size"),("foot","Before cutting")):
            box = shift(PARTS[role]["bbox"])
            canvas.drawString(box[0]+2,height-box[3]+3,text)
        canvas.save()
        pdf = paths["source_pdf"].read_bytes()
        plate, plate_receipt = capture(pdf, digest(pdf), 8, [10,10,250,130+extra], 360)
        (neutral/"images/model.png").write_bytes(plate)
        paths["plate_sources"] = root/"plate-sources.json"
        save(paths["plate_sources"], dict(schema=1, figures={"model":plate_receipt}))
        stripped = root / "stripped"
        main(["--partition-only", "--batch", str(paths["batch"]), "--layout", str(paths["layout"]),
              "--geometry", str(paths["geometry"]), "--out", str(stripped)])
        projected = partition(encode(batch), encode(layout), g)
        self.assertEqual(projected[0], (stripped / "surrounding-batch.json").read_bytes())
        self.assertEqual(projected[1], (stripped / "surrounding-layout.json").read_bytes())
        job = root / "job"
        import_batch(stripped/"surrounding-batch.json", stripped/"surrounding-layout.json",
                     neutral/"images", job, "fixture", "c8", "Mẫu giấy")
        (job/"GLOSSARY.md").write_bytes(paths["glossary"].read_bytes())
        (job/"glossary_rules.json").write_bytes(rules)
        project = job / "project.json"
        run = assess(project)
        plan = dict(schema=1, fingerprint=run.report["fingerprint"],
                    pages=decode((job/"gmhs-visual.json").read_bytes())["pages"])
        paths["base_plan"] = root / "plan.json"
        layout_pin = save(paths["base_plan"], plan)
        paths["base_scope"] = root / "scope.json"
        scope_pin = save(paths["base_scope"], dict(inventory=coverage(run, project, plan),
            prepared_by="maker", reviewer="scope", checked_against_source=True, checked_glossary=True))
        figure = root / "model"
        preview, checked = figure/"preview", figure/"checked"
        preview.mkdir(parents=True)
        checked.mkdir()
        images, form = label_masks.preview(project, "model", FONT)
        for k, v in images.items():
            (preview/k).write_bytes(v)
        for label in form["labels"].values():
            label.update(ink_only=True, direction_and_text_checked=True)
        form.update(prepared_by="maker", reviewer="mask")
        review = figure / "review.json"
        save(review, form)
        receipt = label_masks.check(images, form, preview, review)
        self.mask_before = images["original.png"]
        self.mask_after = images["candidate.png"]
        self.assertEqual([p["ccw"] for p in form["labels"].values()], [90,270,0])
        label_index = root/"label-index.json"
        label_pin = save(label_index, dict(schema=1, coverage_sha256=scope_pin,
            layout_sha256=layout_pin, receipts={"model": save(checked/"mask-receipt.json", receipt)}))
        output = root/"base"
        self.assertEqual(build(project, paths["base_plan"], {"normal": FONT}, output,
            paths["base_scope"], scope_pin, label_reviews=label_index, label_pin=label_pin)["status"],
            "needs_independent_reviews")
        paths.update(base_summary=output/"summary.json", base_audit=output/"proofs/layout-audit.json",
                     base_original=output/"proofs/original.pdf", base_reflow=output/"proofs/reflow.pdf")
        request = prepare(*(paths[k] for k in ("batch","layout","grid","rules","glossary","geometry",
                                                "parts")), FONT)
        table_form = request[-1]
        table_form.update(prepared_by="maker", reviewer="table", checked_source_and_glossary=True,
                          checked=dict.fromkeys(table_form["checked"], True))
        paths["table_review"] = root/"table-review.json"
        table_pin = save(paths["table_review"], table_form)
        for name, v in make_proofs(request, paths["table_review"], table_pin).items():
            paths[name.replace(".pdf","").replace(".json","").replace("-","_")] = root/name
            (root/name).write_bytes(v)
        paths["table_parts"] = paths.pop("parts")
        paths["font"] = FONT
        paths.update(base_project=project, base_label_index=label_index)
        self.paths = paths
        self.out, self.scope = root / "union", root / "signed-union.json"
        if tall:
            return
        self.assertEqual(assemble(paths, 260, root/"plan"), "needs_source_reconciliation")
        self.form = decode((root/"plan/composition-scope.json").read_bytes())
        self.form.update(prepared_by="maker", reviewer="source map", checked_against_full_source=True)
        self.pin = save(self.scope, self.form)

    def test_two_full_page_pdfs_keep_measured_rotation_and_art(self):
        from PIL import Image
        from pypdf import PdfReader
        self.setup_case()
        args = [s for k, p in self.paths.items() for s in ("--"+k.replace("_","-"), str(p))]
        rv = main([*args, "--reflow-top", "260", "--out", str(self.out), "--scope",
                   str(self.scope), "--expected", self.pin])
        self.assertEqual(rv, 0)
        audit = decode((self.out/"composition-audit.json").read_bytes())
        self.assertEqual(audit["status"], "needs_combined_visual_review")
        self.assertEqual(audit["source"]["physical_rotation"], 90)
        self.assertFalse(audit["authorizes_v1"])
        self.assertEqual(audit["source"]["source_pdf_page"], 8)
        for mode, angle in (("original",[0,1,-1,0]), ("reflow",[1,0,0,1])):
            raw = (self.out/(mode+".pdf")).read_bytes()
            self.assertEqual(digest(raw), audit["outputs"][mode+".pdf"])
            proof = PdfReader(BytesIO(raw), strict=True)
            page, = proof.pages
            text = page.extract_text()
            for item in ("−2 cm","1,5 cm","Khổ giấy","Mô hình giấy."):
                self.assertEqual(text.count(item), 1)
            self.assertIn(angle, [op[0][:4] for op in page.get_contents().operations if op[1] == b"cm"])
            pic, = page.images
            self.assertEqual(pic.image.tobytes(), Image.open(BytesIO(self.mask_after)).tobytes())
        self.assertFalse((self.out/"v1").exists())

    def test_cannot_repin_replaced_proof_and_own_audit(self):
        from reportlab.pdfgen.canvas import Canvas

        self.setup_case()
        for mode, altered, metadata, reversed_field, dimensions in (
            ("reflow","base_reflow","base_summary","reflow_sha256",(595,842)),
            ("original","table_original","table_audit","pdf_sha256",(400,580)),
        ):
            file, sidecar = (self.paths[k] for k in (altered,metadata))
            start, evidence = file.read_bytes(), sidecar.read_bytes()
            buffer = BytesIO()
            canvas = Canvas(buffer,pagesize=dimensions,invariant=1)
            canvas.drawString(44,250,"OLD 99 cm")
            canvas.showPage()
            canvas.save()
            file.write_bytes(buffer.getvalue())
            forged = decode(evidence)
            if altered.startswith("base"):
                forged[reversed_field] = digest(buffer.getvalue())
                reason = "stale surrounding proof"
            else:
                forged[mode][reversed_field] = digest(buffer.getvalue())
                reason = "stale table proof"
            save(sidecar, forged)
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError,reason):
                assemble(self.paths,260,self.out)
            self.assertFalse(self.out.exists())
            if altered.startswith("base"):
                # Strong case: repin BOTH existing receipts, and reproduce the metadata,
                # but a one-line fake contains none of the producer's known figure.
                from pypdf import PdfReader
                old_doc = PdfReader(BytesIO(start), strict=True)
                meta = old_doc.metadata
                original_audit = self.paths["base_audit"].read_bytes()
                forged_audit = decode(original_audit)
                b = BytesIO()
                c = Canvas(b,pagesize=dimensions,invariant=1)
                c.setTitle(meta.title)
                c.setSubject(meta.subject)
                c.setKeywords(meta.keywords)
                c.drawString(44,250,"OLD 99 cm")
                c.showPage()
                c.save()
                file.write_bytes(b.getvalue())
                forged["reflow_sha256"] = forged_audit["reflow_sha256"] = digest(b.getvalue())
                forged["audit_sha256"] = save(self.paths["base_audit"],forged_audit)
                save(sidecar,forged)
                with self.assertRaisesRegex(ValueError,"differs from reproducible base producer"):
                    assemble(self.paths,260,self.out)
                self.assertFalse(self.out.exists())
                self.paths["base_audit"].write_bytes(original_audit)
            file.write_bytes(start)
            sidecar.write_bytes(evidence)

    def test_sixteen_rows_and_explicit_blanks_preserve_both_full_pages(self):
        from pypdf import PdfReader
        from booktranslate.page_compose import _render
        from PIL import Image, ImageChops
        self.setup_case(blank_big=True)
        g = decode(self.paths["geometry"].read_bytes())
        self.assertEqual(len(g["slots"]),17)  # measured header + 16 real data rows
        self.assertTrue(all(len(row)==5 for row in g["slots"]))
        self.assertEqual(len(g["cells"]),84)
        self.assertEqual(assemble(self.paths,260,self.out,self.scope,self.pin),
                         "needs_combined_visual_review")
        audit = decode((self.out/"composition-audit.json").read_bytes())["source"]
        table = decode(self.paths["table_audit"].read_bytes())
        for mode in ("original","reflow"):
            pdf = (self.out/(mode+".pdf")).read_bytes()
            page, = PdfReader(BytesIO(pdf),strict=True).pages
            self.assertEqual(page.extract_text().count("−2 cm"),1)
            ink = _render(pdf,0)
            try:
                dy = 0 if mode=="original" else audit["reflow_target"][1]-audit["reflow_clip"][1]
                for cell in g["cells"]:
                    if not cell.get("blank"):
                        continue
                    p = table[mode]["positions"][cell["id"]]
                    self.assertEqual((p["lines"],p["font_pt"]),(0,None))
                    l,t,r,b = p["bbox"]
                    # Avoid the measured border and its renderer antialias samples.
                    # The entire central cell must remain blank, with no fake glyph.
                    crop = (int((l+3)*2), int((t+dy+3)*2), int((r-3)*2),int((b+dy-3)*2))
                    self.assertGreater(crop[2],crop[0])
                    self.assertGreater(crop[3],crop[1])
                    interior = ink.crop(crop)
                    self.assertIsNone(ImageChops.difference(interior,
                        Image.new("RGB",interior.size,"white")).getbbox())
            finally:
                ink.close()
        with self.assertRaisesRegex(ValueError,"no room for unscaled reflow"):
            assemble(self.paths,580,self.root/"held")
        self.assertFalse((self.root/"held").exists())

    def test_long_white_figure_keeps_semantic_reservation(self):
        self.setup_case(tall=True)
        with self.assertRaisesRegex(ValueError, "after actual reflow content"):
            assemble(self.paths, 205, self.out)
        self.assertFalse(self.out.exists())

    def test_holds_overlap_changed_source_and_forged_inventory(self):
        self.setup_case()
        # Fresh independent signature does not allow drawing table over existing content.
        root = self.root
        with self.assertRaisesRegex(ValueError, "after actual reflow content"):
            assemble(self.paths, 52, root/"overlap-plan")
        self.assertFalse((root/"overlap-plan").exists())
        self.assertFalse(self.out.exists())
        save(self.scope, self.form)
        p = self.paths["source_pdf"]
        old = p.read_bytes()
        p.write_bytes(old+b"\n")
        with self.assertRaisesRegex(ValueError, "source PDF SHA differs"):
            assemble(self.paths, 260, self.out, self.scope, self.pin)
        self.assertFalse(self.out.exists())
        p.write_bytes(old)
        p = self.paths["base_scope"]
        doc = decode(p.read_bytes())
        doc["inventory"]["source_layout_sha256"] = self.form["scope"]["files"]["layout"]
        save(p,doc)
        with self.assertRaisesRegex(ValueError, "exact remaining source projection"):
            assemble(self.paths, 260, self.out, self.scope, self.pin)
        self.assertFalse(self.out.exists())
