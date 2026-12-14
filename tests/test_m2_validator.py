"""Request validator R1-R8 and the grammar interpreter (MockProvider interpretation)."""
import copy
import unittest

from _support import catalog

from processguard.interpret import grammar_interpret
from processguard.validator import apply_clarifications, validate

T = "Keep ammonia violations under 10 days and minimize aeration electricity."


def failing(rep):
    return {c["rule"] for c in rep.checks if c["status"] == "fail"}


class TestValidator(unittest.TestCase):
    def setUp(self):
        self.cat = catalog()
        self.base = grammar_interpret(T)

    def test_valid(self):
        rep = validate(self.cat, self.base, T)
        self.assertEqual(rep.status, "valid")
        self.assertEqual(rep.request.constraints[0].value, 10.0)

    def test_r1_schema(self):
        self.assertEqual(validate(self.cat, "nope", T).status, "invalid")
        bad = copy.deepcopy(self.base)
        bad["constraints"][0]["operator"] = "~"
        rep = validate(self.cat, bad, T)
        self.assertEqual(rep.status, "invalid")
        self.assertIn("R1", failing(rep))

    def test_r2_span_must_be_substring(self):
        bad = copy.deepcopy(self.base)
        bad["constraints"][0]["source_span"] = "ammonia violations under 50 days"
        rep = validate(self.cat, bad, T)
        self.assertEqual(rep.status, "invalid")
        self.assertIn("R2", failing(rep))

    def test_r3_value_must_be_in_span(self):
        bad = copy.deepcopy(self.base)
        bad["constraints"][0]["value"] = 50.0  # relaxed threshold, span unchanged
        rep = validate(self.cat, bad, T)
        self.assertEqual(rep.status, "invalid")
        self.assertIn("R3", failing(rep))

    def test_r4_range(self):
        t = "Keep ammonia violations under 900 days."
        rep = validate(self.cat, grammar_interpret(t), t)
        self.assertEqual(rep.status, "invalid")
        self.assertIn("R4", failing(rep))

    def test_r5_catalog_membership(self):
        bad = copy.deepcopy(self.base)
        bad["scenario_ids"] = ["S999"]
        rep = validate(self.cat, bad, T)
        self.assertEqual(rep.status, "invalid")
        self.assertIn("R5", failing(rep))

    def test_r6_unsupported_recorded(self):
        t = "What happens at KLa 200?"
        rep = validate(self.cat, grammar_interpret(t), t)
        self.assertEqual(rep.status, "valid")
        self.assertEqual([u.code for u in rep.request.unsupported], ["UNSIMULATED_SETTING"])
        self.assertEqual(rep.request.constraints, ())  # the 200 is never a constraint

    def test_r7_missing_threshold_never_defaulted(self):
        t = "Keep ammonia violations low."
        rep = validate(self.cat, grammar_interpret(t), t)
        self.assertEqual(rep.status, "needs_clarification")
        self.assertIsNone(rep.request)

    def test_r8_unqualified_energy(self):
        for t in ("Minimize electricity.", "Which scenario uses the least energy?", "I want the lowest energy cost.",
                  "Keep energy below 5000 kWh/d."):
            rep = validate(self.cat, grammar_interpret(t), t)
            self.assertEqual(rep.status, "needs_clarification", t)
            self.assertEqual(rep.clarifications[0]["options"], ["AE", "energy_subtotal_AE_PE_ME", "OCI"])

    def test_r8_qualified_energy_maps(self):
        cases = {"Minimize aeration electricity.": "AE", "Lowest blower energy.": "AE",
                 "Minimize operating cost.": "OCI",
                 "Which scenario has the lowest combined aeration, pumping and mixing energy?": "energy_subtotal_AE_PE_ME"}
        for t, m in cases.items():
            rep = validate(self.cat, grammar_interpret(t), t)
            self.assertEqual(rep.status, "valid", t)
            self.assertEqual(rep.request.objective.metric, m, t)

    def test_r8_mislabelled_metric_forced_to_clarification(self):
        t = "Minimize electricity."
        bad = copy.deepcopy(grammar_interpret("Minimize aeration electricity."))
        bad["objective"]["source_span"] = "Minimize electricity"  # a model guessing AE from unqualified text
        rep = validate(self.cat, bad, t)
        self.assertEqual(rep.status, "needs_clarification")

    def test_clarification_answers(self):
        t = "Cut electricity use and keep ammonia low."
        interp = grammar_interpret(t)
        rep = validate(self.cat, interp, t)
        self.assertEqual(len(rep.clarifications), 2)
        done = apply_clarifications(interp, {"0": "AE", "1": 10})
        rep2 = validate(self.cat, done, t)
        self.assertEqual(rep2.status, "valid")
        self.assertEqual(rep2.request.objective.metric, "AE")
        self.assertEqual(rep2.request.constraints[0].value, 10.0)


if __name__ == "__main__":
    unittest.main()
