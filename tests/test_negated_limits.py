"""Upper limits written with a negation ("must not go above 30 days"), through the model-reply path (Dec 22, 2026).

In the live smoke test DeepSeek read "Ammonia violations must not go above 30 days. Lowest OCI?" correctly (at most 30) and
the adapter refused it: it looked only at the word beside the number, "above", and the model's quote left out "ammonia".
"""
from __future__ import annotations

import json
import unittest

from _support import ROOT, catalog
from processguard.llm_contract import adapt_interpretation
from processguard.validator import validate
from test_m4_adapter import con, model_out

Q1 = "Ammonia violations must not go above 30 days. Lowest OCI?"
GOAL = {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI"}


def read(text, *limits, goal=GOAL):
    out = adapt_interpretation(model_out(constraints=list(limits), **({"objective": goal} if goal else {})), text, "test-model")
    return validate(catalog(), out, text)


def limits(rep):
    return [(c.metric, c.operator, c.value) for c in rep.request.constraints] if rep.request else None


def snh(op, span, value="30", unit="days"):
    return con("viol_days_SNH", op, value, unit, span)


class UpperBounds(unittest.TestCase):
    # wording, the operator the words state
    WORDINGS = [("must not go above", "<="), ("must not exceed", "<="), ("cannot go above", "<="), ("can't go above", "<="),
                ("never above", "<="), ("must remain at most", "<="), ("no more than", "<="), ("must stay below", "<"),
                ("must be under", "<"), ("should never exceed", "<="), ("must not rise above", "<="), ("may not be more than", "<="),
                ("must be no greater than", "<="), ("are not allowed to exceed", "<="), ("must never remain above", "<="),
                ("under", "<"), ("at most", "<="), ("below", "<")]

    def test_every_wording_with_a_short_and_a_full_quote(self):
        for words, op in self.WORDINGS:
            text = f"Ammonia violations {words} 30 days. Lowest OCI?"
            for quote in (f"{words} 30 days", f"Ammonia violations {words} 30 days"):
                for proposed in ("<=", "<"):        # the words, not the model, decide whether 30 itself is allowed
                    with self.subTest(words=words, quote=quote, proposed=proposed):
                        rep = read(text, snh(proposed, quote))
                        self.assertEqual((rep.status, limits(rep)), ("valid", [("viol_days_SNH", op, 30.0)]))
                        self.assertEqual(rep.request.objective.metric, "OCI")

    def test_a_reply_that_turns_the_limit_round_is_never_run(self):
        for words, _ in self.WORDINGS:
            for proposed in (">", ">="):
                with self.subTest(words=words, proposed=proposed):
                    rep = read(f"Ammonia violations {words} 30 days. Lowest OCI?", snh(proposed, f"Ammonia violations {words} 30 days"))
                    self.assertEqual(rep.status, "needs_clarification")

    def test_the_recorded_reply(self):
        data = json.loads((ROOT / "tests/fixtures/live_2026_12_22/replies.json").read_text())["scenarios"]["Q1"]
        self.assertEqual(data["question"], Q1)
        rep = validate(catalog(), adapt_interpretation(json.loads(data["calls"][0]["response_text"]), Q1, "recorded"), Q1)
        self.assertEqual((rep.status, limits(rep)), ("valid", [("viol_days_SNH", "<=", 30.0)]))


class StillAsked(unittest.TestCase):
    def asked(self, text, *lims, **kw):
        rep = read(text, *lims, **kw)
        with self.subTest(text=text):
            self.assertEqual(rep.status, "needs_clarification", limits(rep))

    def test_double_negation(self):
        self.asked("Ammonia violations must not be not above 30 days. Lowest OCI?", snh("<=", "must not be not above 30 days"))
        self.asked("It is not true that ammonia violations must not exceed 30 days. Lowest OCI?", snh("<=", "must not exceed 30 days"))
        self.asked("Never let ammonia violations not exceed 30 days. Lowest OCI?", snh("<=", "ammonia violations not exceed 30 days"))

    def test_wrong_unit(self):
        self.asked("Ammonia violations must not exceed 30 mg/L. Lowest OCI?", snh("<=", "must not exceed 30 mg/L", unit="mg/L"))

    def test_wrong_quantity(self):
        self.asked("Total nitrogen violations must not exceed 30 days. Lowest OCI?", snh("<=", "must not exceed 30 days"))

    def test_two_quantities_in_the_clause(self):
        self.asked("Total nitrogen and ammonia violations must not exceed 30 days. Lowest OCI?", snh("<=", "must not exceed 30 days"))

    def test_no_quantity_in_the_clause(self):
        self.asked("Ammonia matters to us. It must not exceed 30 days. Lowest OCI?", snh("<=", "must not exceed 30 days"))

    def test_the_same_words_twice(self):
        t = "Ammonia violations must not exceed 30 days and total nitrogen violations must not exceed 30 days. Lowest OCI?"
        self.asked(t, snh("<=", "must not exceed 30 days"), con("viol_days_Ntot", "<=", "30", "days", "must not exceed 30 days"))


class SeveralLimits(unittest.TestCase):
    def test_each_keeps_its_own_quantity_number_and_direction(self):
        t = "Ammonia violations must not exceed 35 days and total nitrogen violations must stay below 25 days. Lowest OCI?"
        rep = read(t, snh("<=", "Ammonia violations must not exceed 35 days", "35"),
                   con("viol_days_Ntot", "<", "25", "days", "must stay below 25 days"))
        self.assertEqual(limits(rep), [("viol_days_SNH", "<=", 35.0), ("viol_days_Ntot", "<", 25.0)])

    def test_two_limits_on_one_quantity(self):
        t = "Ammonia violations must not go above 35 days, and ammonia violations must stay under 32 days. Lowest OCI?"
        rep = read(t, snh("<=", "must not go above 35 days", "35"), snh("<", "must stay under 32 days", "32"))
        self.assertEqual(limits(rep), [("viol_days_SNH", "<=", 35.0), ("viol_days_SNH", "<", 32.0)])

    def test_a_number_is_not_moved_to_the_other_quantity(self):
        t = "Ammonia violations must not exceed 35 days and total nitrogen violations must stay below 25 days. Lowest OCI?"
        rep = read(t, con("viol_days_Ntot", "<=", "35", "days", "must not exceed 35 days"), snh("<", "must stay below 25 days", "25"))
        self.assertEqual(rep.status, "needs_clarification")


class LowerBounds(unittest.TestCase):
    def test_a_negated_lower_bound_is_not_read_as_an_upper_one(self):
        t = "Ammonia violations must not go below 30 days. Lowest OCI?"
        self.assertEqual(read(t, snh("<=", "Ammonia violations must not go below 30 days")).status, "needs_clarification")
        rep = read(t, snh(">=", "Ammonia violations must not go below 30 days"))
        if rep.status == "valid":
            self.assertEqual(limits(rep), [("viol_days_SNH", ">=", 30.0)])


if __name__ == "__main__":
    unittest.main()
