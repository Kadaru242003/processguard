"""Zyrelyx patch 3: what the first real-model run (qwen, dev set, Dec 17) showed about the explainer.

- Raw metric ids with digits (viol_days_BOD5) are rewritten to their prose label before verification, so they
  are neither false "free number" hits nor a way around the metric-word checks.
- Every verifier failure sent back to the model carries a plain fix built from the claim table.
- A ranks_best assertion on a tie (material false) is still rejected; the fix says so.
- The fallback notice holds no digit, so the number-trace audit cannot count it as an untraced number.
- OpenRouter's exact slug counts as the pinned model only when the router reports the OpenRouter layer."""
import json
import unittest

import _m2  # noqa: F401
from test_m4_hf_provider import Base, FakeRouter, envelope, explain_like_model, interp_obj, ok_explain, ok_interp

from evals import harness
from processguard import model_config
from processguard.budget import Ledger
from processguard.explain import humanize_metric_ids
from processguard.hf_router import PROMPT_VERSIONS, HFRouterProvider, serving_provider
from processguard.llm_contract import explanation_from_model
from processguard.model_config import CANDIDATES, returned_model_matches
from processguard.providers import LLMError


class MetricIds(unittest.TestCase):
    def test_ids_become_labels(self):
        self.assertEqual(humanize_metric_ids("S075 is best on viol_days_BOD5."), "S075 is best on BOD5 violation duration.")
        self.assertEqual(humanize_metric_ids("viol_days_SNH"), "ammonia (SNH) violation duration")
        self.assertEqual(humanize_metric_ids("energy_subtotal_AE_PE_ME"),
                         "modeled energy subtotal (aeration, pumping and mixing)")

    def test_only_whole_ids_change(self):
        for t in ("BOD5 stays", "xviol_days_BOD5", "viol_days_BOD5x", "AE and OCI"):
            self.assertEqual(humanize_metric_ids(t), t)

    def test_adapter_rewrites_segment_text(self):
        obj = {"sections": [{"id": "summary", "segments": [{"text": "On viol_days_TSS, S075 and S100 tie.",
                                                            "claim_refs": []}]}], "assertions": []}
        out = explanation_from_model(obj)
        self.assertEqual(out["sections"][0]["segments"][0]["text"], "On TSS violation duration, S075 and S100 tie.")


def ranking_rows(user, material):
    return [r for r in user["claims"] if r["type"] == "ranking" and r["material"] is material]


class ExplainerRun(Base):
    def test_metric_id_with_digit_no_longer_fails_verification(self):
        def add(e):
            e["sections"][-1]["segments"].append({"text": "The request names no limit on viol_days_BOD5.",
                                                  "claim_refs": []})
        store, orch, _ = self.make(FakeRouter(explain=[ok_explain(add)]))
        aid = self.run_text(orch)
        a = store.get(aid)
        self.assertEqual(a["state"], "COMPLETED")
        expl = a["final_report_md"][a["final_report_md"].index("## Explanation"):]
        self.assertIn("names no limit on BOD5 violation duration", expl)
        self.assertNotIn("viol_days_BOD5", expl)

    def test_free_number_is_still_rejected(self):
        def add(e):
            e["sections"][-1]["segments"].append({"text": "viol_days_BOD5 is about 5 days.", "claim_refs": []})
        store, orch, _ = self.make(FakeRouter(explain=[ok_explain(add)]))
        self.assertEqual(store.get(self.run_text(orch))["state"], "COMPLETED_FALLBACK")

    def test_tie_called_best_is_rejected_with_a_fix_then_repaired(self):
        seen = {}

        def bad(b):
            user = json.loads(b["messages"][1]["content"])
            tie = ranking_rows(user, False)
            self.assertTrue(tie, "the requested ranking has no material best")
            seen["tie"] = tie[0]["id"]

            def mutate(e):
                e["assertions"].append({"kind": "ranks_best", "scenario_id": tie[0]["best"], "claim_ref": tie[0]["id"],
                                        "constraint_ref": -1, "by": ""})
            return 200, {"x-inference-provider": "deepinfra"}, envelope(json.dumps(explain_like_model(user, mutate)))
        # Phase 2A (Dec 21): the explainer now sees only the ranking the request asks for, and demo B's (aeration energy)
        # has a material best. The tie is therefore asked for directly: TSS violation days, tied across all three runs.
        tie_q = "Rank the scenarios by TSS violation days."
        tie_model = interp_obj(objective={"metric": "viol_days_TSS", "direction": "minimize",
                                          "source_span": "Rank the scenarios by TSS violation days"},
                               comparison_requested=True)
        router = FakeRouter(interpret=[ok_interp(tie_model)], explain=[bad, ok_explain()])
        store, orch, _ = self.make(router)
        aid = self.run_text(orch, tie_q)
        self.assertEqual(store.get(aid)["state"], "COMPLETED")
        second = json.loads([c for c in router.calls if c["stage"] == "explain"][1]["body"]["messages"][1]["content"])
        fixes = [e["fix"] for e in second["verifier_errors"]]
        self.assertTrue(any(seen["tie"] in f and "material false" in f for f in fixes), fixes)
        self.assertTrue(all(isinstance(f, str) and f for f in fixes))

    def test_unknown_placeholder_gets_a_fix(self):
        def add(e):
            e["sections"][0]["segments"].append({"text": "These results use the {{config_phrase}}.", "claim_refs": []})
        router = FakeRouter(explain=[ok_explain(add), ok_explain()])
        store, orch, _ = self.make(router)
        self.run_text(orch)
        second = json.loads([c for c in router.calls if c["stage"] == "explain"][1]["body"]["messages"][1]["content"])
        unk = [e for e in second["verifier_errors"] if e["code"] == "UNKNOWN_CLAIM"]
        self.assertTrue(unk and "configuration phrase is plain text" in unk[0]["fix"])

    def test_claim_rows_carry_prose_labels(self):
        router = FakeRouter()
        store, orch, _ = self.make(router)
        self.run_text(orch)
        user = json.loads([c for c in router.calls if c["stage"] == "explain"][0]["body"]["messages"][1]["content"])
        for r in user["claims"]:
            if r["metric"]:
                self.assertTrue(r["label"])
                self.assertNotIn("_", r["label"])

    def test_fallback_notice_has_no_untraced_number(self):
        def add(e):
            e["sections"][-1]["segments"].append({"text": "S125 is about 21 days over.", "claim_refs": []})
        store, orch, _ = self.make(FakeRouter(explain=[ok_explain(add)]))
        aid = self.run_text(orch)
        a = store.get(aid)
        self.assertEqual(a["state"], "COMPLETED_FALLBACK")
        self.assertIn("after two repair attempts", a["final_report_md"])
        self.assertEqual(harness.number_trace(store, aid)[1], [])


