"""Require actual, successful execution of the synthetic PDF intake sentinels."""
from __future__ import annotations

from importlib import metadata
from pathlib import Path
import sys
import unittest


CASES = (
    "tests.test_adapters.AdapterTests.test_pdf_init_on_broken_file_never_leaves_partial_output",
    "tests.test_intake.IntakeTests.test_pdf_page_range_stable_ids_and_blank_page_failure",
    "tests.test_workflow.Workflow.test_pdf_mixed_pages_warn_but_image_only_still_blocks",
)


def main() -> int:
    try:
        version = metadata.version("pypdf")
    except metadata.PackageNotFoundError:
        version = "missing"
    if version != "6.21.4":
        print(f"PDF intake requires pypdf 6.21.4, found {version}", file=sys.stderr)
        return 2

    # Resolve the pinned dependency before adding this checkout to the test path.
    import pypdf
    if pypdf.__version__ != version:
        print("PDF intake: pypdf import/version mismatch", file=sys.stderr)
        return 2

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    suite = unittest.defaultTestLoader.loadTestsFromNames(CASES)
    if not selected(suite):
        print("PDF intake: missing or misidentified test", file=sys.stderr)
        return 1
    return check(suite)


def selected(suite: unittest.TestSuite) -> bool:
    # loadTestsFromNames creates one inner suite per fully qualified method.
    return (len(set(CASES)) == 3 and len(CASES) == 3
            and tuple(test.id() for group in suite for test in group) == CASES)


def check(suite: unittest.TestSuite) -> int:
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not result.wasSuccessful() or result.testsRun != len(CASES)
            or result.skipped or result.expectedFailures):
        print("PDF intake: every named test must run and pass", file=sys.stderr)
        return 1
    print(f"PDF intake: {result.testsRun} passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
