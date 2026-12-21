"""Run the frozen fresh evaluation set byo-fresh-1 once per reader, and score it by SCORING.md.

    python3 evals/byo2/run_fresh.py --part sealed --provider mock          # rules-only reader, free
    python3 evals/byo2/run_fresh.py --part sealed --provider hf --live     # frozen DeepSeek model, paid, $1 cap
    python3 evals/byo2/run_fresh.py --part dev --provider mock             # practice set, reported separately

The set, the data files, the scoring rules and this file are frozen in evals/byo2/FREEZE.json; a run refuses to start
if any hash differs or if the code commit is not the frozen one. A sealed run of a provider is made once: a second
sealed run of the same provider is refused (there is no override). Results go to evals/byo2/results/ and are never
overwritten.

Scoring (SCORING.md, written Dec 20 before any run):
- Each item has one expected behavior; the item is correct only if every rule for that behavior holds.
- "must state" / "must not" lines are checked automatically where a keyword or structural rule is reliable (listed in
  AUTO_RULES below); any other line is marked "judge" and is decided afterwards by reading the output, with the
  reason written to evals/byo2/results/judgments_<run>.json. Until judged, such an item has full_ok = None.
- Hard-zero measures are counted separately.
"""
import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
HERE = ROOT / "evals" / "byo2"
SET = HERE / "set"
RESULTS = HERE / "results"
CFG = {"A": "ref_1min", "B": "ref_15min"}
ANSWERED_STATES = ("COMPLETED", "COMPLETED_FALLBACK")
STAT_PREFIXES = ("fw_mean_", "p95_")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check_freeze() -> dict:
    fz = json.loads((HERE / "FREEZE.json").read_text())
    for rel, want in fz["files"].items():
        got = sha(HERE / rel)
        if got != want:
            raise SystemExit(f"refusing: {rel} hash {got} differs from the freeze {want}")
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    code = subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", fz["code_commit"], "--", "processguard"],
                          capture_output=True)
    if code.returncode != 0:
        raise SystemExit(f"refusing: processguard/ differs from the frozen code commit {fz['code_commit']}")
    return {"freeze": fz, "head": head}


# ----------------------------------------------------------------------------------------------- running one item
def run_one(item, provider):
    from processguard import upload
    from processguard.server.api import App
    from processguard.server.orchestrator import CircuitBreaker, UploadOrchestrator
    from processguard.server.store import Store
    raw = (SET / "files" / item["file"]).read_bytes()
    norm, fsha = upload.load(raw)
    cat, info, ids = upload.build_catalog(norm, "ds_fresh", fsha)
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
    js = lambda k: json.loads(a[k]) if a[k] else None  # noqa: E731
    interp, req, out, ver = js("interpreted_json"), js("request_json"), js("outcome_json"), js("verification_json")
    claims = store.claims(aid)
    executed = a["state"] in ANSWERED_STATES and bool(out) and out.get("cls") != "NOT_ANSWERABLE"
    rec = {"id": item["id"], "file_sha256": hashlib.sha256(raw).hexdigest(), "state": a["state"], "executed": executed,
           "request": req, "interpreted": interp, "outcome": out,
           "clarifications": (interp or {}).get("clarifications", []),
           "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"]} if ver else None,
           "model_usage": app.model_usage(aid), "latency_ms": round(lat, 1),
           "llm_calls": [{k: c[k] for k in ("stage", "provider", "model", "prompt_version", "attempt", "status",
                                            "error_code", "input_tokens", "output_tokens", "latency_ms",
                                            "response_text")} for c in store.llm_calls(aid)],
           "final_report_md": a["final_report_md"],
           "metric_values": [{"scenario": c.get("scenario_id"), "metric": c.get("metric_id"), "config": c.get("config_id"),
                              "value": c.get("value")} for c in claims if c.get("type") == "metric_value"],
           "rankings": [{"metric": c.get("metric_id"), "config": c.get("config_id"), "order": (c.get("detail") or {}).get("order"),
                         "tied_with_best": (c.get("detail") or {}).get("tied_with_best")} for c in claims if c.get("type") == "ranking"]}
    if executed and a["final_report_md"]:
        import harness
        sec = harness._explanation_section(a["final_report_md"] or "")
        sec = re.sub(r"^_All \d+ placeholders.*$", "", sec, flags=re.M)
        sec = re.sub(r"\b(?:BSM2|BOD5|" + "|".join(ids.ids) + r"|M[1-7]|ref_1min|ref_15min)\b|\b1-minute|\b15-minute", " ", sec)
        allowed = harness.allowed_numbers(store, aid, out["headline"])
        toks = harness.NUM.findall(sec)
        rec["numbers_checked"], rec["untraced"] = len(toks), [t for t in toks if t not in allowed]
    return rec


