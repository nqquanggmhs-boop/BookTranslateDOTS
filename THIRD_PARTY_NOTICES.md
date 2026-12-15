# Provenance and third-party notices

BookTranslateDOTS is an independent implementation of local interchange formats.
This notice does not license private project code, source documents, extracted
artwork, translations or glossaries for redistribution.

## Luka-Loop 1.1.87

The supplied Luka-Loop source informed the page-marker contract in
`tools/src/chunk_ops.py`, the full on-disk figure manifest in
`tools/src/figure_detector/extract.py`, and containment checks in
`tools/src/path_guards.py`. BookTranslateDOTS implements its own readers;
it neither bundles Luka's binaries nor runs its workflows, OCR, PDF renderer
or PyMuPDF/MuPDF. The original Luka-Loop notice is retained below for attribution.

```text
MIT License

Copyright (c) 2026 Nguyễn Đức Anh

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## GMHS Content Pipeline

Owner-supplied source informed the batch adapter (analyze_pdf.py), split-marker
contract, common translation for multiple outputs and literal glossary checks
(qa_check.py, validate_nbme_mcq.py). The old scripts are not vendored. The new
schema makes units immutable by hash, validates each table cell and shares one
rules engine for translations and study drafts. It deliberately omits personal
paths, agent settings, the private glossary, study data, legacy databases and
the downstream application importer. This is not a drop-in binary or package
replacement.

## Optional PDF text extraction

The core uses only Python's standard library. A separately installed
[pypdf](https://github.com/py-pdf/pypdf/blob/main/LICENSE) distribution is used
only by the PDF intake path and its optional test. pypdf 6.21.4 was tested
locally with its BSD-3-Clause license. No pypdf source or binary is included
here. Preserve its own notices if distributing a bundle in future.

GitHub Actions references the official [checkout](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1)
and [setup-python](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0)
actions by pinned revisions. No external service is needed to run the CLI.
