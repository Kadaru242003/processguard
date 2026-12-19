"""Phase 1 deployment hardening: per-deployment spending cap and per-client rate limiting.

Nothing here opens a socket to the outside: the Hugging Face path uses the scripted FakeRouter transport, and the
HTTP tests use a loopback server on an ephemeral port with an in-memory store."""
import json
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest import mock

import _m2  # noqa: F401
from test_m2_api import DEMO_B, Blocking, Server
from test_m4_hf_provider import FAKE_TOKEN, FakeRouter

from processguard.budget import (HARD_CAP_USD, SAFETY_BUFFER_USD, BudgetExceeded, Ledger,
                                 parse_deployment_cap)
from processguard.hf_router import HFRouterProvider
from processguard.model_config import CANDIDATES
from processguard.providers import LLMError
from processguard.server import api
from processguard.server.orchestrator import Orchestrator
from processguard.server.store import Store
from _support import catalog
from processguard.server.ratelimit import RateLimiter, parse_windows

SPENDABLE = HARD_CAP_USD - SAFETY_BUFFER_USD


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


# ====================================================================================== spending cap
class HardLimitUnchanged(unittest.TestCase):
    def test_application_limits_are_unchanged(self):
        self.assertEqual((HARD_CAP_USD, SAFETY_BUFFER_USD), (10.0, 1.0))
        self.assertEqual(Ledger(":memory:").limit, 9.0)
        self.assertEqual(Ledger(":memory:").effective_limit, 9.0)   # no deployment cap: identical to before

    def test_totals_unchanged_without_a_deployment_cap(self):
        t = Ledger(":memory:").totals()
        self.assertNotIn("deployment_cap_usd", t)
        self.assertEqual((t["spendable_limit_usd"], t["remaining_usd"]), (9.0, 9.0))


class CapParsing(unittest.TestCase):
    def test_valid(self):
        for raw, want in (("0.50", 0.5), ("1", 1.0), (" 2.25 ", 2.25), ("9", 9.0), ("9.000000", 9.0), ("0.000001", 1e-6)):
            self.assertEqual(parse_deployment_cap(raw), want, raw)

    def test_invalid_is_refused(self):
        for raw in ("", " ", "abc", "-1", "0", "0.0", "1e3", "1E-2", "inf", "nan", "$5", "5 USD", "5,00", "+5",
                    "0x10", "9.0000001", None, 5, 5.0):
            with self.assertRaises(ValueError, msg=repr(raw)):
                parse_deployment_cap(raw)

    def test_attempted_override_above_the_application_limit_is_refused(self):
        for raw in ("9.01", "10", "10.0", "50", "999"):
            with self.assertRaises(ValueError) as cm:
                parse_deployment_cap(raw)
            self.assertIn("can only lower", str(cm.exception))

    def test_long_values_are_not_echoed(self):
        secret_like = "hf_" + "x" * 40
        with self.assertRaises(ValueError) as cm:
            parse_deployment_cap(secret_like)
        self.assertNotIn(secret_like, str(cm.exception))