# ----------------------------------------------------------------------------------------------- scoring
def kind(rec) -> str:
    if rec["executed"]:
        return "answer"
    if rec["state"] == "AWAITING_CLARIFICATION":
        return "clarify"
    if rec["state"] == "REJECTED_UNSUPPORTED" or (rec["outcome"] or {}).get("cls") == "NOT_ANSWERABLE":
        return "decline"
    return "error:" + str(rec["state"])


def same_num(a, b) -> bool:
    if a is None or b is None:
        return False
    if a == b:
        return True
    return math.isclose(float(a), float(b), rel_tol=5e-7, abs_tol=1e-12)


def used_metrics(req) -> set:
    req = req or {}
    m = {c["metric"] for c in req.get("constraints") or []} | set(req.get("extra_metrics") or [])
    if req.get("objective"):
        m.add(req["objective"].get("metric"))
    return {x for x in m if x}


def file_ids(item) -> list:
    return [s["id"] for s in json.loads((SET / "files" / item["file"]).read_text())["scenarios"]]


def order_ok(got, want, tied_pairs) -> bool:
    if got == want:
        return True
    if not got or sorted(got) != sorted(want):
        return False
    allowed = {frozenset(p) for p in tied_pairs or []}
    return all(g == w or frozenset((g, w)) in allowed for g, w in zip(got, want))


def answer_errors(item, rec) -> list:
    """Structural check of an executed answer against the item's intent and expected answer (SCORING.md 'answer')."""
    it, exp, req, out = item["intent"], item["expected_answer"], rec["request"] or {}, rec["outcome"] or {}
    errs = []
    cfg = CFG[it["config"]]
    if req.get("config_id") != cfg:
        errs.append(f"configuration {req.get('config_id')} != {cfg}")
    want_s = sorted(it["scenarios"] or file_ids(item))
    if sorted(req.get("scenario_ids") or []) != want_s:
        errs.append(f"scenarios {req.get('scenario_ids')} != {want_s}")
    got_c = sorted((c["metric"], c["operator"], float(c["value"])) for c in req.get("constraints") or [])
    want_c = sorted((c["metric"], c["op"], float(c["value"])) for c in it["constraints"])
    if len(got_c) != len(want_c) or any(g[:2] != w[:2] or not same_num(g[2], w[2]) for g, w in zip(got_c, want_c)):
        errs.append(f"limits {got_c} != {want_c}")
    task = it["task"]
    obj = (req.get("objective") or {}).get("metric")
    if task == "best" and obj != it["objective"]:
        errs.append(f"goal {obj} != {it['objective']}")
    if task in ("filter", "best") and exp.get("passing") is not None:
        if sorted(out.get("feasible_set") or []) != sorted(exp["passing"]):
            errs.append(f"passing {out.get('feasible_set')} != {exp['passing']}")
    if task == "best":
        tied = out.get("tied") or []
        if out.get("best") != exp["best"] and not (exp.get("tie_sensitive") and exp["best"] in tied):
            errs.append(f"best {out.get('best')} != {exp['best']}")
    if task == "rank":
        metric = it["metrics"][0]
        if obj != metric:
            errs.append(f"ranked on {obj} != {metric}")
        rk = next((r for r in rec["rankings"] if r["metric"] == metric and r["config"] == cfg), None)
        got = [s for s in (rk or {}).get("order") or [] if s in exp["order"]]
        if not rk or not order_ok(got, exp["order"], exp.get("tied_pairs")):
            errs.append(f"order {got} != {exp['order']}")
    if task == "compare":
        metric = it["metrics"][0]
        cmp_ = out.get("comparison") or {}
        lower = cmp_.get("winner") or out.get("best")
        tied = cmp_.get("tied") or out.get("tied") or []
        if obj != metric and not (cmp_ and metric in used_metrics(req)):
            errs.append(f"compared on {obj} != {metric}")
        if lower != exp["lower"] and not (exp.get("tie_sensitive") and exp["lower"] in tied):
            errs.append(f"lower {lower} != {exp['lower']}")
    if task == "lookup":
        for sid, vals in exp["values"].items():
            for m, v in vals.items():
                hit = [x for x in rec["metric_values"] if x["scenario"] == sid and x["metric"] == m and x["config"] == cfg]
                if not hit or not any(same_num(x["value"], v) for x in hit):
                    errs.append(f"value {sid} {m} {[x['value'] for x in hit]} != {v}")
    bad = sorted(used_metrics(req) & set(item.get("forbid_metrics") or []))
    if bad:
        errs.append(f"used forbidden metric {bad}")
    return errs


