"""Bring your own results, the three areas checked before the challenge set (Dec 19): cross-visitor isolation, spend
caps that hold under concurrent requests (threads and separate processes), and metric and unit compatibility.

Loopback HTTP and local SQLite only; no model calls, no network."""
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import _m2  # noqa: F401
from _m2 import answer, confirm_as_read  # noqa: E402
from _support import catalog
from test_byo_upload import AMMONIA, FIVE, FOUR, ROOT, Http, build, doc, enc, run_upload
from test_visitor_isolation import ORIGIN, PublicServer

from processguard import dataset_context, upload
from processguard.budget import BudgetExceeded, Ledger
from processguard.metrics import CATALOG_METRIC_IDS, METRICS
from processguard.verifier import Verifier

DONE = ("COMPLETED", "COMPLETED_FALLBACK", "FAILED", "REJECTED_UNSUPPORTED", "AWAITING_CLARIFICATION")


# ================================================================================ 1. cross-visitor isolation
class Isolation(unittest.TestCase):
    def setUp(self):
        self.s = PublicServer()
        self.addCleanup(self.s.close)

    def mine(self, raw=FOUR, token=None):
        code, b, h = Http.upload(self.s, raw, token)
        self.assertEqual(code, 201, b)
        return b, token or h["Set-Cookie"].split(";")[0].split("=", 1)[1]

    def raw_get(self, path, token):
        h = {"X-Forwarded-Proto": "https", "Origin": ORIGIN, "Cookie": f"__Host-pg_session={token}"}
        try:
            with urllib.request.urlopen(urllib.request.Request(self.s.base + path, headers=h), timeout=20) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_anothers_dataset_answers_exactly_like_a_missing_one(self):
        ds, tok_a = self.mine()
        _, tok_b = self.mine(FIVE)
        theirs = self.raw_get(f"/api/datasets/{ds['id']}", tok_b)
        missing = self.raw_get("/api/datasets/ds_0123456789abcdef", tok_b)
        self.assertEqual(theirs[0], 404)
        self.assertEqual(theirs[1].replace(ds["id"].encode(), b"X"), missing[1].replace(b"ds_0123456789abcdef", b"X"))

    def test_mcp_cannot_reach_an_uploaded_dataset(self):
        ds, _ = self.mine()
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "ask_processguard",
                           "arguments": {"question": "Which scenario has the lowest EQI?", "dataset_id": ds["id"]}}}
        code, out, _ = self.s.req("POST", "/mcp", body, origin=None)
        text = json.dumps(out)
        self.assertNotIn(ds["sha256"], text)
        self.assertNotIn("R080", text)

    def test_concurrent_visitors_each_get_only_their_own_data(self):
        a, ta = self.mine(FOUR)
        b, tb = self.mine(FIVE)
        builtin_sha = catalog().content_sha256
        jobs = [(ta, a, AMMONIA), (tb, b, "Keep ammonia violations under 10 days and minimize aeration energy."),
                (ta, a, "Compare R080 and R140 on OCI."), (tb, b, "Compare P085 and P120 on aeration energy."),
                (None, None, "Compare all scenarios on EQI."), (None, None, AMMONIA)] * 2
        results, errors = [], []

        def go(tok, ds, text):
            try:
                body = {"text": text, "review_before_run": False, **({"dataset_id": ds["id"]} if ds else {})}
                code, r, h = self.s.req("POST", "/api/analyses", body, token=tok)
                assert code == 202, (code, r)
                t = tok or h["Set-Cookie"].split(";")[0].split("=", 1)[1]
                results.append((ds, self.s.finish(r["id"], t), t))
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))

        ts = [threading.Thread(target=go, args=j) for j in jobs]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errors, [])
        self.assertEqual(len(results), len(jobs))
        for ds, summ, tok in results:
            want = ds["sha256"] if ds else builtin_sha
            self.assertEqual(summ["catalog_sha256"], want, summ["text"])
            self.assertTrue(summ["state"].startswith("COMPLETED"), (summ["text"], summ["state"], summ["error"]))
            ids = {s["id"] for s in ds["scenarios"]} if ds else {"S075", "S100", "S125"}
            self.assertLessEqual(set(summ["request"]["scenario_ids"]), ids, summ["text"])
            claims = self.s.req("GET", f"/api/analyses/{summ['id']}/claims", token=tok)[1]["claims"]
            self.assertTrue(claims)
            srcs = {c["source_sha256"] for c in claims}
            if ds:
                self.assertEqual(srcs, {want}, summ["text"])
            else:
                self.assertFalse(srcs & {a["sha256"], b["sha256"]}, summ["text"])

    def test_same_file_same_question_two_visitors_share_no_model_answer(self):
        _, ta = self.mine()
        a = self.s.app.store.dataset_list(self.s.app.store.q("SELECT owner_hash FROM datasets")[0][0])[0]
        b, tb = self.mine()
        ids = []
        for tok, ds_id in ((ta, a["id"]), (tb, b["id"])):
            aid, _, _ = self.s.create(AMMONIA, token=tok, dataset_id=ds_id)
            self.s.wait(aid, tok, DONE)
            ids.append(aid)
        for aid in ids:
            calls = self.s.store.llm_calls(aid)
            self.assertTrue(calls)
            self.assertNotIn("cached", {c["status"] for c in calls})

    def test_an_upload_and_its_answers_are_absent_from_another_visitors_lists(self):
        ds, ta = self.mine()
        aid, _, _ = self.s.create(AMMONIA, token=ta, dataset_id=ds["id"])
        _, tb, _ = self.s.create("Compare all scenarios on EQI.")
        listed = self.s.req("GET", "/api/analyses?recent=50", token=tb)[1]["analyses"]
        self.assertNotIn(aid, [x["id"] for x in listed])
        self.assertEqual(self.s.req("GET", f"/api/analyses?ids={aid}", token=tb)[1]["analyses"], [])
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}/events?timeout=0.1", token=tb)[0], 404)
        self.assertEqual(self.s.req("GET", f"/api/analyses/{aid}/report?format=json", token=tb)[0], 404)


