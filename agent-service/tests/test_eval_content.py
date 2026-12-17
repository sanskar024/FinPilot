from unittest import TestCase

from evals.run_evals import contains_expected


class TestContent(TestCase):
    def test_numeric_matches(self):
        for answer in ("1.8 months.", "Runway is 1.80.", "(1.8)"):
            self.assertTrue(contains_expected(answer, "1.8"), answer)

    def test_numeric_false_positives(self):
        for answer in ("11.8", "1.85", "-1.8", "1,001.8", "unknown"):
            self.assertFalse(contains_expected(answer, "1.8"), answer)

    def test_text(self):
        self.assertTrue(contains_expected("CRITICAL risk", "critical"))
        self.assertFalse(contains_expected("Low risk", "critical"))
