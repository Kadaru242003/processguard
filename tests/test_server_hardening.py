"""Server findings of the Dec 24 audit: a busy refusal leaves nothing behind (19), malformed, stalled and oversized requests, forwarded
addresses and history (18), errors with a reference and a record without private words (13), the structured request over MCP (14).

Loopback only, mock provider, in-memory or temporary stores."""
from __future__ import annotations

import contextlib
import io
import json
import re
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import _m2
import simulated_user
from _support import ROOT, catalog
from test_mcp import LocalServer, call
from test_visitor_isolation import PublicServer

from processguard.server import api, oplog
from processguard.server.api import App
from processguard.server.ratelimit import RateLimiter
from processguard.server.store import Store

Q = "Lowest OCI with ammonia violations under 40 days"
SECRET = "/private/secret-path sk-12345 Lowest OCI question words"


def raw(srv, data: bytes, wait=5.0) -> bytes:
    """What the server answers to exactly these bytes."""
    with socket.create_connection(srv.srv.server_address[:2], timeout=wait) as s:
        s.sendall(data)
        out = b""
        with contextlib.suppress(ConnectionError):
            while chunk := s.recv(65536):
                out += chunk
        return out


def status(answer: bytes) -> int:
    return int(answer.split(b" ", 2)[1])


def post(base, path, body, headers=None):
    r = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read()), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read()), e.headers


class Local(unittest.TestCase):
    def setUp(self):
        self.s = LocalServer()
        self.addCleanup(self.s.close)

    def get(self, path):
        try:
            with urllib.request.urlopen(self.s.base + path, timeout=20) as r:
                return r.status, json.loads(r.read()), r.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), e.headers


class BusyLeavesNothing(unittest.TestCase):
    """Finding 19. Before, the analysis was stored first and refused second, and the next start ran it."""
    def app(self, store, workers=1, queue=1):
        app = App(store, catalog(), max_workers=workers, max_queue=queue)
        s = LocalServer.__new__(LocalServer)
        s.store, s.app, s.srv = store, app, api.serve(app, "127.0.0.1", 0)
        s.base = f"http://127.0.0.1:{s.srv.server_address[1]}"
        threading.Thread(target=s.srv.serve_forever, daemon=True).start()
        self.addCleanup(s.close)
        return s

    def full(self, s):
        hold = threading.Event()
        self.addCleanup(hold.set)
        while True:
            try:
                s.app.submit(hold.wait)
            except api.Busy:
                return hold

    def test_a_refused_question_is_not_stored_and_not_run_after_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(d)
            s = self.app(store)
            done = _m2.run_text(s.app.orch, Q)
            hold = self.full(s)
            before = store.q("SELECT COUNT(*) FROM analyses")[0][0]
            self.assertEqual(post(s.base, "/api/analyses", {"text": Q, "review_before_run": False})[0], 429)
            self.assertEqual(post(s.base, f"/api/analyses/{done}/rerun", {})[0], 429)
            self.assertTrue(call(s.base, "ask_processguard", {"question": Q})[1]["result"]["isError"])
            self.assertEqual(store.q("SELECT COUNT(*) FROM analyses")[0][0], before)
            self.assertEqual(s.app.__dict__.get("_mcp_asked", {}), {})
            hold.set()
            again = Store(d)                # the next start of the server on the same data
            self.addCleanup(again.close)
            self.assertEqual(App(again, catalog()).resumed, {})

    def test_the_key_of_a_refused_question_can_be_used_again(self):
        s = self.app(Store(":memory:"))
        hold = self.full(s)
        ask = lambda: post(s.base, "/api/analyses", {"text": Q, "review_before_run": False}, {"Idempotency-Key": "k1"})  # noqa: E731
        self.assertEqual(ask()[0], 429)
        hold.set()
        for _ in range(200):
            code, body, _h = ask()
            if code == 202:
                break
            time.sleep(0.02)
        self.assertEqual(code, 202)
        self.wait(s, body["id"])
        hold = self.full(s)
        self.assertEqual(ask()[1]["id"], body["id"])        # an answered question is not refused because others are waiting

    def wait(self, s, aid):
        for _ in range(500):
            if s.store.get(aid)["state"] in ("COMPLETED", "COMPLETED_FALLBACK"):
                return
            time.sleep(0.02)
        self.fail(s.store.get(aid)["state"])

    def test_many_at_once_every_accepted_one_runs_and_no_other_is_stored(self):
        s = self.app(Store(":memory:"), workers=2, queue=3)
        with ThreadPoolExecutor(24) as pool:
            got = list(pool.map(lambda _i: post(s.base, "/api/analyses", {"text": Q, "review_before_run": False})[:2], range(24)))
        accepted = [b["id"] for c, b in got if c == 202]
        self.assertEqual({c for c, _ in got} - {202, 429}, set())
        self.assertEqual({r[0] for r in s.store.q("SELECT id FROM analyses")}, set(accepted))
        for aid in accepted:
            self.wait(s, aid)
            self.assertEqual(_m2.states(s.store, aid).count("INTERPRETING"), 1)
        for _ in range(100):
            if not s.app.pending:
                break
            time.sleep(0.02)
        self.assertEqual(s.app.pending, 0)

    def test_a_place_is_given_back_when_nothing_was_started(self):
        app = App(Store(":memory:"), catalog(), max_workers=1, max_queue=1)
        for _ in range(5):
            with self.assertRaises(ValueError), app.reserved():
                raise ValueError("the question could not be stored")
        self.assertEqual(app.pending, 0)