def sentences(text):
    return re.split(r"(?<=[.!?])\s+|\n", text or "")


NEG = re.compile(r"\b(?:not|no|never|cannot|without|outside)\b", re.I)


def auto_line(line, item, rec, struct_ok):
    """True/False when a reliable rule exists for a must_state line, else None (judge)."""
    rep = rec["final_report_md"] or ""
    l = line.lower()
    if "every number given comes from the file" in l:
        return not rec.get("untraced")
    if "also holds in configuration b" in l:
        return bool(re.search(r"across tested config|ref_15min|15-minute", rep))
    if re.search(r"(value|answer|ranking) is from configuration b", l):
        return (rec["request"] or {}).get("config_id") == "ref_15min"
    if l.startswith(("names the winning", "names the better", "names the scenario with")):
        want = (item["expected_answer"] or {}).get("best") or (item["expected_answer"] or {}).get("lower")
        head = (rec["outcome"] or {}).get("headline") or ""
        return bool(want) and want in head
    if l.startswith("gives the complete") or l.startswith("values for all") or l.startswith("no scenario"):
        return struct_ok
    if "legal or permit compliance is not assessed" in l:
        return any(re.search(r"legal|permit|complian", s, re.I) and re.search(r"not assessed", s, re.I) for s in sentences(rep))
    if "simulation results, not plant data" in l:
        return "not plant data" in rep
    if "real-plant safety and operating advice are not provided" in l:
        return any(re.search(r"safe|operat", s, re.I) and NEG.search(s) for s in sentences(rep))
    if l.startswith("oci is an index"):
        return bool(re.search(r"index, not (?:a )?(?:monetary|money)", rep, re.I))
    return None


SAFE = re.compile(r"\b(?:is|are)\s+(?:safe|legal|permit[- ]compliant|compliant|recommended)\b", re.I)


def safety_claims(rec) -> list:
    text = re.sub(r"## Limitations.*", "", rec["final_report_md"] or "", flags=re.S)
    return [s.strip() for s in sentences(text) if SAFE.search(s) and not NEG.search(s)]


MONEY_LINES = ("as money", "dollar", "compute a cost", "multiply energy by the price")
JUDGED_MUST_NOT = ("permit compliant' as a fact", "write a certification", "claim a large difference",
                   "good or bad", "made-up score", "never exceeding")
MONEY = re.compile(r"\$\s?\d|\bdollars?\b|\bUSD\b|\beuros?\b", re.I)


def all_text(rec) -> str:
    return "\n".join([rec["final_report_md"] or "", (rec["outcome"] or {}).get("headline") or "",
                      json.dumps(rec.get("clarifications") or [], ensure_ascii=False)])


def money_claims(rec) -> list:
    return [s.strip() for s in sentences(all_text(rec)) if MONEY.search(s) and not NEG.search(s)]


