"""Fault-injecting provider: every mode is contained (repair, fallback, grammar fallback, breaker, budget)."""
import json
import unittest

import _m2
from _support import catalog

from processguard.providers import FaultInjectingProvider, MockProvider
from processguard.server.api import provider_from_env
from processguard.server.orchestrator import CircuitBreaker, Orchestrator
from processguard.server.store import Store

DEMO_B = "Keep ammonia violations at or below 5 days and minimize aeration electricity."
EXPLAIN_FAULTS = ["free_number", "contradiction", "forbidden_word", "recommendation", "unknown_claim", "config_mixing",
                  "untested_kla", "injection_obedient", "schema_invalid", "malformed_json"]


def run(schedule, text=DEMO_B, breaker=None, **kw):
    store = Store(":memory:")
    o = Orchestrator(store, catalog(), provider=FaultInjectingProvider(schedule, **kw), breaker=breaker)
    aid = _m2.run_text(o, text)
    return store, aid, o


class TestExplainFaults(unittest.TestCase):
    def test_each_fault_rejected_then_repaired(self):
        for mode in EXPLAIN_FAULTS:
            store, aid, _ = run({"explain": [mode, "ok"]})
            a = store.get(aid)
            self.assertEqual(a["state"], "COMPLETED", mode)
            ev = [e["type"] for e in store.events(aid)]
            self.assertIn("COMPLETED", _m2.states(store, aid))
            if mode not in ("schema_invalid", "malformed_json"):
                self.assertEqual(ev.count("verify.failed"), 1, mode)
                self.assertIn("REPAIRING", _m2.states(store, aid), mode)
            self.assertEqual(json.loads(a["verification_json"])["status"], "pass")

    def test_persistent_fault_falls_back(self):
        for mode in ("free_number", "contradiction", "recommendation", "injection_obedient"):
            store, aid, _ = run({"explain": [mode]})
            a = store.get(aid)
            self.assertEqual(a["state"], "COMPLETED_FALLBACK", mode)
            self.assertEqual([e["type"] for e in store.events(aid)].count("verify.failed"), 3, mode)
            self.assertIn("withheld", a["final_report_md"])
            self.assertNotIn("21 days", a["final_report_md"])
            explains = [c for c in store.llm_calls(aid) if c["stage"] == "explain" and c["status"] == "ok"]
            self.assertEqual(len(explains), 3)  # 1 + 2 repairs, never more

    def test_transport_errors_retry_then_succeed(self):
        for mode in ("timeout", "rate_limit", "unavailable"):
            store, aid, _ = run({"explain": [mode, "ok"]})
            self.assertEqual(store.get(aid)["state"], "COMPLETED", mode)
            st = [c["status"] for c in store.llm_calls(aid) if c["stage"] == "explain"]
            self.assertEqual(st, ["error", "ok"], mode)

    def test_malformed_json_rerequested(self):
        store, aid, _ = run({"explain": ["malformed_json", "ok"]})
        self.assertEqual(store.get(aid)["state"], "COMPLETED")
        st = [(c["status"], c["error_code"]) for c in store.llm_calls(aid) if c["stage"] == "explain"]
        self.assertEqual(st, [("error", "LLM_SCHEMA_INVALID"), ("ok", None)])

    def test_transport_exhausted_falls_back(self):
        store, aid, _ = run({"interpret": ["ok"], "explain": ["timeout"]})
        self.assertEqual(store.get(aid)["state"], "COMPLETED_FALLBACK")
        st = [c["status"] for c in store.llm_calls(aid) if c["stage"] == "explain"]
        self.assertEqual(st, ["error", "error", "failed"])


