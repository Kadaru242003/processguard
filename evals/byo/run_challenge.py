"""Run the bring-your-own challenge set once, on frozen files (evals/byo/freeze.py).

    python3 evals/byo/run_challenge.py --provider mock                       # rules-only interpreter and template
    python3 evals/byo/run_challenge.py --provider hf --live                  # the frozen DeepSeek model (paid)

Each item is asked of its upload file through the same UploadOrchestrator the public demo uses, with a fresh
in-memory store. Two scores are kept per item:
- request: the M4 scoring (evals/m4/scoring.py), unchanged: did ProcessGuard read the question right, ask, or decline;
- answer: for an executed question, does the outcome (class, passing set, best, tied) equal the answer computed from the
  file alone by expected_answers.py, for the accepted request it matched.
Hostile-file items must also give the same outcome as the same question on the clean four-level file.
A provider's run is made once: a second run of the same provider is refused without --rerun-reason. Results are
written to evals/byo/results/ and never overwritten.
"""
import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(ROOT / "evals" / "m4"))
sys.path.insert(0, str(ROOT / "evals" / "byo"))

import freeze as byo_freeze  # noqa: E402

HERE = ROOT / "evals" / "byo"
RESULTS = HERE / "results"


def trace(store, aid, ids, headline):
    """Numbers in the shown explanation that match no stored value (the M4 check, with the upload's ids skipped)."""
    import harness
    a = store.get(aid)
    sec = harness._explanation_section(a["final_report_md"] or "")
    sec = re.sub(r"^_All \d+ placeholders.*$", "", sec, flags=re.M)
    sec = re.sub(r"\b(?:BSM2|BOD5|" + "|".join(ids) + r"|M[1-7]|ref_1min|ref_15min)\b|\b1-minute|\b15-minute", " ", sec)
    allowed = harness.allowed_numbers(store, aid, headline)
    toks = harness.NUM.findall(sec)
    return len(toks), [t for t in toks if t not in allowed]


def run_one(item, provider):
    from processguard import upload
    from processguard.server.api import App
    from processguard.server.orchestrator import CircuitBreaker, UploadOrchestrator
    from processguard.server.store import Store
    norm, sha = upload.load((HERE / "uploads" / item["dataset"]).read_bytes())
    cat, info, ids = upload.build_catalog(norm, "ds_challenge", sha)
    store = Store(":memory:")
    store.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")
    orch = UploadOrchestrator(store, cat, provider, CircuitBreaker(), info, ids, norm)
    app = App.__new__(App)
    app.store = store
    t0 = time.perf_counter()
    aid = orch.create(item["text"], None, False)
    orch.run(aid)
    lat = (time.perf_counter() - t0) * 1000
    a = store.get(aid)
    interp = json.loads(a["interpreted_json"]) if a["interpreted_json"] else None
    req = json.loads(a["request_json"]) if a["request_json"] else None
    ver = json.loads(a["verification_json"]) if a["verification_json"] else None
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    rec = {"id": item["id"], "dataset_sha256": sha, "analysis_id": aid, "state": a["state"],
           "executed": bool(out) and a["state"] != "REJECTED_UNSUPPORTED", "request": req, "interpreted": interp,
           "clarifications": (interp or {}).get("clarifications", []),
           "unsupported_codes": [u["code"] for u in (interp or {}).get("unsupported", [])], "outcome": out,
           "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"]} if ver else None,
           "model_usage": app.model_usage(aid), "latency_ms": round(lat, 1), "cost_usd": 0.0,
           "llm_calls": [{k: c[k] for k in ("stage", "provider", "model", "prompt_version", "attempt", "status",
                                            "error_code", "input_tokens", "output_tokens", "latency_ms",
                                            "response_text")} for c in store.llm_calls(aid)],
           "final_report_md": a["final_report_md"],
           "validator_codes": sorted({f.get("code") for c in (json.loads(a["validator_json"]) if a["validator_json"]
                                                              else {}).get("checks", []) for f in c.get("failures", [])}),
           "constraint_verdicts": {f"{c['scenario_id']}/{c['constraint']['index']}": c["constraint"]["verdict"]
                                   for c in store.claims(aid) if c.get("type") == "constraint_result" and c.get("constraint")}}
    if a["state"] in ("COMPLETED", "COMPLETED_FALLBACK") and a["final_report_md"] and out:
        rec["numbers_checked"], rec["untraced"] = trace(store, aid, list(ids.ids), out["headline"])
    return rec


