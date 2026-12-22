"""A value of one configuration never speaks for the others (Dec 22, 2026, independent review of the release candidate).

"Across all four configurations, S075 ammonia violation duration is {{C31}}" passed the whole verifier, although C31 is the value
of configuration A only: `Reader._everywhere` returned success for any clause that held a placeholder. Every test here goes
through Verifier.verify(), with the stored catalogue. Ammonia violation days, S100: A 31.02, B 42.99, C 31.52, D 43.49.
"""
from __future__ import annotations

import copy
import unittest
from dataclasses import replace

from _support import catalog
from processguard.analysis import run_analysis
from processguard.explain import explain_payload, template_explanation
from processguard.interpret import grammar_interpret
from processguard.validator import validate
from processguard.verifier import Verifier

D = "ammonia (SNH) violation duration"
AE = "aeration energy (modeled)"
FOUR = "Across all four configurations, "


class Verified(unittest.TestCase):
    QUESTIONS = {"A": "Keep ammonia violations under 35 days with the lowest aeration energy.",
                 "D": "With package routing and the 15-minute timestep, which scenarios keep ammonia violations under 35 days?"}

    @classmethod
    def setUpClass(cls):
        cls.cat, cls.ctx = catalog(), {}
        for k, q in cls.QUESTIONS.items():
            r = validate(cls.cat, grammar_interpret(q), q).request
            cls.ctx[k] = run_analysis(cls.cat, r)

    def ids(self, a):
        """R075, R100, R125: pass and fail rows. X: the sensitivity row of S100. M100: its ammonia value. E100: its aeration energy."""
        c = {f"R{c.scenario_id[1:]}": c.claim_id for c in a.claims if c.type == "constraint_result"}
        c["X"] = next(c.claim_id for c in a.claims if c.type == "sensitivity" and c.scenario_id == "S100")
        for name, metric in (("M100", "viol_days_SNH"), ("E100", "AE")):
            c[name] = next((c.claim_id for c in a.claims if c.type == "metric_value" and c.scenario_id == "S100" and c.metric_id == metric), "none")
        return c

    def codes(self, text, asked="A", claims=None):
        """Refused with every row cited and with none: both must refuse, so the citations do not decide it."""
        a = self.ctx[asked]
        for name, cid in self.ids(a).items():
            text = text.replace("{" + name + "}", "{{" + cid + "}}").replace("{" + name + ".", "{{" + cid + ".")
        text = text.replace(".A}", ".A}}").replace(".B}", ".B}}").replace(".C}", ".C}}").replace(".D}", ".D}}").replace("margin}", "margin}}")
        e = template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, []))
        for refs in ([c.claim_id for c in a.claims if c.type in ("constraint_result", "sensitivity")], []):
            trial = copy.deepcopy(e)
            next(s for s in trial["sections"] if s["id"] == "robustness")["segments"].append({"text": text, "claim_refs": refs})
            got = Verifier(claims or a.claims, a.outcome, a.request, self.cat).verify(trial).codes
            if not got:
                return got
        return got

    def refused(self, *texts, **kw):
        for s in texts:
            with self.subTest(sentence=s):
                self.assertTrue(self.codes(s, **kw))

    def accepted(self, *texts, **kw):
        for s in texts:
            with self.subTest(sentence=s):
                self.assertEqual(self.codes(s, **kw), [])


