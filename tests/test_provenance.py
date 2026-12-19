"""Provenance completeness: every claim, for all 12 cells and every catalog metric, is fully traceable."""
import itertools
import unittest
from dataclasses import replace

from _support import RESULTS_SHA256, catalog, original_results, resolve_pointer
from processguard.analysis import run_analysis
from processguard.claims import ClaimBuilder, ProvenanceIncompleteError, provenance_problems
from processguard.metrics import METRICS
from processguard.request import AnalysisRequest, Constraint, Objective

ALL_METRICS = tuple(METRICS)
CONSTRAINT_SETS = [
    (),
    (Constraint("viol_days_SNH", "<", 10), Constraint("viol_days_Ntot", "<", 5)),
    (Constraint("viol_days_SNH", "<=", 5),),
    (Constraint("viol_days_COD", "<=", 0.1), Constraint("EQI", "<=", 6000)),
    (Constraint("OCI", "<=", 9500), Constraint("p95_SNH", "<", 5)),
]
VALUE_TYPES = ("metric_value", "constraint_result", "unconstrained_concern")


class Provenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat, cls.R = catalog(), original_results()
        cls.analyses = []
        for cid in cls.cat.configs:
            for cons in CONSTRAINT_SETS:
                req = AnalysisRequest(constraints=cons, objective=Objective("AE"), config_id=cid,
                                      extra_metrics=ALL_METRICS)
                cls.analyses.append(run_analysis(cls.cat, req))

    def test_every_claim_complete(self):
        n = 0
        for a in self.analyses:
            for c in a.claims:
                self.assertEqual(provenance_problems(c), [], f"{c.claim_id} {c.type}")
                self.assertEqual(c.source_sha256, RESULTS_SHA256)
                n += 1
        self.assertGreater(n, 1000)
        self.__class__.n_claims = n

    def test_all_12_cells_x_all_metrics_covered(self):
        cells = set()
        for a in self.analyses:
            for c in a.claims_of("metric_value"):
                cells.add((c.scenario_id, c.config_id, c.metric_id))
        self.assertEqual(len(cells), 12 * len(ALL_METRICS))

    def test_value_claims_resolve_to_original_results(self):
        for a in self.analyses:
            for c in a.claims:
                if c.type not in VALUE_TYPES:
                    continue
                vals = [resolve_pointer(self.R, p) for p in c.json_paths]
                if len(vals) == 1:
                    self.assertEqual(c.value, vals[0], c.claim_id)
                    continue
                self.assertEqual(c.derived_from["formula"], "AE + PE + ME")
                # exact, in any addition order (floating-point addition is not associative in the last bit)
                orders = {a + b + d for a, b, d in itertools.permutations(vals)}
                self.assertIn(c.value, orders, c.claim_id)

    def test_run_provenance_matches_catalog(self):
        prov = self.cat.raw["provenance"]
        for a in self.analyses:
            for c in a.claims:
                for rid, h, rec in zip(c.run_ids, c.run_artifact_sha256s, c.hash_recorded):
                    match = [p for p in prov.values() if p["run_id"] == rid]
                    self.assertEqual(len(match), 1)
                    self.assertEqual(match[0]["run_npz_sha256"], h)
                    self.assertEqual(match[0]["hash_recorded"], rec)

    def test_claim_config_timestep_window(self):
        for a in self.analyses:
            cfg = self.cat.config(a.request.config_id)
            for c in a.claims:
                self.assertEqual(c.config_id, cfg["id"])
                self.assertEqual(c.timestep_min, cfg["timestep_min"])
                self.assertEqual(c.routing, cfg["routing"])
                self.assertEqual(c.evaluation_window["start_d"], 245.0)
                for p in c.json_paths:
                    if p.startswith("/cells/"):
                        if c.type in VALUE_TYPES:
                            self.assertIn("~1" + cfg["results_key"] + "/", p)

    def test_incomplete_claim_cannot_be_created(self):
        b = ClaimBuilder(self.cat, AnalysisRequest().validated(self.cat))
        good = b.metric_value("S100", "EQI", "T0")
        for field, bad in (("source_sha256", "abc"), ("json_paths", ()), ("run_ids", ()), ("unit", None),
                           ("evaluation_window", {}), ("sensitivity", {}), ("timestep_min", 5)):
            c = replace(good, **{field: bad})
            self.assertIn(field, provenance_problems(c))
        with self.assertRaises(ProvenanceIncompleteError):
            b.add(**{k: v for k, v in good.__dict__.items() if k != "claim_id"} | {"json_paths": ()})


if __name__ == "__main__":
    unittest.main()
