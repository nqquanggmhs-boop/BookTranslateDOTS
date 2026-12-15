"""Mechanically append keys only after the chapter compositor has replayed its inputs.

No CLI accepts caller-supplied PDFs. _build consumes the current in-process proof
snapshot; it does not vouch for editorial, visual, medical or v1 approval.
"""
from io import BytesIO

from .storage import digest, identifier, read, require

_NAMES = ("original-layout-with-detached-keys.pdf", "reflow-with-detached-keys.pdf")
_TITLES = ("Original-layout proof with detached keys", "Reflow proof with detached keys")
_LIMIT = 64 * 1024 * 1024
_MAX_PAGES = 96


def _parse(data, expected_pages, *, output=False):
    from pypdf import PdfReader

    require(type(expected_pages) is int and 0 < expected_pages <= _MAX_PAGES,
            "invalid pinned page count")
    pdf = PdfReader(BytesIO(data), strict=True)
    require(not pdf.is_encrypted and len(pdf.pages) == expected_pages, "wrong pinned page count")
    catalog = {"/Type", "/Pages", "/PageMode", "/Version", "/Lang"}
    if output:
        catalog.add("/Outlines")
    require(pdf.root_object.keys() <= catalog, "unsupported proof catalog")
    for page in pdf.pages:
        require(not ({"/Annots", "/AA", "/AF", "/PresSteps", "/PieceInfo"} & page.keys()) and
                page.rotation == 0 and page.user_unit == 1 and page.mediabox == page.cropbox and
                0 < float(page.cropbox.width) <= 800 and 0 < float(page.cropbox.height) <= 880,
                "unsupported proof page")
    return pdf


def _snapshot(path, pin, pages):
    raw = read(path, _LIMIT)
    require(digest(raw) == pin, "replayed proof bytes changed")
    return raw, _parse(raw, pages)


def _stamp(document, reader, index):
    p = reader.pages[index]
    boxes = tuple(tuple(float(v) for v in getattr(p, k)) for k in
                  ("mediabox", "cropbox", "trimbox", "bleedbox", "artbox"))
    native = document[index]
    try:
        bitmap = native.render(scale=300 / 72, draw_annots=False, may_draw_forms=False)
        try:
            with bitmap.to_pil().convert("RGB") as pixels:
                return boxes, p.extract_text(), pixels.size, digest(pixels.tobytes())
        finally:
            bitmap.close()
    finally:
        native.close()


def _write(inputs, outline, title, subject):
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _, pdf in inputs:
        for page in pdf.pages:
            writer.add_page(page)
    writer.add_metadata({"/Title": title, "/Subject": subject})
    for heading, dst in outline:
        writer.add_outline_item(heading, dst)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _local_outline(result, expected):
    """Check the exact writer structure, not pypdf's normalized destinations."""
    from pypdf.generic import (ArrayObject, DictionaryObject, IndirectObject, NameObject,
                               NumberObject, TextStringObject)

    def ref(mapping, key):
        obj = mapping.raw_get(key)
        require(type(obj) is IndirectObject, "expected a local outline object reference")
        return obj

    def mark(obj):
        key = (obj.idnum, obj.generation)
        require(key not in used, "repeated or cyclic outline reference")
        used.add(key)

    used = set()
    root_ref = ref(result.root_object, "/Outlines")
    mark(root_ref)
    root = root_ref.get_object()
    require(type(root) is DictionaryObject and root.keys() == {"/Count", "/First", "/Last"} and
            type(root.raw_get("/Count")) is NumberObject and root["/Count"] == len(expected) > 0,
            "unexpected outline root")
    node = ref(root, "/First")
    last = ref(root, "/Last")
    previous = None
    for index, (title, page) in enumerate(expected):
        mark(node)
        leaf = node.get_object()
        keys = {"/A", "/Title", "/Parent", "/Count"}
        if previous is not None:
            keys.add("/Prev")
        more = index + 1 < len(expected)
        if more:
            keys.add("/Next")
        require(type(leaf) is DictionaryObject and leaf.keys() == keys and
                ref(leaf, "/Parent") == root_ref and
                type(leaf.raw_get("/Count")) is NumberObject and leaf["/Count"] == 0 and
                type(leaf.raw_get("/Title")) is TextStringObject and leaf["/Title"] == title and
                (previous is None or ref(leaf, "/Prev") == previous) and
                (more or node == last), "unexpected outline item")
        action_ref = ref(leaf, "/A")
        mark(action_ref)
        action = action_ref.get_object()
        require(type(action) is DictionaryObject and action.keys() == {"/S", "/D"} and
                type(action.raw_get("/S")) is NameObject and action["/S"] == "/GoTo",
                "unexpected outline action")
        destination = action.raw_get("/D")
        require(type(destination) is ArrayObject and len(destination) == 2 and
                type(destination[0]) is IndirectObject and
                destination[0] == result.pages[page].indirect_reference and
                type(destination[1]) is NameObject and destination[1] == "/Fit",
                "wrong outline page destination")
        if more:
            previous, node = node, ref(leaf, "/Next")


