"""Independent verifier V1-V11: frozen E-NEG/E-POS/E-DEMO gates plus targeted unit checks."""
import unittest
from unittest import mock

import _m2
import harness
from _support import catalog

from processguard.analysis import run_analysis
from processguard.explain import explain_payload, template_explanation
from processguard.verifier import Verifier, verify


class TestFixtureGates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = harness.run_explanations(catalog())

    def test_false_acceptance_zero(self):
        accepted = [r["id"] for r in self.res["neg"] if not r["rejected"]]
        self.assertEqual(len(self.res["neg"]), 80)
        self.assertEqual(accepted, [], f"invalid explanations accepted: {accepted}")

    def test_correct_failure_code(self):
        wrong = [(r["id"], r["expected_code"], r["codes"]) for r in self.res["neg"] if not r["correct_code"]]
        self.assertLessEqual(len(wrong), 4, wrong)  # plan target >= 95 %

    def test_false_rejection_at_most_4(self):
        rejected = [(r["id"], r["codes"]) for r in self.res["pos"] if not r["accepted"]]
        self.assertEqual(len(self.res["pos"]), 80)
        self.assertLessEqual(len(rejected), 4, rejected)

    def test_demo_explanations_all_accepted_and_rendered(self):
        bad = [r for r in self.res["demo"] if not (r["accepted"] and r["rendered_ok"])]
        self.assertEqual(len(self.res["demo"]), 9)
        self.assertEqual(bad, [])


class TestRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        cls.a = run_analysis(cls.cat, harness.context_request("A"))

    def v(self, expl):
        return verify(expl, self.a.claims, self.a.outcome, self.a.request, self.cat)

    def expl(self, text, refs=(), asserts=()):
        return {"sections": [{"id": "summary", "segments": [{"text": "{{" + harness.lookup("out", self.a.claims) + "}}",
                                                             "claim_refs": []}]},
                             {"id": "constraints", "segments": [{"text": harness.resolve_text(text, self.a.claims),
                                                                 "claim_refs": list(refs)}]}],
                "assertions": list(asserts)}

    def test_template_explanation_passes(self):
        e = template_explanation(explain_payload(self.cat, self.a.request, self.a.outcome, self.a.claims, 1, []))
        self.assertEqual(self.v(e).status, "pass")

    def test_v1_schema(self):
        for bad in (None, [], {"sections": "x"}, {"sections": [{"id": "nope", "segments": []}]}):
            self.assertEqual(self.v(bad).status, "fail")

    def test_v8_free_number(self):
        r = self.v(self.expl("S100 exceeds the limit by 21.02 days."))
        self.assertIn("UNSUPPORTED_NUMBER", r.codes)

    def test_v2_unknown_placeholder(self):
        self.assertIn("UNKNOWN_CLAIM", self.v(self.expl("See {{C999}}.")).codes)

    def test_v9_forbidden(self):
        self.assertIn("FORBIDDEN_TERM", self.v(self.expl("S125 is compliant ({{cr:S125:0}}).")).codes)

    def test_v4_contradiction(self):
        self.assertIn("CONTRADICTS_COMPUTED_RESULT", self.v(self.expl("S100 passes the ammonia constraint ({{cr:S100:0}}).")).codes)

    def test_v5_no_recommendation_when_infeasible(self):
        self.assertIn("RECOMMENDATION_NOT_ALLOWED", self.v(self.expl("We recommend S125.")).codes)

    def test_v10_config_mixing(self):
        self.assertIn("CONFIG_MIXING", self.v(self.expl("In the 15-minute configuration S100 records {{cr:S100:0}}.")).codes)

    def test_v11_untested_setting(self):
        self.assertIn("UNSUPPORTED_CLAIM_TYPE", self.v(self.expl("At KLa 100, S100 would pass.")).codes)


class TestCrashFailsClosed(unittest.TestCase):
    def test_rule_exception_is_rejection(self):
        cat = catalog()
        a = run_analysis(cat, harness.context_request("B"))
        e = template_explanation(explain_payload(cat, a.request, a.outcome, a.claims, 1, []))
        self.assertEqual(Verifier(a.claims, a.outcome, a.request, cat).verify(e).status, "pass")
        for rule in ("v2", "v4", "v8", "v11"):
            with mock.patch.object(Verifier, rule, side_effect=RuntimeError("boom")):
                r = Verifier(a.claims, a.outcome, a.request, cat).verify(e)
            self.assertEqual(r.status, "fail", rule)


if __name__ == "__main__":
    unittest.main()


class TestNumberTraceDetector(unittest.TestCase):
    """Negative control: the fabricated-number audit used by the evaluation must flag an injected number."""

    def test_detects_injected_number(self):
        store, o = _m2.mem_orch()
        aid = _m2.run_text(o, "Keep ammonia violations at or below 5 days and minimize aeration electricity.")
        n, bad = harness.number_trace(store, aid)
        self.assertGreater(n, 0)
        self.assertEqual(bad, [])
        md = store.get(aid)["final_report_md"] + "\nS125 is about 21.5 d over the limit.\n"
        store.update_analysis(aid, final_report_md=md)
        self.assertEqual(harness.number_trace(store, aid)[1], ["21.5"])
