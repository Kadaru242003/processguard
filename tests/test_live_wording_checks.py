"""Post-freeze verifier checks (Dec 17) for three wording faults seen in live real-model runs of demo B:
a bare value placeholder written as the limit, {{OUTCOME}} written inside a longer sentence, and per-configuration
values that include fails all called passes. Also checks the plain meanings sent with claim rows, added after the
live text called ranking robustness "violation durations are inconclusive" and wrote "unconstrained concerns"."""
import unittest

import _m2  # noqa: F401  (puts evals/ on the path)
import harness
from _support import catalog

from processguard.analysis import run_analysis
from processguard.explain import explain_payload, repair_hint, template_explanation
from processguard.request import AnalysisRequest, Objective
from processguard.verifier import verify


class TestLiveWordingChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        cls.a = run_analysis(cls.cat, harness.context_request("B"))

    def v(self, summary, constraints):
        e = {"sections": [{"id": "summary", "segments": [{"text": harness.resolve_text(summary, self.a.claims),
                                                          "claim_refs": []}]},
                          {"id": "constraints", "segments": [{"text": harness.resolve_text(constraints, self.a.claims),
                                                              "claim_refs": []}]}],
             "assertions": []}
        return verify(e, self.a.claims, self.a.outcome, self.a.request, self.cat)

    def test_value_written_as_limit_is_rejected(self):
        r = self.v("{{OUTCOME}}", "The ammonia constraint ({{cr:S075:0}} limit) is missed by S075.")
        self.assertIn("WRONG_PLACEHOLDER_FIELD", r.codes)
        r = self.v("{{OUTCOME}}", "S075 is beyond the limit of {{cr:S075:0}}.")
        self.assertIn("WRONG_PLACEHOLDER_FIELD", r.codes)

    def test_threshold_field_next_to_limit_is_fine(self):
        r = self.v("{{OUTCOME}}", "S075 records {{cr:S075:0}} against the limit of {{cr:S075:0.threshold}}.")
        self.assertNotIn("WRONG_PLACEHOLDER_FIELD", r.codes)
        r = self.v("{{OUTCOME}}", "S100 does not satisfy it because {{cr:S100:0}} is beyond the limit of "
                                  "{{cr:S100:0.threshold}}.")
        self.assertNotIn("WRONG_PLACEHOLDER_FIELD", r.codes)

    def test_outcome_inside_a_sentence_is_rejected(self):
        r = self.v("The outcome is {{OUTCOME}}: only S125 meets the limit.", "S125 meets it.")
        self.assertIn("OUTCOME_NOT_STANDALONE", r.codes)

    def test_outcome_alone_is_fine(self):
        r = self.v("{{OUTCOME}} Only S125 meets the ammonia limit.", "S125 meets it.")
        self.assertNotIn("OUTCOME_NOT_STANDALONE", r.codes)

    def test_template_still_passes(self):
        e = template_explanation(explain_payload(self.cat, self.a.request, self.a.outcome, self.a.claims, 1, []))
        self.assertEqual(verify(e, self.a.claims, self.a.outcome, self.a.request, self.cat).status, "pass")

    def test_mixed_configuration_values_called_passes_is_rejected(self):
        r = self.v("{{OUTCOME}}", "S125 is sensitive to timestep, with per-configuration passes at {{sen:S125:0.A}}, "
                                  "{{sen:S125:0.B}}, {{sen:S125:0.C}} and {{sen:S125:0.D}}.")
        self.assertIn("PER_CONFIG_RESULT_MISLABELED", r.codes)

    def test_passes_and_fails_named_separately_is_fine(self):
        r = self.v("{{OUTCOME}}", "S125 passes in A and C ({{sen:S125:0.A}}, {{sen:S125:0.C}}), but fails in B and D "
                                  "({{sen:S125:0.B}}, {{sen:S125:0.D}}).")
        self.assertNotIn("PER_CONFIG_RESULT_MISLABELED", r.codes)

    def test_repair_hints_name_the_fix(self):
        h = repair_hint({"code": "WRONG_PLACEHOLDER_FIELD", "claim_id": "C31"}, self.a.claims)
        self.assertIn("{{C31.threshold}}", h)
        self.assertIn("alone", repair_hint({"code": "OUTCOME_NOT_STANDALONE"}, self.a.claims))
        self.assertIn("separately", repair_hint({"code": "PER_CONFIG_RESULT_MISLABELED"}, self.a.claims))

    def test_claim_table_gives_plain_meanings(self):
        rows = explain_payload(self.cat, self.a.request, self.a.outcome, self.a.claims, 1, [])["claims"]
        uc = [r for r in rows if r["type"] == "unconstrained_concern"]
        self.assertTrue(uc)
        for r in uc:
            self.assertIn("no limit", r["note"])
        # Phase 2A (Dec 21): ranking rows reach the explainer only for the quantity the request ranks, and demo B ranks
        # aeration energy, whose robustness is not assessed. The inconclusive note is checked on a request that ranks
        # TSS violation days, whose best is inconclusive; the assertions below are unchanged.
        tss = run_analysis(self.cat, AnalysisRequest(objective=Objective("viol_days_TSS"), comparison_requested=True))
        rows = rows + explain_payload(self.cat, tss.request, tss.outcome, tss.claims, 1, [])["claims"]
        inconclusive = [r for r in rows if r["type"] == "ranking" and r["robustness"] == "Best inconclusive"]
        self.assertTrue(inconclusive)
        for r in inconclusive:
            self.assertIn("could not settle which scenario ranks best", r["robustness_note"])
            self.assertIn("not in doubt", r["robustness_note"])
        for r in rows:
            self.assertNotIn("\u2014", r.get("note", "") + r.get("robustness_note", ""))

    def test_headline_names_the_configuration_in_words(self):
        h = self.a.outcome.headline
        self.assertIn("one-minute MATLAB-reference configuration", h)
        self.assertNotIn("ref_1min", h)
        self.assertFalse(any(ch.isdigit() for ch in h.replace("S125", "")))


if __name__ == "__main__":
    unittest.main()