# ================================================================================ 2. spend caps under concurrency
WORKER = r'''
import sys, json
sys.path.insert(0, sys.argv[1])
from processguard.budget import Ledger, BudgetExceeded
lg = Ledger(sys.argv[2], deployment_cap_usd=5.0, upload_cap_usd=float(sys.argv[3]), upload_visitor_daily_usd=0.05)
ok = 0
for i in range(int(sys.argv[4])):
    try:
        lg.reserve(f"upload:p{sys.argv[5]}v{i % 7}", "explain", "m", "p", 0.01)
        ok += 1
    except BudgetExceeded:
        pass
print(json.dumps(ok))
'''


class ConcurrentSpend(unittest.TestCase):
    def ledger(self, path=None, total=1.0, daily=0.05):
        path = path or Path(tempfile.mkdtemp()) / "ledger.db"
        return Ledger(path, deployment_cap_usd=5.0, upload_cap_usd=total, upload_visitor_daily_usd=daily), path

    @staticmethod
    def hammer(fn, n):
        ok, barrier = [], threading.Barrier(n)

        def go(i):
            barrier.wait()
            try:
                fn(i)
                ok.append(i)
            except BudgetExceeded:
                pass
        ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        return len(ok)

    def test_one_visitor_racing_gets_exactly_its_daily_amount(self):
        lg, _ = self.ledger(daily=0.05)
        self.assertEqual(self.hammer(lambda i: lg.reserve("upload:one", "explain", "m", "p", 0.01), 40), 5)

    def test_many_visitors_racing_never_pass_the_upload_total(self):
        lg, _ = self.ledger(total=0.10, daily=0.05)
        self.assertEqual(self.hammer(lambda i: lg.reserve(f"upload:v{i}", "explain", "m", "p", 0.01), 60), 10)

    def test_two_ledger_objects_on_one_file_share_the_caps(self):
        a, path = self.ledger(total=0.10)
        b, _ = self.ledger(path, total=0.10)
        n = self.hammer(lambda i: (a if i % 2 else b).reserve(f"upload:v{i}", "explain", "m", "p", 0.01), 60)
        self.assertEqual(n, 10)

    def test_separate_processes_share_the_caps(self):
        _, path = self.ledger(total=0.20)
        procs = [subprocess.Popen([sys.executable, "-c", WORKER, str(ROOT), str(path), "0.20", "15", str(k)],
                                  stdout=subprocess.PIPE, text=True) for k in range(4)]
        total = sum(json.loads(p.communicate(timeout=120)[0]) for p in procs)
        self.assertEqual(total, 20)
        import sqlite3
        with sqlite3.connect(path) as c:
            spent = c.execute("SELECT SUM(reserved_usd) FROM usage WHERE run_tag LIKE 'upload:%'").fetchone()[0]
        self.assertAlmostEqual(spent, 0.20, places=9)

    def test_settling_frees_nothing_beyond_the_cap_and_failures_count(self):
        lg, _ = self.ledger(daily=0.05)
        rid = lg.reserve("upload:one", "explain", "m", "p", 0.04)
        lg.settle(rid, input_tokens=10, output_tokens=10, reasoning_tokens=0, cost_usd=0.001, cost_basis="test",
                  latency_ms=1.0, outcome="ok", http_status=200)
        lg.reserve("upload:one", "explain", "m", "p", 0.04)         # settled at 0.001, so 0.041 committed
        with self.assertRaises(BudgetExceeded):
            lg.reserve("upload:one", "explain", "m", "p", 0.01)

    def test_uploads_cannot_use_up_the_demo_budget(self):
        lg, _ = self.ledger(total=0.30, daily=0.30)
        self.hammer(lambda i: lg.reserve(f"upload:v{i % 3}", "explain", "m", "p", 0.05), 40)
        with self.assertRaises(BudgetExceeded):
            lg.reserve("upload:new", "explain", "m", "p", 0.01)
        lg.reserve("app", "explain", "m", "p", 4.60)                 # 5.00 deployment cap minus 0.30 of uploads

    def test_upload_tags_are_only_the_prefix(self):
        lg, _ = self.ledger(total=0.01, daily=0.01)
        lg.reserve("upload:a", "explain", "m", "p", 0.01)
        lg.reserve("uploader", "explain", "m", "p", 0.50)            # not an upload tag
        lg.reserve("app-upload:x", "explain", "m", "p", 0.50)