def _reopen(raw, inputs, count, outline, title, subject):
    from pypdfium2 import PdfDocument

    require(0 < len(raw) <= _LIMIT, "composite proof exceeds byte budget")
    result = _parse(raw, count, output=True)
    require(result.metadata.title == title and result.metadata.subject == subject,
            "composite label differs")
    _local_outline(result, outline)
    with PdfDocument(raw) as output:
        require(len(output) == count, "rendered composite page count differs")
        offset = 0
        for before, source in inputs:
            with PdfDocument(before) as native:
                require(len(native) == len(source.pages), "rendered proof page count differs")
                for index in range(len(source.pages)):
                    require(_stamp(native, source, index) == _stamp(output, result, offset + index),
                            "page text, geometry, pixels or order changed")
                offset += len(source.pages)


def _build(base_dir, baseline, detached, companion_dir, *, ledger_pin):
    """Consume only the current verified, ordered chapter replay state."""
    bases = []
    annex = []
    pins = set()
    byte_budget = _LIMIT

    def item(path, pin, page_count):
        nonlocal byte_budget
        require(pin not in pins, "reused proof artifact")
        pins.add(pin)
        result = _snapshot(path, pin, page_count)
        byte_budget -= len(result[0])
        require(byte_budget >= 0, "proof inputs exceed byte budget")
        return result

    for mode in ("original", "reflow"):
        count = baseline["pages"][mode]
        bases.append(item(base_dir / (mode + ".pdf"), baseline[mode + "_sha256"], count))
    for uid, data in detached.items():
        uid = identifier(uid)
        sheets = [row["companion"] for row in data["items"] if row["role"] != "plate_reference"]
        require(sheets and all(type(i) is int and 0 < i <= _MAX_PAGES for i in sheets) and
                sheets == sorted(sheets) and set(sheets) == set(range(1, max(sheets) + 1)),
                "incomplete ordered key placement")
        ref = data["reference"]
        require(ref["figure"] == uid, "key reference differs")
        # Only key pages. The stand-alone reflow component starts with a second
        # copy of the plate, which the full reflow base already includes.
        key = item(companion_dir / uid / "proofs/companion.pdf",
                   data["outputs"]["companion.pdf"], max(sheets))
        annex.append((uid, ref, key))
    require(annex, "no replayed detached keys")
    subject = "Technical proof only; detached keys; no same-page VI; ledger=" + ledger_pin
    out, modes = {}, {}
    for mode, title, name, base in zip(("original", "reflow"), _TITLES, _NAMES, bases, strict=True):
        base_pages = len(base[1].pages)
        outline, mappings, offset = [("Base proof", 0)], [], base_pages
        for uid, ref, key in annex:
            src, printed = ref["pdf_page"], ref["printed"]
            require(type(src) is type(printed) is int and src > 0 and printed > 0,
                    "invalid key source reference")
            caption = detached[uid]["baseline_caption"][mode]
            require(isinstance(caption, list) and caption and
                    all(type(p) is int and 1 <= p <= base_pages for p in caption),
                    "missing base caption placement")
            outline.append((f"Detached key: {uid} (PDF {src}, print {printed})", offset))
            last = offset + len(key[1].pages)
            mappings.append(dict(figure=uid, source_page=src, printed=printed,
                                 baseline_caption_pages=caption, key_pages=[offset + 1, last],
                                 key_pdf_sha256=detached[uid]["outputs"]["companion.pdf"]))
            offset = last
        require(offset <= _MAX_PAGES, "too many composed pages")
        inputs = [base] + [entry[2] for entry in annex]
        data = _write(inputs, outline, title, subject)
        _reopen(data, inputs, offset, outline, title, subject)
        out[name] = data
        modes[name] = dict(base_pages=base_pages, total_pages=offset, detached_keys=mappings,
                           baseline_sha256=digest(base[0]), sha256=digest(data))
    receipt = dict(schema=1, status="needs_combined_independent_review", ledger_sha256=ledger_pin,
                   outputs=modes, same_page_vi=False, full_chapter_proofs=False,
                   authorizes_v1=False, clinical_approval=False)
    return out, receipt
