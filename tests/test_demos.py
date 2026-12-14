"""Required demo outcomes (PHASE3A_REVIEW.md §3)."""
import unittest

from _support import catalog
from processguard.analysis import run_analysis
from processguard.report import DYNAMIC_END, DYNAMIC_START, render_report
from processguard.request import AnalysisRequest, Constraint, Objective, Unsupported

DEMO_A = AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<", 10), Constraint("viol_days_Ntot", "<", 5)),
                         objective=Objective("AE"), text="Cut aeration electricity ...")
DEMO_B = AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 5),), objective=Objective("AE"))
DEMO_C = AnalysisRequest(unsupported=(Unsupported("UNSIMULATED_SETTING", "Set KLa to 100 in reactors 3 and 4"),
                                      Unsupported("REAL_PLANT_SAFETY", "tell me if it's safe for my plant")))


def cr(a, sid, idx=0):
    return next(c for c in a.claims_of("constraint_result") if c.scenario_id == sid and c.constraint["index"] == idx)


class DemoA(unittest.TestCase):
    def test_infeasible_in_every_tested_configuration(self):
        cat = catalog()
        for cid in cat.configs:
            a = run_analysis(cat, AnalysisRequest(constraints=DEMO_A.constraints, objective=DEMO_A.objective,
                                                  config_id=cid))
            self.assertEqual(a.outcome.cls, "INFEASIBLE", cid)
            self.assertEqual(a.outcome.feasible_set, [])
            self.assertEqual(a.outcome.headline,
                             "None of the tested operating scenarios satisfies all selected constraints.")

    def test_values_exceedances_and_stability(self):
        a = run_analysis(catalog(), DEMO_A)
        exp = {("S075", 0): ("342.16 d", False, "332.16 d"), ("S075", 1): ("264.32 d", False, "259.32 d"),
               ("S100", 0): ("31.02 d", False, "21.02 d"), ("S100", 1): ("0.50 d", True, "0.00 d"),
               ("S125", 0): ("2.97 d", True, "0.00 d"), ("S125", 1): ("21.18 d", False, "16.18 d")}
        for (sid, i), (rendered, ok, exc) in exp.items():
            c = cr(a, sid, i)
            self.assertEqual(c.rendered, rendered)
            self.assertEqual(c.constraint["pass"], ok)
            self.assertEqual(c.constraint["rendered_exceedance"], exc)
            self.assertEqual(c.sensitivity["result_stability"], "STABLE_ACROSS_TESTED_CONFIGS")
        f = a.claims_of("feasibility")[0]
        self.assertEqual(f.value, [])
        self.assertEqual(f.sensitivity["result_stability"], "STABLE_ACROSS_TESTED_CONFIGS")
        self.assertEqual(f.detail["feasible_set_by_config"], {"A": [], "B": [], "C": [], "D": []})
        ae = {c.scenario_id: c.rendered for c in a.claims_of("metric_value") if c.metric_id == "AE"}
        self.assertEqual(ae, {"S075": "3,000 kWh/d", "S100": "4,000 kWh/d", "S125": "5,000 kWh/d"})
        self.assertIsNone(a.outcome.best)

    def test_no_pick_without_priority_and_labelled_pick_with_priority(self):
        a = run_analysis(catalog(), DEMO_A)
        self.assertIsNone(a.outcome.closest_under_priority)
        p = run_analysis(catalog(), AnalysisRequest(constraints=DEMO_A.constraints, objective=DEMO_A.objective,
                                                    priority_order=("viol_days_SNH",)))
        self.assertEqual(p.outcome.cls, "INFEASIBLE")
        self.assertEqual(p.outcome.closest_under_priority, "S125")
        self.assertIn("still violates a selected constraint", render_report(catalog(), p))


class DemoB(unittest.TestCase):
    def test_feasible_unique_primary_with_timestep_sensitivity(self):
        a = run_analysis(catalog(), DEMO_B)
        self.assertEqual(a.outcome.cls, "FEASIBLE_UNIQUE")
        self.assertEqual(a.outcome.feasible_set, ["S125"])
        c = cr(a, "S125")
        self.assertEqual(c.rendered, "2.97 d")
        self.assertEqual(c.sensitivity["result_stability"], "SENSITIVE_TO_TIMESTEP")
        self.assertEqual(c.sensitivity["per_config_pass"], {"A": True, "B": False, "C": True, "D": False})
        self.assertAlmostEqual(c.sensitivity["per_config_values"]["B"], 5.0833, delta=5e-5)
        self.assertAlmostEqual(c.sensitivity["per_config_values"]["D"], 5.1875, delta=5e-5)
        s = a.claims_of("sensitivity")
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0].detail["rendered_per_config"], {"A": "2.97 d", "B": "5.08 d", "C": "3.18 d", "D": "5.19 d"})
        self.assertIn({"code": "SENSITIVE_TO_TIMESTEP", "scenario_id": "S125", "constraint_index": 0},
                      a.outcome.flags)

    def test_unconstrained_ntot_concern(self):
        a = run_analysis(catalog(), DEMO_B)
        n = [c for c in a.claims_of("unconstrained_concern") if c.metric_id == "viol_days_Ntot"]
        self.assertEqual(len(n), 1)
        self.assertEqual((n[0].scenario_id, n[0].rendered), ("S125", "21.18 d"))

    def test_fails_in_both_15min_configs(self):
        for cid in ("ref_15min", "pkg_15min"):
            a = run_analysis(catalog(), AnalysisRequest(constraints=DEMO_B.constraints, objective=DEMO_B.objective,
                                                        config_id=cid))
            self.assertEqual(a.outcome.cls, "INFEASIBLE", cid)
        a = run_analysis(catalog(), AnalysisRequest(constraints=DEMO_B.constraints, config_id="pkg_1min"))
        self.assertEqual(a.outcome.feasible_set, ["S125"])

    def test_report_shows_warning(self):
        r = render_report(catalog(), run_analysis(catalog(), DEMO_B))
        self.assertIn("## Sensitivity warnings", r)
        self.assertIn("ref_15min 5.08 d fail", r)
        self.assertIn("pkg_15min 5.19 d fail", r)


class DemoC(unittest.TestCase):
    def test_unsupported_produces_no_values_and_no_recommendation(self):
        cat = catalog()
        a = run_analysis(cat, DEMO_C)
        self.assertEqual(a.outcome.cls, "NOT_ANSWERABLE")
        self.assertEqual(a.claims, [])
        self.assertEqual(a.plan, ["list_supported_scenarios"])
        self.assertEqual(set(a.results), {"list_supported_scenarios"})
        r = render_report(cat, a)
        dyn = r[r.index(DYNAMIC_START):r.index(DYNAMIC_END)].lower()
        for word in ("recommend", "safe ", "safely", "optimal", "should use", "100 d"):
            self.assertNotIn(word, dyn.replace("safe for my plant", ""))
        self.assertIn("UNSIMULATED_SETTING", r)
        self.assertIn("no interpolation is performed", r)


if __name__ == "__main__":
    unittest.main()