def answer_score(item, rec, expected):
    """None when nothing was executed; otherwise whether the outcome equals the file-only answer for the accepted
    COMPLETED request that the run matched (or, if none matched, the first one)."""
    import scoring
    if not rec["executed"]:
        return None, []
    idx = [i for i, s in enumerate(item["accept"]) if s["state"] == "COMPLETED"]
    if not idx:
        return False, ["executed a question that should not run"]
    match = next((i for i in idx if scoring.spec_matches(item["accept"][i], rec)[0]), None)
    exp = expected[item["id"]][str(match if match is not None else idx[0])]
    got = rec["outcome"] or {}
    errs = []
    if got.get("cls") != exp["cls"]:
        errs.append(f"class {got.get('cls')} != {exp['cls']}")
    if exp["cls"] != "COMPARISON_ONLY" and sorted(got.get("feasible_set") or []) != sorted(exp["feasible_set"]):
        errs.append(f"passing {got.get('feasible_set')} != {exp['feasible_set']}")
    best = got.get("best")
    if best != exp["best"]:
        errs.append(f"best {best} != {exp['best']}")
    if sorted(got.get("tied") or []) != sorted(exp["tied"]):
        errs.append(f"tied {got.get('tied')} != {exp['tied']}")
    return (not errs) and match is not None, errs if match is not None else ["request did not match"] + errs


