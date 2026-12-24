"""MCP endpoint (processguard/server/mcp.py): protocol, tools, origin checks and public-mode isolation.

Loopback HTTP server on an ephemeral port with an in-memory store; mock provider only, no network beyond 127.0.0.1."""
import json
import threading
import unittest
import urllib.error
import urllib.request

import _m2  # noqa: F401
from _support import catalog
from test_visitor_isolation import ORIGIN, PublicServer

from processguard.server.api import App, serve
from processguard.server.store import Store

ASK = "Which scenario uses the least aeration energy while keeping ammonia violations under 30 days?"


def post(base, body, headers=None):
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", **(headers or {})}
    r = urllib.request.Request(base + "/mcp", data=json.dumps(body).encode(), method="POST", headers=h)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw else None)


def call(base, name, args=None, headers=None, mid=3):
    return post(base, {"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                       "params": {"name": name, "arguments": args or {}}}, headers)


class LocalServer:
    def __init__(self):
        self.store = Store(":memory:")
        self.app = App(self.store, catalog())
        self.srv = serve(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class TestMcpProtocol(unittest.TestCase):
    def setUp(self):
        self.s = LocalServer()

    def tearDown(self):
        self.s.close()

    def test_initialize_list_and_notification(self):
        code, r = post(self.s.base, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                     "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                "clientInfo": {"name": "test", "version": "0"}}})
        self.assertEqual(code, 200)
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["result"]["capabilities"])
        self.assertEqual(r["result"]["serverInfo"]["name"], "processguard")
        code, r = post(self.s.base, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual((code, r), (202, None))
        code, r = post(self.s.base, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(sorted(t["name"] for t in r["result"]["tools"]), ["ask_processguard", "get_analysis", "list_scenarios"])
        for t in r["result"]["tools"]:
            self.assertEqual(t["inputSchema"]["type"], "object")

    def test_unknown_version_gets_the_latest_supported(self):
        _, r = post(self.s.base, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "1999-01-01"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")

    def test_errors(self):
        _, r = post(self.s.base, {"jsonrpc": "2.0", "id": 9, "method": "nope"})
        self.assertEqual(r["error"]["code"], -32601)
        _, r = call(self.s.base, "drop_tables")
        self.assertEqual(r["error"]["code"], -32602)
        code, r = post(self.s.base, [{"jsonrpc": "2.0", "id": 1, "method": "ping"}])
        self.assertEqual(code, 400)
        code, _ = post(self.s.base, {"hello": "world"})
        self.assertEqual(code, 400)
        r = urllib.request.Request(self.s.base + "/mcp", method="GET")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(r, timeout=10)
        self.assertEqual(e.exception.code, 405)

    def test_list_scenarios(self):
        _, r = call(self.s.base, "list_scenarios")
        res = r["result"]
        self.assertFalse(res["isError"])
        ids = [s["id"] for s in res["structuredContent"]["scenarios"]]
        self.assertEqual(ids, ["S075", "S100", "S125"])
        self.assertIn("S100", res["content"][0]["text"])

    def test_ask_returns_verified_answer_with_sources(self):
        _, r = call(self.s.base, "ask_processguard", {"question": ASK})
        res = r["result"]
        self.assertFalse(res["isError"], res)
        sc = res["structuredContent"]
        self.assertEqual(sc["state"], "COMPLETED")
        self.assertEqual(sc["best"], "S125")
        self.assertEqual(sc["verification"]["status"], "pass")
        self.assertGreater(sc["claims_total"], 0)
        c = sc["claims"][0]
        for k in ("claim_id", "value", "source_file", "source_sha256", "json_paths"):
            self.assertIn(k, c)
        self.assertEqual(sc["usage"]["cost_usd"], 0.0)            # mock: nothing paid
        self.assertIn("Verified", res["content"][0]["text"])
        self.assertIn(sc["headline"], res["content"][0]["text"])

    def test_ambiguous_question_returns_clarification(self):
        _, r = call(self.s.base, "ask_processguard", {"question": "Which scenario uses the least energy?"})
        sc = r["result"]["structuredContent"]
        self.assertEqual(sc["state"], "AWAITING_CLARIFICATION")
        self.assertIn("Options:", r["result"]["content"][0]["text"])

    def test_out_of_scope_is_refused(self):
        _, r = call(self.s.base, "ask_processguard", {"question": "What should my real plant in Ohio do tomorrow?"})
        sc = r["result"]["structuredContent"]
        self.assertEqual(sc["state"], "REJECTED_UNSUPPORTED")
        self.assertIn("does not answer", r["result"]["content"][0]["text"])

    def test_bad_arguments_are_tool_errors(self):
        _, r = call(self.s.base, "ask_processguard", {"question": ""})
        self.assertTrue(r["result"]["isError"])
        _, r = call(self.s.base, "ask_processguard", {"question": "x" * 2001})
        self.assertTrue(r["result"]["isError"])

    def test_browser_origin_must_be_local(self):
        code, _ = post(self.s.base, {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                       headers={"Origin": "https://evil.example"})
        self.assertEqual(code, 403)
        code, r = post(self.s.base, {"jsonrpc": "2.0", "id": 1, "method": "ping"},
                       headers={"Origin": "http://localhost:5173"})
        self.assertEqual((code, r["result"]), (200, {}))


class TestMcpPublicMode(unittest.TestCase):
    def setUp(self):
        self.s = PublicServer()

    def tearDown(self):
        self.s.close()

    def _post(self, body, origin=None, proto="https"):
        h = {"X-Forwarded-Proto": proto}
        if origin:
            h["Origin"] = origin
        return post(self.s.base, body, h)

    def test_https_required(self):
        code, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, proto="http")
        self.assertEqual(code, 403)

    def test_no_origin_is_allowed_and_foreign_origin_refused(self):
        code, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(code, 200)
        code, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, origin=ORIGIN)
        self.assertEqual(code, 200)
        code, _ = self._post({"jsonrpc": "2.0", "id": 1, "method": "ping"}, origin="https://evil.example")
        self.assertEqual(code, 403)

    def test_mcp_analyses_are_private_and_set_no_cookie(self):
        req = urllib.request.Request(self.s.base + "/mcp", method="POST", data=json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "ask_processguard", "arguments": {"question": ASK}}}).encode(),
            headers={"Content-Type": "application/json", "X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            self.assertIsNone(resp.headers.get("Set-Cookie"))
            r = json.loads(resp.read())
        aid = r["result"]["structuredContent"]["analysis_id"]
        self.assertEqual(r["result"]["structuredContent"]["state"], "COMPLETED")
        row = self.s.store.get(aid)
        self.assertIsNotNone(row["owner_hash"])
        self.assertEqual(row["public_example"], 0)
        # a visitor (new session) cannot read it, and it is not listed for anyone
        code, _, _ = self.s.req("GET", f"/api/analyses/{aid}")
        self.assertEqual(code, 404)
        _, tok, _ = self.s.create()
        code, _, _ = self.s.req("GET", f"/api/analyses/{aid}", token=tok)
        self.assertEqual(code, 404)
        code, b, _ = self.s.req("GET", "/api/analyses?recent=50", token=tok)
        self.assertNotIn(aid, [a["id"] for a in b["analyses"]])


if __name__ == "__main__":
    unittest.main()
