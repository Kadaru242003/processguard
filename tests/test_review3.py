"""Regressions for the third independent review of the intent changes (Dec 21, 2026).

The cases in tests/data/review3_cases.json hold both sides: what must be refused or asked about, and the sentences and
questions that must still go through.
"""
import itertools
import json
import unittest

from _support import ROOT, catalog
from test_review2 import Explained, Flow, LEFT_OUT

from processguard.interpret import grammar_interpret
from processguard.question import augment
from processguard.request import Constraint, Objective

CASES = json.loads((ROOT / "tests" / "data" / "review3_cases.json").read_text())


def both(name):
    return CASES[name + "_first"] + CASES[name + "_second"]


class Overclaims(Explained):
    """P0-A: a "left out" anywhere in a clause excused a claim that everything was covered."""

    def scopes(self):
        n = (Constraint("viol_days_Ntot", "<=", 200.0),)
        for k in ({"constraints": n}, {"constraints": n, "objective": Objective("EQI")},
                  {"objective": Objective("EQI"), "comparison_requested": True}):
            a = self.run_(clauses=LEFT_OUT, **k)
            yield a, [c.claim_id for c in a.claims if c.type == "constraint_result" and c.scenario_id == "S100"]

    def test_the_reviewed_sentence(self):
        for a, refs in self.scopes():
            self.assertTrue(self.codes(a, "One condition was left out, but all your conditions are met.", refs))

    def test_a_disclosure_excuses_no_overclaim(self):
        for a, refs in self.scopes():
            for t in both("overclaim"):
                with self.subTest(goal=bool(a.request.objective), text=t):
                    self.assertTrue(self.codes(a, t, refs))

    def test_every_disclosure_with_every_overclaim(self):
        """The two halves are combined every way, so no joining word or order lets the claim through."""
        said = ("one condition was left out", "one part was excluded", "a condition was not checked")
        claim = ("all your conditions are met", "every limit is satisfied", "your question is answered", "S100 meets all your limits")
        join = ("{0}, but {1}", "{0} and {1}", "{0}, {1}", "{0}; {1}", "{0} - {1}", "{1} ({0})", "{1}, although {0}", "{1} and {0}",
                "{0} while {1}", "{0}. {1}")
        for a, refs in self.scopes():
            for s, c, j in itertools.product(said, claim, join):
                t = ". ".join(x[0].upper() + x[1:] for x in j.format(s, c).split(". ")) + "."
                with self.subTest(text=t):
                    self.assertTrue(self.codes(a, t, refs))

    def test_the_systems_own_text_about_a_declined_part_passes(self):
        """Found by the fuzzer while this was fixed: a left-out part beside a part that was declined."""
        s = "The part of your request about a topic outside this tool cannot be answered from the tested scenarios."
        for a, refs in self.scopes():
            self.assertEqual(self.codes(a, s, refs), [])
            self.assertTrue(self.codes(a, "Every part of your request is answered.", refs))

    def test_honest_disclosures_pass(self):
        for a, refs in self.scopes():
            for t in both("disclosure"):
                if refs or ("S100" not in t and "limits that were checked" not in t):
                    with self.subTest(goal=bool(a.request.objective), text=t):
                        self.assertEqual(self.codes(a, t, refs), [])