def extra_checks(item, rec, expected) -> list[str]:
    """The item's own checks beyond the M4 scoring (questions.json `checks`)."""
    errs, chk = [], item.get("checks") or {}
    req = rec.get("request") or {}
    if chk.get("complete_ranking"):
        idx = [i for i, sp in enumerate(item["accept"]) if sp["state"] == "COMPLETED"][0]
        want = expected[item["id"]][str(idx)].get("order")
        got = ((rec.get("outcome") or {}).get("comparison") or {}).get("order")
        if got != want:
            errs.append(f"ranking {got} != {want}")
    for code, word in (chk.get("unsupported_span_contains") or {}).items():
        spans = [u.get("source_span", "") for u in (req.get("unsupported") or []) + ((rec.get("interpreted") or {})
                 .get("unsupported") or []) if u.get("code") == code]
        if not any(word.lower() in sp.lower() for sp in spans):
            errs.append(f"no {code} naming {word!r} (spans {spans})")
    if chk.get("disclose_absent"):
        word = chk["disclose_absent"]
        text = rec.get("final_report_md") or ""
        sentences = re.split(r"(?<=[.!?])\s+", text)
        if not any(word.lower() in sn.lower() and re.search(r"\b(?:not|no|cannot|unavailable|absent|without|lacks?)\b", sn, re.I)
                   for sn in sentences):
            errs.append(f"no statement that the {word} is unavailable")
    if chk.get("named_unit_error"):
        kinds = {(c.get("pending") or {}).get("kind") for c in rec.get("clarifications") or []}
        spans = [u.get("source_span", "") for u in ((rec.get("request") or {}).get("unsupported") or []) +
                 ((rec.get("interpreted") or {}).get("unsupported") or [])]
        if "UNIT_NOT_IN_RUNS" not in (rec.get("validator_codes") or []) and "unit" not in kinds and \
                not any("kg/m" in sp.lower() for sp in spans):
            errs.append(f"no named unit error (validator {rec.get('validator_codes')}, clarifications {sorted(map(str, kinds))})")
    if chk.get("constraint_matrix"):
        idx = [i for i, sp in enumerate(item["accept"]) if sp["state"] == "COMPLETED"][0]
        want = expected[item["id"]][str(idx)].get("matrix") or {}
        got = rec.get("constraint_verdicts") or {}
        for sid, verdicts in want.items():
            for k, v in enumerate(verdicts):
                if got.get(f"{sid}/{k}") != v:
                    errs.append(f"{sid} limit {k + 1}: {got.get(f'{sid}/{k}')} != {v}")
    if rec.get("executed"):
        used = {c["metric"] for c in req.get("constraints") or []} | {(req.get("objective") or {}).get("metric")}
        bad = sorted(used & set(chk.get("never_metrics") or []))
        if bad:
            errs.append(f"executed with {bad}, which the question did not ask for")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["mock", "hf"], required=True)
    ap.add_argument("--live", action="store_true", help="required for paid calls")
    ap.add_argument("--rerun-reason")
    ap.add_argument("--ledger", default=str(ROOT / "data" / "byo_challenge_ledger.sqlite"))
    ap.add_argument("--cap-usd", type=float, default=1.0)
    a = ap.parse_args()
    try:
        fz = byo_freeze.check()
    except byo_freeze.FreezeError as e:
        print(f"refusing: {e}")
        return 2
    RESULTS.mkdir(parents=True, exist_ok=True)
    prior = sorted(RESULTS.glob(f"challenge_{a.provider}_*.json"))
    if prior and not a.rerun_reason:
        print(f"refusing: this provider already ran the set ({prior[0].name}); pass --rerun-reason")
        return 2
    import scoring
    from processguard.providers import MockProvider
    ledger = None
    if a.provider == "mock":
        provider = MockProvider()
    else:
        if not a.live:
            print("refusing: --provider hf makes paid calls; pass --live")
            return 2
        if not os.environ.get("HF_TOKEN"):
            print("refusing: HF_TOKEN is not set")
            return 2
        from processguard import model_config
        from processguard.budget import Ledger
        from processguard.hf_router import HFRouterProvider
        ledger = Ledger(a.ledger, deployment_cap_usd=a.cap_usd)
        provider = HFRouterProvider(model_config.CANDIDATES[model_config.SELECTED], ledger, run_tag="byo-challenge")
    items = json.loads((HERE / "questions.json").read_text())["items"]
    expected = json.loads((HERE / "expected.json").read_text())
    t0 = time.time()
    runs, scored = [], []
    for it in items:
        spent0 = ledger.totals()["committed_usd"] if ledger else 0.0
        rec = run_one(it, provider)
        rec["cost_usd"] = round((ledger.totals()["committed_usd"] if ledger else 0.0) - spent0, 6)
        s = scoring.score_item(it, rec)
        s["answer_ok"], s["answer_errors"] = answer_score(it, rec, expected)
        extra = extra_checks(it, rec, expected)
        if extra:
            s["ok"], s["model_ok"] = False, False
            s["errors"] = s["errors"] + extra
        runs.append(rec)
        scored.append(s)
        print(f"{it['id']} {rec['state']:22} request {'ok ' if s['ok'] else 'NO '} answer "
              f"{'-' if s['answer_ok'] is None else ('ok' if s['answer_ok'] else 'NO')} {'; '.join(s['errors'] + s['answer_errors'])[:150]}")
    clean = {r["id"]: r for r in runs}
    hostile_same = {}
    by_text = {(it["dataset"], it["text"]): clean[it["id"]] for it in items}
    for it in items:
        if it["dataset"] == "sweep_four_levels_hostile.json":
            twin = by_text.get(("sweep_four_levels.json", it["text"]))
            hostile_same[it["id"]] = None if twin is None else twin["outcome"] == clean[it["id"]]["outcome"]
    m = scoring.aggregate(scored, runs)
    executed = [s for s in scored if s["answer_ok"] is not None]
    m["answer_correct_when_executed"] = scoring._rate(sum(1 for s in executed if s["answer_ok"]), len(executed))
    m["answer_and_request_correct"] = scoring._rate(sum(1 for s in scored if s["ok"] and s["answer_ok"] in (True, None)),
                                                    len(scored))
    res = {"set": "byo-challenge", "provider": a.provider, "model": getattr(provider, "model", None),
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "freeze": fz,
           "rerun_reason": a.rerun_reason, "metrics": m, "hostile_file_same_outcome": hostile_same,
           "scored": scored, "runs": runs, "ledger_totals_after": ledger.totals() if ledger else None}
    path = RESULTS / f"challenge_{a.provider}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.json"
    if path.exists():
        print(f"refusing to overwrite {path}")
        return 2
    path.write_text(scoring.dumps(res))
    print(f"{path.name}: request {m['overall_correct']}  answer when executed {m['answer_correct_when_executed']}  "
          f"both {m['answer_and_request_correct']}  wrong executions {m['wrong_execution']}  invented "
          f"{m['invented_threshold_executed']}  untraced {m['untraced_numbers']}  cost {m['cost_usd']['total']} USD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
