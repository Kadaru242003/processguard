"""tools/results_table.py: every headline number maps to a stored result file and field, never to a dataset."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("results_table", ROOT / "tools" / "results_table.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


class ResultsTable(unittest.TestCase):
    def test_reads_only_result_folders(self):
        for row in rt.ROWS:
            directory, pattern = row[3], row[4]
            self.assertIn(directory, (rt.M4, rt.M5))
            self.assertNotIn("dataset", pattern)

    def test_newest_file_and_fields(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            old = {"metrics": {"overall_correct": {"k": 1, "n": 40}}}
            new = {"metrics": {"overall_correct": {"k": 34, "n": 40}, "latency_ms": {"p50": 5.0, "p95": 9.0}}}
            (d / "dev_hf_deepseek_20261201T000000Z.json").write_text(json.dumps(old))
            (d / "dev_hf_deepseek_20261217T000000Z.json").write_text(json.dumps(new))
            f = rt.newest(d, "dev_hf_deepseek*.json")
            self.assertTrue(f.name.endswith("20261217T000000Z.json"))
            data = json.loads(f.read_text())
            self.assertEqual(rt.show(rt.dig(data, ("metrics", "overall_correct")), "kn"), "34 of 40")
            self.assertEqual(rt.show(rt.dig(data, ("metrics", "latency_ms")), "latency"), "5.0 / 9.0")
            self.assertEqual(rt.show(rt.dig(data, ("metrics", "absent")), "int"), "field missing")
            self.assertEqual(rt.show({"count": 4, "n": 15}, "count"), "4 of 15")

    def test_runs_without_any_result_files(self):
        out = rt.rows()
        self.assertEqual(len(out), len(rt.ROWS))
        for r in out:
            self.assertTrue(r["value"])
            self.assertTrue(r["file"].startswith("evals/"))


if __name__ == "__main__":
    unittest.main()
