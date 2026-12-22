"""What may be called stable, the same, sensitive, or a range (Dec 22, 2026, live smoke test).

The live page said "The ammonia violation duration results are stable across the tested configurations for all three
scenarios". The pass and fail results were stable; the duration of S100 runs from 31.02 to 43.49 days.
"""
from __future__ import annotations

import copy
import json
import unittest

from _support import ROOT, catalog
from processguard.analysis import run_analysis
from processguard.compose import compose
from processguard.explain import explain_payload, template_explanation
from processguard.interpret import grammar_interpret
from processguard.validator import validate
from processguard.verifier import verify

D = "ammonia (SNH) violation duration"


class Base(unittest.TestCase):
    QUESTIONS = {30: "Which scenario uses the least blower power while keeping ammonia violations under 30 days?",   # nothing sensitive
                 35: "Keep ammonia violations under 35 days with the lowest aeration energy."}                       # S100 sensitive

    @classmethod
    def setUpClass(cls):
        cls.cat, cls.a = catalog(), {}
        for k, q in cls.QUESTIONS.items():
            cls.a[k] = run_analysis(cls.cat, validate(cls.cat, grammar_interpret(q), q).request)
        cls.X = next(c.claim_id for c in cls.a[35].claims if c.type == "sensitivity")

    def codes(self, limit, sentence):
        """Codes for the fixed explanation with one more sentence in the robustness section. Tried with all
        pass and fail rows cited and with none; empty when either passes, so "refused" means refused both ways."""
        a = self.a[limit]
        e = copy.deepcopy(template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, [])))
        rows = [c.claim_id for c in a.claims if c.type == "constraint_result"]
        for refs in (rows, []):
            trial = copy.deepcopy(e)
            next(s for s in trial["sections"] if s["id"] == "robustness")["segments"].append(
                {"text": sentence.replace("{{X", "{{" + self.X), "claim_refs": refs})
            got = verify(trial, a.claims, a.outcome, a.request, self.cat).codes
            if not got:
                return got
        return got

    def refused(self, sentences, limits=(30, 35)):
        for s in sentences:
            for k in limits:
                with self.subTest(limit=k, sentence=s):
                    self.assertTrue(self.codes(k, s))

    def accepted(self, sentences, limits=(30, 35)):
        for s in sentences:
            for k in limits:
                with self.subTest(limit=k, sentence=s):
                    self.assertEqual(self.codes(k, s), [])


