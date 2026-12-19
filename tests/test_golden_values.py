"""Golden values: the catalog must equal the ORIGINAL research results.json exactly, for all 12 cells."""
import unittest

from _support import catalog, original_results
from processguard.metrics import CATALOG_METRIC_IDS

KEY = {"ref_1min": "A", "ref_15min": "B", "pkg_1min": "C", "pkg_15min": "D"}

# (scenario, config key, metric, stored value) as listed in PHASE3A_REVIEW.md §3
GOLDEN = [
    ("S100", "A", "EQI", 5655.915082406413),
    ("S075", "A", "EQI", 14270.28740548617), ("S125", "A", "EQI", 5831.603172170282),
    ("S075", "A", "OCI", 8133.5320), ("S100", "A", "OCI", 9196.8391), ("S125", "A", "OCI", 10204.4340),
    ("S075", "A", "viol_days_SNH", 342.1563), ("S100", "A", "viol_days_SNH", 31.0153),
    ("S125", "A", "viol_days_SNH", 2.9708),
    ("S075", "A", "viol_days_Ntot", 264.3160), ("S100", "A", "viol_days_Ntot", 0.4951),
    ("S125", "A", "viol_days_Ntot", 21.1750),
    ("S125", "B", "viol_days_SNH", 5.0833), ("S125", "C", "viol_days_SNH", 3.1819),
    ("S125", "D", "viol_days_SNH", 5.1875),
    ("S100", "B", "viol_days_SNH", 42.9895), ("S100", "C", "viol_days_SNH", 31.5194),
    ("S100", "D", "viol_days_SNH", 43.4896),
    ("S075", "A", "AE", 3000.0), ("S100", "A", "AE", 4000.0), ("S125", "A", "AE", 5000.0),
    ("S100", "D", "EQI", 5765.4988),
]


class GoldenValues(unittest.TestCase):
    def test_all_12_cells_all_metrics_exact(self):
        R, cat = original_results(), catalog()
        n = 0
        for sid in cat.scenarios:
            for cid, key in KEY.items():
                for m in CATALOG_METRIC_IDS:
                    orig = R["cells"][f"{sid}/{key}"][m]
                    got = cat.value(sid, cid, m).value
                    self.assertEqual(got, orig, f"{sid}/{key}.{m}")
                    self.assertEqual(repr(got), repr(orig))
                    n += 1
        self.assertEqual(n, 12 * len(CATALOG_METRIC_IDS))

    def test_listed_golden_values(self):
        cat = catalog()
        inv = {v: k for k, v in KEY.items()}
        for sid, key, m, expected in GOLDEN:
            got = cat.value(sid, inv[key], m).value
            self.assertAlmostEqual(got, expected, delta=5e-5, msg=f"{sid}/{key}.{m}")
        self.assertEqual(cat.value("S100", "ref_1min", "EQI").value, 5655.915082406413)

    def test_derived_energy_subtotal(self):
        cat = catalog()
        for sid, exp in (("S075", 4208.8742), ("S100", 5208.8974), ("S125", 6208.8993)):
            cv = cat.value(sid, "ref_1min", "energy_subtotal_AE_PE_ME")
            self.assertAlmostEqual(cv.value, exp, delta=5e-5)
            self.assertEqual(cv.derived_formula, "AE + PE + ME")
            self.assertEqual(len(cv.json_paths), 3)

    def test_robustness_copied_verbatim(self):
        R, cat = original_results(), catalog()
        self.assertEqual(cat.robustness["decisions"], R["decisions"])
        self.assertEqual(cat.robustness["pareto"], R["pareto"])
        self.assertEqual(cat.robustness["rules"], R["rules"])
        for k in "ABCD":
            self.assertEqual(R["pareto"]["sets"][k], ["S075", "S100"])


if __name__ == "__main__":
    unittest.main()
