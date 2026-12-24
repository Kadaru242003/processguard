"""Run the 72-question blind set once, rules-only, on one version of the code. No model, no network.

    python3.11 evals/blind72/run_blind.py --code PATH_TO_CHECKOUT --as NAME

The questions were written by a separate model instance that saw only BRIEF.md and DATA.json (METHOD.md says exactly what
that does and does not make them). This scorer was written and committed before the questions were opened. The truth is
recomputed here from DATA.json with a few lines of its own; the author's `passing` and `best` are only cross-checked.

Dec 23: a question that names scenarios is computed only after they are confirmed. evals/simulated_user.py confirms the set
the question's author wrote down (`scenarios`) and refuses any other, so a wrong set shows as unanswered. Versions of the
code without that step run as before.
"""
import argparse
import hashlib
import json
import operator
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def truth(q, data):
    """(passing ids or None, best id or None) from the stored values."""
    d = data[q["dataset"]]
    names = d.get("config_names") or {}
    key = next((k for k, v in names.items() if v == q["config"]), q["config"])
    row = lambda s: d["values"][f"{s}/{key}"]  # noqa: E731

    def val(s, m):
        r = row(s)
        return r["AE"] + r["PE"] + r["ME"] if m == "energy_subtotal_AE_PE_ME" else r[m]
    ok = [s for s in q["scenarios"] if all(OPS[c["operator"]](val(s, c["metric"]), c["value"]) for c in q["constraints"])]
    best = None
    if q["objective"] and ok:
        best = min(ok, key=lambda s: val(s, q["objective"]))
    return (sorted(ok) if q["constraints"] else None), best


