"""State-machine orchestrator: traces, transitions, idempotency, clarification, review, crash/resume."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

import _m2
from _support import ROOT, catalog

from processguard.server.orchestrator import ConflictError, Orchestrator, SimulatedCrash
from processguard.server.store import Store

DEMO_A = "Keep ammonia violations under 10 days and total nitrogen violations under 5 days while minimizing aeration electricity."
DEMO_B = "Keep ammonia violations at or below 5 days and minimize aeration electricity."
DEMO_C = "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant."
HAPPY = ["RECEIVED", "INTERPRETING", "VALIDATED", "EXECUTING_TOOLS", "OUTCOME_DECIDED", "EXPLAINING", "VERIFYING",
         "COMPLETED"]


class TestTraces(unittest.TestCase):
    def setUp(self):
        self.store, self.o = _m2.mem_orch()

    def test_demo_traces(self):
        for text, outcome in ((DEMO_A, "INFEASIBLE"), (DEMO_B, "FEASIBLE_UNIQUE")):
            aid = _m2.run_text(self.o, text)
            self.assertEqual(_m2.states(self.store, aid), HAPPY)
            self.assertEqual(json.loads(self.store.get(aid)["outcome_json"])["cls"], outcome)
            seqs = [e["seq"] for e in self.store.events(aid)]
            self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        aid = _m2.run_text(self.o, DEMO_C)
        self.assertEqual(_m2.states(self.store, aid), HAPPY[:5] + ["REJECTED_UNSUPPORTED"])
        self.assertEqual(self.store.llm_calls(aid)[-1]["stage"], "interpret")  # no explain call for Demo C

    def test_tool_events_follow_plan(self):
        aid = _m2.run_text(self.o, DEMO_A)
        ev = self.store.events(aid)
        plan = next(e for e in ev if e["type"] == "plan.created")["payload"]["steps"]
        started = [e["payload"]["key"] for e in ev if e["type"] == "tool.started"]
        skipped = [e["payload"]["key"] for e in ev if e["type"] == "tool.skipped"]
        self.assertEqual(sorted(started + skipped), sorted(c["key"] for c in plan))
        completed = [e for e in ev if e["type"] == "tool.completed"]
        self.assertEqual(len(self.store.tool_results(aid)), len(completed))  # every completed tool result persisted
        # decide_outcome / build_claims persist as the outcome and claims rows instead of tool_results
        self.assertTrue(any(e["type"] == "outcome.decided" for e in ev) and any(e["type"] == "claims.built" for e in ev))
        self.assertEqual(len(self.store.claims(aid)), next(e for e in ev if e["type"] == "claims.built")["payload"]["count"])

    def test_illegal_transition(self):
        aid = _m2.run_text(self.o, DEMO_B)
        with self.assertRaises(ConflictError):
            self.o._transition(aid, "EXPLAINING")
        with self.assertRaises(ConflictError):
            _m2.confirm(self.o, aid)

    def test_idempotency(self):
        a1 = self.o.create(DEMO_B, idempotency_key="k1")
        a2 = self.o.create(DEMO_B, idempotency_key="k1")
        self.assertEqual(a1, a2)
        self.assertEqual(self.store.q("SELECT COUNT(*) FROM analyses")[0][0], 1)

    def test_review_then_confirm(self):
        aid = self.o.create(DEMO_B)  # review_before_run defaults to True
        self.assertEqual(self.o.run(aid), "VALIDATED")
        self.assertEqual(self.store.claims(aid), [])
        self.assertEqual(_m2.confirm(self.o, aid), "COMPLETED")

    def test_confirm_with_patch_revalidates(self):
        aid = self.o.create(DEMO_B)
        self.o.run(aid)
        st = _m2.confirm(self.o, aid, {"constraints": [{"metric": "viol_days_Ntot", "operator": "<", "value": 25}]})
        self.assertEqual(st, "COMPLETED")
        req = json.loads(self.store.get(aid)["request_json"])
        self.assertEqual([c["metric"] for c in req["constraints"]], ["viol_days_SNH", "viol_days_Ntot"])

    def test_clarification_flow(self):
        aid = _m2.run_text(self.o, "Which scenario uses the least energy?")
        self.assertEqual(self.store.get(aid)["state"], "AWAITING_CLARIFICATION")
        self.assertEqual(self.store.claims(aid), [])
        self.assertEqual(self.o.clarify(aid, {"0": "OCI"}), "COMPLETED")
        self.assertEqual(json.loads(self.store.get(aid)["request_json"])["objective"]["metric"], "OCI")
        with self.assertRaises(ConflictError):
            self.o.clarify(aid, {"0": "AE"})

    def test_text_limit(self):
        with self.assertRaises(ValueError):
            self.o.create("x" * 2001)

    def test_cache_reuse(self):
        a1 = self.o.create(DEMO_B, review_before_run=False)
        self.o.run(a1)
        a2 = self.o.create(DEMO_B, review_before_run=False)
        self.o.run(a2)
        self.assertEqual({c["status"] for c in self.store.llm_calls(a2)}, {"cached"})
        self.assertEqual(self.store.get(a1)["final_report_md"], self.store.get(a2)["final_report_md"])


class TestCrashResume(unittest.TestCase):
    def test_in_process_crash_each_state(self):
        for crash in ("INTERPRETING", "VALIDATED", "EXECUTING_TOOLS", "OUTCOME_DECIDED", "EXPLAINING", "VERIFYING"):
            store = Store(":memory:")
            o = Orchestrator(store, catalog(), crash_at=(crash,))
            aid = o.create(DEMO_A, review_before_run=False, no_cache=True)
            with self.assertRaises(SimulatedCrash):
                o.run(aid)
            self.assertEqual(store.get(aid)["state"], crash)
            o2 = Orchestrator(store, catalog())
            self.assertEqual(o2.resume_incomplete(), {aid: "COMPLETED"}, crash)
            explains = [c for c in store.llm_calls(aid) if c["stage"] == "explain" and c["status"] == "ok"]
            self.assertEqual(len(explains), 1, crash)
            seqs = [e["seq"] for e in store.events(aid)]
            self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
            self.assertTrue(any(e["type"] == "replay.verified" for e in store.events(aid)) or crash == "INTERPRETING"
                            or crash == "VALIDATED" or crash == "EXECUTING_TOOLS", crash)

    def test_real_process_kill_and_resume(self):
        """A child process is killed with os._exit right after a committed state change; a new process resumes."""
        child = textwrap.dedent("""
            import os, sys
            sys.path.insert(0, %r)
            from processguard.catalog import Catalog
            from processguard.server.orchestrator import Orchestrator
            from processguard.server.store import Store
            target = sys.argv[2]
            class Killer(Orchestrator):
                def _transition(self, aid, to, **f):
                    super()._transition(aid, to, **f)
                    if to == target:
                        os._exit(137)
            s = Store(sys.argv[1])
            o = Killer(s, Catalog.load())
            aid = o.create(%r, review_before_run=False, no_cache=True)
            print(aid, flush=True)
            o.run(aid)
            os._exit(0)
        """) % (str(ROOT), DEMO_A)
        for target in ("EXECUTING_TOOLS", "EXPLAINING", "VERIFYING"):
            with tempfile.TemporaryDirectory() as d:
                p = subprocess.run([sys.executable, "-c", child, d, target], capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 137, p.stderr)
                aid = p.stdout.strip()
                s = Store(d)
                self.assertEqual(s.get(aid)["state"], target)
                res = Orchestrator(s, catalog()).resume_incomplete()
                self.assertEqual(res, {aid: "COMPLETED"})
                ok_explains = [c for c in s.llm_calls(aid) if c["stage"] == "explain" and c["status"] == "ok"]
                self.assertEqual(len(ok_explains), 1, target)  # no duplicate provider call after resume
                seqs = [e["seq"] for e in s.events(aid)]
                self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
                s.close()


if __name__ == "__main__":
    unittest.main()
