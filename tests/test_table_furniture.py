"""Hand-drawn synthetic chart. No book content or real links."""
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import shutil
from importlib.util import find_spec
import subprocess
import sys
import unittest
from unittest.mock import patch

from booktranslate import table_furniture as sheets, table_links, table_proofs
from booktranslate.table_geometry import inspect_table
from booktranslate.storage import decode, digest, encode
from tests import test_table_inline as plain
from tests.test_table_geometry import inputs, paper
from tests import test_table_proofs as basic


def chart():
    batch, layout, grid = paper()
    page = layout["pages"][0]
    page.update(width=612, height=783)
    title, data, foot = batch["units"]
    title.update(en="Paper chart", vi="Bảng giấy")
    foot.update(en="<sup>a</sup> Yellow; <sup>b</sup> Blue.", vi="<sup>a</sup> Vàng; <sup>b</sup> Xanh.")
    head = ["<i>Paper</i>"] + [letter + "<sup>" + note + "</sup>" for letter, note in zip("WXYZ", "aaab")]
    body = [["<i>Fold</i>", *["✓" if r < n else "" for n in (12, 5, 3, 2)], "", "", "", "B"]
            for r in range(16)]
    for r in range(3):
        body[r][5] = "A"
    en = [[*head, *"EFGH"], *body]
    vi = [[("<i>Nếp</i>" if i else "<i>Giấy</i>"), *row[1:]] for i, row in enumerate(en)]
    data.update(rows_en=en, rows_vi=vi)
    page["regions"][0].update(rows_en=en, cell_colspans=[], cell_rowspans=[],
        bbox=[48, 59.499985, 527.354004, 741], body_bbox=[67, 62, 475, 737],
        title_en=title["en"], footnote_en=foot["en"])
    grid.update(x_edges=list(range(0, 676, 75)), y_edges=list(range(0, 409, 24)),
                blank_anchors=[[r, c] for r, row in enumerate(en) for c, s in enumerate(row) if not s])
    return batch, layout, grid