class DescribedScenarios(Explained):
    """P0-C: with no scenario id in a clause, unknown wording was not checked at all."""

    def setUp(self):
        self.eqi = self.run_(objective=Objective("EQI"), comparison_requested=True)

    def test_the_reviewed_sentence(self):
        self.assertIn("RANKING_NOT_REQUESTED", self.codes(self.eqi, "The low-air run looks cleaner on EQI."))

    def test_descriptions_and_pronouns_fail_closed(self):
        for t in both("alias"):
            with self.subTest(text=t):
                self.assertTrue(self.codes(self.eqi, t))

    def test_invented_words_fail_closed_for_every_way_to_point_at_a_run(self):
        for who in ("The low-air run", "This scenario", "It", "That option", "The former", "Less air", "The default setting", "One run"):
            for w in ("zorbs", "looks cleaner", "is a delight"):
                for before in ("", "S075 is listed in the table. ", "S100 is listed in the table. "):
                    self.assertTrue(self.codes(self.eqi, f"{before}{who} {w} on EQI."), (before, who, w))

    def test_a_description_is_never_matched_to_a_scenario_by_guessing(self):
        for t in ("The low-air run ranks best on EQI.", "The high-air run ranks last on EQI."):
            for sid in ("S075", "S100", "S125"):
                self.assertTrue(self.codes(self.eqi, f"{sid} is listed in the table. {t}"), (sid, t))

    def test_a_pronoun_is_checked_as_the_scenario_it_stands_for(self):
        for who in ("It", "This scenario", "That run", "That option"):
            for sid in ("S075", "S100", "S125"):
                got = self.codes(self.eqi, f"{sid} is listed in the table. {who} ranks best on EQI.")
                self.assertEqual(got == [], sid == "S100", (who, sid))

    def test_a_trend_is_checked_against_every_pair_of_scenarios(self):
        ids, names = ("S075", "S100", "S125"), {"AE": "aeration energy", "OCI": "operating cost index", "viol_days_SNH":
                                                "ammonia violation time", "EQI": "effluent quality index"}
        value = lambda s, m: self.cat.value(s, "ref_1min", m).value  # noqa: E731
        for (a, na), (b, nb) in itertools.permutations(names.items(), 2):
            for word, sign in (("lower", 1), ("higher", -1)):
                true = all((value(x, b) - value(y, b)) * sign < 0 for x, y in itertools.permutations(ids, 2)
                           if value(x, a) < value(y, a))
                t = f"Lower {na} comes with {word} {nb}."
                with self.subTest(text=t):
                    self.assertEqual(self.codes(self.eqi, t) == [], true)

    def test_method_words_are_no_licence_to_speak_of_a_scenario(self):
        self.assertEqual(self.codes(self.eqi, "The objective is to minimize EQI."), [])
        for t in ("S075 minimizes EQI.", "The low-air run minimizes EQI.", "S075 is listed in the table. It minimizes EQI."):
            self.assertTrue(self.codes(self.eqi, t), t)

    def test_plain_sentences_pass(self):
        for t in both("plain"):
            with self.subTest(text=t):
                self.assertEqual(self.codes(self.eqi, t) != [], t in CASES["known_refused_plain"])


class PersonalWords(Flow):
    """P0-B: any personal word made a part an aside, so a condition that held one was dropped."""

    def state(self, q):
        aid = self.ask(q)
        return aid, self.store.get(aid)["state"]

    def test_the_reviewed_question(self):
        aid, state = self.state("Keep ammonia violations under 10 days and your effluent colour stays clear.")
        self.assertEqual(state, "AWAITING_CLARIFICATION")
        self.assertEqual([i["status"] for t, i in self.items(aid).items() if "colour" in t], ["open"])

    def test_conditions_with_a_personal_word_are_asked_about(self):
        for q, word in both("unread"):
            with self.subTest(question=q):
                aid, state = self.state(q)
                if q in CASES["known_side_question"]:
                    self.assertIn('"safe": Safety for a real plant was not assessed', self.store.get(aid)["deterministic_report_md"])
                elif state != "REJECTED_UNSUPPORTED":
                    self.assertEqual(state, "AWAITING_CLARIFICATION")
                    self.assertIn(word, " ".join(c["question"] for c in self.interp(aid)["clarifications"]))

    def test_asides_and_legitimate_questions_run(self):
        for q in both("legitimate"):
            with self.subTest(question=q):
                self.assertEqual(self.state(q)[1], "COMPLETED")


class NeedlessQuestions(Flow):
    """Four legitimate questions that were stopped, with the near misses that must still be asked about."""

    def test_they_run_as_they_were_meant(self):
        every = ["S075", "S100", "S125"]
        for q, limits, goal, ids in (
                ("I only care about operating cost. Which scenario is lowest?", set(), "OCI", every),
                ("Energy is expensive here, so rank the scenarios by aeration energy.", set(), "AE", every),
                ("Limit ammonia violations to 40 days and total nitrogen violations to 25 days and rank what is left by OCI.",
                 {("viol_days_SNH", 40.0), ("viol_days_Ntot", 25.0)}, "OCI", every),
                ("Between S075 and S100, which one has fewer total nitrogen violation days?", set(), "viol_days_Ntot", every[:2])):
            with self.subTest(question=q):
                aid = self.ask(q)
                self.assertEqual(self.store.get(aid)["state"], "COMPLETED")
                self.assertEqual(self.request(aid)[:3], (limits, goal, ids))

    def test_near_misses_are_still_asked_about(self):
        for q in CASES["must_ask"]:
            with self.subTest(question=q):
                self.assertEqual(self.store_state(q), "AWAITING_CLARIFICATION")

    def store_state(self, q):
        aid = self.ask(q)
        return self.store.get(aid)["state"]

    def test_a_priority_among_limits_is_not_a_second_goal(self):
        q = "Keep ammonia violations under 10 days and total nitrogen violations under 5 days; ammonia is my top priority."
        aid = self.ask(q)
        r = json.loads(self.store.get(aid)["request_json"])
        self.assertEqual((r["priority_order"], r["objective"]), (["viol_days_SNH"], None))
        q = "Ammonia is my top priority. Rank by the lowest ammonia."
        catalog()
        self.assertTrue(augment(grammar_interpret(q), q)[0]["clarifications"])


if __name__ == "__main__":
    unittest.main()
