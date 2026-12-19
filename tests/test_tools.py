import unittest

from _support import catalog, original_results
from processguard import tools as T
from processguard.catalog import UnsupportedScenarioError
from processguard.metrics import UnsupportedMetricError
from processguard.request import AnalysisRequest, Constraint, Objective, RequestValidationError

SIDS = ("S075", "S100", "S125")


class Tools(unittest.TestCase):
    def test_pareto_matches_research_for_all_configs(self):
        cat, R = catalog(), original_results()
        for cfg in cat.configs.values():
            out = T.identify_pareto_front(cat, SIDS, cfg["id"]).output
            self.assertEqual(out["front"], R["pareto"]["sets"][cfg["results_key"]], cfg["id"])
            self.assertEqual([d["dominated"] for d in out["dominance"]], ["S125"])

    def test_best_matches_research_decisions_M1_to_M7(self):
        cat, R = catalog(), original_results()
        for did, d in R["decisions"].items():
            for cfg in cat.configs.values():
                out = T.compare_scenarios(cat, SIDS, cfg["id"], (d["metric"],)).output[d["metric"]]
                self.assertEqual(out["best"], d["best_per_config"][cfg["results_key"]], f"{did} {cfg['id']}")

    def test_evaluate_constraints_demo_a(self):
        cat = catalog()
        cons = (Constraint("viol_days_SNH", "<", 10), Constraint("viol_days_Ntot", "<", 5))
        out = T.evaluate_constraints(cat, SIDS, "ref_1min", cons).output
        self.assertEqual(out["feasible_set"], [])
        r = {(x["scenario_id"], x["constraint_index"]): x for x in out["rows"]}
        self.assertFalse(r[("S100", 0)]["pass"])
        self.assertAlmostEqual(r[("S100", 0)]["exceedance"], 21.0153, delta=5e-5)
        self.assertTrue(r[("S100", 1)]["pass"])
        self.assertTrue(r[("S125", 0)]["pass"])
        self.assertAlmostEqual(r[("S125", 1)]["exceedance"], 16.1750, delta=5e-5)

    def test_operators_strict_vs_inclusive(self):
        c = T.passes
        self.assertTrue(c(5.0, Constraint("viol_days_SNH", "<=", 5)))
        self.assertFalse(c(5.0, Constraint("viol_days_SNH", "<", 5)))
        self.assertTrue(c(5.0, Constraint("viol_days_SNH", ">=", 5)))
        self.assertFalse(c(5.0, Constraint("viol_days_SNH", ">", 5)))

    def test_thresholds_never_altered(self):
        cat = catalog()
        out = T.evaluate_constraints(cat, SIDS, "ref_1min", (Constraint("viol_days_SNH", "<=", 31),)).output
        for row in out["rows"]:
            self.assertEqual(row["threshold"], 31)
        s100 = next(r for r in out["rows"] if r["scenario_id"] == "S100")
        self.assertFalse(s100["pass"])  # 31.0153 > 31: not relaxed
        self.assertTrue(s100["near_threshold"])

    def test_routing_sensitive_cod(self):
        cat = catalog()
        out = T.check_sensitivity(cat, SIDS, ("viol_days_COD",), (Constraint("viol_days_COD", "<=", 0.1),)).output
        for r in out["constraints"]:
            self.assertEqual(r["stability"], "SENSITIVE_TO_ROUTING", r["scenario_id"])
        self.assertEqual(out["feasible_set_by_config"], {"A": [], "B": [], "C": list(SIDS), "D": list(SIDS)})

    def test_classify_stability(self):
        f = T.classify_stability
        self.assertEqual(f(dict(A=True, B=True, C=True, D=True)), "STABLE_ACROSS_TESTED_CONFIGS")
        self.assertEqual(f(dict(A=True, B=False, C=True, D=False)), "SENSITIVE_TO_TIMESTEP")
        self.assertEqual(f(dict(A=False, B=False, C=True, D=True)), "SENSITIVE_TO_ROUTING")
        self.assertEqual(f(dict(A=True, B=False, C=False, D=False)), "SENSITIVE_TO_BOTH")

    def test_unsupported_scenarios_are_refused_not_interpolated(self):
        cat = catalog()
        for bad in ("KLa100", "S090", "S110", "custom"):
            with self.assertRaises(UnsupportedScenarioError):
                cat.value(bad, "ref_1min", "EQI")
            with self.assertRaises(UnsupportedScenarioError):
                AnalysisRequest(scenario_ids=("S100", bad)).validated(cat)

    def test_request_validation(self):
        cat = catalog()
        bad = [
            AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 3), Constraint("viol_days_SNH", ">=", 10))),
            AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 400),)),
            AnalysisRequest(constraints=(Constraint("viol_days_SNH", "~", 3),)),
            AnalysisRequest(constraints=(Constraint("OCI", "<=", -1),)),
            AnalysisRequest(constraints=(Constraint("SP", "<=", 3000),)),
            AnalysisRequest(objective=Objective("SP")),
            AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", float("nan")),)),
        ]
        for r in bad:
            with self.assertRaises(RequestValidationError):
                r.validated(cat)
        with self.assertRaises(UnsupportedMetricError):
            AnalysisRequest(constraints=(Constraint("dollars", "<=", 5),)).validated(cat)

    def test_tool_results_are_traceable(self):
        cat = catalog()
        tr = T.retrieve_simulation_evidence(cat, SIDS, "ref_1min", ("EQI", "energy_subtotal_AE_PE_ME"))
        self.assertTrue(tr.json_paths)
        self.assertEqual(tr.catalog_manifest_sha256, cat.manifest_sha256)
        self.assertIn("/cells/S100~1A/EQI", tr.json_paths)


if __name__ == "__main__":
    unittest.main()
