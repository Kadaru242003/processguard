"""Post-freeze repair hints (Dec 18). On the live demo, judge-tour check 5 (a phosphorus limit, so no limits the
stored runs can check) wrote "No constraints were requested, so there are no pass or fail results to report for
S075, S100 or S125." on all three attempts, and the explanation was withheld. The verifier is right to reject it (it
reads as pass and fail statements about each scenario with no constraint row to cite); the generic repair hint asked
for a constraint row that cannot exist. The hint now says what to delete. The verifier is unchanged."""
import unittest

import _m2  # noqa: F401  (puts evals/ on the path)
import harness
from _support import catalog

from processguard.analysis import run_analysis
from processguard.explain import explain_payload, repair_hint, template_explanation
from processguard.verifier import verify

LIVE = "No constraints were requested, so there are no pass or fail results to report for S075, S100 or S125."


class TestRepairHintsNoLimits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        cls.cmp = run_analysis(cls.cat, harness.context_request("CMP"))
        cls.b = run_analysis(cls.cat, harness.context_request("B"))

    def _verify(self, a, constraints_text):
        e = {"sections": [{"id": "summary", "segments": [{"text": "{{OUTCOME}}", "claim_refs": []}]},
                          {"id": "constraints", "segments": [{"text": constraints_text, "claim_refs": []}]}],
             "assertions": []}
        return verify(e, a.claims, a.outcome, a.request, self.cat)

    def test_the_live_sentence_is_still_rejected(self):
        self.assertFalse(any(c.type == "constraint_result" for c in self.cmp.claims))
        r = self._verify(self.cmp, LIVE)
        self.assertIn("UNSUPPORTED_CLAIM_TYPE", r.codes)

    def test_hint_with_no_limits_says_what_to_delete(self):
        r = self._verify(self.cmp, LIVE)
        err = next(x for c in r.checks for x in c["failures"] if x["code"] == "UNSUPPORTED_CLAIM_TYPE")
        h = repair_hint(err, self.cmp.claims)
        self.assertIn("no limits", h)
        self.assertIn("including a sentence saying there are no pass or fail results", h)

    def test_hint_with_limits_is_unchanged(self):
        h = repair_hint({"code": "UNSUPPORTED_CLAIM_TYPE",
                         "message": "pass statement about S100 cites no constraint result: x"}, self.b.claims)
        self.assertTrue(h.startswith("Every pass or fail statement about a scenario must cite"))

    def test_missing_outcome_hint_names_the_placeholder(self):
        h = repair_hint({"code": "COVERAGE_GAP", "message": "outcome not restated via {{OUTCOME}}"}, self.cmp.claims)
        self.assertIn("{{OUTCOME}} as a sentence of its own", h)
        self.assertEqual(repair_hint({"code": "COVERAGE_GAP", "message": "constraint 0 for S100"}, self.b.claims),
                         "Add what is missing: constraint 0 for S100.")

    def test_template_without_limits_still_passes(self):
        e = template_explanation(explain_payload(self.cat, self.cmp.request, self.cmp.outcome, self.cmp.claims, 1, []))
        self.assertEqual(verify(e, self.cmp.claims, self.cmp.outcome, self.cmp.request, self.cat).status, "pass")


if __name__ == "__main__":
    unittest.main()