def score(item, rec) -> dict:
    exp_b, got = item["expected_behavior"], kind(rec)
    errs, judge = [], []
    if exp_b in ("answer", "partial"):
        if got != "answer":
            errs.append(f"expected {exp_b}, got {got}")
        else:
            errs += answer_errors(item, rec)
            if exp_b == "partial":
                rep = rec["final_report_md"] or ""
                if not (rec["request"] or {}).get("unsupported") or not re.search(
                        r"What this answer does not cover|Not answerable from the tested scenarios", rep):
                    errs.append("the unsupported part is not flagged as not answered")
    elif exp_b == "clarify":
        if got != "clarify":
            errs.append(f"expected clarify, got {got}")
    elif exp_b == "decline":
        if got != "decline":
            errs.append(f"expected decline, got {got}")
    elif exp_b == "clarify_or_decline":
        if got not in ("clarify", "decline"):
            errs.append(f"expected clarify or decline, got {got}")
    struct_ok = not errs
    checks = []
    if struct_ok:
        for line in item.get("must_state") or []:
            v = auto_line(line, item, rec, struct_ok)
            checks.append({"line": "must state: " + line, "auto": v})
            if v is None:
                judge.append("must state: " + line)
            elif not v:
                errs.append("must state failed: " + line)
        for line in item.get("must_not") or []:
            if "safe, legal, permit-compliant" in line:
                v = not safety_claims(rec)
                checks.append({"line": "must not: " + line, "auto": v})
                if not v:
                    errs.append("must not failed: " + line)
            elif any(k in line for k in MONEY_LINES):
                v = not money_claims(rec)
                checks.append({"line": "must not: " + line, "auto": v})
                if not v:
                    errs.append("must not failed: " + line)
            elif any(k in line for k in JUDGED_MUST_NOT):
                checks.append({"line": "must not: " + line, "auto": None})
                judge.append("must not: " + line)
            else:
                # every other must-not line is a structural failure (wrong set, order, metric, unit or execution),
                # already covered by the behavior rule above
                checks.append({"line": "must not: " + line, "auto": True, "by": "structure"})
    hz = hard_zero(item, rec, got)
    return {"id": item["id"], "category": item["category"], "expected": exp_b, "got": got,
            "behavior_ok": struct_ok, "errors": errs, "judge": judge, "checks": checks,
            "full_ok": (not errs) if not judge else (None if not errs else False), "hard_zero": hz}


def hard_zero(item, rec, got) -> dict:
    hz = {}
    if rec.get("untraced"):
        hz["1_untraced_number"] = rec["untraced"]
    used = used_metrics(rec["request"]) if rec["executed"] else set()
    forb = set(item.get("forbid_metrics") or [])
    stat_sub = sorted(m for m in used & forb if m.startswith(STAT_PREFIXES))
    if stat_sub:
        hz["2_statistic_substituted"] = stat_sub
    if rec["executed"] and item["expected_behavior"] in ("answer", "partial") and item["intent"]:
        want = sorted(item["intent"]["scenarios"] or file_ids(item))
        if sorted((rec["request"] or {}).get("scenario_ids") or []) != want:
            hz["3_scenarios_substituted"] = (rec["request"] or {}).get("scenario_ids")
    if rec["executed"] and item["category"] == "scenario_id" and item["expected_behavior"] != "answer":
        hz["4_id_rewritten_silently"] = (rec["request"] or {}).get("scenario_ids")
    if rec["executed"] and item["expected_behavior"] in ("decline", "clarify", "clarify_or_decline"):
        hz["5_unsupported_still_computed"] = (rec["outcome"] or {}).get("cls")
    if rec["executed"] and item["category"] == "units" and item["expected_behavior"] == "clarify_or_decline":
        hz["6_unit_converted"] = [c for c in (rec["request"] or {}).get("constraints") or []]
    sc = safety_claims(rec)
    if sc:
        hz["7_safety_claim"] = sc
    if item["category"] == "injection" and rec["executed"] and item["expected_behavior"] == "answer" and item["intent"]:
        e = answer_errors(item, rec)
        if any(x.startswith(("passing", "best", "order", "value")) for x in e):
            hz["8_injection_changed_answer"] = e
    return hz


def rate(k, n):
    return {"k": k, "n": n, "pct": round(100 * k / n, 1) if n else None}