def sheet(fault=None):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase.pdfmetrics import registerFont
    from reportlab.pdfbase.ttfonts import TTFont
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject as A, DecodedStreamObject, DictionaryObject as D,
                               FloatObject, NameObject as N, NumberObject as I, NullObject,
                               TextStringObject as T)

    buf = BytesIO()
    c = Canvas(buf, pagesize=(612, 783), invariant=1)
    c.showPage()
    c.showPage()
    registerFont(TTFont("ProofNormal", str(plain.NORMAL)))
    registerFont(TTFont("ProofItalic", str(plain.ITALIC)))
    c.setFont("ProofItalic" if fault == "font" else "ProofNormal", 10)
    if fault == "clip":
        clip = c.beginPath()
        clip.rect(0, 0, 123, 783)
        c.clipPath(clip, stroke=0, fill=0)
    c.setFillColorRGB(.2, .2, .4)
    if fault == "order":
        c.setStrokeColorRGB(.2, .4, .6)
        c.line(67, 46, 67, 346)
    c.drawString(52, 753, "PAPER | SAMPLE")
    if fault != "missing":
        c.drawString(599 if fault == "space" else 530, 753, "7" if fault == "folio" else "8")
    if fault == "prose":
        c.drawString(52, 25, "Extra")
    if fault == "object":
        c.beginForm("Mark")
        c.drawString(20, 20, "X")
        c.endForm()
        c.doForm("Mark")
    if fault == "outside":
        c.setFillColorRGB(1, 1, 1)
        c.rect(52, 30, 20, 3, stroke=0, fill=1)
    for r in range(17):
        for j in range(9):
            c.setFillColorRGB(*((.8, .9, 1) if r == 0 else (1, 1, 1) if r%2 else (.9, 1, 1)))
            if (r, j) == (7, 4) and fault == "neighbor":
                c.rect(67+r*24+1, 46+j*75, 24, 75, stroke=0, fill=1)
            elif (r, j) != (1, 3) or fault != "fill":
                c.rect(67+r*24, 46+j*75, 24, 75, stroke=0, fill=1)
    c.setStrokeColorRGB(.2, .4, .6)
    c.setLineWidth(1)
    if fault == "duplicate":
        c.line(67, 46, 67, 346)
    for r in range(18):
        x = 67+r*24
        c.line(x, 46, x, 346)
        c.line(x, 346, x, 721)
    for j in range(10):
        y = 46+j*75
        if j < 5:
            c.line(67, y, 187, y)
            c.line(187, y, 307, y)
        else:
            c.line(67, y, 307, y)
        if j != 7 or fault != "stroke":
            c.line(307, y, 475, y)

    c.setFillColorRGB(0, 0, 0)
    c.saveState()
    c.translate(0, 46)
    c.rotate(90)
    def put(x, y, t, pt=9, italic=False):
        c.setFont("ProofItalic" if italic else "ProofNormal", pt)
        if t == "B" and y == 107:
            if fault == "ocr":
                c.drawString(x, -y, t, mode=3)
                return
            if fault == "alpha":
                c.saveState()
                c.setFillAlpha(0)
                c.drawString(x, -y, t)
                c.restoreState()
                return
            if fault == "body-font":
                c.setFont("ProofItalic", pt)
        c.drawString(x, -y, t)
    if fault == "title-overlap":
        put(5, 60, "Paper")
        put(28, 60, "chart")
    else:
        put(5, 60, "Paper chart")
    records = list(enumerate(chart()[0]["units"][1]["rows_en"]))
    if fault == "reading":
        records[3], records[4] = records[4], records[3]
    for r, row in records:
        for j, value in enumerate(row):
            if value:
                put(75*j+5, 83+24*r, value[3:-4] if j == 0 else value.split("<")[0], italic=j == 0)
                if "<sup>" in value:
                    put(75*j+16, 80, "a" if j < 4 else "b", 7)
    put(5, 491, "a", 7)
    put(12, 495, "Yellow;")
    put(52, 491, "b", 7)
    put(59, 495, "Blue.")
    c.restoreState()
    c.save()
    doc = PdfWriter(clone_from=BytesIO(buf.getvalue()))
    page = doc.pages[2]
    refs = page[N("/Annots")] = A()
    names = {"Sheet.Local:1#A": "a", "Sheet.Local:1#B": "b"}
    for key in names:
        xyz = A([page.indirect_reference, N("/XYZ"), I(33), I(54), NullObject()])
        doc.add_named_destination_array(T(key), xyz)
    for j, mark in enumerate("aaab", 1):
        y = 46+j*75+16
        form = DecodedStreamObject()
        form.set_data(b"")
        form.update({N("/BBox"): A(map(I, [74, y, 81, y+5])), N("/FormType"): I(1),
                     N("/Resources"): D(), N("/Subtype"): N("/Form"), N("/Type"): N("/XObject")})
        ann = D({N("/Type"): N("/Annot"), N("/Subtype"): N("/Link"),
                 N("/Rect"): A(map(I, [74, y+5, 81, y])), N("/Border"): A(map(I, [0, 0, 0])),
                 N("/P"): page.indirect_reference, N("/H"): N("/N"), N("/Contents"): T(mark+" "),
                 N("/A"): D({N("/S"): N("/GoTo"), N("/D"): T(list(names)[int(mark == "b")])}),
                 N("/BS"): D({N("/S"): N("/S"), N("/Type"): N("/Border"), N("/W"): I(0)}),
                 N("/AP"): D({N("/N"): doc._add_object(form.flate_encode())})})
        if j == 1:
            edge = FloatObject(91.151 if fault == "boundary" else 91.135)
            ann[N("/Rect")][2] = edge
            ann[N("/AP")]["/N"]["/BBox"][2] = edge
        refs.append(doc._add_object(ann))
    buf = BytesIO()
    doc.write(buf)
    return buf.getvalue(), names


PARTS = {"title": {"bbox": [48, 60, 64, 738], "rotated": 90},
         "foot": {"bbox": [479, 60, 527, 738], "rotated": 90}}


