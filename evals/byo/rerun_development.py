"""Development rerun of the opened bring-your-own set (50 questions) on the present code. Rules-only reader, offline, free.

    python3.11 evals/byo/rerun_development.py --out PATH [--code PATH_TO_CHECKOUT]

This is NOT the frozen run. That one was made once with run_challenge.py, whose file and code are pinned in FREEZE.json; it
refuses to start on any other code. This script uses the frozen runner's own functions for running and scoring, on any
version, and writes only where --out says. The scenarios a question means come from its expected answer in questions.json;
evals/simulated_user.py confirms those and refuses any other set.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run(code: Path) -> dict:
    sys.path[:0] = [str(code), str(code / "evals"), str(code / "evals" / "m4"), str(code / "evals" / "byo")]
    spec = importlib.util.spec_from_file_location("run_challenge", code / "evals/byo/run_challenge.py")
    rc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rc)
    spec = importlib.util.spec_from_file_location("simulated_user", HERE.parent / "simulated_user.py")
    user = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(user)
    import scoring
    from processguard.providers import MockProvider
    items = json.loads((HERE / "questions.json").read_text())["items"]
    expected = json.loads((HERE / "expected.json").read_text())
    rows, decisions = [], {}
    for it in items:
        every = [s["id"] for s in json.loads((HERE / "uploads" / it["dataset"]).read_text())["scenarios"]]
        log = []
        with user.answering(user.intended_sets(it["accept"], every), log):
            rec = rc.run_one(it, MockProvider())
        decisions[it["id"]] = log[0] if log else None
        s = scoring.score_item(it, rec)
        answer_ok, errors = rc.answer_score(it, rec, expected)
        extra = rc.extra_checks(it, rec, expected)
        rows.append({"id": it["id"], "state": rec["state"], "executed": rec["executed"], "request_ok": s["ok"] and not extra,
                     "answer_ok": answer_ok, "errors": s["errors"] + extra + errors, "untraced": len(rec.get("untraced") or []),
                     "best": (rec["outcome"] or {}).get("best"), "feasible": (rec["outcome"] or {}).get("feasible_set")})
    done = [r for r in rows if r["answer_ok"] is not None]
    return {"set": "byo-challenge, development rerun, not the frozen run", "questions": len(rows),
            "request_ok": sum(r["request_ok"] for r in rows), "executed": len(done), "answer_ok": sum(r["answer_ok"] for r in done),
            "executed_wrong": [r["id"] for r in done if not r["answer_ok"]], "untraced": sum(r["untraced"] for r in rows),
            "confirmation": user.tally(decisions), "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--code", default=str(HERE.parents[1]))
    a = ap.parse_args()
    if HERE / "results" in Path(a.out).resolve().parents:
        print("refusing: evals/byo/results holds the frozen runs")
        return 2
    res = run(Path(a.code).resolve())
    Path(a.out).write_text(json.dumps(res, indent=1))
    print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
