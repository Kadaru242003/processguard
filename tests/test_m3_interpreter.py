"""M3 interpreter coverage and no-guessing safety nets; structured builder requests."""
import json
import unittest

import _m2
import fixtures_paraphrases as F
import harness
from _support import catalog

from processguard.interpret import grammar_interpret


class TestCoverage(unittest.TestCase):
    def test_e_para_regression(self):
        r = harness.run_paraphrases(catalog(), F.E_PARA)
        self.assertEqual((r["ok"], r["unsafe"]), (40, 0), [x for x in r["rows"] if not x["ok"]])

    def test_e_para_2_never_unsafe(self):
        """Held-out set: coverage is reported, not gated; executing a wrong or incomplete request is never allowed."""
        r = harness.run_paraphrases(catalog(), F.E_PARA_2)
        self.assertEqual(r["unsafe"], 0, [x for x in r["rows"] if x["unsafe"]])


class TestNoGuessing(unittest.TestCase):
    def test_unplaced_limit_number_asks(self):
        for t in ("Keep ammonia around 12 days.", "ammonia: 10 days; nitrogen 5 days"):
            i = grammar_interpret(t)
            self.assertEqual([c["field"] for c in i["clarifications"]], ["form"], t)
            self.assertEqual(i["constraints"], [])

    def test_irrelevant_numbers_ignored(self):
        for t in ("Is the ammonia sensor drifting in reactor 5?", "Keep total nitrogen violations under 5 days {{C1}}"):
            self.assertFalse(any(c["field"] == "form" for c in grammar_interpret(t)["clarifications"]), t)

    def test_objective_word_without_metric_asks(self):
        i = grammar_interpret("Which scenario has the shortest ammonia violation time?")
        self.assertEqual(i["clarifications"][0]["field"], "objective")
        self.assertIn("viol_days_SNH", i["clarifications"][0]["options"])

    def test_comparator_before_metric(self):
        i = grammar_interpret("I need fewer than 10 days of ammonia violations and fewer than 5 days of total nitrogen violations.")
        self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in i["constraints"]],
                         [("viol_days_SNH", "<", 10.0), ("viol_days_Ntot", "<", 5.0)])
        for c in i["constraints"]:
            self.assertIn(str(int(c["value"])), c["source_span"])

    def test_cheapest_is_ambiguous(self):
        for t in ("Which is cheapest to run?", "What's the most energy-efficient scenario?"):
            self.assertEqual(grammar_interpret(t)["clarifications"][0]["options"], ["AE", "energy_subtotal_AE_PE_ME", "OCI"])

    def test_objective_clarification_answer(self):
        store, o = _m2.mem_orch()
        # Sprint Dec 21: "the fewest total nitrogen violation days" names its metric and is now ranked directly; the
        # clarification flow is exercised with a question that names no pollutant
        aid = _m2.run_text(o, "Find the scenario with the fewest violations.")
        self.assertEqual(store.get(aid)["state"], "AWAITING_CLARIFICATION")
        self.assertEqual(o.clarify(aid, {"0": "viol_days_Ntot"}), "COMPLETED")
        self.assertEqual(json.loads(store.get(aid)["request_json"])["objective"]["metric"], "viol_days_Ntot")


class TestStructuredBuilder(unittest.TestCase):
    def test_form_only_request_skips_model(self):
        store, o = _m2.mem_orch()
        form = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 10},
                                {"metric": "viol_days_Ntot", "operator": "<", "value": 5}], "objective": "AE"}
        aid = o.create("", form=form, review_before_run=False, no_cache=True)
        self.assertEqual(o.run(aid), "COMPLETED")
        self.assertEqual(json.loads(store.get(aid)["outcome_json"])["cls"], "INFEASIBLE")
        self.assertEqual([c["stage"] for c in store.llm_calls(aid)], ["explain"])  # no interpret call
        self.assertTrue(any(e["type"] == "request.structured" for e in store.events(aid)))

    def test_form_validation_still_applies(self):
        store, o = _m2.mem_orch()
        aid = o.create("", form={"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 900}]},
                       review_before_run=False, no_cache=True)
        o.run(aid)
        self.assertEqual(store.get(aid)["state"], "AWAITING_CLARIFICATION")
        self.assertIsNone(store.get(aid)["outcome_json"])

    def test_form_config_and_scenarios(self):
        store, o = _m2.mem_orch()
        aid = o.create("", form={"constraints": [{"metric": "viol_days_Ntot", "operator": "<", "value": 1}],
                                 "config_id": "ref_15min"}, review_before_run=False, no_cache=True)
        o.run(aid)
        out = json.loads(store.get(aid)["outcome_json"])
        self.assertEqual((out["cls"], out["feasible_set"]), ("FEASIBLE_UNIQUE", ["S100"]))


if __name__ == "__main__":
    unittest.main()


class ReviewSkipForRejection(unittest.TestCase):
    """Review-before-run must not park a request that would compute nothing (Demo C)."""

    def test_unsupported_only_skips_review_and_rejects(self):
        _, o = _m2.mem_orch()
        aid = o.create("Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant.")
        self.assertEqual(o.run(aid), "REJECTED_UNSUPPORTED")
        types = [e["type"] for e in o.store.events(aid, 0)]
        self.assertIn("review.skipped", types)
        self.assertNotIn("explain.started", types)

    def test_normal_request_still_waits_for_review(self):
        _, o = _m2.mem_orch()
        aid = o.create("Keep ammonia violations at or below 5 days and minimize aeration electricity.")
        self.assertEqual(o.run(aid), "VALIDATED")
        self.assertNotIn("review.skipped", [e["type"] for e in o.store.events(aid, 0)])