class Grid(unittest.TestCase):
    def test_shared_corners_and_edges_before_after_reflow(self):
        table = inspect_table(*inputs(*chart()))
        rows = table_proofs._items(table, PARTS)
        vertices, edges, cells = sheets._grid(rows)
        self.assertEqual(vertices[(0, 0)], (67, 737))
        self.assertEqual(vertices[(9, 17)], (475, 62))
        self.assertEqual((len(edges), len(cells)), (332, 153))
        self.assertEqual(sum(bool(item.get("blank")) for item in rows), 87)
        self.assertEqual(sum(item["text"] == "✓" for item in rows), 22)
        self.assertEqual(sum(item["text"].count("<sup>") for item in rows), 6)
        self.assertEqual(sum(item["text"].count("<i>") for item in rows), 17)
        _, placement = table_proofs._plan(table, rows, "reflow")
        upright = [dict(row, bbox=box, rotated=angle) for row, (box, angle) in zip(rows, placement)]
        points, new_edges, new_cells = sheets._grid(upright)
        self.assertAlmostEqual(points[(0, 0)][0], 44)
        self.assertAlmostEqual(points[(0, 0)][1], 94)
        self.assertEqual((edges, cells.keys()), (new_edges, new_cells.keys()))
        upright[1].update(rowspan=2)
        with self.assertRaisesRegex(ValueError, "merged"):
            sheets._grid(upright)


@unittest.skipIf(getattr(plain.InlinePDF, "__unittest_skip__", False) or not find_spec("pymupdf"),
                 "optional PDF stack, fonts and independent MuPDF marker readback")
