"""Resolve immutable-reference Link names with two readers; never navigate or copy."""
from __future__ import annotations

from ctypes import byref, c_float, c_ulong
from math import isclose

from .source_crop import _local_destination
from .storage import require


class NamedTargets:
    """A bounded name-tree walk, without pypdf's lossy duplicate-key normalization."""

    def __init__(self, doc):
        from pypdf.generic import DictionaryObject

        root = doc.root_object
        names = root["/Names"] if "/Names" in root else None
        require("/Dests" not in root and type(names) is DictionaryObject and "/Dests" in names,
                "need one unambiguous named destination tree")
        self._entries = {}
        self._visited = set()
        self._walk(names["/Dests"], 0)
        refs = [page.indirect_reference for page in doc.pages]
        self._pages = {ref: i for i, ref in enumerate(refs, 1) if ref is not None}
        require(len(self._pages) == len(refs), "ambiguous destination page tree")

    @staticmethod
    def _name(value):
        from pypdf.generic import TextStringObject

        require(type(value) is TextStringObject and 0 < len(value) <= 1024
                and value.isprintable() and value.strip(), "unsupported destination key")
        try:
            return value.get_original_bytes()
        except Exception as exc:
            raise ValueError("cannot verify destination key encoding") from exc

    def _walk(self, root, depth):
        from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject

        require(type(root) is DictionaryObject and root.keys() <= {"/Kids", "/Names", "/Limits"}
                and ("/Kids" in root) != ("/Names" in root)
                and depth <= 32 and len(self._visited) < 8192 and id(root) not in self._visited,
                "invalid, repeated or oversized named destination node")
        self._visited.add(id(root))
        ranges = []
        if "/Kids" in root:
            kids = root["/Kids"]
            require(type(kids) is ArrayObject and 0 < len(kids) <= 8192
                    and all(type(kid) is IndirectObject for kid in kids),
                    "invalid named destination children")
            for kid in kids:
                ranges.append(self._walk(kid.get_object(), depth+1))
        else:
            names = root["/Names"]
            require(type(names) is ArrayObject and len(names) % 2 == 0 and
                    0 < len(names) <= 131_072, "invalid named destination pairs")
            for key, target in zip(names[::2], names[1::2], strict=True):
                ordered = self._name(key)
                require(key not in self._entries and len(self._entries) < 65_536,
                        "duplicate or oversized named destination inventory")
                self._entries[key] = target
                ranges.append((ordered, ordered))
        require(all(left[1] < right[0] for left, right in zip(ranges, ranges[1:])),
                "unordered or overlapping named destination ranges")
        ends = ranges[0][0], ranges[-1][1]
        if depth or "/Limits" in root:
            limits = root.get("/Limits")
            require(type(limits) is ArrayObject and len(limits) == 2 and
                    tuple(map(self._name, limits)) == ends, "disputed named destination limits")
        return ends

    def resolve(self, name):
        from pypdf.generic import ArrayObject, DictionaryObject, NameObject

        require(name in self._entries, "named destination does not exist")
        entry = self._entries[name].get_object()
        if type(entry) is DictionaryObject:
            keys = set(entry)
            require(keys == {"/D"} or (keys == {"/D", "/S"} and
                    type(entry.get("/S")) is NameObject and entry["/S"] == "/GoTo"),
                    "unsupported named destination dictionary")
            entry = entry["/D"]
        require(type(entry) is ArrayObject and _local_destination(entry),
                "malformed named destination fit")
        ref, mode, *offsets = entry
        require(ref in self._pages, "named destination not in document page tree")
        return self._pages[ref], [ref.idnum, ref.generation], mode, offsets


def check_engine_target(page, annot, expected):
    """Get destination metadata by annotation handle; never open a target page."""
    from pypdf.generic import NullObject
    from pypdfium2 import raw as api

    modes = {"/XYZ": api.PDFDEST_VIEW_XYZ, "/Fit": api.PDFDEST_VIEW_FIT,
             "/FitH": api.PDFDEST_VIEW_FITH, "/FitV": api.PDFDEST_VIEW_FITV,
             "/FitR": api.PDFDEST_VIEW_FITR, "/FitB": api.PDFDEST_VIEW_FITB,
             "/FitBH": api.PDFDEST_VIEW_FITBH, "/FitBV": api.PDFDEST_VIEW_FITBV}
    number, _, fit, values = expected
    link = api.FPDFAnnot_GetLink(annot)
    action = api.FPDFLink_GetAction(link) if link else None
    require(action and api.FPDFAction_GetType(action) == api.PDFACTION_GOTO,
            "PDFium could not verify local destination action")
    dest = api.FPDFAction_GetDest(page.pdf, action)
    require(dest and api.FPDFDest_GetDestPageIndex(page.pdf, dest) == number-1,
            "destination page differs between readers")
    count, args = c_ulong(), (c_float*4)()
    require(api.FPDFDest_GetView(dest, byref(count), args) == modes[fit]
            and count.value == len(values)
            and all(type(value) is NullObject or
                    isclose(float(value), args[i], rel_tol=1e-6, abs_tol=.001)
                    for i, value in enumerate(values)), "destination fit differs between readers")