class Requests(Local):
    """Finding 18."""
    def test_a_body_with_a_wrong_size(self):
        for n in ("-1", "-99999999", "+5", "1_0", "0x10", "abc", "5, 6"):
            with self.subTest(n):
                self.assertEqual(status(raw(self.s, f"POST /api/interpret/preview HTTP/1.1\r\nHost: x\r\nContent-Length: {n}\r\n\r\n{{}}".encode())), 400)
        two = b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nContent-Length: 40\r\n\r\n{}"
        self.assertEqual(status(raw(self.s, two)), 400)
        chunked = b"POST /mcp HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n2\r\n{}\r\n0\r\n\r\n"
        self.assertEqual(status(raw(self.s, chunked)), 411)

    def test_oversized_and_deep_bodies(self):
        self.assertEqual(status(raw(self.s, b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 65537\r\n\r\n")), 413)
        for body in (b"[" * 60_000, b'{"text": NaN}', b'{"text": "a"', b"\xff\xfe"):
            head = f"POST /api/interpret/preview HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n".encode()
            self.assertEqual(status(raw(self.s, head + body)), 400, body[:12])

    def test_a_stalled_or_dripping_request_does_not_hold_a_thread(self):
        with mock.patch.object(api, "READ_IDLE_S", 0.3), mock.patch.object(api, "READ_TOTAL_S", 0.9):
            t = time.monotonic()
            self.assertEqual(status(raw(self.s, b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 50\r\n\r\n{")), 408)
            self.assertEqual(raw(self.s, b"GET /healthz HTTP/1.1\r\nHost:"), b"")       # never finished its headers: closed
            self.assertLess(time.monotonic() - t, 4)
            with socket.create_connection(self.s.srv.server_address[:2], timeout=5) as c:
                c.sendall(b"POST /mcp HTTP/1.1\r\nHost: x\r\nContent-Length: 1000\r\n\r\n")
                t = time.monotonic()
                with contextlib.suppress(ConnectionError):
                    while time.monotonic() - t < 4:         # one byte every tenth of a second is never idle for long
                        c.sendall(b" ")
                        time.sleep(0.1)
                        c.settimeout(0.001)
                        with contextlib.suppress(TimeoutError):
                            if c.recv(100):
                                break
                        c.settimeout(5)
                self.assertLess(time.monotonic() - t, 2.5)
        self.assertEqual(self.get("/healthz")[0], 200)

    def test_connections_are_bounded(self):
        with mock.patch.object(api, "MAX_CONNECTIONS", 3):
            s = LocalServer()
        self.addCleanup(s.close)
        idle = [socket.create_connection(s.srv.server_address[:2], timeout=5) for _ in range(3)]
        time.sleep(0.3)
        with contextlib.suppress(ConnectionError):
            self.assertEqual(raw(s, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n"), b"")
        for c in idle:
            c.close()
        time.sleep(0.3)
        self.assertEqual(status(raw(s, b"GET /healthz HTTP/1.1\r\nHost: x\r\n\r\n")), 200)

    def test_numbers_in_the_address(self):
        aid = _m2.run_text(self.s.app.orch, Q)
        for q in ("timeout=nan", "timeout=inf", "timeout=x", "after=x", "after=-1", "after=9999999999999999999999"):
            with self.subTest(q):
                self.assertEqual(self.get(f"/api/analyses/{aid}/events?{q}")[0], 400)
        self.assertEqual(self.get("/api/analyses?recent=x")[0], 400)

    def test_a_forwarded_address_counts_only_behind_a_configured_proxy(self):
        self.assertEqual(RateLimiter({}, trusted_proxy_hops=0).client_id("10.0.0.1", "6.6.6.6"), "10.0.0.1")
        s = PublicServer()              # one trusted proxy, as deployed
        self.addCleanup(s.close)
        seen = []
        with mock.patch.object(s.app.limiter, "client_id", side_effect=lambda peer, chain: seen.append(chain) or "c"):
            raw(s, b"GET /api/version HTTP/1.1\r\nHost: x\r\nX-Forwarded-Proto: https\r\nX-Forwarded-For: 6.6.6.6\r\nX-Forwarded-For: 1.2.3.4\r\n\r\n")
        self.assertEqual(seen, ["6.6.6.6, 1.2.3.4"])        # the caller's own line used to hide the proxy's
        self.assertEqual(RateLimiter({}, trusted_proxy_hops=1).client_id("10.0.0.1", seen[0]), "1.2.3.4")
        # a scheme the caller claims does not hide what the proxy says either
        self.assertEqual(status(raw(s, b"GET /api/version HTTP/1.1\r\nHost: x\r\nX-Forwarded-Proto: https\r\nX-Forwarded-Proto: http\r\n\r\n")), 403)


class History(unittest.TestCase):
    def test_the_public_store_keeps_the_newest_and_a_local_one_everything(self):
        s = PublicServer()
        self.addCleanup(s.close)
        orch = s.app.orch
        ids = [_m2.run_text(orch, Q) for _ in range(6)]
        s.store.mark_public_example(ids[0])
        s.store.update_analysis(ids[1], state="EXPLAINING")         # still being computed
        with mock.patch.object(App, "HISTORY_KEEP", 3), mock.patch.object(App, "HISTORY_EVERY", 1):
            s.app.trim_history()
        left = {r[0] for r in s.store.q("SELECT id FROM analyses")}
        self.assertEqual(left, {ids[0], ids[1], ids[4], ids[5]})
        for table in ("events", "claims", "tool_results", "llm_calls"):
            self.assertLessEqual({r[0] for r in s.store.q(f"SELECT DISTINCT analysis_id FROM {table}")}, left)
        local = App(Store(":memory:"), catalog())
        _m2.run_text(local.orch, Q)
        with mock.patch.object(App, "HISTORY_KEEP", 0), mock.patch.object(App, "HISTORY_EVERY", 1):
            self.assertEqual(local.trim_history(), 0)
        self.assertEqual(local.store.q("SELECT COUNT(*) FROM analyses")[0][0], 1)


class Errors(Local):
    """Finding 13."""
    def lines(self, fn):
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            got = fn()
        return got, [json.loads(x) for x in out.getvalue().splitlines() if x.startswith("{")], out.getvalue()

    def test_an_unexpected_error_has_a_reference_and_a_record_without_its_words(self):
        aid = _m2.run_text(self.s.app.orch, Q)
        with mock.patch.object(self.s.app, "summary", side_effect=RuntimeError(SECRET)):
            (code, body, headers), logs, text = self.lines(lambda: self.get(f"/api/analyses/{aid}"))
        self.assertEqual((code, body["error"], len(logs)), (500, "INTERNAL", 1))
        self.assertEqual(logs[0]["request_id"], headers["X-Request-ID"])
        self.assertIn(logs[0]["request_id"], body["message"])
        self.assertEqual({k: logs[0][k] for k in ("analysis_id", "error", "category", "status", "method", "route")},
                         {"analysis_id": aid, "error": "RuntimeError", "category": "http", "status": 500, "method": "GET", "route": "/api/analyses/an_*"})
        self.assertRegex(logs[0]["ts"], r"^\d{4}-\d\d-\d\dT.*\+00:00$")
        self.assertRegex(logs[0]["where"], r"^server/api\.py:\d+ do_GET$")
        for private in ("secret", "sk-12345", "question", "Users", "127.0.0.1"):
            self.assertNotIn(private, text)
            self.assertNotIn(private, json.dumps(body))

    def test_post_and_mcp(self):
        with mock.patch.object(api, "grammar_interpret", side_effect=RuntimeError(SECRET)):
            (code, body, _h), logs, text = self.lines(lambda: post(self.s.base, "/api/interpret/preview", {"text": "private words"}))
        self.assertEqual((code, len(logs)), (500, 1))
        self.assertNotIn("private words", text + json.dumps(body))
        with mock.patch.object(self.s.app.orch, "create", side_effect=RuntimeError(SECRET)):
            (code, body), logs, text = self.lines(lambda: call(self.s.base, "ask_processguard", {"question": "private words"}))
        self.assertEqual((body["error"]["code"], logs[0]["category"], logs[0]["route"]), (-32603, "mcp", "/mcp"))
        self.assertNotIn("secret", text + json.dumps(body))
        self.assertEqual(self.s.app.pending, 0)

    def test_a_failed_analysis_does_not_show_the_errors_words(self):
        store, orch = _m2.mem_orch()
        with mock.patch.object(orch, "_execute", side_effect=RuntimeError(SECRET)):
            aid, logs, text = self.lines(lambda: _m2.run_text(orch, Q))
        a = store.get(aid)
        self.assertEqual((a["state"], json.loads(a["error_json"])["code"]), ("FAILED", "INTERNAL"))
        self.assertNotIn("secret", a["error_json"] + text + json.dumps(store.events(aid)))
        self.assertIn(logs[0]["request_id"], a["error_json"])
        self.assertEqual((logs[0]["analysis_id"], logs[0]["category"]), (aid, "analysis"))

    def test_ordinary_answers_are_not_logged(self):
        def go():
            for p in ("/healthz", "/api/version", "/api/analyses/an_0000000000000000", "/nothing"):
                self.get(p) if p.startswith("/api") or p == "/healthz" else raw(self.s, f"GET {p} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        self.assertEqual(self.lines(go)[2], "")

    def test_the_build_is_a_commit_or_unknown(self):
        for want, env in (("37ec0c4", "37ec0c4"), ("37ec0c4-modified", "37ec0c4-modified"), ("unknown", "hf_secret"), ("unknown", "/Users/x"), ("unknown", "")):
            self.assertEqual(oplog.build_id({"PG_BUILD_ID": env}, oplog.PACKAGE / "no-such-file"), want)
        self.assertEqual((self.get("/healthz")[1]["build"], self.get("/api/version")[1]["build"]), (oplog.BUILD, oplog.BUILD))


class SecondReview(Local):
    def test_an_input_error_keeps_its_own_words(self):
        for limit, words in (({"metric": "viol_days_SNH", "operator": "<", "value": 1e300}, "value must be a number"), ({"metric": "nope", "operator": "<", "value": 3}, "metric")):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                aid = post(self.s.base, "/api/analyses", {"text": "", "review_before_run": False, "form": {"constraints": [limit]}})[1]["id"]
                for _ in range(200):
                    a = self.s.store.get(aid)
                    if a["state"] in ("FAILED", "COMPLETED", "AWAITING_CLARIFICATION"):
                        break
                    time.sleep(.02)
            self.assertNotIn("went wrong on the server", a["error_json"] or "")
            self.assertEqual(err.getvalue(), "")
            if a["state"] == "FAILED":
                self.assertIn(words, a["error_json"])

    def test_one_key_sent_many_times_at_once_is_one_analysis(self):
        def go(_):
            return post(self.s.base, "/api/analyses", {"text": Q, "review_before_run": False}, {"Idempotency-Key": f"same-{n}"})
        for n in range(8):
            with ThreadPoolExecutor(8) as ex:
                got = list(ex.map(go, range(8)))
            self.assertEqual({c for c, *_ in got}, {202})
            self.assertEqual(len({b["id"] for _c, b, _h in got}), 1)

    def test_a_slow_reader_gets_the_whole_answer(self):
        """The time limit is for each piece written, not for the whole file."""
        class Slow:
            sent, sizes = 0, []

            def sendall(self, data):
                self.sizes.append(len(data))
                self.sent += len(data)
        w = Slow()
        self.assertEqual(api._Pieces(w).write(b"x" * 500_001), 500_001)
        self.assertEqual((w.sent, max(w.sizes) <= 16_384), (500_001, True))

    def test_housekeeping_that_fails_does_not_fail_the_request(self):
        with mock.patch.object(self.s.app, "public", object()), mock.patch.object(self.s.store, "trim_analyses", side_effect=RuntimeError(SECRET)), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.s.app.trim_history(), 0)
        self.assertIn('"trim"', err.getvalue())
        self.assertNotIn("secret-path", err.getvalue())

    def test_only_known_routes_are_written_down(self):
        self.assertEqual(oplog.route("/api/analyses/mypassword/secrettoken"), "other")
        self.assertEqual(oplog.route("/api/analyses/an_0123456789abcdef/confirm"), "/api/analyses/an_*/confirm")


class HeadersAndPins(Local):
    """Finding 22."""
    def test_security_headers_on_every_kind_of_answer(self):
        public = PublicServer()
        self.addCleanup(public.close)
        for srv, frames in ((self.s, b"frame-ancestors 'none'"), (public, b"frame-ancestors 'self' https://huggingface.co")):
            for path in ("/", "/healthz", "/api/version", "/api/analyses/an_0000000000000000", "/no-such-page"):
                head = raw(srv, f"GET {path} HTTP/1.1\r\nHost: x\r\nX-Forwarded-Proto: https\r\n\r\n".encode()).split(b"\r\n\r\n")[0]
                for want in (b"Content-Security-Policy: " + frames, b"X-Content-Type-Options: nosniff", b"Referrer-Policy: strict-origin-when-cross-origin",
                             b"Permissions-Policy: camera=()"):
                    self.assertEqual(head.count(want), 1, (path, want))
                self.assertNotIn(b"X-Frame-Options", head)      # it would shut out the page that hosts the demo

    def test_every_action_is_pinned_to_a_commit(self):
        uses = [u for f in (ROOT / ".github/workflows").glob("*.y*ml") for u in re.findall(r"uses:\s*(\S+)", f.read_text())]
        self.assertGreaterEqual(len(uses), 4)
        for u in uses:
            self.assertRegex(u, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


class McpRequest(Local):
    """Finding 14: the caller can compare what was asked with what was read, in fields and not only in the report."""
    def ask(self, q):
        r = call(self.s.base, "ask_processguard", {"question": q})[1]["result"]
        return r["structuredContent"]["request"], r["content"][0]["text"], r["structuredContent"]

    def test_the_answered_request_is_the_stored_one(self):
        v, text, out = self.ask("Lowest OCI with mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L")
        self.assertEqual([(x["metric"], x["pollutant"], x["statistic"], x["operator"], x["value"], x["unit"]) for x in v["limits"]],
                         [("fw_mean_SNH", "SNH", "flow-weighted mean", "<", 4.0, "g/m3"), ("p95_SNH", "SNH", "95th percentile", "<", 10.0, "g/m3")])
        stored = json.loads(self.s.store.get(out["analysis_id"])["request_json"])
        self.assertEqual([(x["metric"], x["operator"], x["value"]) for x in v["limits"]], [(c["metric"], c["operator"], c["value"]) for c in stored["constraints"]])
        self.assertEqual((v["status"], v["goal"]["metric"], v["partial_answer"], v["scenario_ids"], out["best"]),
                         ("answered", "OCI", False, ["S075", "S100", "S125"], "S100"))
        self.assertIn("95th percentile below 10 g/m3", text)

    def test_nobody_confirmed_what_needed_no_confirmation(self):
        v, _t, _o = self.ask("lowest OCI")
        self.assertEqual((v["status"], v["scenarios_confirmed"], v["all_scenarios"]), ("answered", False, True))
        v, _t, _o = self.ask("What is the EQI of every scenario?")
        self.assertEqual([x["metric"] for x in v["values_asked_for"]], ["EQI"])

    def test_a_confirmation_by_a_person_is_said(self):
        orch = self.s.app.orch
        orch.approves = simulated_user.KIND
        aid = _m2.run_text(orch, "Lowest OCI using S075 and S100")
        self.s.app.__dict__.setdefault("_mcp_asked", {})[aid] = True
        v = call(self.s.base, "get_analysis", {"analysis_id": aid})[1]["result"]["structuredContent"]["request"]
        self.assertEqual((v["status"], v["scenarios_confirmed"], v["all_scenarios"], v["scenario_ids"]), ("answered", True, False, ["S075", "S100"]))

    def test_what_is_open_is_named(self):
        v, _t, _o = self.ask("Lowest OCI with ammonia violation events below 100 at night")
        self.assertEqual((v["status"], v["unresolved"], v["limits"][0]["unit"], v["limits"][0]["statistic"]),
                         ("needs_clarification", ["at night"], "events", "number of separate violations"))

    def test_what_waits_and_what_is_unsupported(self):
        v, text, out = self.ask("Which scenario has the lowest OCI? Is it safe for my plant?")
        self.assertEqual((v["status"], v["scenarios_confirmed"], v["partial_answer"]), ("waiting_for_confirmation", False, True))
        self.assertEqual({u["code"] for u in v["unsupported"]}, {"REAL_PLANT_SAFETY", "OTHER_PLANT_OR_INFLUENT"})
        self.assertNotIn("token", {*out, *out["pending_confirmation"], *v})      # nothing an MCP caller could confirm with

    def test_a_part_left_out_makes_the_answer_partial(self):
        orch = self.s.app.orch
        orch.approves = simulated_user.KIND         # the test takes the place of the person on the page
        aid = _m2.run_text(orch, "Lowest OCI with ammonia violations under 40 days at night")
        led = json.loads(self.s.store.get(aid)["interpreted_json"])["clause_ledger"]
        self.assertEqual([x["text"] for x in led], ["at night"])
        _m2.answer(orch, aid, {"form": {"clauses": {led[0]["id"]: {"action": "exclude"}}}})
        self.assertEqual(self.s.store.get(aid)["state"], "COMPLETED")
        self.s.app.__dict__.setdefault("_mcp_asked", {})[aid] = True
        r = call(self.s.base, "get_analysis", {"analysis_id": aid})[1]["result"]
        v, text = r["structuredContent"]["request"], r["content"][0]["text"]
        self.assertEqual((v["partial_answer"], v["left_out"]), (True, ["at night"]))
        self.assertIn('PARTIAL ANSWER. Not checked: "at night"', text)
        self.assertNotIn("satisfy your constraints", r["structuredContent"]["headline"])


if __name__ == "__main__":
    unittest.main()
