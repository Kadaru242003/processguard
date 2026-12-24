"""REST API + SSE event trace over a real loopback HTTP server (stdlib only)."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request

import _m2  # noqa: F401
from _support import catalog

from processguard.providers import MockProvider
from processguard.server.api import App, serve
from processguard.server.store import Store

DEMO_B = "Keep ammonia violations at or below 5 days and minimize aeration electricity."


class Blocking(MockProvider):
    def __init__(self):
        self.gate = threading.Event()

    def generate_structured(self, *a, **k):
        self.gate.wait(10)
        return super().generate_structured(*a, **k)


class Server:
    def __init__(self, **kw):
        self.app = App(Store(":memory:"), catalog(), **kw)
        self.srv = serve(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=20) as resp:
                raw = resp.read()
                ct = resp.headers.get("Content-Type", "")
                return resp.status, (json.loads(raw) if "json" in ct else raw.decode()), dict(resp.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}"), dict(e.headers)

    def sse(self, aid, last_id=None):
        h = {"Last-Event-ID": str(last_id)} if last_id else {}
        r = urllib.request.Request(f"{self.base}/api/analyses/{aid}/events", headers=h)
        events = []
        with urllib.request.urlopen(r, timeout=30) as resp:
            self_ct = resp.headers["Content-Type"]
            cur = {}
            for line in resp:
                line = line.decode().rstrip("\n")
                if line.startswith("id: "):
                    cur["id"] = int(line[4:])
                elif line.startswith("event: "):
                    cur["event"] = line[7:]
                elif line.startswith("data: "):
                    cur["data"] = json.loads(line[6:])
                elif line == "" and cur:
                    events.append(cur)
                    if cur.get("event") == "stream.end":
                        break
                    cur = {}
        return self_ct, events

    def wait(self, aid, states, timeout=20):
        t = time.time()
        while time.time() - t < timeout:
            st = self.app.store.get(aid)["state"]
            if st in states:
                return st
            time.sleep(0.02)
        raise AssertionError(f"timeout waiting for {states}; state={self.app.store.get(aid)['state']}")


class TestAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = Server()

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def test_health_version_catalog(self):
        code, h, _ = self.s.req("GET", "/healthz")
        self.assertEqual((code, h["status"]), (200, "ok"))
        self.assertEqual(h["catalog"]["content_sha256"], catalog().content_sha256)
        self.assertEqual(self.s.req("GET", "/api/version")[0], 200)
        code, c, _ = self.s.req("GET", "/api/catalog")
        self.assertEqual(code, 200)
        self.assertEqual(self.s.req("GET", "/api/catalog/values?config_id=nope")[0], 400)
        self.assertEqual(self.s.req("GET", "/api/catalog/values?config_id=ref_1min")[0], 200)
        self.assertEqual(self.s.req("GET", "/api/metrics")[0], 200)

    def test_full_flow_with_sse(self):
        code, r, _ = self.s.req("POST", "/api/analyses", {"text": DEMO_B}, {"Idempotency-Key": "flow-1"})
        self.assertEqual(code, 202)
        aid = r["id"]
        self.assertEqual(self.s.req("POST", "/api/analyses", {"text": DEMO_B}, {"Idempotency-Key": "flow-1"})[1]["id"], aid)
        self.s.wait(aid, ("VALIDATED",))
        ct, ev = self.s.sse(aid)
        self.assertTrue(ct.startswith("text/event-stream"))
        self.assertEqual(ev[-1]["event"], "stream.end")
        self.assertEqual(ev[-1]["data"]["state"], "VALIDATED")
        last = ev[-2]["id"]
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}/report")[0], 409)  # not ready
        me = _m2.sign_in(self.s.base, self.s.app.approvals.key)
        token = self.s.req("GET", f"/api/analyses/{aid}", None, me)[1]["confirm_token"]
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/confirm", {"token": token}, me)[0], 202)
        self.s.wait(aid, ("COMPLETED",))
        _, ev2 = self.s.sse(aid, last)
        self.assertGreater(ev2[0]["id"], last)  # resume after Last-Event-ID, no replay
        self.assertIn("verify.passed", [e["event"] for e in ev2])
        self.assertEqual(ev2[-1]["data"]["state"], "COMPLETED")
        ids = [e["id"] for e in ev + ev2 if "id" in e]
        self.assertEqual(ids, list(range(1, len(ids) + 1)))
        code, md, _ = self.s.req("GET", f"/api/analyses/{aid}/report?format=md")
        self.assertEqual(code, 200)
        self.assertIn("placeholders rendered from verified claims", md)
        code, b, hdr = self.s.req("GET", f"/api/analyses/{aid}/bundle")
        self.assertEqual(code, 200)
        self.assertEqual(len(hdr["X-Bundle-SHA256"]), 64)
        code, t, _ = self.s.req("GET", f"/api/analyses/{aid}/trace")
        self.assertEqual({c["stage"] for c in t["llm_calls"]}, {"interpret", "explain"})
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}/claims")[0], 200)
        self.assertEqual(self.s.req("GET", f"/api/analyses?ids={aid}")[1]["analyses"][0]["state"], "COMPLETED")
        code, rr, _ = self.s.req("POST", f"/api/analyses/{aid}/rerun", {})
        self.assertEqual((code, rr["parent_analysis_id"]), (202, aid))

    def test_clarify_flow(self):
        code, r, _ = self.s.req("POST", "/api/analyses", {"text": "I want the lowest energy cost.",
                                                         "review_before_run": False})
        aid = r["id"]
        self.s.wait(aid, ("AWAITING_CLARIFICATION",))
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/clarify", {"answers": {"0": "BOGUS"}})[0], 400)
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/clarify", {"answers": "x"})[0], 400)
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/clarify", {"answers": {"0": "OCI"}})[0], 202)
        self.assertEqual(self.s.wait(aid, ("COMPLETED",)), "COMPLETED")

    def test_error_codes(self):
        self.assertEqual(self.s.req("GET", "/api/analyses/an_0000000000000000")[0], 404)
        self.assertEqual(self.s.req("GET", "/nope")[0], 404)
        self.assertEqual(self.s.req("POST", "/api/analyses", {"text": "x" * 2001})[0], 413)
        self.assertEqual(self.s.req("POST", "/api/analyses", {"nope": 1})[0], 400)
        code, r, _ = self.s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})
        self.s.wait(r["id"], ("COMPLETED",))
        self.assertEqual(self.s.req("POST", f"/api/analyses/{r['id']}/confirm", {}, _m2.sign_in(self.s.base, self.s.app.approvals.key))[0], 409)
        self.assertEqual(self.s.req("POST", f"/api/analyses/{r['id']}/clarify", {"answers": {}})[0], 409)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{r['id']}/report?format=xml")[0], 400)


class TestBackpressure(unittest.TestCase):
    def test_429_when_full(self):
        p = Blocking()
        s = Server(provider=p, max_workers=1, max_queue=1)
        try:
            codes = [s.req("POST", "/api/analyses", {"text": DEMO_B + f" ({i})", "review_before_run": False})[0]
                     for i in range(3)]
            self.assertEqual(codes, [202, 202, 429])
        finally:
            p.gate.set()
            time.sleep(0.2)
            s.close()


class TestFaultLabel(unittest.TestCase):
    def test_test_header_and_label(self):
        from processguard.server.api import provider_from_env
        prov, label = provider_from_env({"PG_ENV": "test", "PG_FAULT_INJECTION": "explain:contradiction,ok"})
        s = Server(provider=prov, test_label=label)
        try:
            code, r, hdr = s.req("POST", "/api/analyses", {"text": DEMO_B, "review_before_run": False})
            self.assertEqual(hdr.get("X-ProcessGuard-Test"), "fault-injection")
            s.wait(r["id"], ("COMPLETED", "COMPLETED_FALLBACK"))
            _, md, _ = s.req("GET", f"/api/analyses/{r['id']}/report")
            self.assertTrue(md.startswith("> TEST: fault injection"))
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
