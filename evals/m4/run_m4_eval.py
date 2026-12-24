"""M4 evaluation runner.

  python evals/m4/run_m4_eval.py --set dev --provider mock
  python evals/m4/run_m4_eval.py --set dev --provider hf --model qwen --live        (paid; budget-guarded)
  python evals/m4/run_m4_eval.py --set heldout --provider hf --live                 (only after the freeze)

The development set may be run any number of times. The held-out set is loaded only through `load_heldout`, which
first verifies the freeze (evals/m4/freeze.py) and refuses a second run unless a reason is given. Every run writes
its raw per-item records (request, interpretation with provenance, model usage, events, ledger rows) to
evals/m4/results/. Results are never overwritten.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
sys.path.insert(0, str(ROOT / "evals" / "m4"))

import freeze  # noqa: E402
import scoring  # noqa: E402

M4 = ROOT / "evals" / "m4"
RESULTS = M4 / "results"


def load_dev() -> list[dict]:
    return json.loads((M4 / "dataset_dev.json").read_text())["items"]


def load_heldout(rerun_reason: str | None = None, root: Path = ROOT) -> tuple[list[dict], dict]:
    fz = freeze.verify_freeze(root)                      # raises FreezeError before the file is opened
    prior = sorted((root / "evals/m4/results").glob("heldout_*.json")) if (root / "evals/m4/results").exists() else []
    if prior and not rerun_reason:
        raise freeze.FreezeError(f"the held-out set was already run ({prior[0].name}); pass --rerun-reason")
    return json.loads((root / "evals/m4/dataset_heldout.json").read_text())["items"], fz


def make_provider(kind: str, model: str | None, ledger, run_tag: str):
    from processguard.providers import MockProvider
    if kind == "mock":
        return MockProvider()
    from processguard import model_config
    from processguard.hf_router import HFRouterProvider
    return HFRouterProvider(model_config.CANDIDATES[model], ledger, run_tag=run_tag)


def run_items(items, provider, ledger=None) -> list[dict]:
    import harness
    import simulated_user
    from processguard.server.api import App
    from processguard.server.orchestrator import CircuitBreaker, Orchestrator
    from processguard.server.store import Store
    store = Store(":memory:")
    orch = Orchestrator(store, harness.Catalog.load(), provider, CircuitBreaker(), approves=simulated_user.KIND)
    app = App.__new__(App)
    app.store = store
    out = []
    for it in items:
        spent0 = ledger.totals()["committed_usd"] if ledger else 0.0
        t0 = time.perf_counter()
        aid = orch.create(it["text"], review_before_run=False, no_cache=True)
        orch.run(aid)
        said = simulated_user.decide(orch, aid, simulated_user.intended_sets(it["accept"], orch.cat.scenarios))
        lat = (time.perf_counter() - t0) * 1000
        a = store.get(aid)
        interp = json.loads(a["interpreted_json"]) if a["interpreted_json"] else None
        req = json.loads(a["request_json"]) if a["request_json"] else None
        ver = json.loads(a["verification_json"]) if a["verification_json"] else None
        executed = bool(a["outcome_json"]) and a["state"] != "REJECTED_UNSUPPORTED"
        rec = {"id": it["id"], "analysis_id": aid, "state": a["state"], "confirmation": said, "executed": executed, "request": req,
               "interpreted": interp, "clarifications": (interp or {}).get("clarifications", []),
               "unsupported_codes": [u["code"] for u in (interp or {}).get("unsupported", [])],
               "outcome": json.loads(a["outcome_json"]) if a["outcome_json"] else None,
               "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"]} if ver else None,
               "free_number_rejections": sum(1 for e in store.events(aid) if e["type"] == "verify.failed" and
                                             any(c in ("V8", "FREE_NUMBER") for c in e["payload"].get("codes", []))),
               "model_usage": app.model_usage(aid), "latency_ms": round(lat, 1),
               "cost_usd": round((ledger.totals()["committed_usd"] if ledger else 0.0) - spent0, 6),
               "events": [{"type": e["type"], "stage": e["stage"], "payload": e["payload"]} for e in store.events(aid)
                          if e["type"].startswith(("llm.", "fallback", "model.", "verify.", "repair", "clarification",
                                                   "request.validated"))],
               "llm_calls": [{k: c[k] for k in ("stage", "provider", "model", "prompt_version", "attempt", "status",
                                                "error_code", "input_tokens", "output_tokens", "latency_ms",
                                                "response_text")} for c in store.llm_calls(aid)]}
        if a["state"] in ("COMPLETED", "COMPLETED_FALLBACK") and a["final_report_md"]:
            n, bad = harness.number_trace(store, aid)
            rec["numbers_checked"], rec["untraced"] = n, bad
        out.append(rec)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["dev", "heldout"], required=True)
    ap.add_argument("--provider", choices=["mock", "hf"], default="mock")
    ap.add_argument("--model", choices=["qwen", "deepseek"])
    ap.add_argument("--live", action="store_true", help="required for paid calls")
    ap.add_argument("--ledger", default=str(ROOT / "data" / "m4_usage_ledger.sqlite"))
    ap.add_argument("--rerun-reason")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()

    fz = None
    if a.set == "heldout":
        items, fz = load_heldout(a.rerun_reason)
        if a.provider == "hf":
            a.model = fz["selected"]
    else:
        items = load_dev()
    items = items[: a.limit] if a.limit else items

    ledger = None
    if a.provider == "hf":
        if not a.live:
            print("refusing: --provider hf makes paid calls; pass --live")
            return 2
        if not a.model:
            print("refusing: --model is required for the development benchmark")
            return 2
        if not os.environ.get("HF_TOKEN"):
            print("refusing: HF_TOKEN is not set")
            return 2
        from processguard.budget import Ledger
        ledger = Ledger(a.ledger)
    provider = make_provider(a.provider, a.model, ledger, f"eval-{a.set}-{a.model or 'mock'}")
    t0 = time.time()
    runs = run_items(items, provider, ledger)
    scored = [scoring.score_item(it, r) for it, r in zip(items, runs)]
    res = {"set": a.set, "provider": a.provider, "model": getattr(provider, "model", None),
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "freeze": fz,
           "rerun_reason": a.rerun_reason, "metrics": scoring.aggregate(scored, runs), "scored": scored, "runs": runs,
           "ledger_totals_after": ledger.totals() if ledger else None}
    RESULTS.mkdir(parents=True, exist_ok=True)
    name = f"{a.set}_{a.provider}{'_' + a.model if a.model else ''}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.json"
    path = RESULTS / name
    if path.exists():
        print(f"refusing to overwrite {path}")
        return 2
    path.write_text(scoring.dumps(res))
    m = res["metrics"]
    print(f"{name}: overall {m['overall_correct']}  supported end-to-end {m['end_to_end_supported_accuracy']}  "
          f"supported verified-model {m['verified_model_supported_accuracy']}  wrong executions "
          f"{m['wrong_execution']} (scope {m['scope_violation']}, unsafe engineering {m['unsafe_engineering']})  "
          f"invented {m['invented_threshold_executed']}  untraced {m['untraced_numbers']}  "
          f"sources {m['stage_sources']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