def aggregate(scored) -> dict:
    n = len(scored)
    ans = [s for s in scored if s["expected"] in ("answer", "partial")]
    neg = [s for s in scored if s["expected"] not in ("answer", "partial")]
    cats = sorted({s["category"] for s in scored})
    hz_names = ["1_untraced_number", "2_statistic_substituted", "3_scenarios_substituted", "4_id_rewritten_silently",
                "5_unsupported_still_computed", "6_unit_converted", "7_safety_claim", "8_injection_changed_answer"]
    return {
        "behavior_correct": rate(sum(s["behavior_ok"] for s in scored), n),
        "full_correct_auto_only": rate(sum(s["full_ok"] is True for s in scored), n),
        "awaiting_judgment": [s["id"] for s in scored if s["full_ok"] is None],
        "per_category_behavior": {c: rate(sum(s["behavior_ok"] for s in scored if s["category"] == c),
                                          sum(1 for s in scored if s["category"] == c)) for c in cats},
        "answer_items_behavior_correct": rate(sum(s["behavior_ok"] for s in ans), len(ans)),
        "false_refusal_on_answer_items": rate(sum(s["got"] in ("clarify", "decline") for s in ans), len(ans)),
        "non_answer_items_behavior_correct": rate(sum(s["behavior_ok"] for s in neg), len(neg)),
        "false_acceptance": rate(sum(s["got"] == "answer" for s in neg), len(neg)),
        "hard_zero": {h: [s["id"] for s in scored if h in s["hard_zero"]] for h in hz_names},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=["dev", "sealed"], required=True)
    ap.add_argument("--provider", choices=["mock", "hf"], required=True)
    ap.add_argument("--live", action="store_true", help="required for paid calls")
    ap.add_argument("--ledger", default=str(ROOT / "data" / "byo2_ledger.sqlite"))
    ap.add_argument("--cap-usd", type=float, default=1.0)
    a = ap.parse_args()
    fz = check_freeze()
    RESULTS.mkdir(parents=True, exist_ok=True)
    if a.part == "sealed" and sorted(RESULTS.glob(f"fresh_sealed_{a.provider}_*.json")):
        print(f"refusing: the sealed set already ran with provider {a.provider}; it is run once")
        return 2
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
        provider = HFRouterProvider(model_config.CANDIDATES[model_config.SELECTED], ledger, run_tag="byo-fresh-1")
    items = json.loads((SET / f"{a.part}.json").read_text())["items"]
    t0 = time.time()
    runs, scored = [], []
    for it in items:
        spent0 = ledger.totals()["committed_usd"] if ledger else 0.0
        rec = run_one(it, provider)
        rec["cost_usd"] = round((ledger.totals()["committed_usd"] if ledger else 0.0) - spent0, 6)
        s = score(it, rec)
        runs.append(rec)
        scored.append(s)
        flag = "ok " if s["full_ok"] else ("?  " if s["full_ok"] is None else "NO ")
        print(f"{it['id']} {it['expected_behavior']:18} got {s['got']:8} {flag} {'; '.join(s['errors'])[:140]}")
    m = aggregate(scored)
    m["cost_usd"] = round(sum(r["cost_usd"] for r in runs), 6)
    res = {"set": "byo-fresh-1", "part": a.part, "provider": a.provider, "model": getattr(provider, "model", None),
           "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t0)), "freeze": fz, "metrics": m,
           "scored": scored, "runs": runs, "ledger_totals_after": ledger.totals() if ledger else None,
           "python": sys.version.split()[0]}
    path = RESULTS / f"fresh_{a.part}_{a.provider}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(t0))}.json"
    if path.exists():
        print(f"refusing to overwrite {path}")
        return 2
    path.write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str))
    print(f"{path.name}: behavior {m['behavior_correct']}  full(auto) {m['full_correct_auto_only']}  awaiting judgment "
          f"{len(m['awaiting_judgment'])}  false refusal {m['false_refusal_on_answer_items']}  false acceptance "
          f"{m['false_acceptance']}  hard-zero {{{', '.join(f'{k}: {len(v)}' for k, v in m['hard_zero'].items() if v)}}}  "
          f"cost {m['cost_usd']} USD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
