"""21-level grid tooling (tools/grid/grid_run.py): window, metric definitions and the reproduction gate, tested on a
synthetic plant record (no simulator, no network, no held-out contents)."""
import sys
import unittest

import pytest

np = pytest.importorskip("numpy", reason="the grid tooling tests need numpy; the app itself does not")

from _support import ROOT

sys.path.insert(0, str(ROOT / "tools" / "grid"))
import grid_run as g  # noqa: E402


class _Perf:
    def advanced_quantities(self, a, components):
        return np.stack([a[:, 9] + 1, a[:, 9] + a[:, 8] + 1, a[:, 0] * 3, a[:, 1] * 0.65, a[:, 1] * 0.25], 1)

    def oci(self, pe, ae, me, tss, cm, he, mp):
        return 3 * tss + ae + me + pe + 3 * cm + max(0.0, he - 7 * mp) - 6 * mp


def fake(step):
    b = type("B", (), {})()
    b.simtime = np.arange(0, 609, step)
    n = len(b.simtime)
    rng = np.random.default_rng(1)
    b.y_eff_all = rng.random((n, 21)) * 20
    b.y_eff_all[:, 14] = 20000 + rng.random(n) * 1000
    b.eqi_all, b.iqi_all = rng.random(n), rng.random(n)
    b.perf_factors_all, b.qpass_plant_all = rng.random((n, 12)), rng.random((n, 21))
    b.performance = _Perf()
    return g.metrics(b, np)


