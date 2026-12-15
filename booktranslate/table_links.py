"""Opt-in, local table footnotes only. Never transplant source PDF objects or metadata."""
from __future__ import annotations

from contextlib import ExitStack
from ctypes import c_double, c_float, c_int
from io import BytesIO
from math import ceil, cos, floor, radians
import re

from .source_crop import _links
from .storage import digest, require
from .table_inline import runs


def _named(pdf, keys):
    """Read only the selected names. A map built with last-writer-wins hides duplicates."""
    from pypdf.generic import ArrayObject, DictionaryObject, TextStringObject

    root = pdf.root_object
    require("/Dests" not in root and "/Names" in root and "/Dests" in root["/Names"],
            "expected one named destination tree")
    pending, found, seen, total = [root["/Names"]["/Dests"]], {}, set(), 0
    while pending:
        node = pending.pop()
        require(type(node) is DictionaryObject and id(node) not in seen and len(seen) < 32768
                and ("/Names" in node) != ("/Kids" in node), "ambiguous destination tree")
        seen.add(id(node))
        if "/Kids" in node:
            kids = node["/Kids"]
            require(type(kids) is ArrayObject and 0 < len(kids) <= 32768-len(pending),
                    "invalid destination nodes")
            pending.extend(k.get_object() for k in kids)
            continue
        pairs = node["/Names"]
        require(type(pairs) is ArrayObject and len(pairs) % 2 == 0
                and total + len(pairs) <= 500000, "malformed destination names")
        total += len(pairs)
        for i in range(0, len(pairs), 2):
            name = pairs[i]
            if name in keys:
                require(type(name) is TextStringObject and name not in found,
                        "duplicate named destination")
                dest = pairs[i+1].get_object()
                if type(dest) is DictionaryObject:
                    require(dest.keys() == {"/D"}, "unexpected destination metadata")
                    dest = dest["/D"]
                found[str(name)] = dest
    require(keys == found.keys(), "missing named destination")
    return found


def _destination(annot):
    """After source_crop._links validates geometry, allow only a deliberately smaller subset."""
    from pypdf.generic import ArrayObject, NameObject, TextStringObject

    allowed = {"/Type", "/Subtype", "/P", "/Rect", "/F", "/Border", "/BS", "/H",
               "/Dest", "/A", "/Contents"}
    require(annot.keys() <= allowed and ("/Contents" not in annot or
            type(annot["/Contents"]) is TextStringObject and annot["/Contents"] == "")
            and ("/H" not in annot or type(annot["/H"]) is NameObject
                 and annot["/H"] in ("/I", "/N"))
            and ("/BS" in annot and annot["/BS"]["/W"] == 0 or
                 "/Border" in annot and annot["/Border"][2] == 0),
            "unexpected link metadata or visible border")
    if "/A" in annot:
        require(annot["/A"]["/S"] == "/GoTo", "only internal footnote links")
        dest = annot["/A"]["/D"]
    else:
        dest = annot["/Dest"]
    require(type(dest) is ArrayObject or type(dest) is TextStringObject
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", dest),
            "expected an internal array or plain local name")
    return dest


def _xyz(dest, ref):
    from pypdf.generic import ArrayObject, FloatObject, NameObject, NullObject, NumberObject

    require(type(dest) is ArrayObject and len(dest) == 5 and dest[0] == ref
            and type(dest[1]) is NameObject and dest[1] == "/XYZ"
            and all(type(x) in (NumberObject, FloatObject) for x in dest[2:4])
            and (type(dest[4]) is NullObject or type(dest[4]) in (NumberObject, FloatObject)
                 and dest[4] == 0), "need exact same-page XYZ and unchanged zoom")
    return [float(v) for v in dest[2:4]]


