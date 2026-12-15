"""Opt-in evidence for one unmodified historical JPEG plate; never chapter credit."""
from __future__ import annotations

import argparse
from collections import Counter
from io import BytesIO
from math import isfinite
from pathlib import Path
import sys

from .guardrails import parse_rules
from .proof_layout import _box
from .storage import decode, digest, encode, fields, identifier, plain, publish, read, require, version, write_files
from .tier2_key import _check
from .visual import _identity

_POLICY = "historical_facsimile"
_LIMIT = 256 * 1024 * 1024
_ROLES = ("caption", "plate_label", "historical_body")
_LANGS = ("en", "de")


def measure(raw, expected, page_no):
    """Extract the exact JPEG stream only when it is the sole plain image placement."""
    from PIL import Image
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    from pypdf.generic import (ArrayObject, BooleanObject, ContentStream, DictionaryObject, EncodedStreamObject,
                               FloatObject, NameObject, NumberObject, StreamObject)

    require(digest(raw) == expected, "source PDF differs from independent SHA")
    require(type(page_no) is int and 1 <= page_no <= 1_000_000, "expected one-based PDF page")
    try:
        pdf = PdfReader(BytesIO(raw), strict=True)
        require(not pdf.is_encrypted and page_no <= len(pdf.pages), "wrong source PDF or page")
        require(not ({"/OCProperties", "/AcroForm", "/OpenAction", "/AA"} & pdf.root_object.keys()),
                "unsupported document rendering context")
        page = pdf.pages[page_no-1]
        require(page.keys() <= {"/Type", "/Parent", "/MediaBox", "/CropBox", "/Resources",
                                "/Contents", "/Rotate", "/UserUnit"}
                and page.rotation == 0 and page.user_unit == 1 and page.mediabox == page.cropbox
                and page.mediabox.left == page.mediabox.bottom == 0,
                "unsupported historical page geometry or annotation")
        w, h = float(page.mediabox.width), float(page.mediabox.height)
        require(0 < w <= 20_000 and 0 < h <= 20_000, "invalid page size")
        contents = page.get("/Contents")
        require(contents is not None, "missing source page contents")
        contents = contents.get_object()
        require(isinstance(contents, StreamObject)
                and (contents.get("/Filter") is None or type(contents["/Filter"]) is NameObject
                     and contents["/Filter"] == "/FlateDecode")
                and "/DecodeParms" not in contents, "unsupported source content stream")
        raw_stream = contents.get_data()
        require(0 < len(raw_stream) <= 4096, "not a single plain image placement")
        resources = page["/Resources"]
        require(type(resources) is DictionaryObject and resources.keys() <= {"/XObject", "/ProcSet"},
                "unsupported image resources")
        if "/ProcSet" in resources:
            ps = resources["/ProcSet"]
            require(type(ps) is ArrayObject and all(type(k) is NameObject and
                    k in ("/PDF", "/ImageB", "/ImageC", "/ImageI") for k in ps),
                    "unsupported process resources")
        ops = ContentStream(contents, pdf).operations
        require([op for _, op in ops] == [b"q", b"cm", b"Do", b"Q"]
                and len(ops[0][0]) == len(ops[3][0]) == 0 and len(ops[1][0]) == 6
                and len(ops[2][0]) == 1 and type(ops[2][0][0]) is NameObject,
                "not a single plain image placement")
        matrix = ops[1][0]
        require(all(type(n) in (NumberObject, FloatObject) and isfinite(n) for n in matrix),
                "invalid image transform")
        a, b, c, d, x, y = map(float, matrix)
        require(a > 0 and d > 0 and b == c == 0, "rotated, reflected or sheared historical plate")
        box = [x, h-y-d, x+a, h-y]
        _box(box, [0, 0, w, h], "historical plate")
        images = resources.get("/XObject")
        require(images is not None, "missing image resource")
        images = images.get_object()
        name = ops[2][0][0]
        require(type(images) is DictionaryObject and set(images) == {name},
                "expected one matching image resource")
        obj = images[name]
        require(isinstance(obj, EncodedStreamObject) and
                obj.keys() <= {"/Type", "/Subtype", "/Width", "/Height", "/ColorSpace",
                               "/BitsPerComponent", "/Filter", "/Length", "/Interpolate"}
                and all(type(obj.get(key)) is NameObject for key in
                        ("/Type", "/Subtype", "/Filter", "/ColorSpace"))
                and obj["/Type"] == "/XObject" and obj["/Subtype"] == "/Image"
                and obj.get("/Filter") == "/DCTDecode"
                and type(obj.get("/BitsPerComponent")) is NumberObject
                and obj["/BitsPerComponent"] == 8
                and ("/Interpolate" not in obj or type(obj["/Interpolate"]) is BooleanObject
                     and obj["/Interpolate"].value is False),
                "not a single opaque 8-bit native JPEG")
        mode = {"/DeviceGray": "L", "/DeviceRGB": "RGB"}.get(str(obj.get("/ColorSpace")))
        cols, rows = obj.get("/Width"), obj.get("/Height")
        require(mode is not None and type(cols) is NumberObject and type(rows) is NumberObject and
                0 < cols <= 16_000 and 0 < rows <= 16_000 and cols*rows <= 16_000_000,
                "unsupported native dimensions or color space")
        require(abs(a*rows-d*cols) <= 0.0001 * max(a*rows, d*cols),
                "native and placed aspect ratios differ")
        jpeg = obj.get_data()  # For the single DCTDecode filter, pypdf returns encoded JPEG bytes.
        require(0 < len(jpeg) <= 64*1024*1024 and jpeg[-2:] == b"\xff\xd9", "invalid JPEG stream")
        with Image.open(BytesIO(jpeg), formats=("JPEG",)) as im:
            require(im.size == (cols, rows) and im.mode == mode and
                    not im.info.get("icc_profile") and im.getexif().get(274, 1) == 1
                    and (mode == "L" or (im.info.get("jfif") and
                         im.info.get("adobe_transform") in (None, 1))),
                    "mismatched native dimensions, color space or orientation")
            samples = digest(im.tobytes())
        ref = page.indirect_reference
        require(ref is not None, "source page has no stable object ID")
        report = dict(source_pdf_sha256=expected, pdf_page=page_no, page_object=[ref.idnum, ref.generation],
                      page_contents_sha256=digest(raw_stream), page_size_pt=[w, h], bbox_pt=box,
                      size_px=[int(cols), int(rows)], mode=mode, jpeg_sha256=digest(jpeg),
                      native_samples_sha256=samples,
                      effective_ppi=[round(cols*72/a, 6), round(rows*72/d, 6)])
        return jpeg, report
    except (PyPdfError, AttributeError, IndexError, KeyError, OverflowError, TypeError) as exc:
        raise ValueError("unreadable or unsupported historical raster page") from exc


