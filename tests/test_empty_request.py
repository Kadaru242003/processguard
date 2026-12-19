"""Post-held-out fix (Dec 17): a model reading with nothing to run is declined, as the rules-only interpreter does.
Held-out item H50 (an out-of-scope question) came back from the model with no constraint, goal, scenario or
unsupported item, and the pipeline ran a plain screen of all three scenarios instead of declining. Offline tests:
fake model output only, no held-out contents."""
import unittest

from _support import catalog
from test_m4_adapter import model_out, run
from test_m4_review4_scope import interp

from processguard.interpret import grammar_interpret as interpret
from processguard.validator import validate

OFF_TOPIC = "What colour should we paint the blower building?"


def r6(rep):
    return [c for c in rep.checks if c["rule"] == "R6"][0]


class EmptyReadingIsDeclined(unittest.TestCase):
    def test_empty_model_reading_becomes_only_unsupported(self):
        out, rep = run(OFF_TOPIC, model_out())
        self.assertEqual(rep.status, "valid")
        self.assertTrue(rep.request.only_unsupported)
        self.assertEqual([u.code for u in rep.request.unsupported], ["OUT_OF_DOMAIN"])
        self.assertIn("EMPTY_REQUEST_DECLINED", [f["code"] for f in r6(rep)["failures"]])

    def test_rules_only_path_unchanged(self):
        rep = validate(catalog(), interpret(OFF_TOPIC), OFF_TOPIC)
        self.assertTrue(rep.request.only_unsupported)
        self.assertNotIn("EMPTY_REQUEST_DECLINED", [f["code"] for f in r6(rep)["failures"]])

    def test_requests_with_content_are_not_touched(self):
        oci = {"metric": "OCI", "direction": "minimize", "source_span": "lowest OCI"}
        for kw in ({"comparison_requested": True}, {"comparison_requested": False, "objective": oci},
                   {"comparison_requested": False, "scenario_ids": ["S100"]}):
            rep = validate(catalog(), interp(**kw), "Which scenario has the lowest OCI? Show S100.")
            self.assertNotIn("EMPTY_REQUEST_DECLINED", [f["code"] for f in r6(rep)["failures"]], kw)

    def test_clarification_pending_is_not_declined(self):
        clar = [{"field": "objective", "question": "Which quantity?", "options": ["OCI"], "source_span": "best",
                 "pending": {"kind": "objective"}}]
        rep = validate(catalog(), interp(comparison_requested=False, clarifications=clar), "Which is best?")
        self.assertEqual(rep.status, "needs_clarification")


class BareComparisonStillRuns(unittest.TestCase):
    def test_question_naming_scenarios_is_left_to_r10(self):
        out, rep = run("Is S100 better than S125?", model_out())
        self.assertNotIn("EMPTY_REQUEST_DECLINED", [f["code"] for f in r6(rep)["failures"]])