def _hit(doc, page, number, point, rect, xyz, action):
    """Hit-test the actual glyph, not just a page annotation in the object list."""
    from pypdfium2 import raw as k

    link = k.FPDFLink_GetLinkAtPoint(page, *point)
    box = k.FS_RECTF()
    require(link and k.FPDFLink_GetAnnotRect(link, box), "PDFium cannot hit the expected annotation")
    bottom, top = sorted((box.bottom, box.top))
    require(all(abs(a-b) < .001 for a, b in zip(
                (box.left, bottom, box.right, top), rect, strict=True)),
            "PDFium link hit differs from expected rectangle")
    operation = k.FPDFLink_GetAction(link)
    require(bool(operation) == action, "ambiguous action")
    if action:
        require(k.FPDFAction_GetType(operation) == k.PDFACTION_GOTO, "nonlocal action")
        target = k.FPDFAction_GetDest(doc, operation)
    else:
        target = k.FPDFLink_GetDest(doc, link)
    x, y, zoom = c_float(), c_float(), c_float()
    has_x, has_y, has_zoom = c_int(), c_int(), c_int()
    require(target and k.FPDFDest_GetDestPageIndex(doc, target) == number - 1
            and k.FPDFDest_GetLocationInPage(target, has_x, has_y, has_zoom, x, y, zoom)
            and has_x.value and has_y.value and not zoom.value
            and abs(x.value-xyz[0]) < .001 and abs(y.value-xyz[1]) < .001,
            "PDFium disagrees on destination")


def _center(box):
    return [(box[0]+box[2])/2, (box[1]+box[3])/2]


def _contains(box, point, gap=0):
    x, y = point
    return box[0]-gap < x < box[2]+gap and box[1]-gap < y < box[3]+gap