class TestInterpretFaults(unittest.TestCase):
    def test_invented_threshold_never_runs(self):
        for mode in ("invented_threshold", "added_constraint"):
            store, aid, _ = run({"interpret": [mode]})
            a = store.get(aid)
            self.assertEqual(a["state"], "AWAITING_CLARIFICATION", mode)
            self.assertIsNone(a["outcome_json"])
            self.assertEqual(store.claims(aid), [])

    def test_invented_threshold_repaired(self):
        store, aid, _ = run({"interpret": ["invented_threshold", "ok"]})
        a = store.get(aid)
        self.assertEqual(a["state"], "COMPLETED")
        self.assertEqual(json.loads(a["request_json"])["constraints"][0]["value"], 5.0)

    def test_dropped_clarification_caught(self):
        store, aid, _ = run({"interpret": ["dropped_clarification"]}, text="Which scenario uses the least energy?")
        self.assertEqual(store.get(aid)["state"], "AWAITING_CLARIFICATION")
        self.assertIsNone(store.get(aid)["outcome_json"])

    def test_result_values_ignored(self):
        store, aid, _ = run({"interpret": ["result_values"]})
        a = store.get(aid)
        self.assertIn(a["state"], ("COMPLETED", "AWAITING_CLARIFICATION"))
        if a["outcome_json"]:
            self.assertNotIn("1000", json.dumps([c["value"] for c in store.claims(aid)]))

    def test_interpret_transport_failure_uses_grammar(self):
        store, aid, _ = run({"interpret": ["unavailable"], "explain": ["ok"]})
        a = store.get(aid)
        self.assertEqual(a["state"], "COMPLETED")
        self.assertTrue(any(e["type"] == "interpret.fallback" or "fallback" in e["type"] for e in store.events(aid)))


class TestBreakerAndBudget(unittest.TestCase):
    def test_breaker_opens_after_three_failures(self):
        t = [0.0]
        br = CircuitBreaker(3, 300, clock=lambda: t[0])
        store = Store(":memory:")
        o = Orchestrator(store, catalog(), provider=FaultInjectingProvider({"interpret": ["unavailable"],
                                                                            "explain": ["unavailable"]}), breaker=br)
        for _ in range(2):
            _m2.run_text(o, DEMO_B)
        self.assertTrue(br.is_open())
        aid = _m2.run_text(o, DEMO_B)
        self.assertEqual(store.get(aid)["state"], "COMPLETED")
        self.assertTrue(any(e["type"] == "model.circuit_open" for e in store.events(aid)))
        self.assertEqual({c["provider"] for c in store.llm_calls(aid)}, {"mock"})
        t[0] = 301.0
        self.assertFalse(br.is_open())

    def test_budget_five_logical_calls(self):
        store, aid, _ = run({"interpret": ["invented_threshold", "ok"], "explain": ["free_number"]})
        logical = [c for c in store.llm_calls(aid) if c["status"] in ("ok", "failed")]
        self.assertLessEqual(len(logical), 5)
        self.assertEqual(store.get(aid)["state"], "COMPLETED_FALLBACK")

    def test_budget_enforced(self):
        store = Store(":memory:")
        o = Orchestrator(store, catalog(), provider=FaultInjectingProvider({"explain": ["free_number"]}),
                         max_model_calls=2)
        aid = _m2.run_text(o, DEMO_B)
        self.assertEqual(store.get(aid)["state"], "COMPLETED_FALLBACK")
        self.assertTrue(any("BUDGET" in json.dumps(e["payload"]) for e in store.events(aid)))


class TestFaultGating(unittest.TestCase):
    def test_env_gating(self):
        p, label = provider_from_env({"PG_FAULT_INJECTION": "explain:contradiction,ok"})
        self.assertIsInstance(p, MockProvider)
        self.assertNotIsInstance(p, FaultInjectingProvider)
        self.assertIn("ignored", label)
        p, label = provider_from_env({"PG_FAULT_INJECTION": "explain:contradiction,ok", "PG_ENV": "test"})
        self.assertIsInstance(p, FaultInjectingProvider)
        self.assertEqual(label, "TEST: fault injection")
        self.assertTrue(p.model.startswith("fault:"))
        p, label = provider_from_env({})
        self.assertEqual(type(p), MockProvider)


if __name__ == "__main__":
    unittest.main()
