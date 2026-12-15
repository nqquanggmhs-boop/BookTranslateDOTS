"""Exercise the PDF evidence gate without installing any optional packages."""
from contextlib import redirect_stderr, redirect_stdout
import io
import unittest

from tools.check_pdf_intake import CASES, check, selected


class IntakeGateTests(unittest.TestCase):
    def test_require_three_distinct_sentinels(self):
        loader = unittest.defaultTestLoader.loadTestsFromNames
        self.assertTrue(selected(loader(CASES)))
        self.assertFalse(selected(loader(CASES[:1] * 3)))
        self.assertFalse(selected(loader(CASES[:-1])))
        self.assertFalse(selected(loader(CASES[:-1] + ("tests.no_such_case",))))

    def test_incomplete_or_unsuccessful_execution_is_not_evidence(self):
        class Probe(unittest.TestCase):
            def ok(self):
                pass

            def skipped(self):
                self.skipTest("neutral fixture")

            def failed(self):
                self.fail("neutral fixture")

            @unittest.expectedFailure
            def xfail(self):
                self.fail("neutral fixture")

        for last, code in (("ok", 0), ("skipped", 1), ("failed", 1), ("xfail", 1), (None, 1)):
            cases = [Probe("ok"), Probe("ok")]
            if last:
                cases.append(Probe(last))
            with self.subTest(last=last), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                self.assertEqual(check(unittest.TestSuite(cases)), code)
