"""Public demo mode: anonymous visitor sessions, server-side ownership, HTTPS and CSRF (visitor.py).

Loopback HTTP server on an ephemeral port with an in-memory store; the reverse proxy is simulated by sending
X-Forwarded-Proto and Origin headers. No network access beyond 127.0.0.1, no model calls."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest import mock

import _m2  # noqa: F401
from _support import catalog
from test_m2_api import DEMO_B

from processguard.server import api
from processguard.server.api import App, serve
from processguard.server.orchestrator import Orchestrator
from processguard.server.ratelimit import RateLimiter
from processguard.server.store import Store, StorageError
from processguard.server.visitor import (COOKIE, PUBLIC_EXAMPLES, PublicDemo, public_demo_from_env, token_hash)

ORIGIN = "https://demo.example.org"
OTHER = "Compare all scenarios on EQI."


class PublicServer:
    def __init__(self, examples=False, ttl_s=3600, store=None):
        self.store = store or Store(":memory:", public_demo=True)
        self.app = App(self.store, catalog(), rate_limiter=RateLimiter({}, trusted_proxy_hops=1),
                       public=PublicDemo(ORIGIN, ttl_s, examples))
        self.srv = serve(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, method, path, body=None, token=None, origin=ORIGIN, proto="https", headers=None, raw_cookie=None):
        h = {"Content-Type": "application/json", **(headers or {})}
        if proto is not None:
            h["X-Forwarded-Proto"] = proto
        if origin is not None:
            h["Origin"] = origin
        if token is not None:
            h["Cookie"] = f"{COOKIE}={token}"
        if raw_cookie is not None:
            h["Cookie"] = raw_cookie
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                raw, ct = resp.read(), resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ct else raw.decode()), resp.headers
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), e.headers

    def create(self, text=DEMO_B, token=None, review=False, idem=None, **body):
        hdr = {"Idempotency-Key": idem} if idem else None
        code, b, h = self.req("POST", "/api/analyses", {"text": text, "review_before_run": review, **body},
                              token=token, headers=hdr)
        assert code == 202, (code, b)
        cookie = h.get("Set-Cookie")
        new_token = cookie.split(";")[0].split("=", 1)[1] if cookie else None
        return b["id"], new_token or token, cookie

    def wait(self, aid, token, states=("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED",
                                       "AWAITING_CLARIFICATION", "VALIDATED")):
        import time
        for _ in range(600):   # up to 30 s: a loaded machine can take longer than 10 s
            code, b, _ = self.req("GET", f"/api/analyses/{aid}", token=token)
            if code == 200 and b["state"] in states:
                return b
            time.sleep(0.05)
        raise AssertionError("analysis did not settle")

    def finish(self, aid, token):
        """wait() for the answer, confirming the scenarios as they are shown when the question names any."""
        b = self.wait(aid, token)
        if b["state"] == "VALIDATED" and b["scenario_scope"]:
            code, r, _ = self.req("POST", f"/api/analyses/{aid}/confirm", {
                "scenario_ids": b["scenario_scope"]["included"], "token": b["scenario_scope"]["token"]}, token=token)
            assert code == 202, (code, r)
        return self.wait(aid, token, ("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED", "AWAITING_CLARIFICATION"))


class Base(unittest.TestCase):
    examples = False

    def setUp(self):
        self.s = PublicServer(examples=self.examples)
        self.addCleanup(self.s.close)


# ====================================================================================== sessions and cookies
class Cookies(Base):
    def test_cookie_attributes_and_hash_only_storage(self):
        aid, tok, cookie = self.s.create()
        self.assertRegex(tok, r"^[A-Za-z0-9_-]{43}$")                      # 32 random bytes = 256 bits
        parts = [p.strip() for p in cookie.split(";")]
        self.assertEqual(parts[0].split("=")[0], "__Host-pg_session")
        for attr in ("HttpOnly", "Secure", "SameSite=Lax", "Path=/", "Max-Age=3600"):
            self.assertIn(attr, parts)
        self.assertNotIn("Domain", cookie)
        dump = "\n".join(self.s.store.conn.iterdump())
        self.assertNotIn(tok, dump)                                          # the token itself is never stored
        self.assertIn(token_hash(tok), dump)
        self.assertEqual(self.s.store.get(aid)["owner_hash"], token_hash(tok))

    def test_session_is_reused_and_tokens_differ_between_visitors(self):
        _, tok, _ = self.s.create()
        _, tok2, cookie2 = self.s.create(token=tok)
        self.assertEqual((tok2, cookie2), (tok, None))                       # no new cookie for a valid session
        _, other, _ = self.s.create()
        self.assertNotEqual(other, tok)

    def test_no_session_is_created_by_reading(self):
        for path in ("/api/analyses?recent=20", "/api/catalog", "/healthz"):
            _, _, h = self.s.req("GET", path)
            self.assertIsNone(h.get("Set-Cookie"))
        self.assertEqual(self.s.store.q("SELECT COUNT(*) FROM visitor_sessions")[0][0], 0)

    def test_api_responses_are_not_cacheable(self):
        _, _, h = self.s.req("GET", "/api/analyses?recent=5")
        self.assertEqual(h.get("Cache-Control"), "no-store")

    def test_expired_session_loses_access_and_gets_a_new_identity(self):
        aid, tok, _ = self.s.create()
        self.s.wait(aid, tok)
        self.s.store.x("UPDATE visitor_sessions SET expires_at = 0 WHERE token_hash = ?", (token_hash(tok),))
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}", token=tok)[0], 404)
        self.assertEqual(self.s.req("GET", "/api/analyses?recent=20", token=tok)[1]["analyses"], [])
        _, new_tok, cookie = self.s.create(token=tok)
        self.assertIsNotNone(cookie)
        self.assertNotEqual(new_tok, tok)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}", token=new_tok)[0], 404)

    def test_missing_malformed_or_unknown_sessions_have_no_access(self):
        aid, tok, _ = self.s.create()
        unknown = "A" * 43
        for kw in ({}, {"token": unknown}, {"raw_cookie": f"{COOKIE}=short"}, {"raw_cookie": f"{COOKIE}={tok}x"},
                   {"raw_cookie": f"pg_session={tok}"}):
            self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}", **kw)[0], 404, kw)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}", raw_cookie=f"a=b; {COOKIE}={tok}")[0], 200)


# ====================================================================================== ownership
class CrossVisitor(Base):
    def setUp(self):
        super().setUp()
        self.aid, self.a, _ = self.s.create()
        # Wait for a state the pipeline does not leave by itself. The default list also accepts VALIDATED, which a
        # run without review passes through on its way to COMPLETED; stopping there let the pipeline finish during
        # the "change nothing" check below and made it fail on a busy machine.
        self.s.wait(self.aid, self.a, ("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED", "AWAITING_CLARIFICATION"))
        _, self.b, _ = self.s.create(OTHER)

    def test_every_read_returns_404_like_a_missing_analysis(self):
        missing = "an_" + "0" * 16
        for sub in ("", "/claims", "/trace", "/report", "/report?format=json", "/bundle", "/events?timeout=1"):
            own = self.s.req("GET", f"/api/analyses/{self.aid}{sub}", token=self.a)[0]
            self.assertEqual(own, 200, sub)
            for tok in (self.b, None):
                code, body, _ = self.s.req("GET", f"/api/analyses/{self.aid}{sub}", token=tok)
                mcode, mbody, _ = self.s.req("GET", f"/api/analyses/{missing}{sub}", token=tok)
                self.assertEqual((code, body["error"]), (404, "NOT_FOUND"), sub)
                self.assertEqual((mcode, mbody["error"]), (404, "NOT_FOUND"), sub)
                self.assertEqual(set(body), set(mbody))                 # same shape: existence is not revealed

    def test_listing_is_scoped(self):
        mine = [a["id"] for a in self.s.req("GET", "/api/analyses?recent=50", token=self.a)[1]["analyses"]]
        theirs = [a["id"] for a in self.s.req("GET", "/api/analyses?recent=50", token=self.b)[1]["analyses"]]
        self.assertEqual(mine, [self.aid])
        self.assertNotIn(self.aid, theirs)
        self.assertEqual(len(theirs), 1)
        self.assertEqual(self.s.req("GET", f"/api/analyses?ids={self.aid}", token=self.b)[1]["analyses"], [])
        self.assertEqual(self.s.req("GET", "/api/analyses?recent=50")[1]["analyses"], [])

    def test_mutations_by_another_visitor_return_404_and_change_nothing(self):
        before = self.s.store.get(self.aid)
        for action, body in (("confirm", {}), ("clarify", {"answers": {}}), ("rerun", {})):
            code, b, _ = self.s.req("POST", f"/api/analyses/{self.aid}/{action}", body, token=self.b)
            self.assertEqual((code, b["error"]), (404, "NOT_FOUND"), action)
            code, b, _ = self.s.req("POST", f"/api/analyses/{self.aid}/{action}", body)   # no session
            self.assertEqual(code, 404, action)
        self.assertEqual(self.s.store.get(self.aid), before)
        self.assertEqual(self.s.store.q("SELECT COUNT(*) FROM analyses WHERE parent_id=?", (self.aid,))[0][0], 0)

    def test_owner_can_confirm_and_rerun(self):
        aid, _, _ = self.s.create(OTHER, token=self.a, review=True)
        token = self.s.wait(aid, self.a, ("VALIDATED",))["confirm_token"]
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/confirm", {"token": token}, token=self.a)[0], 202)
        code, b, _ = self.s.req("POST", f"/api/analyses/{aid}/rerun", {}, token=self.a)
        self.assertEqual(code, 202)
        self.assertEqual(self.s.store.get(b["id"])["owner_hash"], token_hash(self.a))

    def test_parent_link_to_another_visitors_analysis_is_dropped(self):
        aid, _, _ = self.s.create(OTHER, token=self.b, parent_analysis_id=self.aid)
        self.assertIsNone(self.s.store.get(aid)["parent_id"])

    def test_idempotency_is_per_visitor(self):
        a1, _, _ = self.s.create(token=self.a, idem="same-key")
        a2, _, _ = self.s.create(token=self.a, idem="same-key")
        b1, _, _ = self.s.create(token=self.b, idem="same-key")
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b1)
        self.assertEqual(self.s.store.get(b1)["owner_hash"], token_hash(self.b))
        self.assertEqual(self.s.req("GET", f"/api/analyses/{a1}", token=self.b)[0], 404)
        self.assertNotIn("same-key", "\n".join(self.s.store.conn.iterdump()))   # stored only as a scoped hash

    def test_sse_requires_ownership(self):
        code, body, h = self.s.req("GET", f"/api/analyses/{self.aid}/events?timeout=1", token=self.a)
        self.assertEqual(code, 200)
        self.assertIn("text/event-stream", h["Content-Type"])
        self.assertIn("state.changed", body)
        for tok in (self.b, None):
            code, body, _ = self.s.req("GET", f"/api/analyses/{self.aid}/events?timeout=1", token=tok)
            self.assertEqual((code, body["error"]), (404, "NOT_FOUND"))

    def test_analyses_without_an_owner_are_never_public(self):
        orch = Orchestrator(self.s.store, catalog())
        legacy = orch.create("Compare all scenarios on OCI.", None, False)
        orch.run(legacy)
        self.assertIsNone(self.s.store.get(legacy)["owner_hash"])
        for tok in (self.a, self.b, None):
            self.assertEqual(self.s.req("GET", f"/api/analyses/{legacy}", token=tok)[0], 404)
            ids = [a["id"] for a in self.s.req("GET", "/api/analyses?recent=100", token=tok)[1]["analyses"]]
            self.assertNotIn(legacy, ids)

    def test_visitor_analyses_cannot_be_made_public(self):
        aid, _, _ = self.s.create(OTHER, token=self.a, public_example=True)
        self.assertEqual(self.s.store.get(aid)["public_example"], 0)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}", token=self.b)[0], 404)


# ====================================================================================== public examples
class PublicExamples(Base):
    examples = True

    def ids(self):
        return self.s.store.public_examples()

    def test_seeded_read_only_with_the_mock(self):
        ids = self.ids()
        self.assertEqual(len(ids), 4)
        states = [self.s.store.get(i)["state"] for i in ids]
        self.assertEqual(states, ["COMPLETED", "COMPLETED", "REJECTED_UNSUPPORTED", "COMPLETED"])
        for i in ids:
            row = self.s.store.get(i)
            self.assertEqual((row["public_example"], row["owner_hash"], row["provider"]), (1, None, "mock"))
            code, b, _ = self.s.req("GET", f"/api/analyses/{i}")              # anyone, even without a session
            self.assertEqual((code, b["public_example"]), (200, True))
            self.assertEqual(self.s.req("GET", f"/api/analyses/{i}/events?timeout=1")[0], 200)
        listed = [a["id"] for a in self.s.req("GET", "/api/analyses?recent=20")[1]["analyses"]]
        self.assertEqual(listed, ids)
        self.assertEqual([self.s.store.get(i)["text"] for i in ids], list(PUBLIC_EXAMPLES))

    def test_examples_cannot_be_changed(self):
        _, tok, _ = self.s.create(OTHER)
        for i in self.ids():
            before = self.s.store.get(i)
            for action, body in (("confirm", {}), ("clarify", {"answers": {}})):
                for t in (tok, None):
                    code, b, _ = self.s.req("POST", f"/api/analyses/{i}/{action}", body, token=t)
                    self.assertEqual((code, b["error"]), (403, "READ_ONLY"))
            self.assertEqual(self.s.store.get(i), before)

    def test_rerun_of_an_example_is_a_private_copy(self):
        ex = self.ids()[0]
        code, b, h = self.s.req("POST", f"/api/analyses/{ex}/rerun", {})
        self.assertEqual(code, 202)
        tok = h["Set-Cookie"].split(";")[0].split("=", 1)[1]
        row = self.s.store.get(b["id"])
        self.assertEqual((row["public_example"], row["owner_hash"], row["parent_id"]), (0, token_hash(tok), ex))
        _, other, _ = self.s.create(OTHER)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{b['id']}", token=other)[0], 404)
        self.assertEqual(len(self.ids()), 4)

    def test_seeding_is_idempotent(self):
        self.assertEqual(self.s.app.seed_public_examples(), [])
        self.assertEqual(len(self.ids()), 4)


# ====================================================================================== HTTPS and CSRF
class TransportAndCsrf(Base):
    def test_https_is_required_except_for_health(self):
        for proto in (None, "http", "https, http", ""):
            for method, path, body in (("GET", "/api/catalog", None), ("GET", "/", None),
                                       ("POST", "/api/analyses", {"text": DEMO_B})):
                code, b, _ = self.s.req(method, path, body, proto=proto)
                self.assertEqual((code, b["error"]), (403, "HTTPS_REQUIRED"), (proto, path))
        self.assertEqual(self.s.req("GET", "/healthz", proto=None)[0], 200)
        self.assertTrue(self.s.req("GET", "/healthz")[1]["public_demo"])

    def test_state_changing_requests_need_the_exact_origin(self):
        for origin, sfs in ((None, None), ("https://evil.example", None), ("http://demo.example.org", None),
                            ("https://demo.example.org.evil.example", None), ("https://DEMO.example.org", None),
                            ("null", None), (ORIGIN, "cross-site"), (ORIGIN, "same-site")):
            hdr = {"Sec-Fetch-Site": sfs} if sfs else None
            for path in ("/api/analyses", "/api/interpret/preview", f"/api/analyses/an_{'0' * 16}/rerun"):
                code, b, h = self.s.req("POST", path, {"text": DEMO_B}, origin=origin, headers=hdr)
                self.assertEqual((code, b["error"]), (403, "CSRF_REJECTED"), (origin, sfs, path))
                self.assertIsNone(h.get("Set-Cookie"))
        self.assertEqual(self.s.store.q("SELECT COUNT(*) FROM analyses")[0][0], 0)
        self.assertEqual(self.s.store.q("SELECT COUNT(*) FROM visitor_sessions")[0][0], 0)
        code, _, _ = self.s.req("POST", "/api/analyses", {"text": DEMO_B}, headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(code, 202)


# ====================================================================================== configuration and storage
class Configuration(unittest.TestCase):
    LIM = RateLimiter({}, trusted_proxy_hops=1)

    def test_off_by_default(self):
        self.assertIsNone(public_demo_from_env({}, None, None))
        self.assertIsNone(public_demo_from_env({"PG_PUBLIC_DEMO": "0"}, None, None))

    def test_valid(self):
        cfg = public_demo_from_env({"PG_PUBLIC_DEMO": "1", "PG_PUBLIC_ORIGIN": ORIGIN}, self.LIM, None)
        self.assertEqual((cfg.origin, cfg.ttl_s, cfg.examples), (ORIGIN, 720 * 3600, False))
        cfg = public_demo_from_env({"PG_PUBLIC_DEMO": "1", "PG_PUBLIC_ORIGIN": "https://x.example:8443",
                                    "PG_SESSION_TTL_HOURS": "48", "PG_PUBLIC_EXAMPLES": "on"}, self.LIM, None)
        self.assertEqual((cfg.ttl_s, cfg.examples), (48 * 3600, True))

    def test_fails_closed(self):
        ok = {"PG_PUBLIC_DEMO": "1", "PG_PUBLIC_ORIGIN": ORIGIN}
        cases = [({"PG_PUBLIC_DEMO": "yes"}, self.LIM, None),
                 ({"PG_PUBLIC_DEMO": "1"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_ORIGIN": "http://demo.example.org"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_ORIGIN": "https://demo.example.org/"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_ORIGIN": "https://demo.example.org/app"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_ORIGIN": "https://Demo.example.org"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_ORIGIN": "https://x.example:99999"}, self.LIM, None),
                 (ok, None, None),                                           # rate limiting off
                 (ok, RateLimiter({}), None),                                # no trusted proxy: no HTTPS signal
                 (ok, self.LIM, api.TEST_LABEL),                             # fault injection
                 ({**ok, "PG_SESSION_TTL_HOURS": "0"}, self.LIM, None),
                 ({**ok, "PG_SESSION_TTL_HOURS": "9999"}, self.LIM, None),
                 ({**ok, "PG_PUBLIC_EXAMPLES": "yes"}, self.LIM, None)]
        for env, lim, label in cases:
            with self.assertRaises(ValueError, msg=env):
                public_demo_from_env(env, lim, label)

    def test_server_refuses_to_start_when_misconfigured(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("sys.argv", ["api"]):
            for env in ({"PG_PUBLIC_DEMO": "1"}, {"PG_PUBLIC_DEMO": "1", "PG_PUBLIC_ORIGIN": ORIGIN},
                        {"PG_PUBLIC_DEMO": "1", "PG_PUBLIC_ORIGIN": ORIGIN, "PG_TRUSTED_PROXY_HOPS": "1",
                         "PG_RATE_LIMIT": "off"}):
                with mock.patch.dict(os.environ, {"PG_DATA_DIR": d, **env}), self.assertRaises(ValueError):
                    api.main()
            self.assertFalse(os.path.exists(os.path.join(d, "processguard.db")), "no database is opened")

    def test_app_and_store_modes_must_match(self):
        pub = PublicDemo(ORIGIN, 3600, False)
        with self.assertRaises(ValueError):
            App(Store(":memory:"), catalog(), rate_limiter=self.LIM, public=pub)
        with self.assertRaises(ValueError):
            App(Store(":memory:", public_demo=True), catalog())
        with self.assertRaises(ValueError):
            App(Store(":memory:", public_demo=True), catalog(), public=pub)          # no rate limiter


class StorageModes(unittest.TestCase):
    def test_local_schema_is_unchanged(self):
        self.assertEqual(Store(":memory:").schema_versions(), ["0001_init", "0002_meta"])
        cols = {r[1] for r in Store(":memory:").q("PRAGMA table_info(analyses)")}
        self.assertNotIn("owner_hash", cols)

    def test_public_schema(self):
        s = Store(":memory:", public_demo=True)
        self.assertEqual(s.schema_versions(), ["0001_init", "0002_meta", "0003_visitor_isolation",
                                               "0004_uploaded_datasets"])
        cols = {r[1] for r in s.q("PRAGMA table_info(analyses)")}
        self.assertTrue({"owner_hash", "public_example"} <= cols)

    def test_existing_local_database_migrates_and_keeps_rows_private(self):
        with tempfile.TemporaryDirectory() as d:
            local = Store(d, mount_check=lambda p: False)
            orch = Orchestrator(local, catalog())
            old = orch.create(DEMO_B, None, False)
            orch.run(old)
            local.close()
            pub = Store(d, mount_check=lambda p: False, public_demo=True)
            row = pub.get(old)
            self.assertEqual((row["owner_hash"], row["public_example"], row["state"]), (None, 0, "COMPLETED"))
            self.assertFalse(App(pub, catalog(), rate_limiter=RateLimiter({}, trusted_proxy_hops=1),
                                 public=PublicDemo(ORIGIN, 3600, False)).readable(row, None))
            pub.close()

    def test_public_database_refuses_to_open_in_local_mode(self):
        with tempfile.TemporaryDirectory() as d:
            Store(d, mount_check=lambda p: False, public_demo=True).close()
            with self.assertRaises(StorageError):
                Store(d, mount_check=lambda p: False)


if __name__ == "__main__":
    unittest.main()