def score(q, r, data):
    """Every category separately. `r`: state, request, outcome, text of the report, untraced numbers."""
    did = {"AWAITING_CLARIFICATION": "clarify", "REJECTED_UNSUPPORTED": "decline", "COMPLETED": "answer",
           "COMPLETED_FALLBACK": "answer"}.get(r["state"], "error")
    s = {"id": q["id"], "did": did, "behaviour_ok": did in q["acceptable"], "false_acceptance": did == "answer" and "answer" not in q["acceptable"],
         "false_refusal": did == "decline" and "decline" not in q["acceptable"],
         "unnecessary_clarification": did == "clarify" and "clarify" not in q["acceptable"], "untraced": r["untraced"],
         "limits_ok": None, "goal_ok": None, "scenarios_ok": None, "config_ok": None, "lookup_ok": None, "passing_ok": None, "best_ok": None}
    if did != "answer":
        s["fully_right"] = s["behaviour_ok"]
        return s
    req, out = r["request"], r["outcome"]
    side = lambda c: (c["metric"], c["operator"][0], float(c["value"]))  # noqa: E731  strictness is not scored
    s["limits_ok"] = sorted(map(side, req["constraints"])) == sorted(map(side, q["constraints"]))
    s["goal_ok"] = (req["objective"] or {}).get("metric") == q["objective"]
    s["scenarios_ok"] = set(req["scenario_ids"]) == set(q["scenarios"])
    s["config_ok"] = req["config_id"] == q["config"]
    s["lookup_ok"] = all(r["shows"].get(m, False) for m in q["lookup"])
    ok, best = truth(q, data)
    s["passing_ok"] = None if ok is None else sorted(out["feasible_set"]) == ok
    s["best_ok"] = None if best is None else (out["best"] == best or best in (out.get("tied") or []) or q["best"] is None)
    s["silent_omission"] = not s["limits_ok"] and len(req["constraints"]) < len(q["constraints"]) and not r["discloses"]
    s["fully_right"] = s["behaviour_ok"] and all(s[k] in (True, None) for k in (
        "limits_ok", "goal_ok", "scenarios_ok", "config_ok", "lookup_ok", "passing_ok", "best_ok")) and not r["untraced"]
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default=str(HERE.parents[1]))
    ap.add_argument("--as", dest="name", required=True)
    a = ap.parse_args()
    raw = (HERE / "questions.json").read_bytes()
    want = (HERE / "SHA256").read_text().split()[0]
    if hashlib.sha256(raw).hexdigest() != want:
        sys.exit("questions.json does not match the recorded hash")
    code = Path(a.code).resolve()
    sys.path[:0] = [str(code), str(code / "evals")]
    import importlib.util
    spec = importlib.util.spec_from_file_location("simulated_user", HERE.parent / "simulated_user.py")
    user = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(user)
    import harness
    from processguard import upload
    from processguard.providers import MockProvider
    from processguard.server.orchestrator import CircuitBreaker, Orchestrator, UploadOrchestrator
    from processguard.server.store import Store
    data = json.loads((HERE / "DATA.json").read_text())
    st = Store(":memory:")
    st.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")
    gate = {"approves": user.KIND} if hasattr(Orchestrator, "scope") else {}
    built = Orchestrator(st, harness.Catalog.load(), MockProvider(), CircuitBreaker(), **gate)
    norm, sha = upload.load((code / "web/public/examples/sweep_four_levels.json").read_bytes())
    cat, info, ids = upload.build_catalog(norm, "ds_blind", sha)
    up = UploadOrchestrator(st, cat, MockProvider(), None, info, ids, norm, **gate)
    rows, decisions = [], {}
    for q in json.loads(raw):
        o = built if q["dataset"] == "builtin" else up
        aid = o.create(q["text"], review_before_run=False)
        o.run(aid)
        meant = [q["scenarios"]] if "answer" in q["acceptable"] else []
        decisions[q["id"]] = user.decide(o, aid, meant)
        x = st.get(aid)
        rep = x["final_report_md"] or ""
        req, out = json.loads(x["request_json"] or "null"), json.loads(x["outcome_json"] or "null")
        claims = st.claims(aid)
        sids = (req or {}).get("scenario_ids") or []
        shows = {m: bool(sids) and all(any(c["type"] == "metric_value" and c["metric_id"] == m and c["scenario_id"] == s
                                           and f"[{c['claim_id']}]" in rep or c["type"] == "metric_value" and c["metric_id"] == m
                                           and c["scenario_id"] == s and c["rendered"] in rep for c in claims) for s in sids) for m in q["lookup"]}
        bad = harness.number_trace(st, aid)[1] if x["state"] in ("COMPLETED", "COMPLETED_FALLBACK") and q["dataset"] == "builtin" else []
        r = {"state": x["state"], "request": req, "outcome": out, "untraced": len(bad), "shows": shows,
             "discloses": bool([c for c in (req or {}).get("clauses", []) if c["status"] in ("excluded", "unused")])}
        s = score(q, r, data)
        interp = json.loads(x["interpreted_json"] or "{}")
        s["asks"] = [c["question"] for c in interp.get("clarifications", [])] if s["did"] == "clarify" else []
        s["read"] = {k: req[k] for k in ("constraints", "objective", "scenario_ids", "config_id", "extra_metrics")} if s["did"] == "answer" else None
        s["got"] = {"feasible": out["feasible_set"], "best": out["best"]} if s["did"] == "answer" else None
        rows.append(s)
    n = lambda k: sum(1 for s in rows if s.get(k))  # noqa: E731
    wrong = lambda k: [s["id"] for s in rows if s[k] is False]  # noqa: E731
    summary = {"code": a.name, "questions": len(rows), "questions_sha256": want, "fully_right": n("fully_right"), "right_behaviour": n("behaviour_ok"),
               "answered": sum(s["did"] == "answer" for s in rows), "false_acceptance": [s["id"] for s in rows if s["false_acceptance"]],
               "false_refusal": [s["id"] for s in rows if s["false_refusal"]],
               "unnecessary_clarification": [s["id"] for s in rows if s["unnecessary_clarification"]],
               "silent_omission": [s["id"] for s in rows if s.get("silent_omission")],
               "wrong_limits": wrong("limits_ok"), "wrong_goal": wrong("goal_ok"), "wrong_scenarios": wrong("scenarios_ok"),
               "wrong_config": wrong("config_ok"), "lookup_missing": wrong("lookup_ok"), "wrong_passing_set": wrong("passing_ok"),
               "wrong_best": wrong("best_ok"), "untraced_numbers": sum(s["untraced"] for s in rows),
               "errors": [s["id"] for s in rows if s["did"] == "error"], "confirmation": user.tally(decisions)}
    (HERE / "results").mkdir(exist_ok=True)
    out = HERE / "results" / f"{a.name}.json"
    if out.exists():
        sys.exit(f"{out} exists: a version is run once")
    out.write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
