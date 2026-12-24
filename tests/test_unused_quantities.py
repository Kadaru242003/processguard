"""A quantity the question names must be used, asked about or quoted (Dec 22, 2026).

"Ammonia violations under a week, lowest OCI" holds only words the readers know. Nothing used the week, nothing said so, and
the answer recommended the scenario with 342 violation days."""
import json
import unittest

import _m2

from processguard import clauses, completeness

ASKED = [   # (question, the words that must be asked about)
    ("Which scenario meets an ammonia limit of 40 violation days with the least aeration energy?", "an ammonia limit of 40 violation days"),
    ("Ammonia violations under a month, lowest aeration energy", "Ammonia violations under a month"),
    ("Ammonia violations below a fortnight, minimise aeration energy", "below a fortnight"),
    ("Ammonia violations less than a couple of days, lowest aeration energy", "less than a couple of days"),
    ("No ammonia violations at all, lowest aeration energy", "No ammonia violations at all"),
    ("Without any nitrogen violations, which has the lowest OCI?", "Without any nitrogen violations"),
    ("Ammonia violations no worse than S100, lowest aeration energy", "no worse than S100"),
    ("Ammonia violations capped, lowest aeration energy", "Ammonia violations capped"),
    ("Lowest aeration energy with acceptable ammonia", "with acceptable ammonia"),
    ("Limit ammonia violations to a month and give me the lowest OCI", "Limit ammonia violations to a month"),
    ("Total nitrogen violations below a week. Lowest aeration energy?", "Total nitrogen violations below a week"),
    ("Ammonia violations under 30 days and nitrogen violations under a week, lowest OCI", "nitrogen violations under a week"),
    ("Which scenario has the lowest OCI without raising EQI?", "without raising EQI"),
    ("Lowest aeration energy with at most 35 ammonia violations", "35 ammonia violations"),
    ("We need hardly any ammonia violations; pick the lowest aeration energy", "need hardly any ammonia violations"),
    ("We need ammonia violations at S125 levels; pick the lowest aeration energy", "ammonia violations at S125 levels"),
    ("Ammonia violations kept to a minimum. Which scenario has the lowest OCI?", "Which scenario has the lowest OCI"),
    ("Which scenario has the lowest EQI and which has the lowest OCI?", "which has the lowest OCI"),
    ("Which scenarios have ammonia violations under a week?", "ammonia violations under a week"),
    ("Keep ammonia violations under 35 days, lowest aeration energy. I also care about nitrogen.", "I also care about nitrogen"),
]
ANSWERED = [   # (question, best, words quoted as not used)
    ("Lowest OCI, and show me the ammonia violations too", "S075", []),
    ("Which has the lowest OCI? Also tell me the ammonia violation days.", "S075", []),
    ("Keep ammonia violations under 35 days; ammonia is our main worry. Lowest OCI?", "S100", ["ammonia is our main worry"]),
    ("Since ammonia is a problem here, which scenario has the lowest OCI?", "S075", ["Since ammonia is a problem here"]),
    ("Keep ammonia violations under 35 days, lowest aeration energy, and tell me what happens to nitrogen", "S100",
     ["tell me what happens to nitrogen"]),
    ("Minimise OCI, not EQI", "S075", ["not EQI"]),
    ("Pick the lowest OCI. Ignore ammonia.", "S075", ["Ignore ammonia"]),
    ("Lowest OCI, ammonia doesn't matter", "S075", ["ammonia doesn't matter"]),
    ("Lowest OCI regardless of ammonia violations", "S075", []),
    ("Keep AE + PE + ME below 5000 kWh/d.", None, []),
    ("How many days does S100 violate the ammonia limit?", None, []),
    ("Compare the scenarios over a year on ammonia violations", None, []),
]


LIMITS = ["{s} under 35 days", "{s} limited to 35 days", "a 35 day limit on {s}", "no more than 35 days of {s}", "at most 35 {s}",
          "{s} below thirty-five days", "{s} under five weeks", "{s} under a month", "{s} nowhere near a month", "hardly any {s}",
          "{s} close to zero", "{s} halved versus S075", "{s} at S125 levels", "a budget of 35 days for {s}"]
AROUND = ["Lowest aeration energy with {l}", "{l}. Which scenario has the lowest OCI?", "{l}, lowest aeration energy",
          "Minimise OCI subject to {l}", "We need {l}; pick the lowest aeration energy", "Give me the scenario with the lowest OCI that has {l}"]


class Base(unittest.TestCase):
    def setUp(self):
        self.st, self.o = _m2.mem_orch()

    def ask(self, text):
        aid = self.o.create(text, review_before_run=False)
        self.o.run(aid)
        _m2.confirm_as_read(self.o, aid)
        return aid, self.st.get(aid)


