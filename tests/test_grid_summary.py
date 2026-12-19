"""tools/grid/grid_summary.py on a synthetic finished sweep (no simulator, no network, no evaluation files)."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT

sys.path.insert(0, str(ROOT / "tools" / "grid"))
import grid_summary as gs  # noqa: E402


def make(tmp: Path, ae_dip=False):
    (tmp / "data" / "grid").mkdir(parents=True)
    (tmp / "evidence" / "source").mkdir(parents=True)
    (tmp / "docs").mkdir()
    cells, stored = {}, {}
    for k in range(21):
        lvl = round(0.5 + 0.05 * k, 2)
        gid = f"G{int(round(lvl * 100)):03d}"
        a = {"level": lvl, "AE": 2000 + 1000 * lvl - (500 if ae_dip and k == 10 else 0),
             "OCI": 9000 - 1500 * lvl + 900 * lvl * lvl, "EQI": 15000 - 1000 * lvl,
             "viol_days_SNH": max(0.0, 120 - 100 * lvl), "viol_days_Ntot": 200.0, "fw_mean_SNH": 5 / lvl,
             "fw_mean_Ntot": 20.0}
        cells[f"{gid}/A"] = a
        cells[f"{gid}/B"] = dict(a, OCI=a["OCI"] * 1.001)
        if gid in gs.STORED:
            stored[f"{gs.STORED[gid]}/A"] = dict(a)
    (tmp / "data" / "grid" / "grid_results.json").write_text(json.dumps({"cells": cells}))
    (tmp / "data" / "grid" / "gate_report.json").write_text(json.dumps(
        {"left_out": ["p95_SNH"], "identity_match": {"OCI": {"max_rel_diff": 9.14e-11}}}))
    (tmp / "evidence" / "source" / "strategy_robustness_results.json").write_text(json.dumps({"cells": stored}))


class Summary(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_page_and_facts(self):
        make(self.tmp)
        text, f = gs.build(self.tmp)
        self.assertEqual(f["levels_1min"], 21)
        self.assertTrue(f["ae_rises_every_step"])
        self.assertAlmostEqual(f["lowest_level_snh_under_30"], 0.95)
        self.assertEqual(f["stored_1min_worst"], 0.0)
        self.assertAlmostEqual(f["timestep_oci_worst"], 0.001 / 1.001, places=9)
        self.assertIn("| 1.00x (stored) |", text)
        self.assertIn("`p95_SNH`", text)
        self.assertIn("SHA-256", text)
        self.assertNotIn("\u2014", text)

    def test_dip_is_reported(self):
        make(self.tmp, ae_dip=True)
        _, f = gs.build(self.tmp)
        self.assertFalse(f["ae_rises_every_step"])

    def test_main_writes_page_and_never_opens_evals(self):
        make(self.tmp)
        real = Path.read_text

        def guard(p, *a, **k):
            if "evals" in str(p) or "dataset" in str(p):
                raise AssertionError(f"opened {p}")
            return real(p, *a, **k)

        Path.read_text = guard
        try:
            self.assertEqual(gs.main(["--root", str(self.tmp)]), 0)
        finally:
            Path.read_text = real
        self.assertTrue((self.tmp / "docs" / "AERATION_SWEEP.md").exists())

    def test_not_finished(self):
        self.assertEqual(gs.main(["--root", str(self.tmp)]), 1)


if __name__ == "__main__":
    unittest.main()