class Grid(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(len(g.LEVELS), 21)
        self.assertEqual((g.LEVELS[0], g.LEVELS[-1]), (0.5, 1.5))
        self.assertEqual({g.level_id(s) for s in g.STORED}, {"G075", "G100", "G125"})

    def test_window_matches_the_stored_research_cells(self):
        self.assertEqual((fake(1 / 1440)["n_samples"], round(fake(1 / 1440)["window_last_step_start"], 6)),
                         (524145, 608.988889))
        self.assertAlmostEqual(fake(1 / 1440)["window_span_d"], 363.98958333, places=6)

    def test_gate_picks_the_reproducing_definition_and_flags_a_mismatch(self):
        m = fake(1 / 96)
        cell = {"fw_mean_BOD5": m["fw_mean_BOD5|qdt|0.25"], "p95_TSS": -1.0}
        for k in g.IDENTITY:
            cell[k] = m.get(k, m.get(k + "|qdt"))
        chosen, problems = g.choose_definitions({"S": m}, {"S": cell})
        self.assertEqual(problems, [])
        self.assertEqual(chosen["fw_mean_BOD5"], "fw_mean_BOD5|qdt|0.25")
        self.assertIsNone(chosen["p95_TSS"])
        cell["EQI"] += 1.0
        self.assertEqual([p["field"] for p in g.choose_definitions({"S": m}, {"S": cell})[1]], ["EQI"])

    def test_aggregate_indices_match_within_1e_6_but_trajectory_fields_stay_at_1e_9(self):
        m = fake(1 / 96)
        cell = {k: m.get(k, m.get(k + "|qdt")) for k in g.IDENTITY}
        near = dict(cell, EQI=cell["EQI"] * (1 + 1.7e-7), OCI=cell["OCI"] * (1 + 5e-8))
        chosen, problems = g.choose_definitions({"S": m}, {"S": near})
        self.assertEqual(problems, [])
        detail = g.choose_with_detail({"S": m}, {"S": near})[1]
        self.assertEqual(detail["EQI"]["tolerance"], g.AGG_TOL)
        self.assertLess(detail["EQI"]["max_rel_diff"], 1e-6)
        drift = dict(cell, fw_mean_SNH=cell["fw_mean_SNH"] * (1 + 1.7e-7))
        self.assertEqual([p["field"] for p in g.choose_definitions({"S": m}, {"S": drift})[1]], ["fw_mean_SNH"])
        far = dict(cell, EQI=cell["EQI"] * (1 + 1e-5))
        self.assertEqual([p["field"] for p in g.choose_definitions({"S": m}, {"S": far})[1]], ["EQI"])

    def test_time_weighted_definition_is_found_when_it_reproduces_the_cell(self):
        m = fake(1 / 96)
        self.assertIn("EQI|tw_left", m)
        self.assertIn("OCI|tw_left", m)
        cell = {k: m.get(k, m.get(k + "|qdt")) for k in g.IDENTITY}
        for k in ("EQI", "IQI_package_tw", "OCI", "SP", "HE"):
            cell[k] = m[k + "|tw_left"]
        chosen = g.choose_definitions({"S": m}, {"S": cell})[0]
        self.assertEqual(chosen["EQI"], "EQI|tw_left")
        self.assertEqual(chosen["OCI"], "OCI|tw_left")

    def test_runs_from_an_older_metrics_version_are_simulated_again(self):
        import json, tempfile
        from pathlib import Path
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            runs = Path(d)
            (runs / "G100_B.json").write_text(json.dumps({"EQI": 1.0}))
            (runs / "G075_B.json").write_text(json.dumps({"metrics_version": g.METRICS_VERSION}))
            calls = []
            with mock.patch.object(g, "RUNS", runs), \
                    mock.patch.object(g, "simulate", lambda s, c: calls.append(s) or {"metrics_version": 2}):
                g.run_one(1.00, "B")
                g.run_one(0.75, "B")
            self.assertEqual(calls, [1.00])
            self.assertEqual(json.loads((runs / "G100_B.json").read_text())["metrics_version"], 2)

    def _one_minute(self):
        m = fake(1 / 1440)
        chosen = {k: (k if k in m else k + "|qdt") for k in g.IDENTITY}
        cell = {k: m[chosen[k]] for k in g.IDENTITY}
        return m, chosen, cell

    def test_one_minute_check_takes_the_dec_17_rounding_on_the_means(self):
        # S125 on Dec 17, 2026: the three flow-weighted means differed by 1.7e-9 to 2.4e-9, everything else matched.
        m, chosen, cell = self._one_minute()
        near = dict(cell, fw_mean_SNH=cell["fw_mean_SNH"] * (1 + 2.04e-9),
                    fw_mean_SNO=cell["fw_mean_SNO"] * (1 + 2.36e-9), fw_mean_TSS=cell["fw_mean_TSS"] * (1 + 1.71e-9))
        diffs, bad = g.compare_1min(m, near, chosen)
        self.assertEqual(bad, [])
        self.assertGreater(diffs["fw_mean_SNO"], g.REL_TOL)

    def test_one_minute_check_still_stops_on_a_real_difference(self):
        m, chosen, cell = self._one_minute()
        self.assertEqual(g.compare_1min(m, dict(cell, fw_mean_SNH=cell["fw_mean_SNH"] * (1 + 1e-5)), chosen)[1],
                         ["fw_mean_SNH"])
        # counts and violation days keep the 1e-9 tolerance of the gate
        self.assertEqual(g.compare_1min(m, dict(cell, viol_days_SNH=cell["viol_days_SNH"] * (1 + 2e-9)), chosen)[1],
                         ["viol_days_SNH"])
        self.assertEqual(g.compare_1min(m, dict(cell, n_samples=cell["n_samples"] + 1), chosen)[1], ["n_samples"])
        self.assertEqual(g.compare_1min(m, dict(cell, EQI=cell["EQI"] * (1 + 1e-5)), chosen)[1], ["EQI"])

    def test_the_15_minute_gate_keeps_1e_9_on_the_means(self):
        self.assertEqual(g.tolerance("fw_mean_SNH"), g.REL_TOL)
        self.assertEqual(g.tolerance_1min("fw_mean_SNH"), g.MEAN_TOL_1MIN)
        self.assertEqual(g.tolerance_1min("viol_days_SNH"), g.REL_TOL)

    def test_never_touches_the_heldout_set(self):
        src = (ROOT / "tools" / "grid" / "grid_run.py").read_text()
        self.assertNotIn("heldout", src)
        self.assertNotIn('"evals"', src)
        self.assertNotIn("dataset_", src)


if __name__ == "__main__":
    unittest.main()


class StepCount(unittest.TestCase):
    """Regression for the 1-minute crash (IndexError: index 876959 is out of bounds for axis 0 with size 876959):
    with a fixed timestep bsm2-python keeps one fewer step size than sample times."""

    def _plant(self, n_times, n_sizes):
        b = type("B", (), {})()
        b.simtime, b.timesteps, b.ran = np.zeros(n_times), np.zeros(n_sizes), []

        def step(i, klas):
            b.timesteps[i]  # raises IndexError past the last step size, as bsm2_base.step does
            b.ran.append(i)
        b.step = step
        return b

    def test_fixed_timestep_stops_before_the_last_sample(self):
        self.assertEqual(g.step_count(self._plant(876960, 876959)), 876959)

    def test_data_timestep_runs_every_sample(self):
        self.assertEqual(g.step_count(self._plant(58465, 58465)), 58465)

    def test_simulate_finishes_with_one_fewer_step_size(self):
        import types
        plant = self._plant(12, 11)
        pkg = types.ModuleType("bsm2_python")
        pkg.__version__ = "0.0.16"
        reg = types.ModuleType("bsm2_python.bsm2.init.reginit_bsm2")
        ol = types.ModuleType("bsm2_python.bsm2_ol")
        ol.BSM2OL = lambda **kw: plant
        mods = {"bsm2_python": pkg, "bsm2_python.bsm2": types.ModuleType("bsm2_python.bsm2"),
                "bsm2_python.bsm2.init": types.ModuleType("bsm2_python.bsm2.init"),
                "bsm2_python.bsm2.init.reginit_bsm2": reg, "bsm2_python.bsm2_ol": ol}
        pkg.bsm2, mods["bsm2_python.bsm2"].init = mods["bsm2_python.bsm2"], mods["bsm2_python.bsm2.init"]
        mods["bsm2_python.bsm2.init"].reginit_bsm2 = reg
        saved = {k: sys.modules.get(k) for k in mods}
        orig = g.metrics
        try:
            sys.modules.update(mods)
            g.metrics = lambda bsm, np_: {}
            out = g.simulate(1.0, "A")
        finally:
            g.metrics = orig
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        self.assertEqual(plant.ran, list(range(11)))
        self.assertEqual(out["timestep_min"], 1)

    def test_the_skipped_last_sample_is_outside_every_metric(self):
        b = type("B", (), {})()
        b.simtime = np.arange(0, 609, 1 / 1440)
        n = len(b.simtime)
        self.assertEqual(n, 876960)
        rng = np.random.default_rng(1)
        b.y_eff_all = rng.random((n, 21)) * 20
        b.y_eff_all[:, 14] = 20000 + rng.random(n) * 1000
        b.eqi_all, b.iqi_all = rng.random(n), rng.random(n)
        b.perf_factors_all, b.qpass_plant_all = rng.random((n, 12)), rng.random((n, 21))
        b.performance = _Perf()
        before = g.metrics(b, np)
        for a in (b.y_eff_all, b.eqi_all, b.iqi_all, b.perf_factors_all, b.qpass_plant_all):
            a[-1] = 0.0  # the never-stepped last sample stays at its initial zeros
        after = g.metrics(b, np)
        self.assertEqual(json_dump(before), json_dump(after))


def json_dump(d):
    import json
    return json.dumps(d, sort_keys=True, default=str)