def _bound(raw, pin):
    require(digest(raw) == pin, "reviewed input differs from independent SHA")
    value = decode(raw)
    require(isinstance(value, dict), "expected an input object")
    return value


def _inventory(scope, target, measured, rules):
    version(scope)
    version(target)
    fields(scope, "schema policy plate printed native items counts prepared_by reviewer checked unresolved "
           "glossary_sha256 glossary_rules_sha256 draft_sha256")
    fields(target, "schema plate target_lang items")
    plate = identifier(scope["plate"])
    checks = scope["checked"]
    fields(checks, "native_image complete_inventory language roles")
    require(scope["policy"] == _POLICY and encode(scope["native"]) == encode(measured)
            and target["plate"] == plate and target["target_lang"] == "vi"
            and type(scope["printed"]) is int and 1 <= scope["printed"] <= 1_000_000
            and all(v is True for v in checks.values()) and scope["unresolved"] == [],
            "unreviewed or stale archival reference")
    require(_identity(scope["prepared_by"]) != _identity(scope["reviewer"]),
            "need independent source reviewer")
    src, draft = scope["items"], target["items"]
    require(isinstance(src, list) and isinstance(draft, list) and 1 <= len(src) == len(draft) <= 512,
            "incomplete archival inventory")
    fields(scope["counts"], " ".join(_ROLES))
    require(all(type(n) is int and 0 <= n <= 512 for n in scope["counts"].values()),
            "invalid reviewed role counts")
    seen, tally, items, warnings = {plate}, Counter(), [], []
    for intro, output in zip(src, draft, strict=True):
        fields(intro, "id role source_lang source_text bbox")
        fields(output, "id source_sha256 vi")
        uid = identifier(intro["id"])
        role, lang = intro["role"], intro["source_lang"]
        text = plain(intro["source_text"], uid, 4096)
        require(uid not in seen and role in _ROLES and lang in _LANGS and uid == output["id"]
                and output["source_sha256"] == digest(text.encode()), "duplicate, unsupported or stale item")
        seen.add(uid)
        tally[role] += 1
        _box(intro["bbox"], measured["bbox_pt"], uid)
        warnings.extend(_check(dict(id=uid, kind="label", text=text, translation=output["vi"]), rules))
        items.append(dict(id=uid, role=role, source_lang=lang, bbox_pt=intro["bbox"],
                          source_sha256=output["source_sha256"], vi_sha256=digest(output["vi"].encode())))
    require(scope["counts"] == {role: tally[role] for role in _ROLES} and tally["caption"] <= 1,
            "reviewed role counts differ; do not hide body in caption")
    return items, warnings


