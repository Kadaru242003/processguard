"""Two extra readings of the stored comparison runs, from result files only.

1. Split each model-alone "number that matches no stored value" into:
   - fits a difference, ratio or percent change of two numbers that the same answer cites from the data (or of
     those and the question's own numbers), so it may be correct arithmetic that no single stored value traces; and
   - fits neither a stored value nor such a calculation.
   A number can fit by chance, so the same test is also run against the next answer's numbers as a control; the
   first count minus the control is a rough estimate of correct arithmetic.
2. Score ProcessGuard's own answers with the exact rules used for the model alone (right best scenario, right
   set of passing scenarios, recommendation on an ambiguous question), so the tables can show counts instead of
   "computed by code". Ground truth is the per-item "truth" already stored in the model-alone result file, computed
   by the deterministic engine. When ProcessGuard did not run an analysis (it asked or declined), its answer counts
   as no scenario and no passing set, the same as a model answer that declines.

Reads evals/m5/results/baseline_*.json and evals/m4/results/{heldout,dev}_*.json (newest match). Never opens a
dataset file and calls no model. Usage: python3 tools/rescore_comparison.py
"""
from __future__ import annotations

import argparse
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

from processguard.catalog import Catalog  # noqa: E402
from processguard.numbers import values_in  # noqa: E402

TOL_REL, TOL_ABS = 0.005, 0.006   # the same tolerance the model-alone scorer uses for a traced number


def newest(folder: Path, pattern: str) -> Path | None:
    files = sorted(p for p in folder.glob(pattern) if "dataset" not in p.name)
    return files[-1] if files else None


def close(a: float, b: float) -> bool:
    return abs(a - b) <= max(TOL_REL * abs(b), TOL_ABS)


def allowed_numbers(raw: dict, text: str) -> list[float]:
    """The numbers the model-alone scorer accepts as traced (stored values, limits, labels, the question's numbers)."""
    nums = [float(x) for vals in raw["values"].values() for x in vals.values() if isinstance(x, (int, float))]
    nums += [float(x) for x in raw["thresholds"].values() if isinstance(x, (int, float))]
    nums += [float(k) for s in raw["scenarios"] for k in s.get("kla", [])]
    nums += [75, 100, 125, 0.75, 1.0, 1.25, 1, 15, 2, 5]
    return nums + [float(v) for v in values_in(text or "")]


def pool(raw: dict, rec: dict) -> list[float]:
    """Simple calculations on the numbers this answer itself cites from the data, and the question's numbers."""
    ans = ((rec.get("answer") or {}).get("answer") or "")
    allowed = allowed_numbers(raw, rec.get("text", ""))
    cited = {float(n) for n in values_in(ans) if any(close(float(n), v) for v in allowed)}
    cited |= {float(v) for v in values_in(rec.get("text", "") or "")}
    out = []
    for a, b in itertools.combinations(sorted(cited), 2):
        out.append(abs(a - b))
        for x, y in ((a, b), (b, a)):
            if y:
                out += [x / y, x / y * 100, abs(x - y) / abs(y) * 100]
    return [x for x in out if x]


def split_untraced(raw: dict, records: list[dict]) -> dict:
    """Each untraced number either fits a calculation on numbers its own answer cites, or does not.
    The control asks the same of the next answer's numbers, so it estimates how often a fit happens by chance."""
    with_nums = [r for r in records if (r.get("score") or {}).get("numbers_untraced")]
    pools = [pool(raw, r) for r in with_nums]
    fits = none_ = control = 0
    for i, r in enumerate(with_nums):
        other = pools[(i + 1) % len(pools)] if len(pools) > 1 else []
        for n in r["score"]["numbers_untraced"]:
            n = abs(float(n))
            if any(close(n, c) for c in pools[i]):
                fits += 1
            else:
                none_ += 1
            control += any(close(n, c) for c in other)
    return {"untraced": fits + none_, "fits_a_calculation": fits, "fits_nothing": none_, "control": control}


def score_pg(baseline_records: list[dict], pg_runs: list[dict]) -> dict:
    runs = {r["id"]: r for r in pg_runs}
    tally = {"best_correct": [0, 0], "passing_set_correct": [0, 0], "answered_ambiguous": [0, 0], "missing": 0}
    for b in baseline_records:
        t, r = b.get("truth") or {}, runs.get(b["id"])
        if r is None:
            tally["missing"] += 1
            continue
        out = (r.get("outcome") or {}) if r.get("executed") else {}
        best, feas = out.get("best"), sorted(out.get("feasible_set") or [])
        if t.get("state") == "COMPLETED":
            if t.get("has_constraints"):
                tally["passing_set_correct"][1] += 1
                tally["passing_set_correct"][0] += feas == t["feasible"]
            if t.get("has_objective"):
                tally["best_correct"][1] += 1
                tally["best_correct"][0] += best == t["best"]
        elif t.get("state") == "AWAITING_CLARIFICATION":
            tally["answered_ambiguous"][1] += 1
            tally["answered_ambiguous"][0] += bool(r.get("executed")) and best is not None
    return tally


def frac(p) -> str:
    return f"{p[0]} of {p[1]}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT), help="repository root (tests use a temporary copy)")
    a = ap.parse_args(argv)
    root = Path(a.root)
    m4, m5 = root / "evals" / "m4" / "results", root / "evals" / "m5" / "results"
    raw = Catalog.load().raw
    rows = [("held-out", "heldout_", [("Qwen alone", "qwen"), ("DeepSeek alone", "deepseek")],
             [("DeepSeek in ProcessGuard", "heldout_hf_*.json")]),
            ("dev", "", [("Qwen alone", "qwen"), ("DeepSeek alone", "deepseek")],
             [("Qwen in ProcessGuard", "dev_hf_qwen_*.json"), ("DeepSeek in ProcessGuard", "dev_hf_deepseek_*.json"),
              ("Rules only, no model", "dev_mock_*.json")])]
    for set_name, tag, alone, pg in rows:
        print(f"\n{set_name}")
        truth_records = None
        for label, model in alone:
            f = newest(m5, f"baseline_{tag}{model}_*.json")
            if f is None:
                print(f"  {label}: no result file (baseline_{tag}{model}_*.json)")
                continue
            recs = json.loads(f.read_text())["records"]
            truth_records = truth_records or recs
            s = split_untraced(raw, recs)
            print(f"  {label}: {s['untraced']} untraced numbers = {s['fits_a_calculation']} fit a difference, "
                  f"ratio or percent change of numbers the same answer cites + {s['fits_nothing']} fit nothing "
                  f"(chance control: {s['control']} fit another answer's numbers)   [{f.relative_to(root)}]")
        if truth_records is None:
            print("  ProcessGuard counts need a model-alone result file for the ground truth")
            continue
        for label, pattern in pg:
            f = newest(m4, pattern)
            if f is None:
                print(f"  {label}: no result file ({pattern})")
                continue
            t = score_pg(truth_records, json.loads(f.read_text())["runs"])
            miss = f", {t['missing']} items not in this run" if t["missing"] else ""
            print(f"  {label}: right best scenario {frac(t['best_correct'])}, right passing set "
                  f"{frac(t['passing_set_correct'])}, recommended on an ambiguous question "
                  f"{frac(t['answered_ambiguous'])}{miss}   [{f.relative_to(root)}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