class UnusedQuantities(Base):
    def test_a_condition_without_a_number_is_asked_about(self):
        for text, words in ASKED:
            with self.subTest(text):
                _, a = self.ask(text)
                self.assertEqual(a["state"], "AWAITING_CLARIFICATION")
                interp = json.loads(a["interpreted_json"])
                self.assertIn(words, " | ".join(c["question"] for c in interp["clarifications"]))
                self.assertTrue([i for i in interp["clause_ledger"] if i["status"] == "open"])
                self.assertIsNone(a["outcome_json"])

    def test_no_phrasing_runs_without_its_limit(self):
        ran = 0
        for s, m in (("ammonia violations", "viol_days_SNH"), ("total nitrogen violations", "viol_days_Ntot")):
            for text in (w.format(l=x.format(s=s)) for x in LIMITS for w in AROUND):
                with self.subTest(text):
                    _, a = self.ask(text)
                    if a["state"].startswith("COMPLETED"):
                        ran += 1
                        self.assertEqual([(c["metric"], c["operator"][0], c["value"]) for c in json.loads(a["request_json"])["constraints"]],
                                         [(m, "<", 35.0)])
        self.assertGreater(ran, 20)     # and it still answers when the limit is read

    def test_background_and_lookups_are_still_answered(self):
        for text, best, quoted in ANSWERED:
            with self.subTest(text):
                _, a = self.ask(text)
                self.assertEqual(a["state"], "COMPLETED")
                if best:
                    self.assertEqual(json.loads(a["outcome_json"])["best"], best)
                notes = [c for c in json.loads(a["request_json"]).get("clauses", []) if c["status"] == "unused"]
                self.assertEqual([c["text"] for c in notes], quoted)
                for q in quoted:
                    self.assertIn(q, a["final_report_md"])

    def settle(self, form):
        aid, a = self.ask("Ammonia violations under a month, lowest aeration energy")
        item = json.loads(a["interpreted_json"])["clause_ledger"][0]["id"]
        _m2.answer(self.o, aid, {"form": {"clauses": {item: form}}})
        return self.st.get(aid)

    def test_the_user_can_give_the_number(self):
        a = self.settle({"action": "limit", "constraint": {"metric": "viol_days_SNH", "operator": "<=", "value": 31}})
        self.assertEqual((a["state"], json.loads(a["outcome_json"] or "{}").get("best")), ("COMPLETED", "S125"))

    def test_the_user_can_leave_it_out_and_the_answer_is_partial(self):
        a = self.settle({"action": "exclude"})
        self.assertEqual((a["state"], json.loads(a["outcome_json"] or "{}").get("best")), ("COMPLETED", "S075"))
        self.assertIn("Ammonia violations under a month", a["final_report_md"])
        self.assertIn("artial answer", a["final_report_md"])


M35 = ("viol_days_SNH", 35.0)
SAME_QUANTITY_ASKED = [   # (question, every part that must stay open)
    ("Keep ammonia violations under a week; separately cap ammonia violations at 35 days; minimize aeration energy.",
     ["Keep ammonia violations under a week", "separately cap ammonia violations at 35 days"]),
    ("Ammonia violations at most 35 days, lowest aeration energy, and no ammonia violations at all", ["no ammonia violations at all"]),
    ("Ammonia violations no worse than S100. Ammonia violations under 35 days. Lowest OCI?", ["Ammonia violations no worse than S100"]),
    ("Ammonia violations under 35 days and ammonia violations under a month, lowest OCI", ["ammonia violations under a month"]),
    ("Ammonia violations under a month and ammonia violations under 35 days, lowest OCI", ["Ammonia violations under a month"]),
    ("Keep ammonia violations under 35 days, acceptable mean ammonia, lowest OCI", ["acceptable mean ammonia"]),
    ("Keep total nitrogen violations under 30 days, total nitrogen under control, lowest OCI", ["total nitrogen under control"]),
    ("Keep ammonia violations under 60 days, hardly any ammonia violations, lowest aeration energy", ["hardly any ammonia violations"]),
    ("Lowest OCI with ammonia violations under 60 days and ammonia violations at S125 levels", ["ammonia violations at S125 levels"]),
    ("Ammonia violations halved versus S075. Keep ammonia violations under 60 days. Lowest OCI?", ["Ammonia violations halved versus S075"]),
    ("Keep days over the ammonia limit under 60 days, days over the ammonia limit under a month, lowest aeration energy",
     ["days over the ammonia limit under a month"]),
    ("Keep AE + PE + ME below 5000 kWh/d and aeration energy under control", ["aeration energy under control"]),
]
SAME_QUANTITY_ANSWERED = [   # (question, limits, best, quoted)
    ("Ammonia violations under 35 days and ammonia violations under 20 days, lowest aeration energy", [M35, ("viol_days_SNH", 20.0)], "S125", []),
    ("Ammonia is a problem here. Keep ammonia violations under 35 days, lowest aeration energy.", [M35], "S100", ["Ammonia is a problem here"]),
    ("Keep ammonia violations under 35 days, lowest OCI. Ignore ammonia otherwise.", [M35], "S100", ["Ignore ammonia otherwise"]),
    ("Keep ammonia violations under 35 days, ignore ammonia concentration, lowest OCI", [M35], "S100", ["ignore ammonia concentration"]),
    ("Lowest OCI. Keep ammonia violations under 35 days and show me the ammonia violations.", [M35], "S100", []),
    ("Keep ammonia violations under 35 days to control ammonia, lowest OCI", [M35], "S100", []),
]