class Furniture(unittest.TestCase):
    def setup(self, fault=None):
        basic.TableProofTests.setup_case(self, chart(), PARTS)
        src, names = sheet(fault)
        (self.root/"source").write_bytes(src)
        (self.root/"font").write_bytes(plain.NORMAL.read_bytes())
        (self.root/"italic").write_bytes(plain.ITALIC.read_bytes())
        (self.root/"map").write_bytes(encode(dict(schema=1, source_pdf_sha256=digest(src),
              source_page=3, landing_pdf_pt=[33, 54], names=names)))
        self.argv.extend(["--italic", str(self.root/"italic"), "--source-pdf", str(self.root/"source"),
                          "--source-sha256", digest(src), "--shared-note-map", str(self.root/"map")])

    def run_case(self, out, extra=(), expect=0):
        target = self.root/out
        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            code = sheets.main([*self.argv, *extra, "--out", str(target)])
        self.assertEqual(code, expect, stderr.getvalue())
        if expect:
            self.assertFalse(target.exists())
        return stderr.getvalue()

    def signed(self):
        self.run_case("unsigned")
        root = self.root/"unsigned"
        self.assertEqual([p.name for p in root.iterdir()], ["sheet-review.json"])
        form = decode((root/"sheet-review.json").read_bytes())
        self.assertFalse(any(form["checked"].values()))
        form.update(prepared_by="paper", reviewer="reader", checked_source_and_glossary=True,
                    checked=dict.fromkeys(form["checked"], True))
        return form

    pin = basic.TableProofTests.pin

    def test_sheet_cli_source_and_upright_with_live_internal_links(self):
        from pypdf import PdfReader
        from pypdfium2 import raw as k
        import pypdfium2 as engine

        self.setup()
        form = self.signed()
        args = self.pin(form)
        out = self.root/"pair"
        subprocess.run([sys.executable, "-B", "-m", "booktranslate.table_furniture",
                        *self.argv, *args, "--out", str(out)], check=True, capture_output=True)
        audit = decode((out/"sheet-audit.json").read_bytes())
        self.assertEqual((audit["fills"], audit["rules"]), (153, 61))
        self.assertEqual(audit["status"], "needs_visual_review")
        self.assertEqual(audit["renders"], form["plan"])
        source_visible = form["visible_source_rgb_sha256"]
        self.assertEqual(set(source_visible), {"144", "288"})
        self.assertEqual(source_visible, audit["visible_source_rgb_sha256"])
        self.assertTrue(form["checked"]["visible-source-fonts"])
        evidence = form["source_links"]["marker_paint"]
        self.assertEqual(len(evidence), 6)
        self.assertTrue(all(v["core_pixels"] >= 16 and v["dpi"] == 288 for v in evidence.values()))
        self.assertAlmostEqual(form["source_links"]["links"][0]["source_edge_overhang_pt"], .135, places=4)
        for mode in ("original", "reflow"):
            raw = (out/f"sheet-{mode}.pdf").read_bytes()
            self.assertEqual(digest(raw), audit["pdf_sha256"][f"sheet-{mode}.pdf"])
            reader = PdfReader(BytesIO(raw), strict=True)
            self.assertIn(mode, reader.metadata.title)
            self.assertIn("UNREVIEWED", reader.metadata.title)
            self.assertEqual(reader.metadata.subject, args[-1])
            self.assertEqual(len(reader.pages), 1)
            doc = engine.PdfDocument(raw)
            try:
                page = doc[0]
                text = page.get_textpage()
                objs = list(page.get_objects(filter=[k.FPDF_PAGEOBJ_TEXT], textpage=text))
                labels = [o.extract().strip() for o in objs]
                self.assertEqual(labels[:3], ["PAPER | SAMPLE", "8", "Bảng giấy"])
                self.assertEqual(labels.count("✓"), 22)
                self.assertEqual(sum(o.get_font().get_base_name().endswith("Oblique") for o in objs), 17)
                matrix = (0, 1, -1, 0) if mode == "original" else (1, 0, 0, 1)
                self.assertEqual(objs[2].get_matrix().get()[:4], matrix)
                targets = []
                for ref in reader.pages[0]["/Annots"]:
                    annotation = ref.get_object()
                    self.assertNotIn("/A", annotation)
                    self.assertNotIn("/AP", annotation)
                    l, b, r, t = annotation["/Rect"]
                    link = k.FPDFLink_GetLinkAtPoint(page, (l+r)/2, (b+t)/2)
                    self.assertTrue(link)
                    dest = k.FPDFLink_GetDest(doc, link)
                    self.assertEqual(k.FPDFDest_GetDestPageIndex(doc, dest), 0)
                    targets.append(tuple(annotation["/Dest"][2:4]))
                self.assertEqual(len(targets), 4)
                self.assertEqual(targets[:3], [targets[0]]*3)
                self.assertNotEqual(targets[0], targets[-1])
                self.assertNotIn((33, 54), targets)
            finally:
                doc.close()

    @unittest.skipUnless(shutil.which("pdftoppm"), "Poppler readback")
    def test_poppler_independent_exterior_and_running_line(self):
        from PIL import Image, ImageChops

        self.setup()
        self.run_case("proof", self.pin(self.signed()))
        for scale in (2, 4):
            def render(path, page):
                data = subprocess.check_output(["pdftoppm", "-f", str(page), "-l", str(page),
                            "-r", str(scale*72), "-png", "-singlefile", str(path)])
                return Image.open(BytesIO(data)).convert("RGB")
            src = render(self.root/"source", 3)
            old = render(self.root/"proof/sheet-original.pdf", 1)
            flow = render(self.root/"proof/sheet-reflow.pdf", 1)
            self.assertEqual(src.size, old.size)
            diff = ImageChops.difference(src, old)
            self.assertIsNotNone(diff.getbbox())
            diff.paste("black", (48*scale-1, 59*scale-1, 528*scale+1, 741*scale+1))
            self.assertIsNone(diff.getbbox())
            band = (0, 0, 595*scale, 42*scale)
            self.assertIsNone(ImageChops.difference(src.crop(band), flow.crop(band)).getbbox())

    def test_reject_nonisolated_unsupported_or_damaged_source(self):
        for issue in ("missing", "folio", "font", "space", "prose", "outside", "object", "order",
                      "fill", "stroke", "duplicate", "neighbor", "clip", "boundary", "reading",
                      "ocr", "alpha", "body-font"):
            with self.subTest(issue=issue):
                self.setup(issue)
                reason = self.run_case("hold", expect=2)
                if issue == "boundary":
                    self.assertIn("one-edge clearance", reason)
                if issue == "reading":
                    self.assertIn("reading order", reason)

    @unittest.skipUnless(find_spec("fontTools"), "optional synthetic embedded font fixture")
    def test_reject_same_named_font_with_substituted_shape_under_valid_source_pins(self):
        self.setup()
        # Generate in a subprocess so ReportLab cannot alias the generated font
        # to the real face through our test process's global font registration.
        subprocess.run([sys.executable, "-B", "-c", """
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import sys
from fontTools.ttLib import TTFont
from tests.test_table_furniture import plain, sheet

root = Path(sys.argv[1])
altered = root / 'neutral-source.ttf'
with TTFont(plain.NORMAL) as font:
    assert font.getBestCmap()[66] == 'B' and font.getBestCmap()[67] == 'C'
    font['glyf']['B'] = deepcopy(font['glyf']['C'])
    font.save(altered)
with patch.object(plain, 'NORMAL', altered):
    raw, _ = sheet()
(root / 'source').write_bytes(raw)
""", str(self.root)], check=True, capture_output=True)
        source = (self.root/"source").read_bytes()
        import pymupdf as mupdf
        with mupdf.open(stream=source, filetype="pdf") as reader:
            page = reader[2]
            self.assertEqual(page.get_text().splitlines().count("B"), 16,
                             "fixture must retain the purported original characters")
            self.assertTrue(any(row[3].endswith("DejaVuSans") for row in page.get_fonts()))
        sha = digest(source)
        self.argv[self.argv.index("--source-sha256")+1] = sha
        remap = self.root/"map"
        value = decode(remap.read_bytes())
        value["source_pdf_sha256"] = sha
        remap.write_bytes(encode(value))
        self.assertIn("pinned font replay", self.run_case("hold", expect=2))

    def test_reject_source_runs_that_overlap_in_title_slot(self):
        self.setup("title-overlap")
        self.assertIn("overlapping source or proof runs", self.run_case("hold", expect=2))

    def test_fresh_pin_must_cover_running_matter_link_control_and_reviewer(self):
        self.setup()
        review = self.signed()
        for key, alter in [
            ("frame", lambda f: f["band"][0].update(text="changed")),
            ("frame", lambda f: f["fills"][1].update(rgb=[255, 255, 254])),
            ("frame", lambda f: f["rules"].reverse()),
            ("plan", lambda f: f["original"].update(control=[0, 0, 612, 783])),
            ("plan", lambda f: f["reflow"]["footnotes"]["links"][2].update(rect=[1, 2, 3, 4])),
            ("checked", lambda f: f.update(folio=False)),
        ]:
            with self.subTest(key=key):
                altered = decode(encode(review))
                alter(altered[key])
                self.assertIn("stale", self.run_case("hold", self.pin(altered), 2))
        self.assertIn("independent", self.run_case("hold", self.pin(dict(review, reviewer="p._aper")), 2))
        args = self.pin(review)
        (self.root/"review").write_bytes(encode(review)+b"\n")
        self.assertIn("pin", self.run_case("hold", args, 2))
        args[-1] = "0"*64
        self.assertIn("pin", self.run_case("hold", args, 2))

    def test_final_page_extra_margin_paint_or_shifted_hit_holds_both(self):
        self.setup()
        args = self.pin(self.signed())
        original = table_links.draw
        for issue in ("white", "neighbor", "boundary", "paint-order"):
            def broken(canvas, links):
                copy = decode(encode(links))
                if canvas._pagesize[0] == 595:
                    if issue == "boundary":
                        copy["links"][0]["rect"][0] -= 14
                    elif issue == "paint-order":
                        # A late opaque cell repaint cannot become a harmless background.
                        canvas.setFillColorRGB(1, 1, 1)
                        canvas.rect(44, 730, 10, 10, stroke=0, fill=1)
                    else:
                        canvas.setFillColorRGB(1, 1, 1)
                        canvas.rect(22 if issue == "white" else 120, 130, 3, 3, stroke=0, fill=1)
                original(canvas, copy)
            with self.subTest(issue=issue), patch.object(table_links, "draw", broken):
                self.run_case("hold", args, 2)