class CapEnforcement(unittest.TestCase):
    def test_exhaustion(self):
        led = Ledger(":memory:", deployment_cap_usd=0.01)
        a = led.reserve("t", "interpret", "m", "p", 0.004)
        led.reserve("t", "explain", "m", "p", 0.004)
        with self.assertRaises(BudgetExceeded) as cm:
            led.reserve("t", "explain", "m", "p", 0.004)          # 0.012 > 0.01
        self.assertIn("deployment cap", str(cm.exception))
        # settling below the reservation frees room, exactly as for the spendable limit
        led.settle(a, input_tokens=1, output_tokens=1, reasoning_tokens=None, cost_usd=0.001, cost_basis="usage",
                   latency_ms=1.0, outcome="ok", http_status=200)
        led.reserve("t", "explain", "m", "p", 0.004)            # 0.001 + 0.004 + 0.004 = 0.009
        self.assertEqual(led.totals()["deployment_cap_usd"], 0.01)
        self.assertAlmostEqual(led.totals()["remaining_usd"], 0.001, places=6)

    def test_prior_spend_in_the_same_ledger_counts(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.sqlite")
            old = Ledger(path)
            r = old.reserve("probe", "interpret", "m", "p", 0.02)
            old.settle(r, input_tokens=1, output_tokens=1, reasoning_tokens=None, cost_usd=0.02, cost_basis="usage",
                       latency_ms=1.0, outcome="ok", http_status=200)
            capped = Ledger(path, deployment_cap_usd=0.025)
            with self.assertRaises(BudgetExceeded):
                capped.reserve("app", "explain", "m", "p", 0.006)
            capped.reserve("app", "explain", "m", "p", 0.005)

    def test_override_cannot_raise_the_limit(self):
        for kw in ({"deployment_cap_usd": 50.0}, {"cap_usd": 50.0, "deployment_cap_usd": 50.0},
                   {"cap_usd": 50.0, "buffer_usd": 0.0, "deployment_cap_usd": 1e9}):
            led = Ledger(":memory:", **kw)
            self.assertLessEqual(led.effective_limit, SPENDABLE, kw)
            self.assertEqual(led.limit, SPENDABLE, kw)
            with self.assertRaises(BudgetExceeded):
                led.reserve("t", "s", "m", "p", SPENDABLE + 0.01)
        for bad in (-1.0, float("nan"), float("inf"), True, "5"):
            with self.assertRaises(ValueError):
                Ledger(":memory:", deployment_cap_usd=bad)

    def test_concurrent_reservations_never_exceed_the_cap(self):
        """40 threads, each with its own Ledger on the same file (as separate processes would), race for 0.002 USD
        against a 0.05 USD cap: exactly 25 succeed and committed spend never exceeds the cap."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.sqlite")
            Ledger(path)
            ok, refused, start = [], [], threading.Barrier(40)

            def worker():
                led = Ledger(path, deployment_cap_usd=0.05)
                start.wait()
                try:
                    ok.append(led.reserve("app", "explain", "m", "p", 0.002))
                except BudgetExceeded:
                    refused.append(1)
            ts = [threading.Thread(target=worker) for _ in range(40)]
            [t.start() for t in ts]
            [t.join(30) for t in ts]
            self.assertEqual((len(ok), len(refused)), (25, 15))
            tot = Ledger(path, deployment_cap_usd=0.05).totals()
            self.assertLessEqual(tot["committed_usd"], 0.05 + 1e-9)
            self.assertEqual(tot["open_reservations"], 25)

    def test_concurrent_reservations_cannot_exceed_the_hard_limit_with_an_oversized_cap(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "l.sqlite")
            Ledger(path)
            ok, start = [], threading.Barrier(12)

            def worker():
                led = Ledger(path, deployment_cap_usd=1e6)     # clamped to the spendable limit
                start.wait()
                try:
                    ok.append(led.reserve("app", "explain", "m", "p", 1.0))
                except BudgetExceeded:
                    pass
            ts = [threading.Thread(target=worker) for _ in range(12)]
            [t.start() for t in ts]
            [t.join(30) for t in ts]
            self.assertEqual(len(ok), 9)
            self.assertLessEqual(Ledger(path).totals()["committed_usd"], SPENDABLE)


class CapThroughTheProvider(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"HF_TOKEN": FAKE_TOKEN})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_no_physical_request_once_the_cap_is_reached(self):
        router = FakeRouter()
        prov = HFRouterProvider(CANDIDATES["qwen"], Ledger(":memory:", deployment_cap_usd=0.000001),
                                run_tag="t", transport=router)
        payload = {"text": DEMO_B, "catalog": Orchestrator(Store(":memory:"), catalog())._catalog_meta()}
        with self.assertRaises(LLMError) as cm:
            prov.generate_structured("interpret", "sys", [{"role": "user", "content": json.dumps(payload)}])
        self.assertEqual(cm.exception.code, "BUDGET_EXCEEDED")
        self.assertEqual(router.calls, [])                          # refused before sending


class FailClosedConfiguration(unittest.TestCase):
    def hf(self, extra, d):
        env = {"PG_LLM_MODE": "hf", "HF_TOKEN": FAKE_TOKEN, "PG_LEDGER_PATH": os.path.join(d, "l.sqlite"), **extra}
        with mock.patch("processguard.model_config.SELECTED", "qwen"):
            return api.provider_from_env(env)

    def test_missing_or_invalid_cap_disables_paid_calls(self):
        for extra in ({}, {"PG_DEPLOYMENT_CAP_USD": ""}, {"PG_DEPLOYMENT_CAP_USD": "abc"},
                      {"PG_DEPLOYMENT_CAP_USD": "0"}, {"PG_DEPLOYMENT_CAP_USD": "-1"},
                      {"PG_DEPLOYMENT_CAP_USD": "50"}, {"PG_DEPLOYMENT_CAP_USD": "inf"}):
            with tempfile.TemporaryDirectory() as d:
                p, note = self.hf(extra, d)
                self.assertEqual(p.name, "mock", extra)
                self.assertIn("PG_DEPLOYMENT_CAP_USD", note)
                self.assertIn("paid calls disabled", note)
                self.assertNotIn(FAKE_TOKEN, note)
                self.assertFalse(os.path.exists(os.path.join(d, "l.sqlite")), "no ledger is opened when failing closed")

    def test_valid_cap_reaches_the_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            p, note = self.hf({"PG_DEPLOYMENT_CAP_USD": "0.75"}, d)
            self.assertEqual((p.name, note), ("huggingface", None))
            self.assertEqual((p.ledger.deployment_cap, p.ledger.effective_limit, p.ledger.limit), (0.75, 0.75, 9.0))

    def test_mock_mode_needs_neither_token_nor_cap(self):
        for env in ({}, {"PG_DEPLOYMENT_CAP_USD": "garbage"}, {"PG_LLM_MODE": "mock"}):
            p, note = api.provider_from_env(env)
            self.assertEqual((p.name, note), ("mock", None))

    def test_cap_setting_cannot_be_reached_without_a_selected_model(self):
        with mock.patch("processguard.model_config.SELECTED", None):   # the state before the freeze
            p, note = api.provider_from_env({"PG_LLM_MODE": "hf", "HF_TOKEN": FAKE_TOKEN,
                                             "PG_DEPLOYMENT_CAP_USD": "1"})
        self.assertEqual(p.name, "mock")
        self.assertIn("no model is selected", note)


# ====================================================================================== rate limiting
class LimiterUnit(unittest.TestCase):
    def lim(self, **rules):
        self.clock = Clock()
        return RateLimiter({k: parse_windows(v, k) for k, v in rules.items()}, clock=self.clock)

    def test_enforcement_and_reset(self):
        rl = self.lim(work="3/10")
        self.assertEqual([rl.check("a", "work") for _ in range(3)], [None] * 3)
        wait = rl.check("a", "work")
        self.assertAlmostEqual(wait, 10.0)
        self.clock.t += 9.9
        self.assertIsNotNone(rl.check("a", "work"))
        self.clock.t += 0.1                                   # the window has slid past the first request
        self.assertIsNone(rl.check("a", "work"))

    def test_refused_requests_are_not_recorded(self):
        rl = self.lim(work="1/10")
        rl.check("a", "work")
        for _ in range(50):
            rl.check("a", "work")
        self.clock.t += 10
        self.assertIsNone(rl.check("a", "work"))

    def test_multiple_windows(self):
        rl = self.lim(work="2/1,3/100")
        self.assertIsNone(rl.check("a", "work"))
        self.assertIsNone(rl.check("a", "work"))
        self.assertIsNotNone(rl.check("a", "work"))          # short window
        self.clock.t += 1
        self.assertIsNone(rl.check("a", "work"))
        self.clock.t += 1
        self.assertGreater(rl.check("a", "work"), 90)         # long window: 3 in 100 s

    def test_clients_and_classes_are_independent(self):
        rl = self.lim(work="1/60", read="2/60")
        self.assertIsNone(rl.check("a", "work"))
        self.assertIsNotNone(rl.check("a", "work"))
        self.assertIsNone(rl.check("b", "work"))
        self.assertIsNone(rl.check("a", "read"))
        self.assertIsNone(rl.check("a", "unlisted-class"))     # no rule: not limited

    def test_concurrent_checks_admit_exactly_the_limit(self):
        rl = RateLimiter({"work": parse_windows("10/60", "w")})
        results, start = [], threading.Barrier(50)

        def worker():
            start.wait()
            results.append(rl.check("same-client", "work"))
        ts = [threading.Thread(target=worker) for _ in range(50)]
        [t.start() for t in ts]
        [t.join(10) for t in ts]
        self.assertEqual(sum(r is None for r in results), 10)

    def test_tracked_clients_are_bounded(self):
        rl = RateLimiter({"work": parse_windows("1/60", "w")}, max_clients=100)
        for i in range(1000):
            rl.check(f"10.0.{i // 256}.{i % 256}", "work")
        self.assertLessEqual(len(rl._hits), 100)

    def test_stream_slots(self):
        rl = RateLimiter({}, sse_concurrent=2)
        self.assertTrue(rl.open_stream("a"))
        self.assertTrue(rl.open_stream("a"))
        self.assertFalse(rl.open_stream("a"))
        self.assertTrue(rl.open_stream("b"))
        rl.close_stream("a")
        self.assertTrue(rl.open_stream("a"))

    def test_client_identity(self):
        rl = RateLimiter({})
        self.assertEqual(rl.client_id("10.0.0.1", "1.2.3.4"), "10.0.0.1")   # header ignored without trusted proxies
        rl = RateLimiter({}, trusted_proxy_hops=1)
        self.assertEqual(rl.client_id("10.0.0.1", "spoofed, 1.2.3.4"), "1.2.3.4")  # rightmost = what our proxy saw
        self.assertEqual(rl.client_id("10.0.0.1", None), "10.0.0.1")
        rl = RateLimiter({}, trusted_proxy_hops=2)
        self.assertEqual(rl.client_id("10.0.0.1", "only-one"), "10.0.0.1")  # chain shorter than the hops: peer

    def test_configuration(self):
        rl = RateLimiter.from_env({})
        self.assertEqual(rl.rules, {"work": ((30, 60), (300, 3600)), "preview": ((120, 60),), "read": ((600, 60),)})
        self.assertEqual((rl.sse_concurrent, rl.hops), (8, 0))
        self.assertIsNone(RateLimiter.from_env({"PG_RATE_LIMIT": "off"}))
        custom = RateLimiter.from_env({"PG_RATE_LIMIT_WORK": "5/60", "PG_TRUSTED_PROXY_HOPS": "1"})
        self.assertEqual((custom.rules["work"], custom.hops), (((5, 60),), 1))
        for bad in ({"PG_RATE_LIMIT": "maybe"}, {"PG_RATE_LIMIT_WORK": "0/60"}, {"PG_RATE_LIMIT_WORK": "30/0"},
                    {"PG_RATE_LIMIT_WORK": "abc"}, {"PG_RATE_LIMIT_WORK": "30/60,"}, {"PG_RATE_LIMIT_READ": ""},
                    {"PG_RATE_LIMIT_SSE_CONCURRENT": "0"}, {"PG_TRUSTED_PROXY_HOPS": "9"},
                    {"PG_TRUSTED_PROXY_HOPS": "-1"}):
            with self.assertRaises(ValueError, msg=bad):
                RateLimiter.from_env(bad)

    def test_server_refuses_to_start_on_invalid_settings(self):
        with mock.patch.dict(os.environ, {"PG_RATE_LIMIT_WORK": "nonsense"}), \
                mock.patch("sys.argv", ["api"]), self.assertRaises(ValueError):
            api.main()


class LimiterOverHttp(unittest.TestCase):
    def server(self, provider=None, **rules):
        self.clock = Clock()
        lim = RateLimiter({k: parse_windows(v, k) for k, v in rules.items() if k != "sse"},
                          sse_concurrent=int(rules.get("sse", 8)), clock=self.clock)
        kw = {"rate_limiter": lim}
        if provider is not None:
            kw.update(provider=provider, max_workers=1, max_queue=0)
        s = Server(**kw)
        self.addCleanup(s.close)
        return s

    def test_work_limit_429_with_retry_after_and_reset(self):
        s = self.server(work="2/60")
        codes = [s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})[0] for _ in range(2)]
        self.assertEqual(codes, [202, 202])
        code, body, headers = s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})
        self.assertEqual((code, body["error"]), (429, "RATE_LIMITED"))
        self.assertEqual(headers["Retry-After"], "60")
        self.assertEqual(s.req("GET", "/healthz")[0], 200)              # health checks are never limited
        self.clock.t += 60
        self.assertEqual(s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})[0], 202)

    def test_rerun_confirm_and_clarify_count_as_work(self):
        s = self.server(work="1/60")
        code, body, _ = s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": True})
        self.assertEqual(code, 202)
        for action in ("confirm", "clarify", "rerun"):
            self.assertEqual(s.req("POST", f"/api/analyses/{body['id']}/{action}", {})[1]["error"], "RATE_LIMITED")

    def test_preview_and_read_limits(self):
        s = self.server(preview="2/60", read="3/60")
        self.assertEqual([s.req("POST", "/api/interpret/preview", {"text": DEMO_B})[0] for _ in range(3)], [200, 200, 429])
        self.assertEqual([s.req("GET", "/api/catalog")[0] for _ in range(4)], [200, 200, 200, 429])

    def test_concurrent_http_requests_admit_exactly_the_limit(self):
        s = self.server(preview="5/60")
        codes, start = [], threading.Barrier(20)

        def worker():
            start.wait()
            for _ in range(50):
                try:
                    codes.append(s.req("POST", "/api/interpret/preview", {"text": DEMO_B})[0])
                    return
                except OSError:      # connection reset by the stdlib listen backlog (5): never reached the handler
                    time.sleep(0.05)
        ts = [threading.Thread(target=worker) for _ in range(20)]
        [t.start() for t in ts]
        [t.join(30) for t in ts]
        self.assertEqual((codes.count(200), codes.count(429)), (5, 15))

    def test_independent_of_the_global_queue(self):
        blocking = Blocking()
        s = self.server(provider=blocking, work="1/60")            # queue capacity: 1 worker, 0 waiting
        self.addCleanup(blocking.gate.set)
        self.assertEqual(s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})[0], 202)
        code, body, _ = s.req("POST", "/api/analyses", {"text": "Compare all scenarios on EQI.", "review_before_run": False})
        self.assertEqual((code, body["error"]), (429, "RATE_LIMITED"))   # refused by the limiter ...
        self.assertEqual(s.app.pending, 1)                               # ... without touching the queue

    def test_queue_still_refuses_when_the_limiter_admits(self):
        blocking = Blocking()
        s = self.server(provider=blocking, work="100/60")
        self.addCleanup(blocking.gate.set)
        self.assertEqual(s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})[0], 202)
        code, body, _ = s.req("POST", "/api/analyses", {"text": "Compare all scenarios on EQI.", "review_before_run": False})
        self.assertEqual((code, body["error"]), (429, "BUDGET_EXCEEDED"))  # the existing queue response, unchanged

    def test_concurrent_event_streams_are_limited_and_released(self):
        blocking = Blocking()
        s = self.server(provider=blocking, sse="1")
        self.addCleanup(blocking.gate.set)
        aid = s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})[1]["id"]
        opened = threading.Event()

        def hold():
            with urllib.request.urlopen(f"{s.base}/api/analyses/{aid}/events?timeout=1.5", timeout=10) as r:
                r.readline()
                opened.set()
                r.read()
        t = threading.Thread(target=hold)
        t.start()
        self.assertTrue(opened.wait(5))
        code, body, _ = s.req("GET", f"/api/analyses/{aid}/events?timeout=1")
        self.assertEqual((code, body["error"]), (429, "RATE_LIMITED"))
        t.join(10)
        time.sleep(0.1)
        blocking.gate.set()
        self.assertEqual(s.req("GET", f"/api/analyses/{aid}/events?timeout=5")[0], 200)

    def test_no_limiter_means_previous_behaviour(self):
        s = Server()
        self.addCleanup(s.close)
        self.assertEqual([s.req("POST", "/api/interpret/preview", {"text": DEMO_B})[0] for _ in range(30)], [200] * 30)
        self.assertFalse(s.req("GET", "/healthz")[1]["rate_limit"])


if __name__ == "__main__":
    unittest.main()
