"""M3 near-threshold display: a PASS never looks like a FAIL because of rounding (and vice versa)."""
import json
import re
import unittest

import _m2
from _support import catalog

from processguard.analysis import run_analysis
from processguard.claims import constraint_display, threshold_decimals
from processguard.request import AnalysisRequest, Constraint

NUM = re.compile(r"[-+]?\d[\d,]*\.?\d*")


def num(s):
    return float(NUM.search(s).group(0).replace(",", ""))


class TestDisplayRule(unittest.TestCase):
    CASES = [  # metric, observed, operator, threshold, expected pass (unrounded)
        ("viol_days_Ntot", 0.99999, "<", 1.0, True),
        ("viol_days_Ntot", 0.9999899999999684, "<", 1.0, True),
        ("viol_days_Ntot", 0.99999, "<=", 1.0, True),
        ("viol_days_Ntot", 1.00001, "<", 1.0, False),
        ("viol_days_Ntot", 1.00001, "<=", 1.0, False),
        ("viol_days_Ntot", 1.00001, ">", 1.0, True),
        ("viol_days_Ntot", 1.00001, ">=", 1.0, True),
        ("viol_days_Ntot", 0.99999, ">", 1.0, False),
        ("viol_days_Ntot", 0.99999, ">=", 1.0, False),
        ("viol_days_SNH", 31.0153, "<", 31.0, False),
        ("viol_days_SNH", 30.9951, "<", 31.0, True),
        ("viol_days_SNH", 31.0049, ">", 31.0, True),
        ("EQI", 5999.9996, "<", 6000.0, True),
        ("EQI", 6000.0004, ">", 6000.0, True),
        ("viol_days_TSS", 1.0000000004, ">", 1.0, True),
    ]

    def test_display_agrees_with_unrounded_comparison(self):
        ops = {"<": float.__lt__, "<=": float.__le__, ">": float.__gt__, ">=": float.__ge__}
        for m, obs, op, thr, ok in self.CASES:
            self.assertEqual(ops[op](obs, thr), ok)
            d = constraint_display(m, obs, thr, op, ok)
            self.assertEqual(d["verdict"], "PASS" if ok else "FAIL", (m, obs, op))
            shown_o, shown_t = num(d["observed"]), num(d["threshold"])
            self.assertNotEqual(d["observed"], d["threshold"], (m, obs, op, d))
            self.assertEqual(ops[op](shown_o, shown_t), ok, f"displayed {d['observed']} {op} {d['threshold']}")
            self.assertNotEqual(num(d["margin"]), 0.0, d)

    def test_regression_099999_lt_1(self):
        d = constraint_display("viol_days_Ntot", 0.9999899999999684, 1.0, "<", True)
        self.assertEqual((d["observed"], d["threshold"], d["verdict"]), ("0.99999 d", "1.00000 d", "PASS"))
        self.assertTrue(d["precision_raised"])

    def test_regression_greater_than(self):
        d = constraint_display("viol_days_Ntot", 0.99999, 1.0, ">", False)
        self.assertEqual((d["observed"], d["threshold"], d["verdict"]), ("0.99999 d", "1.00000 d", "FAIL"))
        d = constraint_display("viol_days_Ntot", 1.00001, 1.0, ">", True)
        self.assertEqual((d["observed"], d["threshold"], d["verdict"]), ("1.00001 d", "1.00000 d", "PASS"))

    def test_exact_equality_label_carries_operator(self):
        self.assertEqual(constraint_display("viol_days_Ntot", 1.0, 1.0, "<=", True)["verdict"], "PASS")
        self.assertEqual(constraint_display("viol_days_Ntot", 1.0, 1.0, "<", False)["verdict"], "FAIL")
        self.assertEqual(threshold_decimals(1.0, 1.0, 2), 2)

    def test_far_values_keep_default_precision(self):
        d = constraint_display("viol_days_SNH", 342.1563, 10.0, "<", False)
        self.assertEqual((d["observed"], d["precision_raised"]), ("342.16 d", False))


class TestRealCells(unittest.TestCase):
    """The two real 0.99999 d cells (S100 Ntot and S100/S125 TSS in the 15-minute MATLAB-reference configuration)."""

    def run_req(self, metric, op, thr, cfg="ref_15min"):
        return run_analysis(catalog(), AnalysisRequest(constraints=(Constraint(metric, op, thr),), config_id=cfg))

    def test_ntot_lt_1_15min(self):
        a = self.run_req("viol_days_Ntot", "<", 1.0)
        c = next(x for x in a.claims if x.type == "constraint_result" and x.scenario_id == "S100")
        self.assertTrue(c.constraint["pass"])
        self.assertEqual((c.rendered, c.constraint["rendered_threshold"], c.constraint["verdict"]),
                         ("0.99999 d", "1.00000 d", "PASS"))
        self.assertNotIn("1.00 d", c.rendered)
        mv = [x for x in a.claims if x.type == "metric_value" and x.scenario_id == "S100" and x.metric_id == "viol_days_Ntot"]
        for x in mv:
            self.assertEqual(x.rendered, "0.99999 d")

    def test_ntot_gt_1_15min_fails(self):
        a = self.run_req("viol_days_Ntot", ">", 1.0)
        c = next(x for x in a.claims if x.type == "constraint_result" and x.scenario_id == "S100")
        self.assertFalse(c.constraint["pass"])
        self.assertEqual((c.rendered, c.constraint["verdict"]), ("0.99999 d", "FAIL"))

    def test_tss_lt_1_15min(self):
        a = self.run_req("viol_days_TSS", "<", 1.0)
        for sid in ("S100", "S125"):
            c = next(x for x in a.claims if x.type == "constraint_result" and x.scenario_id == sid)
            self.assertEqual((c.rendered, c.constraint["verdict"]), ("0.99999 d", "PASS"))

    def test_per_config_display_in_reference_config(self):
        a = self.run_req("viol_days_Ntot", "<", 1.0, cfg="ref_1min")
        c = next(x for x in a.claims if x.type == "constraint_result" and x.scenario_id == "S100")
        pc = c.sensitivity["per_config_display"]
        self.assertEqual(pc["B"]["observed"], "0.99999 d")
        self.assertEqual(pc["B"]["verdict"], "PASS")

    def test_end_to_end_report_r43(self):
        store, o = _m2.mem_orch()
        aid = _m2.run_text(o, "Keep total nitrogen violations under 1 day in the 15-minute configuration.")
        a = store.get(aid)
        self.assertEqual(a["state"], "COMPLETED")
        md = a["final_report_md"]
        self.assertIn("0.99999 d", md)
        self.assertIn("PASS vs 1.00000 d", md)
        self.assertNotRegex(md, r"S100[^\n]*\b1\.00 d[^\n]*PASS")
        claims = store.claims(aid)
        self.assertTrue(any(c["constraint"] and c["constraint"]["verdict"] == "PASS" and c["rendered"] == "0.99999 d"
                            for c in claims))
        self.assertEqual(json.loads(a["verification_json"])["status"], "pass")


if __name__ == "__main__":
    unittest.main()