class OneValueForAll(Verified):                                                                                             # A
    def test_the_stored_values(self):
        per = [self.cat.value("S100", c, "viol_days_SNH").value for c in ("ref_1min", "ref_15min", "pkg_1min", "pkg_15min")]
        self.assertEqual([round(v, 2) for v in per], [31.02, 42.99, 31.52, 43.49])

    def test_the_reported_sentence(self):
        self.refused(FOUR + f"S075 {D} is {{R075}}.", FOUR + f"S100 {D} is {{R100}}.")

    def test_the_same_in_other_words(self):
        self.refused(f"In every configuration, the {D} of S100 is {{X.A}}.", f"The {D} of S100 is {{R100}} across the tested configurations.",
                     f"The {D} of S100 is {{M100}} across the tested configurations.", f"All four configurations give S100 an {D} of {{R100}}.",
                     f"In configurations A, B, C and D, the {D} of S100 is {{R100}}.", f"The {D} of S100 is {{R100}} in both 1-minute configurations.",
                     f"S100 has an {D} of {{R100}} in all of the tested configurations.")

    def test_a_true_statement_does_not_carry_the_value_along(self):
        """These returned before the placeholder was looked at: the failure, the ranking and the comparison do hold everywhere."""
        self.refused(f"S075 fails in every configuration with an {D} of {{R075}}.", f"S125 has the shortest {D} in every configuration, {{R125}}.",
                     f"S125 has a shorter {D} than S100 in every configuration, {{R125}} against {{R100}}.",
                     f"S125 passes in all four configurations, with an {D} of {{R125}}.")

    def test_a_value_that_is_the_same_everywhere(self):
        self.assertEqual(len({self.cat.value("S100", c, "AE").value for c in ("ref_1min", "ref_15min", "pkg_1min", "pkg_15min")}), 1)
        self.accepted(FOUR + f"the {AE} of S100 is {{E100}}.", f"The {AE} of S100 is {{E100}} in every configuration.")


class SeveralValues(Verified):
    def test_two_or_three_are_not_four(self):                                                                               # B
        self.refused(FOUR + f"the {D} of S100 is {{X.A}} and {{X.B}}.", FOUR + f"the {D} of S100 is {{X.A}}, {{X.B}} and {{X.C}}.",
                     FOUR + f"the {D} of S100 is {{X.A}} in A and {{X.B}} in B.", FOUR + f"the {D} of S100 is {{X.A}}, {{X.A}}, {{X.A}} and {{X.A}}.")

    def test_four_correct_ones(self):                                                                                       # C
        self.accepted(FOUR + f"the {D} of S100 is {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}.",
                      FOUR + f"the {D} of S100 is {{X.A}} in A, {{X.B}} in B, {{X.C}} in C and {{X.D}} in D.",
                      f"In configurations A, B, C and D, the {D} of S100 is {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}, respectively.",
                      f"The {D} of S100 changes across the tested configurations: {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}.",
                      f"The {D} of S100 ranges from {{X.A}} to {{X.D}} across the tested configurations.")

    def test_four_correct_ones_with_a_false_comparison(self):                                                               # C
        self.refused(FOUR + f"the {D} of S100 is the same: {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}.",
                     f"The {D} of S100 is {{X.A}} in A, higher than {{X.B}} in B.", f"The {D} of S100 is longest in configuration A, {{X.A}}.",
                     f"The {D} of S100 ranges from {{X.A}} to {{X.B}} across the tested configurations.")

    def test_one_value_under_the_wrong_name(self):                                                                          # D
        self.refused(FOUR + f"the {D} of S100 is {{X.A}} in A, {{X.B}} in B, {{X.D}} in C and {{X.C}} in D.",
                     FOUR + f"the {D} of S100 is {{X.B}} (A), {{X.A}} (B), {{X.C}} (C) and {{X.D}} (D).",
                     f"In configurations A, B, C and D, the {D} of S100 is {{X.B}}, {{X.A}}, {{X.C}} and {{X.D}}, respectively.",
                     FOUR + f"the {D} of S100 is {{X.B}}, {{X.A}}, {{X.D}} and {{X.C}}.")


class SensitivityRow(Verified):
    TRUE = f"The {D} of S100 changes across the tested configurations: {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}."

    def damaged(self, change):
        """The claims with a sensitivity row that no longer says what is stored."""
        out = []
        for c in self.ctx["A"].claims:
            if c.type == "sensitivity":
                c = replace(c, detail=copy.deepcopy(c.detail))
                change(c.detail["per_config"])
            out.append(c)
        return out

    def test_complete_and_correct(self):                                                                                    # E
        self.accepted(self.TRUE, "The pass or fail result of S100 is {X}.",
                      f"On the {D}, S100 passes in configurations A and C ({{X.A}}, {{X.C}}) but fails in configurations B and D ({{X.B}}, {{X.D}}).")

    def test_the_row_is_compared_with_the_stored_values(self):                                                              # E
        text = FOUR + f"the {D} of S100 is {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}."
        self.accepted(text)
        self.refused(text, claims=self.damaged(lambda per: per["C"].update(value=30.0)))

    def test_without_a_configuration_it_vouches_for_nothing_it_does_not_say(self):                                          # F
        self.refused(FOUR + f"S100 has the same {D}, {{X}}.", FOUR + "the pass or fail result of S100 is the same: {X}.",
                     FOUR + f"the {D} of S075 is {{X}}.")

    def test_an_incomplete_row(self):                                                                                       # F
        self.refused(FOUR + f"the {D} of S100 is {{X.A}}, {{X.B}} and {{X.C}}.", claims=self.damaged(lambda per: per.pop("D")))