class Prompt(unittest.TestCase):
    def test_explain_prompt_v2(self):
        from pathlib import Path
        self.assertEqual(PROMPT_VERSIONS["explain"], "explain.m4.v2")
        txt = (Path(__file__).resolve().parents[1] / "processguard/prompts/explain.m4.v2.md").read_text()
        self.assertIn("material false", txt)
        self.assertIn("config_phrase is plain text", txt)
        self.assertNotIn("\u2014", txt)


class OpenRouterSlug(unittest.TestCase):
    DS = CANDIDATES["deepseek"]

    def test_slug_only_under_the_openrouter_layer(self):
        slug = "deepseek/deepseek-v4.1-flash-1017"
        self.assertTrue(returned_model_matches(self.DS, slug, "openrouter"))
        self.assertFalse(returned_model_matches(self.DS, slug))
        self.assertFalse(returned_model_matches(self.DS, slug, None))
        self.assertFalse(returned_model_matches(self.DS, slug, "cohere"))

    def test_slug_variants_rejected(self):
        for v in ("deepseek/deepseek-v4.1-flash", "deepseek/deepseek-v4.1-flash-1017:cohere",
                  "deepseek/deepseek-v4.1-flash-1017-fp8", "deepsee\u212a/deepseek-v4.1-flash-1017",
                  "qwen/qwen4-35b-a3b", "openrouter/deepseek/deepseek-v4.1-flash-1017"):
            self.assertFalse(returned_model_matches(self.DS, v, "openrouter"), v)

    def test_each_slug_belongs_to_one_candidate(self):
        slugs = [s.openrouter_slug for s in model_config.CANDIDATES.values()]
        self.assertEqual(len(slugs), len(set(slugs)))
        for k, s in model_config.CANDIDATES.items():
            for k2, s2 in model_config.CANDIDATES.items():
                if k != k2:
                    self.assertFalse(returned_model_matches(s, s2.openrouter_slug, "openrouter"))

    def test_router_call_with_slug_and_body_provider_is_verified(self):
        def act(url, headers, body, t):
            resp = json.loads(envelope(json.dumps({"x": 1}), model="deepseek/deepseek-v4.1-flash-1017"))
            resp["provider"] = "Cohere"
            return 200, {"x-inference-provider": "openrouter"}, json.dumps(resp).encode()
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"HF_TOKEN": "hf_FAKE"}):
            prov = HFRouterProvider(self.DS, Ledger(":memory:"), "t", transport=act)
            r = prov.generate_structured("interpret", "sys", [{"role": "user", "content": json.dumps(
                {"text": "x", "catalog": {"metrics": [], "scenarios": [], "configs": []}})}])
        self.assertTrue(r["route"]["verified"])
        self.assertEqual(r["route"]["router_layer"], "openrouter")

    def test_slug_without_openrouter_header_is_a_mismatch(self):
        prov = HFRouterProvider(self.DS, Ledger(":memory:"), "t", transport=None)
        with self.assertRaises(LLMError):
            prov.verify_route("deepseek/deepseek-v4.1-flash-1017", "cohere")
        self.assertEqual(serving_provider({"x-inference-provider": "cohere"}, {})[1], None)


if __name__ == "__main__":
    unittest.main()