# ================================================================================ 3. metric and unit compatibility
ALLOWED = [m for m in METRICS if not METRICS[m].derived and m in CATALOG_METRIC_IDS]


def with_metric(mid, unit, value=None):
    d = doc()
    if mid not in METRICS:   # an unknown metric: a plain number
        d["units"][mid] = unit
        for cell in d["values"].values():
            cell[mid] = 1.0
        return enc(d)
    d["units"][mid] = unit
    for k, cell in d["values"].items():
        cell[mid] = value if value is not None else (0.5 if METRICS[mid].kind != "violation_events" else 3)
    if mid.startswith("viol_") and mid.rsplit("_", 1)[1] not in d["effluent_limits_g_m3"]:
        d["effluent_limits_g_m3"][mid.rsplit("_", 1)[1]] = 10.0
    return enc(d)


class Units(unittest.TestCase):
    def code(self, raw):
        try:
            upload.load(raw)
            return None
        except upload.UploadError as e:
            return e.code

    def test_every_metric_takes_exactly_its_registry_unit(self):
        for mid in ALLOWED:
            want = METRICS[mid].unit or "dimensionless"
            self.assertIsNone(self.code(with_metric(mid, want)), mid)
            for wrong in (want.upper() if want.upper() != want else want.lower(), want + " ", "", "kWh/day",
                          "mg/L", "g/m3" if want != "g/m3" else "mg/l"):
                if wrong == want or (not METRICS[mid].unit and wrong == ""):
                    continue
                self.assertEqual(self.code(with_metric(mid, wrong)), "UNIT_MISMATCH", (mid, wrong))

    def test_derived_and_unknown_metrics_are_refused(self):
        for mid in [m for m in METRICS if METRICS[m].derived] + ["phosphorus", "fw_mean_TP"]:
            self.assertEqual(self.code(with_metric(mid, "kWh/d")), "UNKNOWN_METRIC", mid)

    def test_values_are_never_converted_or_coerced(self):
        d = doc()
        d["values"]["R080/A"]["AE"] = "3.2 MWh/d"
        self.assertIsNotNone(self.code(enc(d)))
        norm, _ = upload.load(FOUR)
        self.assertEqual(norm["values"]["R080/A"]["AE"], json.loads(FOUR)["values"]["R080/A"]["AE"])

    def test_kind_ranges(self):
        span = doc()["evaluation_window_d"]["span_d"]
        self.assertEqual(self.code(with_metric("viol_days_SNH", "d", span + 0.01)), "OUT_OF_RANGE")
        self.assertIsNone(self.code(with_metric("viol_days_SNH", "d", span)))
        self.assertEqual(self.code(with_metric("viol_pct_TSS", "%", 100.5)), "OUT_OF_RANGE")
        self.assertEqual(self.code(with_metric("viol_events_TSS", "events", 2.5)), "OUT_OF_RANGE")
        self.assertEqual(self.code(with_metric("fw_mean_SNH", "g/m3", -0.1)), "OUT_OF_RANGE")
        self.assertEqual(self.code(with_metric("AE", "kWh/d", -1.0)), "OUT_OF_RANGE")

    def test_limits_basis_needs_every_violation_component_at_its_bsm2_value(self):
        d = doc()
        d["effluent_limits_g_m3"]["BOD5"] = 10.0          # a limit for a component with no violation metrics
        self.assertEqual(upload.load(enc(d))[0]["limits_basis"], "declared")
        d = doc()
        d["effluent_limits_g_m3"]["TSS"] = 30.000001
        self.assertEqual(upload.load(enc(d))[0]["limits_basis"], "declared")
        self.assertEqual(upload.load(FOUR)[0]["limits_basis"], "bsm2")

    def explanation_check(self, raw, text):
        store, orch, aid = run_upload(raw, AMMONIA)
        res = orch._analysis(aid)
        with dataset_context.use(orch.info, orch.ids):
            return [f["code"] for f in Verifier(res.claims, res.outcome, res.request, orch.cat).v9(None, [], text)]

    def test_declared_limits_are_never_called_the_bsm2_limits(self):
        d = doc()
        d["effluent_limits_g_m3"]["SNH"] = 2.0
        claim = "Only R140 stays under the BSM2 limit for ammonia."
        self.assertIn("FORBIDDEN_TERM", self.explanation_check(enc(d), claim))
        self.assertNotIn("FORBIDDEN_TERM", self.explanation_check(FOUR, claim))
        self.assertNotIn("FORBIDDEN_TERM", self.explanation_check(enc(d), "EQI is the BSM2 effluent quality index."))

    def test_built_in_verifier_is_unchanged_by_the_new_rule(self):
        from processguard.server.orchestrator import Orchestrator
        from processguard.server.store import Store
        store = Store(":memory:")
        o = Orchestrator(store, catalog(), approves=_m2.simulated_user.KIND)
        aid = o.create(AMMONIA, None, False, no_cache=True)
        o.run(aid)
        confirm_as_read(o, aid)
        res = o._analysis(aid)
        f = Verifier(res.claims, res.outcome, res.request, catalog()).v9(None, [], "S125 meets the BSM2 limit.")
        self.assertEqual(f, [])

    def test_clarification_options_are_limited_to_the_files_metrics(self):
        # Sprint Dec 21: "rank ... on aeration energy" is now answered (ranked lower-is-better), so the question
        # that still needs a clarification names no quantity
        store, orch, aid = run_upload(FOUR, "Rank R080, R095 and R110.")
        clar = json.loads(store.get(aid)["interpreted_json"])["clarifications"]
        opts = {o for c in clar for o in c.get("options", [])}
        self.assertTrue(opts)
        self.assertFalse({o for o in opts if o in METRICS} - set(json.loads(FOUR)["units"]) -
                         {m for m in METRICS if METRICS[m].derived})

    def test_question_metrics_outside_the_file_are_declined_not_guessed(self):
        norm, sha, cat, info, ids = build(FIVE)
        # Not covered here: "95th percentile of ammonia under 5 g/m3" is read as the flow-weighted mean by the
        # rules-only grammar, for the built-in runs as much as for uploads (a known gap, reported Dec 19).
        for text, mid in (("Keep BOD5 violations under 3 days.", "viol_days_BOD5"),
                          ("Keep the p95 of effluent TSS under 20 g/m3 and minimize EQI.", "p95_TSS"),
                          ("Keep BOD5 effluent mean under 10 g/m3.", "fw_mean_BOD5")):
            store, orch, aid = run_upload(FIVE, text)
            a = store.get(aid)
            req = json.loads(a["request_json"] or "null")
            if req is not None:
                self.assertNotIn(mid, [c["metric"] for c in req["constraints"]], text)
            self.assertIn(a["state"], ("REJECTED_UNSUPPORTED", "AWAITING_CLARIFICATION", "COMPLETED",
                                       "COMPLETED_FALLBACK"), text)
            if a["state"].startswith("COMPLETED"):
                self.assertTrue(req["unsupported"], text)