class EveryMention(Base):
    """A limit read in one place does not account for the same quantity somewhere else (Dec 22, second review)."""

    def test_the_other_mention_is_asked_about(self):
        for text, parts in SAME_QUANTITY_ASKED:
            with self.subTest(text):
                _, a = self.ask(text)
                self.assertEqual((a["state"], a["outcome_json"]), ("AWAITING_CLARIFICATION", None))
                self.assertEqual([i["text"] for i in json.loads(a["interpreted_json"])["clause_ledger"] if i["status"] == "open"], parts)

    def test_two_read_limits_background_and_waivers_still_run(self):
        for text, limits, best, quoted in SAME_QUANTITY_ANSWERED:
            with self.subTest(text):
                _, a = self.ask(text)
                self.assertEqual(a["state"], "COMPLETED")
                req = json.loads(a["request_json"])
                self.assertEqual([(c["metric"], c["value"]) for c in req["constraints"]], limits)
                self.assertEqual(json.loads(a["outcome_json"])["best"], best)
                self.assertEqual([c["text"] for c in req.get("clauses", []) if c["status"] == "unused"], quoted)

    def test_contradictory_limits_never_pick_a_winner(self):
        for text in ("Ammonia violations under 10 days and ammonia violations over 30 days, lowest OCI",
                     "Ammonia violations at least 100 days and ammonia violations at most 20 days, lowest OCI"):
            with self.subTest(text):
                _, a = self.ask(text)
                self.assertNotEqual(a["state"], "COMPLETED")

    def test_settling_one_mention_leaves_the_other_open(self):
        aid, a = self.ask(SAME_QUANTITY_ASKED[0][0])
        week, days = json.loads(a["interpreted_json"])["clause_ledger"]
        limit = {"metric": "viol_days_SNH", "operator": "<=", "value": 35}
        _m2.answer(self.o, aid, {"form": {"clauses": {days["id"]: {"action": "limit", "constraint": limit}}}})
        a = self.st.get(aid)
        self.assertEqual((a["state"], a["outcome_json"]), ("AWAITING_CLARIFICATION", None))
        self.assertEqual([i["text"] for i in json.loads(a["interpreted_json"])["clause_ledger"] if i["status"] == "open"], [week["text"]])
        _m2.answer(self.o, aid, {"form": {"clauses": {week["id"]: {"action": "exclude"}}}})
        a = self.st.get(aid)
        self.assertEqual((a["state"], json.loads(a["outcome_json"])["best"]), ("COMPLETED", "S100"))
        self.assertIn(week["text"], a["final_report_md"])

    def test_the_guard_covers_a_short_quote_and_a_quote_that_stands_twice(self):
        """What a model reader may send: a limit quoted without its quantity, or a quote without its number."""
        text = "Ammonia violations below 35 days, lowest OCI, and no ammonia violations at all"
        for quote in ("below 35 days", "mmonia violations"):
            interp = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 35.0, "source_span": quote, "origin": "text"}],
                      "objective": {"metric": "OCI", "source_span": "lowest OCI", "origin": "text"}}
            got = [text[a:b] for a, b, said in completeness.unused_quantities(text, interp) if not said]
            with self.subTest(quote):
                self.assertEqual(got, ["no ammonia violations at all"])

    def test_a_reader_cannot_claim_that_the_user_answered(self):
        self.assertEqual(clauses.strip({clauses.ANSWERED: [["viol_days_SNH", "x"]], clauses.KEY: [], "a": 1}), {"a": 1})


if __name__ == "__main__":
    unittest.main()