class FalseStatements(Base):
    def test_the_facts(self):
        per = next(c for c in self.a[35].claims if c.type == "sensitivity").detail["per_config"]
        self.assertEqual([round(per[k]["value"], 1) for k in "ABCD"], [31.0, 43.0, 31.5, 43.5])

    def test_the_sentence_that_was_shown(self):
        self.refused(["Ammonia violation durations are stable across the tested configurations for all three scenarios.",
                      f"The {D} results are stable across the tested configurations for all three scenarios."])

    def test_the_recorded_explanations(self):
        data = json.loads((ROOT / "tests/fixtures/live_2026_12_22/replies.json").read_text())["scenarios"]
        for key in ("T1", "T3"):
            e = json.loads([c for c in data[key]["calls"] if c["stage"] == "explain"][-1]["response_text"])
            text = " ".join(g["text"] for s in e["sections"] for g in s["segments"])
            self.assertRegex(text, "stable across")
            a = self.a[30]
            got = compose(e, self.cat, a.request, a.outcome, a.claims)
            self.assertNotIn("robustness", got["kept"])
            self.assertNotIn("stable across", json.dumps(got["explanation"]))
            self.assertEqual(sorted(got["kept"]), ["constraints", "next_steps", "summary"])      # the valid ones stay

    def test_paraphrases(self):
        self.refused([f"The {D} is {w} across the tested configurations." for w in (
            "stable", "the same", "constant", "consistent", "effectively unchanged", "unchanged", "approximately constant", "comparable",
            "uniform", "similar", "steady", "identical", "not sensitive", "insensitive", "robust", "roughly equal", "practically flat")])
        self.refused([
            f"The {D} is comparable across every configuration.", f"There is no material variation in the {D} between configurations.",
            f"The {D} is uniform in all scenarios.", f"The {D} does not change across the tested configurations.",
            f"The {D} does not differ between the configurations.", f"There is no difference in the {D} across the configurations.",
            f"No change in the {D} was found between the timesteps.", f"The {D} never varies with the timestep.",
            f"The timestep does not affect the {D}.", f"The {D} hardly changes with the timestep.",
            "The values do not change with the timestep.", "The timestep makes no difference to the values."])

    def test_sentences_from_the_second_round(self):
        """34 more wordings were tried on the finished check; these six got through and led to further rules."""
        self.refused(["The results hold across all tested configurations.", "The timestep changes nothing.", "All results are stable.",
                      f"The {D} and the pass or fail result are stable across the tested configurations.",
                      "The energy, cost and violation results are stable.", f"The {D} at S100 is the same under package routing."])

    def test_one_scenario_named(self):
        self.refused([f"The {D} of S100 is stable across the tested configurations.",
                      f"S100 has the same {D} in every configuration.", f"S100 has the same {D} at both timesteps."])

    def test_pass_and_fail_results_that_change(self):
        self.refused(["The pass and fail results are the same in every tested configuration.", "S100 passes in every configuration.",
                      "All scenarios give the same result in every configuration.", "S100 fails in every configuration.",
                      "The feasible set is stable across the tested configurations.", "S125 is sensitive to the timestep.",
                      "S100 is sensitive to the routing.",
                      "S125 passes the limit. The constraint results are stable across the tested configurations."], limits=(35,))
        self.refused(["S100 is sensitive to the timestep.", "All scenarios pass in every configuration.",
                      "S100 passes in every configuration."], limits=(30,))

    def test_ranges(self):
        self.refused([f"The {D} of S100 ranges from {{{{X.A}}}} to {{{{X.C}}}} across the tested configurations.",
                      f"The {D} of S100 ranges from {{{{X.A}}}} to {{{{X.B}}}} across the tested configurations.",
                      f"The {D} of S100 stays between {{{{X.A}}}} and {{{{X.C}}}} in every configuration.",
                      f"The {D} of S100 is at most {{{{X.A}}}} in every configuration.",
                      f"The {D} of S100 is at least {{{{X.B}}}} in every configuration.",
                      f"The {D} of S100 covers a narrow range across the tested configurations."], limits=(35,))

    def test_a_value_beside_another_configuration(self):
        self.refused([f"The {D} of S100 is {{{{X.B}}}} and {{{{X.D}}}} in the 1-minute configurations.",
                      f"On the {D}, S100 passes in both 15-minute configurations ({{{{X.B}}}}, {{{{X.D}}}}) but fails in both 1-minute configurations ({{{{X.A}}}}, {{{{X.C}}}}).",
                      f"On the {D}, S100 passes in configurations A and B ({{{{X.A}}}}, {{{{X.B}}}})."], limits=(35,))

    def test_comparisons_in_every_configuration(self):
        self.refused([f"S100 has a lower {D} than S125 in every configuration.", "S100 is better than S125 in every configuration."])

    def test_a_ranking_is_not_a_value(self):
        rank = next(c.claim_id for c in self.a[30].claims if c.type == "ranking" and c.metric_id == "AE")
        self.refused(["On the aeration energy (modeled), S075 ranks first with {{" + rank + "}}."], limits=(30,))


class TrueStatements(Base):
    def test_results_that_do_not_change(self):
        self.accepted(["The pass and fail results are the same in every tested configuration.", "S125 passes in every configuration.",
                       "The constraint result of S125 is stable across the tested configurations.",
                       "The feasible set is stable across the tested configurations.", "S100 fails in every configuration."], limits=(30,))
        self.accepted(["S125 passes in every configuration.", "S075 fails in all tested configurations.",
                       "S100 is sensitive to the timestep.", "The feasible set is sensitive to the timestep."], limits=(35,))

    def test_values_that_change(self):
        self.accepted([f"The {D} varies across the tested configurations.", f"The {D} of S100 changes with the timestep."])

    def test_a_quantity_that_is_the_same(self):
        self.accepted(["The aeration energy (modeled) is the same in every configuration."])

    def test_true_ranges_and_values(self):
        self.accepted([f"The {D} of S100 ranges from {{{{X.A}}}} to {{{{X.D}}}} across the tested configurations.",
                       f"On the {D}, S100 passes in both 1-minute configurations ({{{{X.A}}}}, {{{{X.C}}}}) but fails in both 15-minute configurations ({{{{X.B}}}}, {{{{X.D}}}}).",
                       f"On the {D}, S100 passes in configurations A and C ({{{{X.A}}}}, {{{{X.C}}}}) but fails in configurations B and D ({{{{X.B}}}}, {{{{X.D}}}})."],
                      limits=(35,))

    def test_sentences_about_the_data(self):
        self.accepted(["The check covers all tested configurations.", "The scenarios are compared on the same limit."])


if __name__ == "__main__":
    unittest.main()
