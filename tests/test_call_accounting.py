"""Every provider call is counted, a refused reply is kept and never shown as free, and the call limit holds on every
path that could make another call (Dec 22, 2026). Mock transports only: nothing here reaches a network."""
from __future__ import annotations

import json
import unittest

from _support import catalog
from processguard.providers import LLMError
from processguard.server.api import App, render_usd
from processguard.server.orchestrator import CALL_LIMIT_ENV, CircuitBreaker, Orchestrator, SimulatedCrash, env_call_limit
from processguard.server.store import Store
from test_m4_hf_provider import DEMO_B_MODEL, FakeRouter, Base, envelope, ok_explain, ok_interp, raw

Q = "Which scenario uses the least blower power while keeping ammonia violations under 30 days?"
NOT_A_NUMBER = {**DEMO_B_MODEL, "constraints": [{**DEMO_B_MODEL["constraints"][0], "value_text": "a month"}]}


def usage(store, orch, aid):
    app = App.__new__(App)
    app.store, app.orch = store, orch
    return App.usage(app, aid)


class Accounting(Base):
    def go(self, router):
        store, orch, _ = self.make(router)
        aid = self.run_text(orch)
        return store, orch, aid, usage(store, orch, aid)

    def test_refused_replies_are_kept_and_counted(self):
        """The shape of Q2: three replies whose number is not a number, then the rules-only reader."""
        router = FakeRouter(interpret=[ok_interp(NOT_A_NUMBER)])
        store, orch, aid, u = self.go(router)
        rows = [c for c in store.llm_calls(aid) if c["stage"] == "interpret"]
        self.assertEqual([c["status"] for c in rows], ["error", "error", "failed"])
        for c in rows:
            self.assertIn("a month", c["response_text"])
            self.assertGreater(c["input_tokens"], 0)
        failed = [e["payload"] for e in store.events(aid) if e["type"] == "llm.call.failed"]
        self.assertTrue(all("not exactly one number" in p["message"] and p["usage"] == "reported" for p in failed))
        self.assertEqual((u["rejected_calls"], u["retries"]), (3, 2))
        self.assertGreater(u["cost_usd"], 0)
        self.assertNotEqual(u["rendered_cost"], "$0.00")

    def test_every_call_is_in_the_total(self):
        router = FakeRouter(interpret=[ok_interp(NOT_A_NUMBER), ok_interp(DEMO_B_MODEL)])
        store, orch, aid, u = self.go(router)
        self.assertEqual(u["model_calls"], len(router.calls))
        self.assertEqual(u["accepted_calls"] + u["rejected_calls"] + u["failed_calls"], u["model_calls"])
        self.assertEqual(u["input_tokens"], sum(c["input_tokens"] for c in store.llm_calls(aid)))
        self.assertTrue(u["cost_known"])

    def test_no_usage_is_unverified_not_zero(self):
        def silent(body):
            status, head, text = ok_interp(DEMO_B_MODEL)(body)
            env = json.loads(text)
            env.pop("usage", None)
            return status, head, json.dumps(env).encode()
        for act in (raw(b"<html>bad gateway</html>"), silent):
            store, orch, aid, u = self.go(FakeRouter(interpret=[act]))
            self.assertFalse(u["cost_known"])
            self.assertGreater(u["cost_unknown_calls"], 0)
            self.assertIn("unverified", u["rendered_cost"])

    def test_truncated_and_empty_replies_keep_their_usage(self):
        for act in (ok_interp(DEMO_B_MODEL, finish="length"), lambda b: (200, {"x-inference-provider": "deepinfra"}, envelope(""))):
            store, orch, aid, u = self.go(FakeRouter(interpret=[act]))
            self.assertGreater(store.llm_calls(aid)[0]["input_tokens"], 0)
            self.assertEqual(u["cost_unknown_calls"], 0)

    def test_an_old_record_without_a_usage_note_is_unknown(self):
        store, orch, aid, _ = self.go(FakeRouter())
        store.record_llm_call(analysis_id=aid, stage="interpret", provider="huggingface", model="x", prompt_version="v", prompt_sha256="p",
                              input_sha256="i", request_text="", attempt=1, response_text=None, input_tokens=0, output_tokens=0,
                              latency_ms=1.0, status="failed", error_code="LLM_SCHEMA_INVALID")
        self.assertIn("unverified for 1 call", usage(store, orch, aid)["rendered_cost"])


class Scripted:
    """Answers each call from a list of actions; the last one repeats."""
    name, model, backoff_s = "scripted", "scripted-1", 0

    def __init__(self, *actions):
        self.actions, self.calls = list(actions), 0

    def generate_structured(self, stage, *a, **kw):
        act = self.actions[min(self.calls, len(self.actions) - 1)]
        self.calls += 1
        if isinstance(act, Exception):
            raise act
        return {"raw_text": act if isinstance(act, str) else json.dumps(act), "input_tokens": 10, "output_tokens": 5}


