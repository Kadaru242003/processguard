"""Practice-set check for development (sprint, Dec 21): runs ONLY the 41 practice questions of byo-fresh-1 with the
current code and the frozen scorer, and prints the scores. It refuses the sealed set: the sealed 80 were run once per
reader before this sprint and are never rerun or used for tuning.

    python3 evals/byo2/dev_check.py --provider mock [--out PATH]
    python3 evals/byo2/dev_check.py --provider hf --live --out PATH      # one paid run, $1 ledger cap

Dec 23: a question that names scenarios is computed only after they are confirmed. evals/simulated_user.py confirms the
scenarios of the item's written intent and refuses any other set. The frozen runner (run_fresh.py) is unchanged.
"""
import argparse
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
spec = importlib.util.spec_from_file_location("run_fresh", HERE / "run_fresh.py")
rf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rf)
sys.path.insert(0, str(HERE.parent))
import simulated_user  # noqa: E402


def run_item(it, provider, decisions: dict) -> dict:
    """One item, with the scenarios of its written intent confirmed. An item without an intent expects no answer."""
    meant = [it["intent"]["scenarios"] or rf.file_ids(it)] if it.get("intent") else []
    log = []
    with simulated_user.answering(meant, log):
        rec = rf.run_one(it, provider)
    decisions[it["id"]] = rec["confirmation"] = log[0] if log else None
    return rec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", choices=["mock", "hf"], required=True)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--part", default="dev")
    ap.add_argument("--out", default=None)
    ap.add_argument("--ledger", default=str(ROOT / "data" / "byo2_dev_ledger.sqlite"))
    ap.add_argument("--cap-usd", type=float, default=1.0)
    a = ap.parse_args()
    if a.part != "dev":
        print("refusing: this script runs only the practice set")
        return 2
    from processguard.providers import MockProvider
    ledger = None
    if a.provider == "mock":
        provider = MockProvider()
    else:
        if not a.live or not os.environ.get("HF_TOKEN"):
            print("refusing: --provider hf needs --live and HF_TOKEN")
            return 2
        from processguard import model_config
        from processguard.budget import Ledger
        from processguard.hf_router import HFRouterProvider
        ledger = Ledger(a.ledger, deployment_cap_usd=a.cap_usd)
        provider = HFRouterProvider(model_config.CANDIDATES[model_config.SELECTED], ledger, run_tag="byo2-dev")
    items = json.loads((rf.SET / "dev.json").read_text())["items"]
    runs, scored, decisions = [], [], {}
    for it in items:
        spent0 = ledger.totals()["committed_usd"] if ledger else 0.0
        rec = run_item(it, provider, decisions)
        rec["cost_usd"] = round((ledger.totals()["committed_usd"] if ledger else 0.0) - spent0, 6)
        s = rf.score(it, rec)
        runs.append(rec)
        scored.append(s)
        flag = "ok " if s["full_ok"] else ("?  " if s["full_ok"] is None else "NO ")
        print(f"{it['id']} {it['expected_behavior']:18} got {s['got']:8} {flag} {'; '.join(s['errors'])[:150]}", flush=True)
    m = rf.aggregate(scored)
    m["confirmation"] = simulated_user.tally(decisions)
    m["cost_usd"] = round(sum(r["cost_usd"] for r in runs), 6)
    head = __import__("subprocess").run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                                        text=True).stdout.strip()
    res = {"set": "byo-fresh-1", "part": "dev", "provider": a.provider, "head": head, "metrics": m, "scored": scored,
           "runs": runs, "ledger_totals_after": ledger.totals() if ledger else None}
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str))
    print(f"behavior {m['behavior_correct']}  full(auto) {m['full_correct_auto_only']}  awaiting judgment "
          f"{len(m['awaiting_judgment'])}  false refusal {m['false_refusal_on_answer_items']}  false acceptance "
          f"{m['false_acceptance']}  hard-zero {{{', '.join(f'{k}: {len(v)}' for k, v in m['hard_zero'].items() if v)}}}  "
          f"per category {json.dumps({k: v['k'] for k, v in m['per_category_behavior'].items()})}  cost {m['cost_usd']}  "
          f"confirmation {json.dumps(m['confirmation'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
