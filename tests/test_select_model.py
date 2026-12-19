"""The production model is chosen by a rule fixed before the runs (tools/select_model.py)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools", ROOT / "evals" / "m4"):
    sys.path.insert(0, str(p))

import select_model as s  # noqa: E402


def r(correct, wrong=0, invented=0, untraced=0):
    return {"correct": correct, "wrong_execution": wrong, "invented": invented, "untraced": untraced}


OK = {"qwen": True, "deepseek": True}


class SelectionRule(unittest.TestCase):
    def test_more_correct_wins(self):
        self.assertEqual(s.choose({"qwen": r(30), "deepseek": r(35)}, OK)[0], "deepseek")

    def test_tie_goes_to_the_first_pin(self):
        self.assertEqual(s.choose({"qwen": r(35), "deepseek": r(35)}, OK)[0], "qwen")

    def test_an_unsafe_result_is_never_selected(self):
        for bad in (r(39, wrong=1), r(39, invented=1), r(39, untraced=1)):
            self.assertEqual(s.choose({"qwen": r(30), "deepseek": bad}, OK)[0], "qwen")
        self.assertIsNone(s.choose({"qwen": r(30, wrong=1), "deepseek": r(35, untraced=2)}, OK)[0])

    def test_a_failed_probe_is_never_selected(self):
        self.assertEqual(s.choose({"qwen": r(30), "deepseek": r(35)}, {"qwen": True, "deepseek": False})[0], "qwen")
        self.assertIsNone(s.choose({"qwen": r(30)}, {"qwen": False})[0])


if __name__ == "__main__":
    unittest.main()
