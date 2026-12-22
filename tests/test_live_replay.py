"""The ten recorded scenarios of the live smoke test, replayed offline. Previously observed replies: a regression check,
not a new model run and not an unseen evaluation."""
from __future__ import annotations

import json
import re
import sys
import unittest

from _support import ROOT, catalog

sys.path.insert(0, str(ROOT / "tools"))
from replay_live import FIXTURE, describe  # noqa: E402

DATA = json.loads(FIXTURE.read_text())


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = {k: describe(k, s, catalog()) for k, s in DATA["scenarios"].items()}

    def test_the_record_says_what_it_is(self):
        self.assertIn("not a fresh model run", DATA["note"])
        self.assertEqual(sum(r["live_calls"] for r in self.r.values()), 18)
        self.assertEqual({k: r["live_cache_hits"] for k, r in self.r.items() if r["live_cache_hits"]}, {"T2": 1, "T3": 3})
        self.assertEqual({k: r["replies_not_stored"] for k, r in self.r.items() if r["replies_not_stored"]}, {"Q2": 3})

    def test_what_each_scenario_now_gives(self):
        want = {"Q1": ("COMPLETED_FALLBACK", "only S125 satisfies"), "Q2": ("AWAITING_CLARIFICATION", None), "Q3": ("AWAITING_CLARIFICATION", None),
                "Q4": ("COMPLETED_FALLBACK", "S100 ranks best"), "T1": ("COMPLETED_FALLBACK", "only S125 satisfies"),
                "T2": ("AWAITING_CLARIFICATION", None), "T3": ("COMPLETED_FALLBACK", "only S125 satisfies"),
                "T4": ("REJECTED_UNSUPPORTED", "Nothing was computed"), "T5": ("AWAITING_CLARIFICATION", None),
                "T6": ("REJECTED_UNSUPPORTED", "Nothing was computed")}
        for k, (state, head) in want.items():
            with self.subTest(k):
                self.assertEqual(self.r[k]["replayed_state"], state)
                self.assertIn(head, self.r[k]["replayed_headline"]) if head else self.assertTrue(self.r[k]["asked"])

    def test_no_recorded_explanation_passes_as_a_whole_and_none_is_said_to(self):
        for k in ("Q4", "T1", "T3"):
            r = self.r[k]
            self.assertEqual(len(r["explanation_attempts"]), 3)
            self.assertTrue(all(a["codes"] for a in r["explanation_attempts"]))
            self.assertFalse(r["sections"]["whole_passed"])
            self.assertIn("did not pass verification as a whole", r["report"])

    def test_the_false_sentence_is_gone(self):
        for k in ("T1", "T3"):
            self.assertIsNone(re.search(r"durations?\b[^.]*\bstable", self.r[k]["report"].split("## Explanation")[1]))


if __name__ == "__main__":
    unittest.main()
