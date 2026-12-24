"""A finished analysis always has its evidence bundle. The final state and the bundle's hash are written together, so a request
that arrives the moment the state changes gets the bundle, never "bundle hash mismatch" (HTTP 500)."""
import json
import threading
import time
import unittest
import urllib.request
from unittest import mock

import _m2
from _support import catalog
from test_m2_api import Server
from test_m2_faults import run as run_faulty

from processguard.server.orchestrator import Orchestrator, SimulatedCrash, sha
from processguard.server.store import TERMINAL, Store

OK, DECLINED = "Keep ammonia violations at or below 5 days and minimize aeration electricity.", "Which scenario keeps phosphorus under 1 mg/L?"
DONE = [s for s in TERMINAL if s != "FAILED"]


class Watched(Store):
    """Checks the row after every write, and holds the writer there so that a reader can arrive between two writes."""
    def __init__(self, path=":memory:", pause=0.0):
        super().__init__(path)
        self.pause, self.bad, self.finished = pause, [], 0

    def update_analysis(self, aid, **fields):
        super().update_analysis(aid, **fields)
        a = self.get(aid)
        if a["state"] in DONE:
            self.finished += 1
            if not a["bundle_sha256"] or not a["final_report_md"]:
                self.bad.append((a["state"], sorted(fields)))
        time.sleep(self.pause)


