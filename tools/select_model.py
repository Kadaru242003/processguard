"""Pick the production model from two development runs made with the current code, then record it.

  python tools/select_model.py --qwen <dev result> --deepseek <dev result> --probe <probe result> [--write]

Rule, fixed before the runs: a pair is eligible only if its structured-output probe passes (evals/m4/freeze.py's
checks) and its development run has zero wrong executions, zero invented thresholds and zero untraced numbers.
Among eligible pairs, the one with more development items correct wins; a tie goes to qwen, the first pin.
If no pair is eligible, nothing is selected and the held-out set stays locked.
--write sets SELECTED in processguard/model_config.py. Prints one JSON line. Reads development results only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals" / "m4"))

ORDER = ["qwen", "deepseek"]


def facts(path: Path) -> dict:
    d = json.loads(path.read_text())
    if d.get("set") != "dev":
        raise SystemExit(f"refusing: {path.name} is not a development result")
    m = d["metrics"]
    return {"file": path.name, "correct": m["overall_correct"]["k"], "n": m["overall_correct"]["n"],
            "wrong_execution": m["wrong_execution"], "invented": m["invented_threshold_executed"],
            "untraced": m.get("untraced_numbers", 0)}


def choose(results: dict[str, dict], probe_ok: dict[str, bool]) -> tuple[str | None, str]:
    eligible = [k for k in ORDER if k in results and probe_ok.get(k)]
    if not eligible:
        return None, "no pair passed the structured-output probe"
    clean = [k for k in eligible if not (results[k]["wrong_execution"] or results[k]["invented"] or results[k]["untraced"])]
    if not clean:
        return None, "every eligible pair had a wrong execution, an invented threshold or an untraced number"
    ranked = sorted(clean, key=lambda k: (-results[k]["correct"], ORDER.index(k)))
    best = ranked[0]
    why = "most items correct among pairs with a passing probe and no unsafe result"
    if len(ranked) > 1 and results[ranked[1]]["correct"] == results[best]["correct"]:
        why += " (tie broken by the fixed order)"
    return best, why


def write_selected(key: str) -> None:
    p = ROOT / "processguard" / "model_config.py"
    s = p.read_text()
    new, n = re.subn(r"^SELECTED: str \| None = .*$",
                     f'SELECTED: str | None = "{key}"   # chosen by tools/select_model.py from the development runs; '
                     "frozen before the held-out run", s, count=1, flags=re.M)
    if n != 1:
        raise SystemExit("could not find the SELECTED line in processguard/model_config.py")
    p.write_text(new)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qwen", type=Path)
    ap.add_argument("--deepseek", type=Path)
    ap.add_argument("--probe", type=Path, required=True)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    import freeze
    from processguard.model_config import CANDIDATES
    results = {k: facts(getattr(a, k)) for k in ORDER if getattr(a, k)}
    probe_ok = {k: not freeze.validate_probe(a.probe, CANDIDATES[k]) for k in results}
    key, why = choose(results, probe_ok)
    if key and a.write:
        write_selected(key)
    print(json.dumps({"selected": key, "why": why, "results": results, "probe_ok": probe_ok}))
    return 0 if key else 1


if __name__ == "__main__":
    raise SystemExit(main())
