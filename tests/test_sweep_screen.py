"""The per-analysis sweep screen (GET /api/analyses/<id>/sweep, tools/sweep_screen.py): each analysis's limits and goal
checked in code against the 21-level sweep, with provenance, and only where the sweep reproduces the stored runs."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import _m2  # noqa: F401
from _support import catalog, resolve_pointer
from test_m2_api import Server

from processguard import sweep

ROOT = Path(__file__).resolve().parents[1]
GRID = ROOT / "data" / "grid" / "grid_results.json"
CHECK1 = "Which scenario uses the least blower power while keeping ammonia violations under 30 days?"


def req(constraints=(), objective=None, config_id="ref_1min", text=""):
    return {"constraints": [dict(metric=m, operator=o, value=v) for m, o, v in constraints],
            "objective": {"metric": objective, "direction": "minimize"} if objective else None,
            "config_id": config_id, "text": text}


@unittest.skipUnless(GRID.exists(), "the published sweep file is not in this checkout")
class Screen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat, cls.raw = catalog(), GRID.read_bytes()
        cls.doc = json.loads(cls.raw)

    def test_check_1_finds_1_05x_below_the_stored_answer(self):
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0)], "AE", text=CHECK1), {"best": "S125"}, self.raw)
        self.assertEqual(r["status"], "ready")
        self.assertEqual((r["best"], r["lowest_passing"], r["rendered_passing"]), ("G105", "G105", "1.05x to 1.50x"))
        c = r["compared_with_stored"]
        self.assertEqual((c["stored_best"], c["stored_value"], c["sweep_value"], c["difference"], c["percent"]),
                         ("S125", "5,000 kWh/d", "4,200 kWh/d", "800 kWh/d", "16.0%"))
        self.assertTrue(c["lower_in_sweep"])
        o = r["other_step"]
        self.assertEqual((o["config_key"], o["level_id"], o["meets_all"], o["checks"][0]["observed"]),
                         ("B", "G105", True, "24.08 d"))

    def test_pass_and_fail_use_unrounded_values(self):
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<=", 31.015277777777754)]), None, self.raw)
        g100 = next(x for x in r["rows"] if x["level_id"] == "G100")
        self.assertTrue(g100["meets_all"])
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 31.015277777777754)]), None, self.raw)
        g100 = next(x for x in r["rows"] if x["level_id"] == "G100")
        self.assertFalse(g100["meets_all"])

    def test_every_value_resolves_to_its_json_pointer(self):
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0), ("viol_days_Ntot", "<", 5.0)],
                                        "energy_subtotal_AE_PE_ME"), None, self.raw)
        self.assertEqual(r["status"], "ready")
        n = 0
        for row in r["rows"]:
            for m, v in row["values"].items():
                total = 0.0
                for p in row["json_paths"][m]:   # plain left-to-right sum, as the catalogue sums AE + PE + ME
                    total += resolve_pointer(self.doc, p)
                self.assertEqual(v, total)
                n += 1
        self.assertEqual(n, 21 * 3)
        self.assertEqual(r["sha256"], __import__("hashlib").sha256(self.raw).hexdigest())
        self.assertEqual(r["rendered_passing"], "1.05x to 1.10x")

    def test_the_worst_agreement_is_the_numeric_maximum(self):
        r = sweep.screen(self.cat, req(text="What happens at 1.10x aeration?"), None, self.raw)
        worst = max(float(v) for v in r["agreement_with_stored_runs"].values())
        self.assertEqual(r["agreement_worst"], f"{worst:.1e}")
        self.assertGreater(worst, 1e-9)    # OCI differs at about 4e-08, which a text sort would hide behind 5.8e-10

    def test_asked_levels(self):
        self.assertEqual(sweep.asked_levels("What happens at 1.10x aeration, or 1.1 times, or 1.12x?"), [1.1, 1.12])
        r = sweep.screen(self.cat, req(text="What happens at 1.10x aeration? And at 1.12x and 1.25x?"), None,
                         self.raw)
        got = {a["rendered_level"]: (a["simulated"], a["level_id"], a["stored_scenario"]) for a in r["asked"]}
        self.assertEqual(got, {"1.10x": (True, "G110", None), "1.12x": (False, None, None),
                               "1.25x": (True, "G125", "S125")})
        self.assertIsNone(r["passing"])

    def test_declines_by_name(self):
        r = sweep.screen(self.cat, req([("viol_days_BOD5", "<", 5.0)]), None, self.raw)
        self.assertEqual((r["status"], r["metric"]), ("metric_not_swept", "viol_days_BOD5"))
        self.assertNotIn("rows", r)
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0)], config_id="pkg_1min"), None, self.raw)
        self.assertEqual(r["status"], "config_not_swept")
        self.assertEqual(sweep.screen(self.cat, req(), None, self.raw)["status"], "nothing_to_screen")

    def test_a_sweep_that_does_not_reproduce_the_stored_runs_is_not_screened(self):
        doc = json.loads(self.raw)
        doc["cells"]["G100/A"]["viol_days_SNH"] += 0.01
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0)]), None, json.dumps(doc).encode())
        self.assertEqual(r["status"], "metric_not_swept")

    def test_limits_no_stored_run_meets(self):
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0), ("viol_days_Ntot", "<", 5.0)], "EQI"),
                         {"best": None, "feasible_set": []}, self.raw)
        self.assertEqual((r["stored_feasible"], r["rendered_passing"], r["best"]), ([], "1.05x to 1.10x", "G105"))
        self.assertIsNone(r["compared_with_stored"])

    def test_15_minute_requests_screen_the_15_minute_cells(self):
        r = sweep.screen(self.cat, req([("viol_days_SNH", "<", 30.0)], "AE", config_id="ref_15min"),
                         {"best": "S125"}, self.raw)
        self.assertEqual((r["config_key"], r["best"], r["other_step"]["config_key"]), ("B", "G105", "A"))

    def test_missing_or_broken_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sweep.screen_file(self.cat, req(), None, Path(d) / "x.json")["status"], "not_ready")
            p = Path(d) / "bad.json"
            p.write_text("{")
            self.assertEqual(sweep.screen_file(self.cat, req(), None, p)["status"], "unavailable")

    def test_offline_tool_matches(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import sweep_screen as tool
        with tempfile.TemporaryDirectory() as d:
            b = Path(d) / "b.json"
            b.write_text(json.dumps({"request": req([("viol_days_SNH", "<", 30.0)], "AE", text=CHECK1),
                                     "outcome": {"best": "S125"}}))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(tool.main([str(b)]), 0)
        self.assertIn("Best passing level on the goal: 1.05x (4,200 kWh/d)", out.getvalue())
        self.assertIn("800 kWh/d (16.0%) lower", out.getvalue())


@unittest.skipUnless(GRID.exists(), "the published sweep file is not in this checkout")
class Endpoint(unittest.TestCase):
    def test_screen_for_a_finished_analysis(self):
        old = os.environ.get("PG_SWEEP_FILE")
        os.environ["PG_SWEEP_FILE"] = str(GRID)
        s = Server()
        try:
            code, body, _ = s.req("POST", "/api/analyses", {"text": CHECK1, "review_before_run": False})
            self.assertIn(code, (200, 201, 202))
            aid = body["id"]
            s.wait(aid, ("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED"))
            code, body, _ = s.req("GET", f"/api/analyses/{aid}/sweep")
            self.assertEqual(code, 200)
            self.assertEqual((body["analysis_id"], body["status"], body["best"]), (aid, "ready", "G105"))
            code, body, _ = s.req("GET", f"/api/analyses/{aid}/bundle")
            self.assertEqual(code, 200)
            self.assertNotIn("sweep", body)   # the evidence bundle and its hash are unchanged
        finally:
            s.close()
            if old is None:
                os.environ.pop("PG_SWEEP_FILE", None)
            else:
                os.environ["PG_SWEEP_FILE"] = old


if __name__ == "__main__":
    unittest.main()