def _intersects(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _source_slot(area, zone, anchor, slots, ink, remap):
    if remap:
        require(sum(_intersects(area, glyph) for glyph in ink) == 1
                and _contains(zone, anchor[:2]) and _contains(zone, anchor[2:]),
                "shared link touches multiple glyphs or has no owning cell")
    if _contains(zone, area[:2]) and _contains(zone, area[2:]):
        return 0
    require(remap and zone in slots, "ambiguous link rectangle")
    # Some genuine rectangles draw slightly through one shared row/column edge.
    # Only an explicit remap can attest this, and only into an adjacent cell
    # strip with zero extra glyph ink. Do not widen/move the output hotspot.
    spills = [zone[0]-area[0], zone[1]-area[1], area[2]-zone[2], area[3]-zone[3]]
    crossing = [(i, v) for i, v in enumerate(spills) if v > 0]
    require(len(crossing) == 1 and crossing[0][1] <= .15
            and all(v < 0 for i, v in enumerate(spills) if i != crossing[0][0]),
            "shared source link exceeds one-edge clearance")
    edge, excess = crossing[0]
    strip = list(area)
    strip[(edge+2)%4] = zone[edge]
    neighbors = [slot for slot in slots if slot != zone and _intersects(slot, strip)]
    require(len(neighbors) == 1
            and all(neighbors[0][i] <= v if i < 2 else v <= neighbors[0][i]
                    for i, v in enumerate(strip)), "shared source link crosses an unmeasured strip")
    return excess


def _spots(page, rows, positions, h, image, verify_ink=None):
    """Identify the exact script character by its offset, size and raised baseline."""
    from pypdfium2 import raw as k

    tx = page.get_textpage()
    anchors, notes, markers = {}, {}, []
    try:
        require(tx.count_chars() <= 50000, "excessive text")
        chars = [(i, chr(k.FPDFText_GetUnicode(tx, i)), tx.get_charbox(i))
                 for i in range(tx.count_chars()) if not chr(k.FPDFText_GetUnicode(tx, i)).isspace()]
        for row in rows:
            uid = row["id"]
            spec = positions[uid] if positions else row
            text = row["translation" if positions else "text"]
            if "<sup>" not in text:
                continue
            l, t, r, b = spec["bbox"]
            zone = [l, h-b, r, h-t]
            actual = [(i, c, box) for i, c, box in chars if _contains(zone, _center(box))]
            expected = [(style, c) for style, value in runs(text) for c in value if not c.isspace()]
            require([c for _, c, _ in actual] == [v for _, v in expected],
                    "cannot locate exact script in slot")
            for pos, (style, mark) in enumerate(expected):
                if style != "sup":
                    continue
                index, _, box = actual[pos]
                other = pos+1 if row["role"] == "foot" else pos-1
                require(re.fullmatch("[a-z]", mark) and 0 <= other < len(actual)
                        and expected[other][0] in ("", "i"), "ambiguous footnote marker")
                neighbor = actual[other][0]
                angle = spec["rotated"]
                baseline = []
                for i in (index, neighbor):
                    x, y = c_double(), c_double()
                    require(k.FPDFText_GetCharOrigin(tx, i, x, y)
                            and cos(k.FPDFText_GetCharAngle(tx, i)+radians(angle)) > .9999,
                            "unexpected marker direction")
                    if i == index:
                        origin = [x.value, y.value]
                    baseline.append({0: y.value, 90: -x.value, 270: x.value}[angle])
                require(0 < k.FPDFText_GetFontSize(tx, index) < k.FPDFText_GetFontSize(tx, neighbor)
                        and baseline[0] > baseline[1]+.15, "not a raised footnote")
                x, y, u, v = box
                require(l < x < u < r and h-b < y < v < h-t
                        and image.crop((floor(x*2), floor((h-v)*2), ceil(u*2),
                                        ceil((h-y)*2))).getextrema()[0] < 180,
                        "unpainted or displaced marker")
                role = "target" if row["role"] == "foot" else "anchor"
                markers.append((f"{role}:{mark if role == 'target' else uid}", role, mark,
                                index, list(box), angle, origin))
                if row["role"] == "foot":
                    require(mark not in notes, "duplicate footnote marker")
                    notes[mark] = list(box)
                else:
                    require(uid not in anchors, "multiple markers in one slot")
                    anchors[uid] = (mark, list(box), zone)
        require(0 < len(anchors) <= 64 and {m for m, _, _ in anchors.values()} == notes.keys(),
                "unmatched superscript or footnote")
        ink = [box for _, _, box in chars]
        slots = [[l, h-b, r, h-t] for row in rows if row["role"] == "cell"
                 for l, t, r, b in [(positions[row["id"]] if positions else row)["bbox"]]]
        if verify_ink is not None:
            verify_ink(tx, markers)
        return anchors, notes, ink, slots
    finally:
        tx.close()


def _targets(pdf, p, doc, page, number, size, anchors, notes, ink, slots, source, remap):
    """One source annotation per marker; repeated references must agree on one target."""
    from pypdf.generic import IndirectObject, TextStringObject

    if remap is not None:
        from .table_link_remap import census as remap_census

        census, dests, labels = remap_census(p, page, size)
    else:
        census = _links(p, page, "", number, *size, True)
        dests = [_destination(ref.get_object()) for ref in p["/Annots"]] if census else []
        labels = None
    require(census and len(census["rects_pdf_pt"]) == len(anchors), "footnote census mismatch")
    refs = p["/Annots"]
    require(all(type(r) is IndirectObject for r in refs) and len(set(refs)) == len(refs),
            "duplicate or direct annotation")
    names = {str(v) for v in dests if type(v) is TextStringObject}
    require(remap is None or remap["names"].keys() == names, "shared named target census differs")
    targets = _named(pdf, names) if names else {}
    result, matched, destinations = [], set(), {}
    for i, (ref, raw, rect) in enumerate(zip(refs, dests, census["rects_pdf_pt"], strict=True)):
        name = str(raw) if type(raw) is TextStringObject else None
        action = "/A" in ref.get_object()
        require(source or not (name or action), "only explicit proof destinations")
        xyz = _xyz(targets[name] if name else raw, p.indirect_reference)
        hits = [uid for uid, (_, a, _) in anchors.items() if _contains(rect, _center(a))]
        require(len(hits) == 1 and hits[0] not in matched, "missing or ambiguous linked marker")
        uid = hits[0]
        matched.add(uid)
        mark, a, zone = anchors[uid]
        # Apply the same tests to both physical rectangles, including rounding near edges.
        overhang = 0
        for boxes in (census["rects_pdf_pt"], census["pdfium_rects_pdf_pt"]):
            area = boxes[i]
            overhang = max(overhang, _source_slot(area, zone, a, slots, ink, remap is not None))
            require(_contains(area, a[:2]) and _contains(area, a[2:])
                    and sum(_contains(area, _center(box)) for box in ink) == 1
                    and all(area[0] > r or area[1] > t or area[2] < l or area[3] < b
                            for l, b, r, t in boxes[:i]), "ambiguous link rectangle")
        if remap is not None:
            require(remap["landing_pdf_pt"] == xyz and remap["names"][name] == labels[i] == mark,
                    "source name, marker, label or common landing point differs")
        else:
            require([key for key, box in notes.items() if _contains(box, xyz, 4)] == [mark]
                    and destinations.setdefault(mark, (name, xyz)) == (name, xyz),
                    "wrong, ambiguous or inconsistent footnote target")
        _hit(doc, page, number, _center(a), rect, xyz, action)
        result.append(dict(slot=uid, mark=mark, rect=rect, xyz=xyz,
                           anchor=a, target=notes[mark]))
        if source:
            result[-1].update(name=name, annotation=[ref.idnum, ref.generation],
                              ordinal=i+1, via="GoTo" if action else "Dest")
        if remap is not None:
            result[-1].update(source_edge_overhang_pt=overhang,
                              source_raw_rect_pdf_pt=[float(v) for v in ref.get_object()["/Rect"]])
    return result


def inspect(raw, number, size, rows, *, pdf=None, positions=None, pins=None, remap=None):
    """Source map, unlinked trial positions, or physical readback of final linked PDFs."""
    import pypdfium2 as engine
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    source = positions is None
    try:
        with ExitStack() as stack:
            def use(resource):
                stack.callback(resource.close)
                return resource
            require(max(size) <= 1440, "page exceeds raster-check budget")
            if pdf is None:
                pdf = PdfReader(BytesIO(raw), strict=True)
            p = pdf.pages[number-1]
            doc = use(engine.PdfDocument(raw))
            page = use(doc[number-1])
            require("/AA" not in p and not page.get_rotation() and
                    all(abs(a-b) < .001 for a, b in zip(page.get_bbox(), [0, 0, *size], strict=True)),
                    "invalid linked page")
            require(remap is None or source, "only source remap")
            bitmap = use(page.render(scale=2, draw_annots=True, may_draw_forms=False))
            image = use(bitmap.to_pil().convert("RGB"))
            rgb = digest(image.tobytes())
            if remap is not None:
                bare = use(page.render(scale=2, draw_annots=False, may_draw_forms=False))
                require(digest(use(bare.to_pil().convert("RGB")).tobytes()) == rgb,
                        "source annotation changes visible pixels")
            proof = {}
            verifier = None
            if remap is not None:
                from .table_link_ink import verify

                def verifier(tx, markers):
                    import pymupdf as mupdf

                    try:
                        proof.update(verify(raw, number, page, tx, markers))
                    except (RuntimeError, mupdf.mupdf.FzErrorBase) as exc:
                        raise ValueError("could not measure visible source marker paint") from exc

            anchors, notes, ink, slots = _spots(page, rows, positions, size[1],
                                                use(image.convert("L")), verifier)
            if source or pins is None:
                links = _targets(pdf, p, doc, page, number, size, anchors, notes, ink, slots, source, remap)
            else:
                require("/Annots" not in p and len(anchors) == len(pins), "unexpected trial link")
                links = []
                for item in pins:
                    uid = item["slot"]
                    mark, a, _ = anchors[uid]
                    require(mark == item["mark"], "changed marker identity")
                    # Small clearance leaves the neighboring base glyph and cell borders intact.
                    rect = [round(v + pad, 3) for v, pad in zip(a, (-.4, -.4, .4, .4))]
                    xyz = [round(v, 3) for v in _center(notes[mark])]
                    links.append(dict(slot=uid, mark=mark, rect=rect, xyz=xyz,
                                      anchor=a, target=notes[mark]))
            result = dict(rgb_sha256_144dpi=rgb, links=links)
            if remap is not None:
                rebuilt = use(page.render(scale=2, draw_annots=True, may_draw_forms=False))
                require(digest(use(rebuilt.to_pil().convert("RGB")).tobytes()) == rgb,
                        "source paint changed during validation")
                result.update(marker_paint=proof)
            return result
    except (PyPdfError, engine.PdfiumError, AttributeError, IndexError, KeyError, TypeError,
            OverflowError, RecursionError) as err:
        raise ValueError("cannot verify linked footnotes") from err


def draw(canvas, spec):
    """Only local array destinations; do not copy any source name, action or metadata."""
    for i, link in enumerate(spec["links"]):
        name = f"local-note-{i}"
        x, y = link["xyz"]
        canvas.bookmarkPage(name, fit="XYZ", left=x, top=y)
        canvas.linkRect("", name, Rect=link["rect"], relative=0, thickness=0)
