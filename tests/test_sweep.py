"""The 21-level sweep view (GET /api/sweep): context only, never read by the pipeline, safe when missing or broken."""
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

import _m2  # noqa: F401
from test_m2_api import Server

from processguard import sweep

ROOT = Path(__file__).resolve().parents[1]


def fake_grid(levels=(50, 75, 100, 125, 150), drop=()) -> dict:
    cells = {}
    for n in levels:
        for cfg, k in (("A", 1.0), ("B", 1.001)):
            c = {"level": n / 100, "AE": 4000.0 * n / 100 * k, "OCI": 9000.0 + n * k, "EQI": 6000.0 - n,
                 "viol_days_SNH": 300.0 / n, "viol_days_Ntot": 1.5}
            for f in drop:
                c.pop(f, None)
            cells[f"G{n:03d}/{cfg}"] = c
    return {"definitions": {}, "levels": [n / 100 for n in levels], "cells": cells}


class Build(unittest.TestCase):
    def test_rows_are_rendered_and_stored_runs_marked(self):
        body = sweep.build(json.dumps(fake_grid()).encode())
        self.assertEqual(body["status"], "ready")
        self.assertIs(body["used_for_answers"], False)
        self.assertEqual([r["rendered_level"] for r in body["rows"]], ["0.50x", "0.75x", "1.00x", "1.25x", "1.50x"])
        self.assertEqual({r["level_id"]: r["stored_scenario"] for r in body["rows"] if r["stored_scenario"]},
                         {"G075": "S075", "G100": "S100", "G125": "S125"})
        r100 = next(r for r in body["rows"] if r["level_id"] == "G100")
        self.assertEqual(r100["rendered"]["AE"], "4,000")
        self.assertEqual(r100["rendered"]["viol_days_SNH"], "3.00")
        self.assertEqual(r100["timestep_oci_change"], "0.00%")
        self.assertEqual(body["levels_15min"], 5)
        self.assertIn("declines 1.10x while the sweep card shows the simulated 1.10x row", body["note"])

    def test_a_field_missing_anywhere_is_left_out(self):
        g = fake_grid()
        del g["cells"]["G050/A"]["EQI"]
        cols = [c["id"] for c in sweep.build(json.dumps(g).encode())["columns"]]
        self.assertNotIn("EQI", cols)
        self.assertIn("AE", cols)

    def test_wrong_shapes_raise(self):
        for raw in (b"[]", b"{}", json.dumps({"cells": {"x": 1}}).encode(), b"not json",
                    json.dumps({"cells": {"G100/A": {"AE": "big"}}}).encode()):
            with self.assertRaises((ValueError, TypeError, KeyError, AttributeError), msg=raw):
                sweep.build(raw)


class Load(unittest.TestCase):
    def test_missing_unreadable_and_ready(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "grid_results.json"
            self.assertEqual(sweep.load(p)["status"], "not_ready")
            p.write_text("{broken")
            body = sweep.load(p)
            self.assertEqual(body["status"], "unavailable")
            self.assertNotIn("rows", body)
            p.write_text(json.dumps(fake_grid()))
            self.assertEqual(sweep.load(p)["status"], "ready")

    def test_env_overrides_the_default_path(self):
        self.assertEqual(sweep.sweep_file({"PG_SWEEP_FILE": "/x/y.json"}), Path("/x/y.json"))
        self.assertEqual(sweep.sweep_file({}), ROOT / "data" / "grid" / "grid_results.json")


class Endpoint(unittest.TestCase):
    def test_api_sweep_serves_the_file_named_by_env(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.json"
            p.write_text(json.dumps(fake_grid()))
            old = os.environ.get("PG_SWEEP_FILE")
            os.environ["PG_SWEEP_FILE"] = str(p)
            s = Server()
            try:
                code, body, _ = s.req("GET", "/api/sweep")
                self.assertEqual(code, 200)
                self.assertEqual(body["status"], "ready")
                self.assertEqual(body["levels"], 5)
                os.environ["PG_SWEEP_FILE"] = str(Path(d) / "missing.json")
                code, body, _ = s.req("GET", "/api/sweep")
                self.assertEqual((code, body["status"]), (200, "not_ready"))
            finally:
                s.close()
                if old is None:
                    os.environ.pop("PG_SWEEP_FILE", None)
                else:
                    os.environ["PG_SWEEP_FILE"] = old


class NotUsedForAnswers(unittest.TestCase):
    def test_only_the_api_route_imports_the_sweep(self):
        users = []
        for f in (ROOT / "processguard").rglob("*.py"):
            if f.name == "sweep.py":
                continue
            if re.search(r"\bimport sweep\b|\bsweep import\b|from \.+sweep\b|from processguard\.sweep\b", f.read_text()):
                users.append(f.relative_to(ROOT).as_posix())
        self.assertEqual(users, ["processguard/server/api.py"])

    def test_space_stages_only_the_summary_file(self):
        stage = (ROOT / "deploy" / "hf-space" / "stage.sh").read_text()
        self.assertIn('cp data/grid/grid_results.json "$OUT/sweep/grid_results.json"', stage)
        self.assertNotIn("data/grid/runs", stage)
        docker = (ROOT / "deploy" / "hf-space" / "Dockerfile").read_text()
        self.assertIn("COPY --chown=pg sweep/ sweep/", docker)
        self.assertIn("PG_SWEEP_FILE=/app/sweep/grid_results.json", docker)


if __name__ == "__main__":
    unittest.main()
