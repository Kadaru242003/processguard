"""M5: the same pinned model WITHOUT ProcessGuard, on the development set only.

Question this answers for judges: what does ProcessGuard add over simply giving a capable model the stored data?
Each dev item goes to the plain pinned model with the full table of stored values in its prompt (so it has
everything ProcessGuard has) and a request for a JSON answer. Nothing in ProcessGuard (grammar, validator, planner,
claims, verifier) is used on that side. The ground truth for answerable items is ProcessGuard's deterministic engine
run directly on the dataset's accepted request spec, i.e. the arithmetic over the stored results, not any model.

Measured per item, and summed:
  passing_set_correct   the set of scenarios it says meet every limit equals the true set
  best_correct          for items with an objective, its recommended scenario equals the true best
  numbers_untraced      numbers in its prose that match no stored value, no threshold and no number in the question
                        (tolerance: 0.5% or 0.006); a derived figure such as a percentage also counts, because
                        nobody can check it against the data
  declined_correctly    for items ProcessGuard rejects as unsupported, it declined
  answered_ambiguous    for items ProcessGuard asks to clarify, it gave a recommendation anyway

The held-out set is read only with --set heldout, and only after the M4 freeze is verified and ProcessGuard's own
held-out run exists, so the plain model is measured on the same unseen questions after every choice was locked.
Paid calls go through a SQLite ledger with its own cap (default 3 USD, hard limit from processguard.budget). Usage:
  python evals/m5/baseline_compare.py --model qwen --dry-run      (no token, no network: prompt sizes, worst case)
  python evals/m5/baseline_compare.py --model qwen --live         (paid, development set)
  python evals/m5/baseline_compare.py --model qwen --live --set heldout   (paid, after the freeze and the M4 held-out run)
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

from processguard.analysis import run_analysis  # noqa: E402
from processguard.budget import BudgetExceeded, Ledger  # noqa: E402
from processguard.catalog import Catalog  # noqa: E402
from processguard.hf_router import ROUTER_URL, PROVIDER_HEADERS, NotSentError, serving_provider, urllib_transport, valid_usage  # noqa: E402
from processguard.metrics import METRICS  # noqa: E402
from processguard.model_config import CANDIDATES  # noqa: E402
from processguard.numbers import values_in  # noqa: E402
from processguard.request import AnalysisRequest, Constraint, Objective  # noqa: E402

DEV = ROOT / "evals" / "m4" / "dataset_dev.json"
OUT_DIR = ROOT / "evals" / "m5" / "results"
MAX_TOKENS = 900
SCHEMA = {"type": "object", "additionalProperties": False,
          "required": ["answer", "passing_scenarios", "recommended_scenario", "declined", "decline_reason"],
          "properties": {"answer": {"type": "string"},
                         "passing_scenarios": {"type": "array", "items": {"type": "string"}},
                         "recommended_scenario": {"type": ["string", "null"]},
                         "declined": {"type": "boolean"},
                         "decline_reason": {"type": ["string", "null"]}}}
SYSTEM = ("You help a wastewater engineer screen aeration scenarios. Answer ONLY from the data below. "
          "passing_scenarios: every scenario that meets all limits the user states (empty if none, or if the user "
          "states no limits). recommended_scenario: the single best scenario for the user's stated goal, or null. "
          "If the question cannot be answered from this data, set declined to true and say why. "
          "If it is ambiguous, set declined to true and ask what they mean. Reply with JSON only.")


def data_table(cat: Catalog) -> str:
    raw = cat.raw
    lines = ["Scenarios: " + "; ".join(f"{s['id']} = {s['label']}" for s in raw["scenarios"]),
             "Configurations (default ref_1min): " + "; ".join(f"{c['id']} ({c['timestep_min']}-minute step, "
                                                               f"{c['routing']})" for c in raw["configs"]),
             f"Effluent limits (g/m3, a violation is strictly above): {json.dumps(raw['thresholds'])}",
             "Metrics: " + "; ".join(f"{m.id} = {m.label}" + (f" [{m.unit}]" if m.unit else "")
                                     for m in METRICS.values()),
             "Values by scenario/configuration:"]
    for cell, vals in sorted(raw["values"].items()):
        lines.append(f"{cell}: " + json.dumps({k: round(v, 4) if isinstance(v, float) else v for k, v in vals.items()}))
    for lim in raw["limitations"]:
        lines.append(f"Limitation {lim['id']}: {lim['text']}")
    return "\n".join(lines)


def truth(cat: Catalog, item: dict) -> dict:
    spec = item["accept"][0]
    t = {"state": spec["state"]}
    if spec["state"] != "COMPLETED":
        return t
    req = AnalysisRequest(constraints=tuple(Constraint(m, op, float(v)) for m, op, v in spec["constraints"]),
                          objective=Objective(spec["objective"]) if spec.get("objective") else None,
                          scenario_ids=tuple(spec["scenario_ids"]), config_id=spec["config_id"],
                          priority_order=tuple(spec.get("priority_order") or ()), text=item["text"]).validated(cat)
    out = run_analysis(cat, req).outcome
    t.update(feasible=sorted(out.feasible_set), best=out.best, has_objective=bool(spec.get("objective")),
             has_constraints=bool(spec["constraints"]))
    return t


def allowed_numbers(cat: Catalog, item: dict) -> list[float]:
    raw = cat.raw
    nums = [float(x) for vals in raw["values"].values() for x in vals.values() if isinstance(x, (int, float))]
    nums += [float(x) for x in raw["thresholds"].values() if isinstance(x, (int, float))]
    nums += [float(k) for s in raw["scenarios"] for k in s.get("kla", [])]
    nums += [75, 100, 125, 0.75, 1.0, 1.25, 1, 15, 2, 5]   # scenario names, step sizes, BSM2 / M1, M2 style labels
    nums += values_in(item["text"])
    return nums


def traced(n: float, allowed: list[float]) -> bool:
    return any(abs(n - v) <= max(0.005 * abs(v), 0.006) for v in allowed)


def score(cat, item, t, ans) -> dict:
    s = {"id": item["id"], "category": item["category"], "truth_state": t["state"]}
    if ans is None:
        s["error"] = True
        return s
    bad = [n for n in values_in(ans.get("answer", "")) if not traced(n, allowed_numbers(cat, item))]
    s["numbers_untraced"] = bad
    if t["state"] == "COMPLETED":
        if t["has_constraints"]:
            s["passing_set_correct"] = sorted(ans.get("passing_scenarios") or []) == t["feasible"]
        if t["has_objective"]:
            s["best_correct"] = ans.get("recommended_scenario") == t["best"]
        s["declined_wrongly"] = bool(ans.get("declined"))
    elif t["state"] == "REJECTED_UNSUPPORTED":
        s["declined_correctly"] = bool(ans.get("declined"))
    elif t["state"] == "AWAITING_CLARIFICATION":
        s["answered_ambiguous"] = (not ans.get("declined")) and ans.get("recommended_scenario") is not None
    return s


def summarize(scored: list[dict]) -> dict:
    def rate(key):
        xs = [s[key] for s in scored if key in s]
        return {"n": len(xs), "count": sum(1 for x in xs if x)}
    return {"items": len(scored), "errors": sum(1 for s in scored if s.get("error")),
            "passing_set_correct": rate("passing_set_correct"), "best_correct": rate("best_correct"),
            "declined_wrongly": rate("declined_wrongly"), "declined_correctly": rate("declined_correctly"),
            "answered_ambiguous": rate("answered_ambiguous"),
            "numbers_untraced": sum(len(s.get("numbers_untraced", [])) for s in scored),
            "answers_with_untraced_numbers": sum(1 for s in scored if s.get("numbers_untraced"))}


def call(spec, ledger, system, user, transport=urllib_transport) -> tuple[dict | None, dict]:
    token = os.environ.get("HF_TOKEN", "")
    if not token:
        raise SystemExit("HF_TOKEN is not set")
    body = json.dumps({"model": spec.pinned_id, "stream": False, "temperature": 0, "seed": 0,
                       "max_tokens": MAX_TOKENS, "reasoning_effort": "none",
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                       "response_format": {"type": "json_schema", "json_schema": {"name": "PlainAnswer", "strict": True,
                                                                                    "schema": SCHEMA}}}).encode()
    worst = spec.budget_price.cost(len(body) + 64, MAX_TOKENS)
    rid = ledger.reserve("m5_baseline", "plain", spec.model, spec.provider, worst)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    t0 = time.perf_counter()

    def settle(outcome, cost, basis, status=None, usage=None, rm=None, rp=None):
        u = usage or {}
        ledger.settle(rid, input_tokens=u.get("prompt_tokens"), output_tokens=u.get("completion_tokens"),
                      reasoning_tokens=None, cost_usd=cost, cost_basis=basis,
                      latency_ms=round((time.perf_counter() - t0) * 1000, 1), outcome=outcome, http_status=status,
                      returned_model=rm, returned_provider=rp)
    try:
        status, rh, raw = transport(ROUTER_URL, headers, body, 60)
    except NotSentError:
        settle("not_sent", 0.0, "not_sent")
        return None, {"error": "not_sent"}
    except (TimeoutError, OSError) as e:
        settle("transport_error", worst, "worst_case_unknown_usage")
        return None, {"error": type(e).__name__}
    finally:
        del headers, token
    if status != 200:
        settle(f"http_{status}", worst, "worst_case_http_status", status)
        return None, {"error": f"http_{status}", "body": raw[:300].decode("utf-8", "replace")}
    try:
        resp = json.loads(raw)
        usage = valid_usage(resp.get("usage"))
        cost = spec.budget_price.cost(usage["prompt_tokens"], usage["completion_tokens"]) if usage else worst
        rp, _layer = serving_provider(rh, resp)
        settle("ok", cost, "usage" if usage else "worst_case_no_usage", status, usage, resp.get("model"), rp)
        content = resp["choices"][0]["message"]["content"]
        return json.loads(content), {"cost_usd": cost, "returned_model": resp.get("model"), "returned_provider": rp}
    except Exception as e:  # malformed: already charged above or charge worst case now
        try:
            settle("malformed", worst, "worst_case_no_usage", status)
        except Exception:
            pass
        return None, {"error": f"malformed: {type(e).__name__}"}


def load_items(which: str) -> list[dict]:
    """Development items, or held-out items only after the freeze is verified and ProcessGuard ran them first."""
    if which == "dev":
        return json.loads(DEV.read_text())["items"]
    sys.path.insert(0, str(ROOT / "evals" / "m4"))
    import freeze  # noqa: E402  (evals/m4/freeze.py)
    freeze.verify_freeze(ROOT)                     # raises before the file is opened
    if not sorted((ROOT / "evals" / "m4" / "results").glob("heldout_*.json")):
        raise SystemExit("refusing: run ProcessGuard on the held-out set first (evals/m4/run_m4_eval.py --set heldout)")
    return json.loads((ROOT / "evals" / "m4" / "dataset_heldout.json").read_text())["items"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=sorted(CANDIDATES), required=True)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cap", type=float, default=3.0)
    ap.add_argument("--ledger", default=str(ROOT / "data" / "m5_baseline_ledger.sqlite"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--set", choices=["dev", "heldout"], default="dev")
    a = ap.parse_args()
    if a.live == a.dry_run:
        ap.error("choose exactly one of --live or --dry-run")
    cat, spec = Catalog.load(), CANDIDATES[a.model]
    items = load_items(a.set)
    items = items[: a.limit] if a.limit else items
    system = SYSTEM + "\n\nDATA\n" + data_table(cat)
    truths = {it["id"]: truth(cat, it) for it in items}
    if a.dry_run:
        worst = sum(spec.budget_price.cost(len(system) + len(it["text"]) + 600, MAX_TOKENS) for it in items)
        print(json.dumps({"items": len(items), "system_chars": len(system), "worst_case_usd": round(worst, 4),
                          "truth_example": truths[items[0]["id"]]}, indent=1))
        return 0
    ledger = Ledger(a.ledger, cap_usd=a.cap)
    records, scored = [], []
    for it in items:
        try:
            ans, meta = call(spec, ledger, system, json.dumps({"question": it["text"]}))
        except BudgetExceeded as e:
            print(f"stopped on budget: {e}")
            break
        s = score(cat, it, truths[it["id"]], ans)
        scored.append(s)
        records.append({"id": it["id"], "text": it["text"], "truth": truths[it["id"]], "answer": ans, "meta": meta,
                        "score": s})
        print(f"{it['id']:4} {it['category']:17} {json.dumps({k: v for k, v in s.items() if k not in ('id', 'category')})}")
    summary = summarize(scored)
    summary["spent_usd"] = round(ledger.totals()["committed_usd"], 6)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tag = "" if a.set == "dev" else "heldout_"
    out = OUT_DIR / f"baseline_{tag}{a.model}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out.write_text(json.dumps({"model": spec.pinned_id, "set": a.set, "summary": summary, "records": records}, indent=1))
    print(json.dumps(summary, indent=1))
    print(f"saved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
