"""Limits whose sentence turns them round, refuses them or asks about them (independent review, Dec 23, 2026). Each was applied as if
the words beside the number were all there is, and named a wrong best scenario. They are asked about now, whichever reader was
used, and nothing is computed."""
import unittest

import _m2
from _support import catalog

from processguard.validator import validate

ASKED = """Where ammonia violations are under 60 days, exclude the run. Lowest OCI.
Where ammonia violations are at least 30 days, exclude the run. Lowest OCI.
Where TSS violations are under 10 days, drop the run. Lowest OCI.
Lowest OCI, where ammonia violations are under 60 days leave out the run.
Do not limit ammonia violations to 60 days. Lowest OCI.
We don't want to limit ammonia violations to 60 days. Which run has the lowest OCI?
Lowest OCI and do not limit ammonia violations to 30 days.
Never limit ammonia violations to 60 days. Lowest OCI.
Do not cap ammonia violations to 60 days. Lowest OCI.
Highest OCI with ammonia violations under 60 days.
Which run has the highest OCI with ammonia violations under 60 days?
Drop runs with ammonia violations over 60 days, highest OCI.
Do we need to keep ammonia violations under 60 days? Lowest OCI.
Must we keep ammonia violations under 60 days? Lowest OCI.
Lowest OCI with ammonia violations under 60 days or higher.
Exclude S075 and ammonia violations under 60 days. Lowest OCI.
Ammonia violations under 60 days, exclude the run. Lowest OCI.
With ammonia violations under 60 days, exclude the run. Lowest OCI.
Ammonia violations at least 30 days, so drop the run. Lowest OCI.
Ammonia violations need not be under 60 days. Lowest EQI.
Ammonia violations do not have to be under 60 days. Lowest EQI.
Which run has higher OCI with ammonia violations under 60 days?
Keep ammonia violations under 60 days. Which run has higher OCI?
Which run has the higher EQI with ammonia violations under 60 days?
Which scenario has higher aeration energy with ammonia violations under 60 days?
Which run is worse on OCI with ammonia violations under 60 days?
Which run gives worse effluent quality with ammonia violations under 60 days?
Which run is worst on OCI with ammonia violations under 60 days?
Which run has the largest OCI with ammonia violations under 60 days?
Rank by OCI, highest first, with ammonia violations under 60 days.
Rank by OCI, highest first. Keep ammonia violations under 60 days.
Rank by OCI from highest to lowest. Keep ammonia violations under 60 days.
Rank by OCI, descending. Keep ammonia violations under 60 days.
Rank by OCI from high to low with ammonia violations under 60 days.
Which run is least good on OCI with ammonia violations under 60 days?
Runs with ammonia violations under 60 days, exclude. Lowest OCI.
Ammonia violations under 60 days. Exclude those runs. Lowest OCI.
Do not under any circumstances limit ammonia violations to 60 days. Lowest OCI.
Ammonia violations under 60 days. Leave those out. Lowest OCI.
Ammonia violations under 60 days. Take them out. Lowest OCI.
Ammonia violations under 60 days. These runs are out. Lowest OCI.
Ammonia violations under 60 days. They must go. Lowest OCI.
Not necessary: ammonia violations under 60 days. Lowest EQI.
Ammonia violations under 60 days are not necessary. Lowest EQI.""".splitlines()

RUN = {"We must not have more than 60 days of ammonia violations. Lowest OCI.": "S100", 
       "Rank all runs by OCI from lowest to highest with ammonia violations under 60 days.": "S100",
       "Rank all runs by EQI from best to worst. Keep ammonia violations under 60 days.": "S100",
       "Rank all runs by OCI from best to worst. Keep ammonia violations under 60 days.": "S100",
       "Lowest OCI with no more than 60 days of ammonia violations.": "S100", "Which run has the lowest OCI with ammonia violations at most 60 days?": "S100",
       "Do not exceed 60 days of ammonia violations. Lowest OCI.": "S100",
       "Which run has lower OCI with ammonia violations under 60 days?": "S100",
       "Ammonia violations must not exceed 60 days. Lowest OCI.": "S100", "Keep ammonia violations under 60 days or less. Lowest OCI.": "S100",
       "Drop runs where ammonia violations exceed 60 days. Lowest OCI.": "S100", "Which run has the highest OCI?": "S075"}


class LimitRefusals(unittest.TestCase):
    def test_asked_and_not_computed(self):
        for text in ASKED:
            with self.subTest(text):
                store, orch = _m2.mem_orch()
                aid = orch.create(text, None, False, no_cache=True)
                orch.run(aid)
                a = store.get(aid)
                self.assertEqual((a["state"], a["outcome_json"], store.claims(aid)), ("AWAITING_CLARIFICATION", None, []))

    def test_a_model_reading_is_held_to_the_same(self):
        for text, span, op in (("Do not limit ammonia violations to 60 days. Lowest OCI.", "ammonia violations to 60 days", "<="),
                               ("Where ammonia violations are under 60 days, exclude the run. Lowest OCI.", "ammonia violations are under 60 days", "<")):
            rep = validate(catalog(), {"constraints": [{"metric": "viol_days_SNH", "operator": op, "value": 60.0, "unit": "d", "source_span": span, "origin": "text"}],
                            "objective": {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI", "origin": "text"},
                            "clarifications": [], "unsupported": []}, text)
            self.assertEqual(rep.status, "needs_clarification", text)

    def test_plain_limits_still_run(self):
        for text, best in RUN.items():
            with self.subTest(text):
                store, orch = _m2.mem_orch()
                aid = orch.create(text, None, False, no_cache=True)
                orch.run(aid)
                self.assertEqual(_m2.jload(store.get(aid)["outcome_json"])["best"], best)


if __name__ == "__main__":
    unittest.main()
