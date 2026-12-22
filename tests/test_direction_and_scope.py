"""Dec 22 audit: a limit points the way its words do, is in the unit they give, and a scenario left out stays out.

Before this, "ammonia violations must not go above 30 days" was run as "> 30 days" and recommended the scenarios that break it;
"excluding S075" was answered with S075; and "no more than 4500 kWh/d" could become a limit on EQI.
"""
import json
import unittest

import _m2  # noqa: F401
from _support import catalog

from processguard import direction
from processguard.interpret import empty_interpretation, excluded_scenarios
from processguard.numbers import find_numbers
from processguard.validator import validate

SNH = "viol_days_SNH"


def run(text):
    store, orch = _m2.mem_orch()
    a = store.get(_m2.run_text(orch, text))
    req = json.loads(a["request_json"] or "null")
    out = json.loads(a["outcome_json"] or "null")
    return a["state"], [(c["metric"], c["operator"], c["value"]) for c in req["constraints"]] if req else None, req, out


class Direction(unittest.TestCase):
    MAX_30 = ["Ammonia violations must not go above 30 days. Lowest OCI?",
              "Ammonia violations shouldn't be over 30 days; which has the lowest OCI?",
              "Ammonia violations shouldn\u2019t be over 30 days; which has the lowest OCI?",
              "I can't accept more than 30 days of ammonia violations. Which scenario has the lowest OCI?",
              "Avoid more than 30 days of ammonia violations and pick the lowest OCI.",
              "Which scenarios never exceed 30 days of ammonia violations?",
              "Which scenarios don't violate ammonia for more than 30 days?",
              "Ammonia violations must not exceed 30 days."]

    def test_a_negated_limit_is_a_maximum(self):
        for t in self.MAX_30:
            with self.subTest(t):
                state, cons, _, out = run(t)
                self.assertEqual((state, cons, out["feasible_set"]), ("COMPLETED", [(SNH, "<=", 30.0)], ["S125"]))

    def test_the_other_way_round(self):
        for t, op in (("Which scenarios exceed 30 days of ammonia violations?", ">"),
                      ("Which scenarios fail to keep ammonia violations under 30 days?", ">="),
                      ("Which scenarios do not keep ammonia violations under 30 days?", ">=")):
            with self.subTest(t):
                _, cons, _, out = run(t)
                self.assertEqual((cons, out["feasible_set"]), ([(SNH, op, 30.0)], ["S075", "S100"]))

    def test_plain_limits_are_unchanged(self):
        for t, op in (("Ammonia violations no more than 30 days", "<="), ("Ammonia violations not exceeding 30 days", "<="),
                      ("Ammonia violations no less than 30 days", ">="), ("Ammonia violations under 30 days", "<"),
                      ("I'm not sure which scenario keeps ammonia violations under 30 days", "<"),
                      ("Not S075. Keep ammonia violations under 30 days", "<")):
            with self.subTest(t):
                self.assertEqual(direction.stated(t, find_numbers(t)[-1]), op)

    def test_a_second_limit_is_negated_only_when_it_is_alike(self):
        t = "Ammonia violations must not exceed 30 days and total nitrogen violations under 60 days."
        self.assertEqual([direction.stated(t, f) for f in find_numbers(t)], ["<=", "<"])
        t = "We cannot accept ammonia violations over 30 days or total nitrogen violations over 60 days."
        self.assertEqual([direction.stated(t, f) for f in find_numbers(t)], ["<=", "<="])

    def test_wording_that_cannot_be_read_is_asked_about(self):
        for t in ("Ammonia violations over 30 days is unacceptable. Lowest OCI?",
                  "Ammonia violations over 30 days are not acceptable. Lowest OCI?",
                  "I do not care whether ammonia violations go over 30 days. Lowest OCI?",
                  "Never, under any circumstances, ammonia violations over 30 days. Lowest OCI?"):
            with self.subTest(t):
                self.assertEqual(run(t)[0], "AWAITING_CLARIFICATION")

    def test_a_not_about_something_else_does_not_touch_the_limit(self):
        for t in ("Keep ammonia violations under 90 days if the night shift is not needed.",
                  "Keep no more than 40 days of ammonia violations with the blowers are not overloaded?"):
            self.assertIn(direction.stated(t, find_numbers(t)[0]), ("<", "<="))

    def test_an_above_limit_beside_a_goal_is_asked_about(self):
        # structural, not a word list: nobody has to foresee how "keep it below" is worded
        for t in ("Keep ammonia violations from going over 30 days; which has the lowest OCI?",
                  "I want ammonia violations over 30 days to be excluded. Lowest OCI?",
                  "Lowest OCI unless ammonia violations exceed 30 days.",
                  "If ammonia violations go above 30 days we get fined. Lowest OCI?",
                  "Ammonia violations above 30 days cost us our bonus. Lowest OCI?"):
            with self.subTest(t):
                self.assertEqual(run(t)[0], "AWAITING_CLARIFICATION")
        self.assertEqual(run("Which scenario uses at least 4500 kWh/d of aeration energy?")[3]["feasible_set"], ["S125"])

    def test_a_model_that_reads_it_backwards_is_not_run(self):
        t = "Ammonia violations must not go above 30 days. Lowest OCI?"
        for op, status in ((">", "needs_clarification"), ("<=", "valid")):
            i = {**empty_interpretation(), "constraints": [{"metric": SNH, "operator": op, "value": 30, "unit": "d", "origin": "text",
                                                            "source_span": "Ammonia violations must not go above 30 days"}],
                 "objective": {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI"}}
            self.assertEqual(validate(catalog(), i, t).status, status, op)

    def test_never_exceed_a_concentration_is_not_a_mean(self):
        self.assertEqual(run("Ammonia must never exceed 4 mg/L. Lowest OCI?")[0], "AWAITING_CLARIFICATION")


class Unit(unittest.TestCase):
    def test_the_limit_goes_with_the_quantity_in_its_unit(self):
        for t in ("Which scenario has the best effluent quality if I can't spend more than 4500 kWh/d on aeration?",
                  "Best EQI with no more than 4500 kWh/d aeration energy?",
                  "Which scenario has the lowest EQI if I can use at most 4500 kWh/d for aeration?"):
            with self.subTest(t):
                _, cons, req, out = run(t)
                self.assertEqual((cons, req["objective"]["metric"], out["best"]), ([("AE", "<=", 4500.0)], "EQI", "S100"))

    def test_a_reading_in_another_unit_is_not_run(self):
        t = "Lowest OCI with EQI below 9000 kWh/d"
        self.assertEqual(run(t)[0], "AWAITING_CLARIFICATION")
        i = {**empty_interpretation(), "constraints": [{"metric": "EQI", "operator": "<", "value": 9000, "unit": "kWh/d",
                                                        "origin": "text", "source_span": "EQI below 9000 kWh/d"}]}
        self.assertEqual(validate(catalog(), i, t).status, "needs_clarification")


class FoundByTheBlindSet(unittest.TestCase):
    """Wrong readings the 72-question blind set found on its first run (evals/blind72). Fixed after it was opened."""

    def test_the_next_limits_statistic_does_not_change_a_violation_limit(self):
        _, cons, _, out = run("Of the runs with at most 5 days of ammonia violation and a 95th percentile ammonia of 3 mg/L or less, "
                              "which has the lowest operating cost index?")
        self.assertEqual((cons, out["best"]), ([(SNH, "<=", 5.0), ("p95_SNH", "<=", 3.0)], "S125"))

    def test_a_goal_named_in_full_is_that_goal(self):
        _, _, req, _ = run("Keep the energy subtotal (aeration + pumping + mixing) at or below 5500 kWh/d and 95th percentile ammonia "
                           "under 6 mg/L, then give me the lowest mean total nitrogen")
        self.assertEqual(req["objective"]["metric"], "fw_mean_Ntot")

    def test_a_limit_without_a_unit_that_could_be_two_things_is_asked_about(self):
        self.assertEqual(run("Keep ammonia below 5 and give me the lowest operating cost index.")[0], "AWAITING_CLARIFICATION")

    def test_configuration_ids_are_read(self):
        for t, c in (("In ref_15min, which scenario has the lowest TSS violation days?", "ref_15min"),
                     ("In pkg_1min, show me the scenarios with mean BOD5 under 2.65 mg/L.", "pkg_1min")):
            self.assertEqual(run(t)[2]["config_id"], c)

    def test_named_quantities_are_shown(self):
        self.assertEqual(run("Operating cost index and effluent quality index of S100?")[2]["extra_metrics"], ["OCI", "EQI"])
        self.assertEqual(run("Methane production term for S100 in kg CH4/d?")[2]["extra_metrics"], ["MP"])

    def test_a_stored_scenario_named_by_its_label_is_not_called_unsimulated(self):
        self.assertEqual(run("How much pumping energy does the 1.25x aeration case use per day?")[0], "AWAITING_CLARIFICATION")
        self.assertEqual(run("How much pumping energy does the 1.5x aeration case use per day?")[0], "REJECTED_UNSUPPORTED")


class LeftOut(unittest.TestCase):
    def test_a_scenario_left_out_is_not_run(self):
        for t in ("Which scenario other than S075 has the lowest OCI?", "Lowest OCI, excluding S075.", "Leave S075 out. Lowest OCI?",
                  "Which scenario, S075 aside, has the lowest OCI?", "We already ruled out S075. Which scenario has the lowest OCI?"):
            with self.subTest(t):
                state, _, req, out = run(t)
                self.assertEqual((state, req["scenario_ids"], out["best"]), ("COMPLETED", ["S100", "S125"], "S100"))

    def test_leaving_out_two_does_not_select_them(self):
        self.assertEqual(excluded_scenarios("Lowest OCI, all except S075 and S100"), {"S075", "S100"})
        self.assertEqual(run("Aeration energy for all scenarios except S075 and S100")[2]["scenario_ids"], ["S125"])

    def test_unclear_wording_is_asked_about(self):
        self.assertEqual(run("S075 is no longer on the table. Which scenario has the lowest OCI?")[0], "AWAITING_CLARIFICATION")

    def test_a_model_that_keeps_it_is_not_run(self):
        t = "Lowest OCI, excluding S075"
        i = {**empty_interpretation(), "objective": {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI"}}
        self.assertEqual(validate(catalog(), {**i, "scenario_ids": ["S075", "S100", "S125"]}, t).status, "needs_clarification")
        self.assertEqual(validate(catalog(), i, t).request.scenario_ids, ("S100", "S125"))


class OtherScope(unittest.TestCase):
    def test_another_place_or_every_configuration_is_asked_about(self):
        for t in ("Which scenario has the second lowest OCI?", "Which scenario is the runner-up on OCI?",
                  "Lowest OCI with ammonia violations under 35 days in all configurations?"):
            with self.subTest(t):
                self.assertEqual(run(t)[0], "AWAITING_CLARIFICATION")

    def test_a_named_limit_without_a_number_is_asked_for(self):
        self.assertEqual(run("Which scenario meets the ammonia limit?")[0], "AWAITING_CLARIFICATION")

    def test_a_compared_quantity_outside_the_table_is_shown(self):
        self.assertIn("MP", run("Compare S075 and S125 on methane production and pumping energy.")[2]["extra_metrics"])


if __name__ == "__main__":
    unittest.main()