class StateAndHashTogether(unittest.TestCase):
    def test_no_write_leaves_a_finished_analysis_without_its_hash(self):
        store = Watched()
        orch = Orchestrator(store, catalog())
        for text, state in ((OK, "COMPLETED"), (DECLINED, "REJECTED_UNSUPPORTED")):
            aid = _m2.run_text(orch, text)
            a = store.get(aid)
            self.assertEqual((a["state"], a["bundle_sha256"]), (state, sha(orch.bundle(aid))))
        self.assertEqual((store.bad, store.finished), ([], 2))

    def test_the_fallback_state_too(self):
        store, aid, orch = run_faulty({"explain": ["free_number"]})
        a = store.get(aid)
        self.assertEqual((a["state"], a["bundle_sha256"]), ("COMPLETED_FALLBACK", sha(orch.bundle(aid))))
        self.assertEqual(orch.bundle(aid)["state"], "COMPLETED_FALLBACK")

    def test_a_crash_right_after_the_final_state_keeps_the_bundle(self):
        store = Watched()
        orch = Orchestrator(store, catalog(), crash_at=("COMPLETED",))
        aid = orch.create(OK, review_before_run=False, no_cache=True)
        with self.assertRaises(SimulatedCrash):
            orch.run(aid)
        a = store.get(aid)
        self.assertEqual((a["state"], a["bundle_sha256"]), ("COMPLETED", sha(orch.bundle(aid))))


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        self.s.app.store.pause = 0

    def tearDown(self):
        self.s.close()

    def slow(self, pause):
        """The server's own store, watched and slowed: every gap between two writes is wide enough to be hit."""
        store = self.s.app.store
        store.__class__ = Watched
        store.pause, store.bad, store.finished = pause, [], 0
        return store

    def start(self, text):
        code, body, _ = self.s.req("POST", "/api/analyses", {"text": text, "review_before_run": False, "no_cache": True})
        self.assertIn(code, (200, 201, 202))
        return body["id"]

    def fetch(self, aid, seen):
        """Ask for the bundle without a pause from creation until it is served."""
        end = time.time() + 40
        while time.time() < end:
            code, b, h = self.s.req("GET", f"/api/analyses/{aid}/bundle")
            seen.append(code)
            if code != 409:
                return code, b, {k.lower(): v for k, v in h.items()}
        raise AssertionError("no bundle in 40 s")

    def test_a_bundle_asked_for_all_along_is_409_then_200(self):
        store = self.slow(0.05)
        for text in (OK, DECLINED):
            seen = []
            aid = self.start(text)
            code, b, h = self.fetch(aid, seen)
            self.assertEqual((set(seen), code), ({409, 200}, 200))
            self.assertEqual(h["x-bundle-sha256"], store.get(aid)["bundle_sha256"])
        self.assertEqual(store.bad, [])

    def test_the_event_that_announces_the_end_is_followed_by_a_bundle(self):
        self.slow(0.05)
        aid = self.start(OK)
        with urllib.request.urlopen(f"{self.s.base}/api/analyses/{aid}/events", timeout=30) as r:
            for line in r:
                if line.startswith(b"data: ") and json.loads(line[6:]).get("payload", {}).get("to") in DONE:
                    break
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}/bundle")[0], 200)

    def test_under_concurrent_load(self):
        """Rounds of analyses at once, each with several readers that never wait."""
        store, results, errors = self.slow(0.003), [], []

        def reader(aid):
            seen = []
            try:
                code, b, h = self.fetch(aid, seen)
                results.append((aid, code, h.get("x-bundle-sha256"), sha(b), set(seen) - {409, 200}))
            except Exception as e:  # noqa: BLE001 - reported by the test, not lost in the thread
                errors.append(repr(e))

        for _ in range(4):
            aids = [self.start(OK if n % 3 else DECLINED) for n in range(6)]
            threads = [threading.Thread(target=reader, args=(a,)) for a in aids for _ in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(60)
        self.assertEqual((errors, store.bad, len(results)), ([], [], 72))
        for aid, code, header, body, other in results:
            self.assertEqual((code, other, header, body), (200, set(), store.get(aid)["bundle_sha256"], header))


class BundleResponses(unittest.TestCase):
    """A failed analysis has no bundle (409). A finished one whose hash is missing or wrong is an integrity error (500)."""
    @classmethod
    def setUpClass(cls):
        cls.s = Server()

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def finished(self, text=OK):
        return _m2.run_text(self.s.app.orch, text)

    def bundle(self, aid):
        return self.s.req("GET", f"/api/analyses/{aid}/bundle")

    def test_a_failed_analysis_has_no_bundle(self):
        orch = self.s.app.orch
        aid = orch.create(OK, review_before_run=False, no_cache=True)
        with mock.patch.object(orch, "_interpret", side_effect=RuntimeError("broken")):
            self.assertEqual(orch.run(aid), "FAILED")       # through the real failure path
        code, body, headers = self.bundle(aid)
        self.assertEqual((code, body), (409, {"error": "NOT_AVAILABLE", "message": "this analysis failed, so it has no evidence bundle"}))
        self.assertNotIn("x-bundle-sha256", {k.lower() for k in headers})
        self.assertIsNone(self.s.app.store.get(aid)["bundle_sha256"])

    def test_a_finished_analysis_still_downloads(self):
        for text, state in ((OK, "COMPLETED"), (DECLINED, "REJECTED_UNSUPPORTED")):
            aid = self.finished(text)
            code, body, headers = self.bundle(aid)
            self.assertEqual((code, body["analysis_id"], body["state"]), (200, aid, state))
            stored = self.s.app.store.get(aid)["bundle_sha256"]
            self.assertEqual(({k.lower(): v for k, v in headers.items()}["x-bundle-sha256"], sha(body)), (stored, stored))

    def test_a_wrong_or_missing_hash_is_still_an_integrity_error(self):
        for text in (OK, DECLINED):
            for bad in ("0" * 64, None):
                aid = self.finished(text)
                self.s.app.store.update_analysis(aid, bundle_sha256=bad)
                self.assertEqual(self.bundle(aid)[:2], (500, {"error": "INTERNAL", "message": "bundle hash mismatch"}))

    def test_changed_content_is_still_an_integrity_error(self):
        aid = self.finished()
        self.s.app.store.update_analysis(aid, final_report_md="edited")
        self.assertEqual(self.bundle(aid)[:2], (500, {"error": "INTERNAL", "message": "bundle hash mismatch"}))

    def test_unknown_and_unfinished_analyses_are_unchanged(self):
        code, body, _ = self.bundle("an_0000000000000000")
        self.assertEqual((code, body["error"]), (404, "NOT_FOUND"))
        aid = self.finished("Which scenario keeps ammonia below 2 mg/L and minimizes energy?")
        self.assertEqual(self.bundle(aid)[:2], (409, {"error": "NOT_READY", "message": "analysis is AWAITING_CLARIFICATION"}))


if __name__ == "__main__":
    unittest.main()