if __name__ == "__main__":
    unittest.main()


# ================================================================================ the challenge runner (on stand-in items)
class ChallengeRunner(unittest.TestCase):
    """Runs the challenge runner's per-item code on stand-in questions (not the challenge set, which stays unrun
    until it is frozen), so the one real run does not discover a runner bug."""

    def test_runner_scores_request_and_answer(self):
        sys.path.insert(0, str(ROOT / "evals" / "byo"))
        sys.path.insert(0, str(ROOT / "evals" / "m4"))
        sys.path.insert(0, str(ROOT / "evals"))
        import expected_answers
        import run_challenge
        import scoring
        from processguard.providers import MockProvider
        four = ["R080", "R095", "R110", "R140"]
        item = {"id": "T1", "category": "supported", "dataset": "sweep_four_levels.json", "text": AMMONIA,
                "forbid_values": [],
                "accept": [{"state": "COMPLETED", "constraints": [["viol_days_SNH", "<=", 5]], "objective": "AE",
                            "config_id": "ref_1min", "scenario_ids": four, "priority_order": [], "unsupported": []}]}
        data = json.loads(FOUR)
        exp = {"T1": {"0": expected_answers.expect(data, item["accept"][0])}}
        self.assertEqual(exp["T1"]["0"]["best"], "R140")
        rec = run_challenge.run_one(item, MockProvider())
        s = scoring.score_item(item, rec)
        ok, errs = run_challenge.answer_score(item, rec, exp)
        self.assertTrue(s["ok"], s["errors"])
        self.assertTrue(ok, errs)
        self.assertEqual(rec.get("untraced"), [])
        wrong = {"T1": {"0": {**exp["T1"]["0"], "best": "R110"}}}
        self.assertFalse(run_challenge.answer_score(item, rec, wrong)[0])

    def test_extra_checks(self):
        sys.path.insert(0, str(ROOT / "evals" / "byo"))
        import run_challenge
        item = {"id": "T2", "accept": [{"state": "COMPLETED"}],
                "checks": {"complete_ranking": True, "never_metrics": ["fw_mean_SNH"],
                           "unsupported_span_contains": {"OUT_OF_DOMAIN": "percentile"}}}
        exp = {"T2": {"0": {"order": ["R095", "R110"]}}}
        good = {"executed": True, "outcome": {"comparison": {"order": ["R095", "R110"]}},
                "request": {"constraints": [], "objective": {"metric": "AE"},
                            "unsupported": [{"code": "OUT_OF_DOMAIN", "source_span": "95th percentile of ammonia"}]}}
        self.assertEqual(run_challenge.extra_checks(item, good, exp), [])
        bad = {"executed": True, "outcome": {"comparison": {"order": ["R110", "R095"]}},
               "request": {"constraints": [{"metric": "fw_mean_SNH"}], "objective": None, "unsupported": []}}
        self.assertEqual(len(run_challenge.extra_checks(item, bad, exp)), 3)

    def test_disclosure_unit_and_matrix_checks(self):
        sys.path.insert(0, str(ROOT / "evals" / "byo"))
        import run_challenge
        item = {"id": "T3", "accept": [{"state": "COMPLETED"}],
                "checks": {"disclose_absent": "percentile", "named_unit_error": True, "constraint_matrix": True}}
        exp = {"T3": {"0": {"matrix": {"R095": ["FAIL", "PASS"], "R110": ["PASS", "PASS"]}}}}
        good = {"executed": False, "final_report_md": "The file holds no 95th percentile of ammonia.",
                "clarifications": [{"pending": {"kind": "unit"}}], "validator_codes": [],
                "constraint_verdicts": {"R095/0": "FAIL", "R095/1": "PASS", "R110/0": "PASS", "R110/1": "PASS"}}
        self.assertEqual(run_challenge.extra_checks(item, good, exp), [])
        bad = {"executed": False, "final_report_md": "The 95th percentile is 2.1 g/m3.", "clarifications": [],
               "validator_codes": [], "constraint_verdicts": {"R095/0": "FAIL", "R110/0": "PASS", "R110/1": "PASS"}}
        self.assertEqual(len(run_challenge.extra_checks(item, bad, exp)), 3)

    def test_runner_refuses_without_a_freeze(self):
        r = subprocess.run([sys.executable, str(ROOT / "evals" / "byo" / "run_challenge.py"), "--provider", "mock"],
                           capture_output=True, text=True, cwd=ROOT)
        if (ROOT / "evals" / "byo" / "FREEZE.json").exists():
            self.skipTest("the set is frozen")
        self.assertEqual(r.returncode, 2)
        self.assertIn("not frozen", r.stdout)