def build(pdf, scope, expected, draft, glossary, rules_path, out):
    inputs = {path: read(path, _LIMIT if path == pdf else 32*1024*1024)
              for path in (pdf, scope, draft, glossary, rules_path)}
    review = _bound(inputs[scope], expected)
    fields(review.get("native"), "source_pdf_sha256 pdf_page page_object page_contents_sha256 "
           "page_size_pt bbox_pt size_px mode jpeg_sha256 native_samples_sha256 effective_ppi")
    native = review["native"]
    jpeg, measured = measure(inputs[pdf], native["source_pdf_sha256"], native["pdf_page"])
    target = _bound(inputs[draft], review.get("draft_sha256"))
    guide = inputs[glossary].decode("utf-8-sig")
    require(guide.strip() and "\0" not in guide and digest(inputs[glossary]) == review.get("glossary_sha256")
            and digest(inputs[rules_path]) == review.get("glossary_rules_sha256")
            and inputs[glossary] != inputs[rules_path], "missing, conflated or stale glossary")
    items, warnings = _inventory(review, target, measured, parse_rules(inputs[rules_path]))
    receipt = dict(schema=1, status="archive_plate_evidence_only", policy=_POLICY, native=measured,
                   plate=review["plate"], printed=review["printed"], source_review_sha256=expected,
                   draft_sha256=review["draft_sha256"], glossary_sha256=review["glossary_sha256"],
                   glossary_rules_sha256=review["glossary_rules_sha256"],
                   review_display_dpi=None, target_lang="vi", items=items, warnings=warnings,
                   full_page_proof=False, clinical_approval=False, book_approved=False,
                   authorizes_v1=False, satisfies_chapter_coverage=False)
    with publish(out) as stage:
        write_files(stage, {"native.jpg": jpeg, "archival-receipt.json": encode(receipt)})
        require(all(digest(read(p, len(raw))) == digest(raw) for p, raw in inputs.items()),
                "archival evidence inputs changed")
    return receipt


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    scan = commands.add_parser("measure")
    check = commands.add_parser("evidence")
    for cmd in (scan, check):
        cmd.add_argument("pdf", type=Path)
        cmd.add_argument("--expected", required=True)
    scan.add_argument("--page", required=True, type=int)
    for key in ("scope", "draft", "glossary", "rules", "out"):
        check.add_argument("--" + key, type=Path, required=True)
    opt = cli.parse_args(argv)
    try:
        if opt.command == "measure":
            _, measured = measure(read(opt.pdf, _LIMIT), opt.expected, opt.page)
            print(encode(measured).decode(), end="")
        else:
            build(opt.pdf, opt.scope, opt.expected, opt.draft, opt.glossary, opt.rules, opt.out)
            print("Native plate evidence only. No full-page proof or chapter credit.")
    except (ImportError, OSError, RecursionError, UnicodeError, ValueError) as exc:
        print(f"archival_plate: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
