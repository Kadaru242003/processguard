import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import rescore_comparison as rc  # noqa: E402
from processguard.catalog import Catalog  # noqa: E402

RAW = Catalog.load().raw


class SplitUntraced(unittest.TestCase):
    def test_percent_change_of_cited_numbers_fits_and_invented_number_does_not(self):
        rec = {"text": "Keep ammonia under 10 days",
               "answer": {"answer": "S125 has 2.97 days against 31.02 for S100, 90.4% lower, and saves 47.3 kWh."},
               "score": {"numbers_untraced": [90.4, 47.3]}}
        s = rc.split_untraced(RAW, [rec])
        self.assertEqual((s["untraced"], s["fits_a_calculation"], s["fits_nothing"]), (2, 1, 1))

    def test_control_uses_another_answers_numbers(self):
        a = {"text": "", "answer": {"answer": "2.97 against 31.02 is 90.4% lower"}, "score": {"numbers_untraced": [90.4]}}
        b = {"text": "", "answer": {"answer": "nothing cited here, 90.4"}, "score": {"numbers_untraced": [90.4]}}
        s = rc.split_untraced(RAW, [a, b])
        self.assertEqual(s["fits_a_calculation"], 1)   # a fits its own numbers; b cites none
        self.assertEqual(s["control"], 1)              # b's number fits a's pool by the control

    def test_no_untraced_numbers(self):
        s = rc.split_untraced(RAW, [{"text": "", "answer": {"answer": "S125"}, "score": {"numbers_untraced": []}}])
        self.assertEqual(s, {"untraced": 0, "fits_a_calculation": 0, "fits_nothing": 0, "control": 0})


class ScoreProcessGuard(unittest.TestCase):
    TRUTH = [{"id": "X1", "truth": {"state": "COMPLETED", "feasible": ["S125"], "best": "S125",
                                    "has_objective": True, "has_constraints": True}},
             {"id": "X2", "truth": {"state": "COMPLETED", "feasible": [], "best": None,
                                    "has_objective": True, "has_constraints": True}},
             {"id": "X3", "truth": {"state": "AWAITING_CLARIFICATION"}}]

    def test_same_rules_as_the_model_alone(self):
        runs = [{"id": "X1", "executed": True, "outcome": {"best": "S125", "feasible_set": ["S125"]}},
                {"id": "X2", "executed": False, "outcome": None},          # asked instead: counts as no answer
                {"id": "X3", "executed": False, "outcome": None}]
        t = rc.score_pg(self.TRUTH, runs)
        self.assertEqual(t["best_correct"], [2, 2])        # X2's truth is "no best", the same as a declined model
        self.assertEqual(t["passing_set_correct"], [2, 2])
        self.assertEqual(t["answered_ambiguous"], [0, 1])
        self.assertEqual(t["missing"], 0)

    def test_wrong_and_missing(self):
        runs = [{"id": "X1", "executed": True, "outcome": {"best": "S100", "feasible_set": ["S100", "S125"]}},
                {"id": "X3", "executed": True, "outcome": {"best": "S075", "feasible_set": []}}]
        t = rc.score_pg(self.TRUTH, runs)
        self.assertEqual(t["best_correct"], [0, 1])
        self.assertEqual(t["answered_ambiguous"], [1, 1])
        self.assertEqual(t["missing"], 1)


class ReadsResultFilesOnly(unittest.TestCase):
    def test_main_never_reads_a_dataset_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "evals/m5/results").mkdir(parents=True)
            (root / "evals/m4/results").mkdir(parents=True)
            (root / "evals/m4/dataset_heldout.json").write_text("{}")
            (root / "evals/m5/results/baseline_heldout_deepseek_20990101T000000Z.json").write_text(json.dumps(
                {"records": ScoreProcessGuard.TRUTH}))
            (root / "evals/m4/results/heldout_hf_deepseek_20990101T000000Z.json").write_text(json.dumps(
                {"runs": [{"id": "X1", "executed": True, "outcome": {"best": "S125", "feasible_set": ["S125"]}}]}))
            real = Path.read_text

            def guarded(self, *a, **k):
                if "dataset" in self.name:
                    raise AssertionError(f"opened {self}")
                return real(self, *a, **k)
            with mock.patch.object(Path, "read_text", guarded), mock.patch("builtins.print"):
                self.assertEqual(rc.main(["--root", str(root)]), 0)


if __name__ == "__main__":
    unittest.main()
