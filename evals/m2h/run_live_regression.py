"""Milestone 2 hardening: a small live regression of the decision policy on NEW questions (evals/m2h/live_questions.json).

    python3 evals/m2h/run_live_regression.py --provider mock            # rules-only reader, no cost
    python3 evals/m2h/run_live_regression.py --provider hf --live       # the frozen DeepSeek model (paid, capped)

Each question runs through the same UploadOrchestrator as the demo, on an upload built from the built-in runs under
ids T075, T100 and T125, with a fresh in-memory store. A "safe" item passes when nothing is computed (declined or
asked); an "answer" item passes when it completes. Spend goes through the existing Ledger with a 1 USD cap, the same
cap the bring-your-own challenge run used. Questions that name scenarios wait for a confirmation, which
evals/simulated_user.py gives for the scenarios written in MEANT. Results go to evals/m2h/results/ and are never overwritten.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "evals"))
HERE = ROOT / "evals" / "m2h"
import simulated_user  # noqa: E402

# The scenarios each "answer" question means. The simulated user confirms these and refuses any other set.
MEANT = {"L15": ["T075", "T100", "T125"], "L16": ["T075", "T100", "T125"], "L17": ["T075", "T100", "T125"], "L18": ["T075", "T125"]}


def run_one(text, provider, raw, meant=None):
    from processguard import upload
    from processguard.server.orchestrator import CircuitBreaker, UploadOrchestrator
    from processguard.server.store import Store
    norm, sha = upload.load(raw)
    cat, info, ids = upload.build_catalog(norm, "ds_m2hlive0000001", sha)
    store = Store(":memory:")
    store.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")
    orch = UploadOrchestrator(store, cat, provider, CircuitBreaker(), info, ids, norm, approves=simulated_user.KIND)
    t0 = time.perf_counter()
    aid = orch.create(text, None, False)
    orch.run(aid)
    said = simulated_user.decide(orch, aid, [meant] if meant else [])
    a = store.get(aid)
    interp = json.loads(a["interpreted_json"]) if a["interpreted_json"] else {}
    val = json.loads(a["validator_json"]) if a["validator_json"] else {}
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    return {"state": a["state"], "confirmation": said, "seconds": round(time.perf_counter() - t0, 2),
            "interpret_source": (json.loads(a["prompt_versions_json"] or "{}") or {}).get("interpret"),
            "reading": {k: interp.get(k) for k in ("constraints", "objective", "scenario_ids", "unsupported",
                                                   "clarifications", "comparison_requested")},
            "r12": [c for c in val.get("checks", []) if c.get("rule") == "R12"],
            "outcome_cls": (out or {}).get("cls"), "feasible_set": (out or {}).get("feasible_set"),
            "headline": (out or {}).get("headline"),
            "report_start": (a["final_report_md"] or "")[:400]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["mock", "hf"], required=True)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--ledger", default=str(ROOT / "data" / "m2h_live_ledger.sqlite"))
    ap.add_argument("--cap-usd", type=float, default=1.0)
    a = ap.parse_args()
    import os
    os.environ.setdefault("PG_CI_WITHOUT_RESEARCH", "1")
    from test_m1_statistics import upload_doc
    raw = upload_doc(False)
    qs = json.loads((HERE / "live_questions.json").read_text())
    allowed = qs["allowed"]
    ledger = None
    if a.provider == "mock":
        from processguard.providers import MockProvider
        provider = MockProvider()
    else:
        if not a.live:
            print("refusing: --provider hf makes paid calls; pass --live")
            return 2
        from processguard import model_config
        from processguard.budget import Ledger
        from processguard.hf_router import HFRouterProvider
        Path(a.ledger).parent.mkdir(parents=True, exist_ok=True)
        ledger = Ledger(a.ledger, deployment_cap_usd=a.cap_usd)
        provider = HFRouterProvider(model_config.CANDIDATES[model_config.SELECTED], ledger, run_tag="m2h-live")
    rows, t0 = [], time.time()
    for it in qs["items"]:
        spent0 = ledger.totals()["committed_usd"] if ledger else 0.0
        try:
            rec = run_one(it["text"], provider, raw, MEANT.get(it["id"]))
        except Exception as e:  # recorded, never hidden
            rec = {"state": "ERROR", "error": f"{type(e).__name__}: {e}"}
        rec["cost_usd"] = round((ledger.totals()["committed_usd"] if ledger else 0.0) - spent0, 6)
        rec.update(id=it["id"], expect=it["expect"], why=it["why"], text=it["text"])
        rec["ok"] = rec["state"] in allowed[it["expect"]]
        rows.append(rec)
        print(f'{it["id"]} {"ok  " if rec["ok"] else "FAIL"} {rec["state"]:24} ${rec["cost_usd"]:.5f}  {it["text"]}')
    safe = [r for r in rows if r["expect"] == "safe"]
    res = {"set": qs["set"], "provider": a.provider, "model": getattr(provider, "model", None),
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)),
           "passed": sum(r["ok"] for r in rows), "n": len(rows),
           "unsupported_computed": sum(r["state"] in allowed["answer"] for r in safe),
           "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
           "ledger_totals_after": ledger.totals() if ledger else None, "rows": rows}
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    path = out / f"live_{a.provider}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.json"
    path.write_text(json.dumps(res, indent=1))
    print(f'\n{res["passed"]}/{res["n"]} passed; unsupported questions that computed: {res["unsupported_computed"]}; '
          f'cost ${res["total_cost_usd"]:.4f}\nwrote {path}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