class ChangeClaims(Verified):
    """That a quantity changes, or stays the same, is one question. Which configuration the number beside it shows is another.
    The first version of this check left the second out when the configurations belonged to a word like "varies"."""
    VARIES = f"The {D} of S100 varies across the tested configurations"

    def test_the_reported_sentence(self):                                                                                   # 1
        self.assertTrue(self.codes("The ammonia violation duration of S100 varies across the tested configurations: {R100}."))

    def test_a_single_value_of_a(self):                                                                                     # 2
        self.refused(self.VARIES + ": {R100}.", self.VARIES + ": {M100}.", self.VARIES + ": {X.A}.", self.VARIES + ", {R100}.",
                     f"The {D} of S100, {{R100}}, changes across the tested configurations.", f"The {D} of S100 is {{R100}} and varies across the tested configurations.",
                     f"The {D} of S100 is sensitive across the tested configurations: {{R100}}.", f"The {D} of S075 varies across the tested configurations: {{R075}}.")

    def test_when_the_configurations_are_named_otherwise_or_not_at_all(self):
        self.refused(f"The {D} of S100 changes with the timestep: {{R100}}.", f"The {D} of S100 varies by configuration: {{R100}}.",
                     f"The {D} of S100 is sensitive to the timestep: {{R100}}.", f"The {D} of S100 varies: {{R100}}.",
                     f"The {D} of S100 varies across the 15-minute configurations: {{X.B}}.")

    def test_an_incomplete_or_misplaced_list(self):
        self.refused(self.VARIES + ": {X.A} and {X.B}.", self.VARIES + ": {X.A}, {X.B} and {X.C}.", self.VARIES + ": {X.B}, {X.A}, {X.C} and {X.D}.",
                     self.VARIES + ": {X.A} in A and {X.B} in B.", self.VARIES + ": {X.B} in A, {X.A} in B, {X.C} in C and {X.D} in D.")

    def test_a_complete_list(self):                                                                                         # 3
        self.accepted(self.VARIES + ": {X.A}, {X.B}, {X.C} and {X.D}.", self.VARIES + ": {X.A} in A, {X.B} in B, {X.C} in C and {X.D} in D.",
                      self.VARIES + ", from {X.A} to {X.D}.")

    def test_without_a_number(self):                                                                                        # 4
        self.accepted(self.VARIES + ".", f"The {D} of S100 changes with the timestep.")

    def test_the_same_everywhere(self):                                                                                     # 5
        self.accepted(f"The {AE} of S100 is the same across the tested configurations: {{E100}}.", f"The {AE} of S100 does not change across the tested configurations: {{E100}}.",
                      f"The {AE} of S100 is the same across the tested configurations.")

    def test_a_pass_that_is_the_same_does_not_vouch_for_the_number(self):
        self.refused("The pass or fail result of S075 is stable across the tested configurations: {R075}.",
                     "The constraint result of S125 is unchanged across the tested configurations with a margin of {R125.margin}.")

    def test_a_false_change(self):                                                                                          # 6
        self.refused(f"The {AE} of S100 varies across the tested configurations.", f"The {AE} of S100 varies across the tested configurations: {{E100}}.",
                     f"The {D} of S100 is the same across the tested configurations.")

    def test_a_named_configuration(self):                                                                                   # 7
        self.accepted(f"In configuration A, the {D} of S100 is {{R100}}.",
                      f"The {D} of S100 is {{R100}} in configuration A and changes across the tested configurations.",
                      f"The {D} of S100 is {{R100}}. It changes across the tested configurations.")