INTERPRETED = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 30.0, "unit": "days", "origin": "text",
                                "source_span": "ammonia violations under 30 days"}],
               "objective": {"metric": "AE", "direction": "minimize", "source_span": "least blower power", "origin": "text"},
               "scenario_ids": None, "config_id": None, "priority_order": None, "clarifications": [], "unsupported": [],
               "assumptions": [], "comparison_requested": False}
UNGROUNDED = {**INTERPRETED, "constraints": [{**INTERPRETED["constraints"][0], "value": 7.0}]}
FALSE_TEXT = {"sections": [{"id": "summary", "segments": [{"text": "S075 is best.", "claim_refs": []}]}], "assertions": []}


class Limit(unittest.TestCase):
    PATHS = {
        "a refused reply is asked for again": ("not json",),
        "a timeout is tried again": (LLMError("LLM_TIMEOUT", "x"),),
        "a rate limit is tried again": (LLMError("LLM_RATE_LIMITED", "x"),),
        "an outage is tried again": (LLMError("LLM_UNAVAILABLE", "x"),),
        "an unsent request is tried again": (LLMError("LLM_UNAVAILABLE", "x", sent=False),),
        "a reading the validator refuses is asked for again": (UNGROUNDED,),
        "a refused explanation is repaired": (INTERPRETED, FALSE_TEXT),
        "an unreadable explanation is asked for again": (INTERPRETED, "not json"),
        "everything works at once": (INTERPRETED, FALSE_TEXT, FALSE_TEXT, FALSE_TEXT),
    }

    def orch(self, *actions, **kw):
        p = Scripted(*actions)
        return p, Orchestrator(Store(":memory:"), catalog(), p, CircuitBreaker(threshold=99), **kw)

    def test_without_a_limit_these_paths_do_call_again(self):
        for name, actions in self.PATHS.items():
            with self.subTest(name):
                p, o = self.orch(*actions)
                o.run(o.create(Q, None, False))
                self.assertGreater(p.calls, 1)

    def test_the_limit_holds_on_every_path(self):
        for name, actions in self.PATHS.items():
            for limit in (0, 1, 2):
                for how in ("request", "process"):
                    with self.subTest(name, limit=limit, how=how):
                        p, o = self.orch(*actions, **({"max_provider_calls": limit} if how == "process" else {}))
                        aid = o.create(Q, None, False, max_provider_calls=limit if how == "request" else None)
                        state = o.run(aid)
                        self.assertLessEqual(p.calls, limit)
                        self.assertIn(state, ("COMPLETED_FALLBACK", "AWAITING_CLARIFICATION"))
                        self.assertEqual(o.provider_calls(aid), (p.calls, limit))

    def test_one_call_gives_an_answer_with_fixed_text(self):
        p, o = self.orch(INTERPRETED, FALSE_TEXT)
        aid = o.create(Q, None, False, max_provider_calls=1)
        self.assertEqual((o.run(aid), p.calls), ("COMPLETED_FALLBACK", 1))
        self.assertEqual(json.loads(o.store.get(aid)["outcome_json"])["best"] or json.loads(o.store.get(aid)["outcome_json"])["feasible_set"][0], "S125")
        self.assertIn("CALL_LIMIT_REACHED", o.store.get(aid)["final_report_md"])

    def test_a_request_cannot_raise_the_limit_of_the_process(self):
        p, o = self.orch("not json", max_provider_calls=1)
        o.run(o.create(Q, None, False, max_provider_calls=50))
        self.assertEqual(p.calls, 1)

    def test_a_restart_does_not_give_another_call(self):
        for state in ("EXPLAINING", "VERIFYING"):
            p = Scripted(INTERPRETED, FALSE_TEXT)
            store = Store(":memory:")
            o = Orchestrator(store, catalog(), p, crash_at=(state,))
            aid = o.create(Q, None, False, max_provider_calls=2)
            with self.assertRaises(SimulatedCrash):
                o.run(aid)
            Orchestrator(store, catalog(), p).resume_incomplete()
            with self.subTest(state):
                self.assertLessEqual(p.calls, 2)
                self.assertEqual(store.get(aid)["state"], "COMPLETED_FALLBACK")

    def test_a_call_that_never_came_back_counts(self):
        p, o = self.orch(INTERPRETED)
        aid = o.create(Q, None, False, max_provider_calls=1)
        o._event(aid, "llm.call.started", "llm", {"stage": "interpret", "attempt": 1, "try": 1, "provider": "scripted", "model": "m"})
        o.run(aid)
        self.assertEqual(p.calls, 0)
        self.assertFalse(usage(o.store, o, aid)["cost_known"])

    def test_the_request_field(self):
        from test_m2_api import Server
        p = Scripted("not json")
        s = Server(provider=p)
        try:
            for bad in (-1, "1", 1.5, True, 100):
                self.assertEqual(s.req("POST", "/api/analyses", {"text": Q, "max_provider_calls": bad})[0], 400)
            code, body, _ = s.req("POST", "/api/analyses", {"text": Q, "review_before_run": False, "max_provider_calls": 1})
            self.assertEqual(code, 202)
            s.wait(body["id"], ("COMPLETED_FALLBACK", "AWAITING_CLARIFICATION"))
            self.assertEqual(p.calls, 1)
            u = s.req("GET", "/api/analyses/" + body["id"])[1]["usage"]
            self.assertEqual((u["max_provider_calls"], u["model_calls"], u["rejected_calls"]), (1, 1, 1))
            again = s.req("POST", f"/api/analyses/{body['id']}/rerun", {})[1]["id"]     # a rerun keeps the limit
            s.wait(again, ("COMPLETED_FALLBACK", "AWAITING_CLARIFICATION"))
            self.assertEqual(p.calls, 2)
        finally:
            s.close()

    def test_the_setting(self):
        self.assertIsNone(env_call_limit({}))
        self.assertEqual(env_call_limit({CALL_LIMIT_ENV: "1"}), 1)
        for bad in ("one", "-1", "1.5", "\u0661"):
            with self.assertRaises(ValueError):
                env_call_limit({CALL_LIMIT_ENV: bad})


