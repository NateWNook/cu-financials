"""Tests for the pipeline, run against small synthetic zips in NCUA's layout.

The fixture institutions are fictional. Run with:  python -m unittest discover tests
"""
import csv
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import build_dataset  # noqa: E402


def _csv(rows):
    buf = io.StringIO()
    csv.writer(buf, quoting=csv.QUOTE_NONNUMERIC).writerows(rows)
    return buf.getvalue()


def make_zip(path, profiles, fs220, fs220a):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("FOICU.txt", _csv([["CU_NUMBER", "CYCLE_DATE", "CU_NAME", "CITY", "STATE"]] + profiles))
        zf.writestr("FS220.txt", _csv([["CU_NUMBER", "CYCLE_DATE", "ACCT_010"]] + fs220))
        zf.writestr("FS220A.txt", _csv(
            [["CU_NUMBER", "CYCLE_DATE", "ACCT_661A", "ACCT_115", "ACCT_117", "ACCT_997"]] + fs220a))


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.current = tmp / "call-report-data-2026-09.zip"
        self.prior = tmp / "call-report-data-2025-12.zip"
        make_zip(
            self.current,
            [[1, "9/30/2026", "EXAMPLE ONE", "Springfield", "MN"],
             [2, "9/30/2026", "EXAMPLE TWO", "Riverton", "FL"],
             [3, "9/30/2026", "NEW CHARTER", "Lakeside", "TX"]],
            [[1, "9/30/2026", 1100], [2, "9/30/2026", 500], [3, "9/30/2026", 200]],
            [[1, "9/30/2026", 9, 60, 15, 110], [2, "9/30/2026", -3, 20, 5, 40], [3, "9/30/2026", 1.5, 8, 2, 20]],
        )
        make_zip(
            self.prior,
            [[1, "12/31/2025", "EXAMPLE ONE", "Springfield", "MN"],
             [2, "12/31/2025", "EXAMPLE TWO", "Riverton", "FL"]],
            [[1, "12/31/2025", 900], [2, "12/31/2025", 500]],
            [[1, "12/31/2025", 10, 70, 20, 90], [2, "12/31/2025", 1, 25, 6, 44]],
        )
        self.dataset = build_dataset.build(self.current, self.prior)
        self.by_name = {r["name"]: r for r in self.dataset["credit_unions"]}

    def tearDown(self):
        self.tmp.cleanup()

    def test_metadata(self):
        self.assertEqual(self.dataset["as_of"], "2026-09")
        self.assertEqual(self.dataset["count"], 3)
        self.assertAlmostEqual(self.dataset["annualisation_factor"], 12 / 9)

    def test_sorted_by_assets(self):
        assets = [r["total_assets"] for r in self.dataset["credit_unions"]]
        self.assertEqual(assets, sorted(assets, reverse=True))

    def test_roaa_and_roe(self):
        one = self.by_name["EXAMPLE ONE"]
        # annualised income 9 * 12/9 = 12; average assets (1100 + 900) / 2 = 1000
        self.assertEqual(one["roaa"], 1.2)
        # average net worth (110 + 90) / 2 = 100
        self.assertEqual(one["roe"], 12.0)
        self.assertEqual(one["total_income_ytd"], 75)

    def test_negative_income(self):
        two = self.by_name["EXAMPLE TWO"]
        self.assertEqual(two["roaa"], -0.8)   # -3 * 12/9 = -4; -4 / 500
        self.assertEqual(two["roe"], -9.52)   # -4 / 42

    def test_previous_quarters(self):
        self.assertEqual(build_dataset.previous_quarters(2026, 9, 3), ["2025-12", "2026-03", "2026-06"])
        self.assertEqual(len(build_dataset.previous_quarters(2026, 9, 8)), 8)
        self.assertEqual(build_dataset.previous_quarters(2026, 9, 8)[0], "2024-09")

    def test_asset_history(self):
        dataset = build_dataset.build(self.current, self.prior, [self.prior])
        self.assertEqual(dataset["history_periods"], ["2025-12", "2026-09"])
        by_name = {r["name"]: r for r in dataset["credit_unions"]}
        self.assertEqual(by_name["EXAMPLE ONE"]["assets_history"], [900, 1100])
        self.assertEqual(by_name["NEW CHARTER"]["assets_history"], [None, 200])

    def test_history_defaults_to_current_quarter_only(self):
        self.assertEqual(self.dataset["history_periods"], ["2026-09"])
        self.assertEqual(self.by_name["EXAMPLE ONE"]["assets_history"], [1100])

    def test_no_prior_year_end(self):
        new = self.by_name["NEW CHARTER"]
        self.assertFalse(new["prior_year_end_available"])
        self.assertEqual(new["roaa"], 1.0)    # 1.5 * 12/9 = 2; 2 / 200


if __name__ == "__main__":
    unittest.main()
