"""The event stream ends only when no work is left for that analysis (Dec 22, 2026).

An answer is accepted (202) before its worker writes anything. A page that opened the stream in that moment was told "still
waiting for you, the end" and stayed there until it was reloaded. Found when a browser test failed on a busy computer."""
import threading
import time
import unittest

import _m2
from test_m2_api import Server


class SlowWorkers:
    """The app's worker pool, with every job starting late, as on a busy machine."""

    def __init__(self, pool, before):
        self.pool, self.before = pool, before

    def submit(self, fn):
        return self.pool.submit(lambda: (time.sleep(self.before), fn()))


class EventStream(unittest.TestCase):
    def setUp(self):
        self.s = Server()
        self.addCleanup(self.s.close)

    def ask(self, text, **kw):
        aid = self.s.req("POST", "/api/analyses", {"text": text, "review_before_run": False, **kw})[1]["id"]
        return aid, self.s.sse(aid)[1]

    def last_state(self, events):
        self.assertEqual(events[-1]["event"], "stream.end")
        return events[-1]["data"]["state"]

    def test_a_stream_opened_right_after_an_answer_follows_it_to_the_end(self):
        aid, ev = self.ask("Keep ammonia violations under 35 days and effluent colour is clear, lowest OCI.")
        self.assertEqual(self.last_state(ev), "AWAITING_CLARIFICATION")
        item = self.s.req("GET", f"/api/analyses/{aid}")[1]["interpreted"]["clause_ledger"][0]["id"]
        self.s.app.pool = SlowWorkers(self.s.app.pool, before=0.6)
        code = self.s.req("POST", f"/api/analyses/{aid}/clarify", {"answers": {"form": {"clauses": {item: {"action": "exclude"}}}}})[0]
        self.assertEqual(code, 202)
        ev = self.s.sse(aid, ev[-2]["id"])[1]       # words the reader does not know: the scenarios are the user's to pick
        self.assertEqual(self.last_state(ev), "VALIDATED")
        me = _m2.sign_in(self.s.base, self.s.app.approvals.key)
        scope = self.s.req("GET", f"/api/analyses/{aid}", None, me)[1]["scenario_scope"]
        code, r = self.s.req("POST", f"/api/analyses/{aid}/scenarios", {"scenario_ids": scope["available"], "token": scope["token"]}, me)[:2]
        self.assertEqual(code, 200)
        scope = r["scenario_scope"]
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/confirm", {"scenario_ids": scope["included"], "token": scope["token"]}, me)[0], 202)
        self.assertEqual(self.last_state(self.s.sse(aid, ev[-2]["id"])[1]), "COMPLETED")

    def test_a_stream_opened_right_after_a_confirmation_follows_it_too(self):
        aid, ev = self.ask("Lowest OCI?", review_before_run=True)
        self.assertEqual(self.last_state(ev), "VALIDATED")
        self.s.app.pool = SlowWorkers(self.s.app.pool, before=0.6)
        me = _m2.sign_in(self.s.base, self.s.app.approvals.key)
        token = self.s.req("GET", f"/api/analyses/{aid}", None, me)[1]["confirm_token"]
        self.assertEqual(self.s.req("POST", f"/api/analyses/{aid}/confirm", {"token": token}, me)[0], 202)
        self.assertEqual(self.last_state(self.s.sse(aid, ev[-2]["id"])[1]), "COMPLETED")

    def test_no_event_is_written_after_the_stream_has_ended(self):
        # the worker writes one more event after the state is already final
        orch, done = self.s.app.orch, threading.Event()
        run = orch.run

        def late(aid):
            run(aid)
            time.sleep(0.4)
            orch._event(aid, "test.late", "system", {})
            done.set()
        orch.run = late
        _, ev = self.ask("Lowest OCI?")
        self.assertTrue(done.is_set())
        self.assertEqual(ev[-2]["event"], "test.late")

    def test_a_job_that_fails_or_is_refused_does_not_keep_the_stream_open(self):
        aid, _ = self.ask("Lowest OCI?")

        def broken(aid):
            raise RuntimeError("made up")
        self.s.app.submit(broken, aid)
        t = time.time()
        self.s.sse(aid)
        self.assertLess(time.time() - t, 5)
        self.assertFalse(self.s.app.working(aid))


if __name__ == "__main__":
    unittest.main()