class OnTheWire(Base):
    """The real provider class, with a transport that counts the requests that would have left this machine."""
    REPLIES = {
        "HTTP 429": lambda b: (429, {}, b"{}"), "HTTP 500": lambda b: (500, {}, b"{}"), "HTTP 402": lambda b: (402, {}, b"{}"),
        "HTTP 401": lambda b: (401, {}, b"{}"), "not JSON": raw(b"<html>"), "wrong shape": ok_interp({"x": 1}), "cut off": ok_interp(DEMO_B_MODEL, finish="length"),
        "another model": lambda b: (200, {"x-inference-provider": "deepinfra"}, envelope(json.dumps(DEMO_B_MODEL), model="other/model")),
        "another provider": ok_interp(DEMO_B_MODEL, headers={"x-inference-provider": "someone-else"}), "a good reply": ok_interp(DEMO_B_MODEL)}

    @staticmethod
    def late(b):
        raise TimeoutError()

    @staticmethod
    def reset(b):
        raise ConnectionResetError()

    def one(self, act, limit):
        router = FakeRouter(interpret=[act])
        store, orch, _ = self.make(router, breaker=CircuitBreaker(threshold=99))
        aid = orch.create(Q, review_before_run=False, no_cache=True, max_provider_calls=limit)
        orch.run(aid)
        return router, store, orch, aid, usage(store, orch, aid)

    def test_a_limit_of_one_sends_one_request(self):
        for name, act in {**self.REPLIES, "timeout": self.late, "reset": self.reset}.items():
            with self.subTest(name):
                router, store, orch, aid, u = self.one(act, 1)
                self.assertEqual(len(router.calls), 1)
                self.assertEqual((u["model_calls"], u["max_provider_calls"]), (1, 1))
                self.assertNotIn("$0.00", u["rendered_cost"].replace("$0.000", ""))

    def test_a_limit_of_zero_sends_none(self):
        router, *_, u = self.one(self.REPLIES["a good reply"], 0)
        self.assertEqual((len(router.calls), u["model_calls"], u["rendered_cost"]), (0, 0, "$0.00"))

    def test_an_error_without_usage_has_no_price(self):
        for name in ("HTTP 429", "HTTP 500", "not JSON"):
            with self.subTest(name):
                *_, u = self.one(self.REPLIES[name], 1)
                self.assertEqual((u["cost_known"], u["rendered_cost"]), (False, "unverified for 1 call"))

    def test_tokens_are_the_providers_and_the_price_is_ours(self):
        router, store, orch, aid, u = self.one(self.REPLIES["a good reply"], 1)
        self.assertEqual((u["input_tokens"], u["output_tokens"]), (900, 300))       # as reported in the reply
        spec = orch.provider.spec
        self.assertEqual(u["cost_usd"], round(spec.catalogue_price.cost(900, 300), 6))     # those tokens at the catalogue price: an estimate

    def test_a_cached_reply_is_not_a_call(self):
        router = FakeRouter()
        store, orch, _ = self.make(router)
        for _ in range(2):
            aid = orch.create("Ammonia violations at or below 5 days, minimize aeration energy", review_before_run=False, no_cache=False)
            orch.run(aid)
        sent, u = len(router.calls), usage(store, orch, aid)
        self.assertEqual(sent, 2)               # both by the first analysis
        self.assertEqual((u["model_calls"], u["cached_replies"], u["input_tokens"], u["cost_usd"]), (0, 2, 0, 0))

    def test_a_tiny_cost_does_not_look_free(self):
        self.assertEqual([render_usd(x) for x in (0, 0.00003, 0.0002, 0.05)], ["$0.00", "under $0.0001", "$0.0002", "$0.05"])


if __name__ == "__main__":
    unittest.main()