class OneOccurrenceAtATime(Verified):
    """A placeholder that was checked in one place says nothing for the same placeholder in another place."""
    RANGE = f"The {D} of S100 ranges from {{X.A}} to {{X.D}} across the tested configurations"
    ALL = f"Across all four configurations, the {D} of S100 is {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}"

    def test_the_reported_sentence(self):                                                                                   # 1
        self.assertTrue(self.codes("The ammonia violation duration of S100 ranges from {X.A} to {X.D} across the tested configurations; "
                                   "the duration is {X.A} in every configuration."))

    def test_a_correct_range(self):                                                                                         # 2
        self.accepted(self.RANGE + ".", f"The {D} of S100 ranges from {{X.A}} in A to {{X.D}} in D across the tested configurations.",
                      f"The {D} of S100 ranges from {{X.A}} to {{X.C}} across the 1-minute configurations.",
                      self.RANGE + "; it is {X.A} in configuration A.", self.RANGE + f"; the {AE} of S100 is {{E100}} in every configuration.")

    def test_a_range_does_not_vouch_for_what_follows(self):                                                                 # 3
        self.refused(self.RANGE + f"; the {D} of S100 is {{X.B}} in every configuration.", self.RANGE + f"; the {D} of S100 is {{R100}} in every configuration.",
                     self.RANGE + f"; the {D} of S100 is {{X.D}} in every configuration.", self.RANGE + ", and it is {X.A} in configuration B.",
                     self.RANGE + ", with {X.A} in every configuration.", self.RANGE + " ({X.A} in every configuration).",
                     f"In every configuration the {D} of S100 is {{X.A}}, and it ranges from {{X.A}} to {{X.D}} across the tested configurations.")

    def test_a_value_bound_to_a_is_not_that_of_all(self):                                                                   # 4
        self.refused(f"The {D} of S100 is {{X.A}} in configuration A, and it is {{X.A}} in every configuration.",
                     f"The {D} of S100 is {{X.A}} in configuration A and {{X.A}} in every configuration.",
                     f"In configuration A, the {D} of S100 is {{X.A}}; across all four configurations, it is {{X.A}}.",
                     self.ALL + "; it is {X.B} in every configuration.")

    def test_a_complete_statement(self):                                                                                    # 5
        self.accepted(self.ALL + ".", f"Across all four configurations, the {D} of S100 is {{X.A}} in A, {{X.B}} in B, {{X.C}} in C and {{X.D}} in D.",
                      f"The {D} of S100 is {{X.A}} in configuration A; across all four configurations, it is {{X.A}}, {{X.B}}, {{X.C}} and {{X.D}}.")

    def test_a_range_of_other_configurations(self):
        self.refused(f"The {D} of S100 ranges from {{X.A}} to {{X.D}} in configurations A and B.", f"The {D} of S100 ranges from {{X.A}} to {{X.D}} in configuration B.",
                     f"The {D} of S100 ranges from {{X.A}} in B to {{X.D}} in C across the tested configurations.")


class OneConfiguration(Verified):                                                                                           # G
    def test_correct_statements(self):
        self.accepted(f"In configuration A, the {D} of S075 is {{R075}}.", f"In configuration A, the {D} of S100 is {{X.A}}.",
                      f"In configuration B, the {D} of S100 is {{X.B}}.", f"The {D} of S100 is {{R100}}.",
                      f"Under the 1-minute MATLAB-reference configuration, the {D} of S100 is {{R100}}.",
                      f"The {D} of S100 is {{X.A}} in configuration A and {{X.D}} in configuration D.")

    def test_a_value_beside_the_name_of_another(self):
        self.refused(f"In configuration B, the {D} of S100 is {{R100}}.", f"The {D} of S100 is {{X.A}} in configuration D.",
                     f"The {D} of S100 is {{R100}} with package routing.", f"The {D} of S100 is {{R100}} in the other configurations.")

    def test_the_requested_configuration_need_not_be_the_first(self):
        self.accepted(f"In configuration D, the {D} of S100 is {{R100}}.", asked="D")
        self.refused(f"In configuration A, the {D} of S100 is {{R100}}.", FOUR + f"the {D} of S100 is {{R100}}.", asked="D")


if __name__ == "__main__":
    unittest.main()
