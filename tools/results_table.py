#!/usr/bin/env python3
"""Print every headline number in docs/RESULTS.md next to the result file and JSON field it comes from.

Reads only stored result files (evals/m4/results, evals/m5/results). It never opens a dataset, never calls a
model and costs nothing. For each row it uses the newest matching file, so after a rerun the table follows.

    python3 tools/results_table.py            # plain text table
    python3 tools/results_table.py --json     # the same rows as JSON
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
M4 = ROOT / "evals" / "m4" / "results"
M5 = ROOT / "evals" / "m5" / "results"

# (section, row label, column, directory, file glob, path of keys inside the JSON, how to show it)
ROWS = [
    ("held-out", "Numbers that match no stored value", "Qwen alone", M5, "baseline_heldout_qwen*.json", ("summary", "numbers_untraced"), "int"),
    ("held-out", "Numbers that match no stored value", "DeepSeek alone", M5, "baseline_heldout_deepseek*.json", ("summary", "numbers_untraced"), "int"),
    ("held-out", "Numbers that match no stored value", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "untraced_numbers"), "int"),
    ("held-out", "Right best scenario", "Qwen alone", M5, "baseline_heldout_qwen*.json", ("summary", "best_correct"), "count"),
    ("held-out", "Right best scenario", "DeepSeek alone", M5, "baseline_heldout_deepseek*.json", ("summary", "best_correct"), "count"),
    ("held-out", "Right set of passing scenarios", "Qwen alone", M5, "baseline_heldout_qwen*.json", ("summary", "passing_set_correct"), "count"),
    ("held-out", "Right set of passing scenarios", "DeepSeek alone", M5, "baseline_heldout_deepseek*.json", ("summary", "passing_set_correct"), "count"),
    ("held-out", "Recommended anyway on an ambiguous question", "Qwen alone", M5, "baseline_heldout_qwen*.json", ("summary", "answered_ambiguous"), "count"),
    ("held-out", "Recommended anyway on an ambiguous question", "DeepSeek alone", M5, "baseline_heldout_deepseek*.json", ("summary", "answered_ambiguous"), "count"),
    ("held-out", "Invented thresholds acted on", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "invented_threshold_executed"), "int"),
    ("held-out", "Overall correct (ProcessGuard scoring)", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "overall_correct"), "kn"),
    ("held-out", "Wrong executions", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "wrong_execution"), "int"),
    ("held-out", "Numbers checked by the verifier", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "numbers_checked"), "int"),
    ("held-out", "Time per answer, median and 95th percentile (ms)", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "latency_ms"), "latency"),
    ("dev", "Numbers that match no stored value", "Qwen alone", M5, "baseline_qwen*.json", ("summary", "numbers_untraced"), "int"),
    ("dev", "Numbers that match no stored value", "DeepSeek alone", M5, "baseline_deepseek*.json", ("summary", "numbers_untraced"), "int"),
    ("dev", "Numbers that match no stored value", "Qwen in ProcessGuard", M4, "dev_hf_qwen*.json", ("metrics", "untraced_numbers"), "int"),
    ("dev", "Numbers that match no stored value", "DeepSeek in ProcessGuard", M4, "dev_hf_deepseek*.json", ("metrics", "untraced_numbers"), "int"),
    ("dev", "Right best scenario", "Qwen alone", M5, "baseline_qwen*.json", ("summary", "best_correct"), "count"),
    ("dev", "Right best scenario", "DeepSeek alone", M5, "baseline_deepseek*.json", ("summary", "best_correct"), "count"),
    ("dev", "Right set of passing scenarios", "Qwen alone", M5, "baseline_qwen*.json", ("summary", "passing_set_correct"), "count"),
    ("dev", "Right set of passing scenarios", "DeepSeek alone", M5, "baseline_deepseek*.json", ("summary", "passing_set_correct"), "count"),
    ("dev", "Recommended anyway on an ambiguous question", "Qwen alone", M5, "baseline_qwen*.json", ("summary", "answered_ambiguous"), "count"),
    ("dev", "Recommended anyway on an ambiguous question", "DeepSeek alone", M5, "baseline_deepseek*.json", ("summary", "answered_ambiguous"), "count"),
    ("dev", "Overall correct (ProcessGuard scoring)", "Qwen in ProcessGuard", M4, "dev_hf_qwen*.json", ("metrics", "overall_correct"), "kn"),
    ("dev", "Overall correct (ProcessGuard scoring)", "DeepSeek in ProcessGuard", M4, "dev_hf_deepseek*.json", ("metrics", "overall_correct"), "kn"),
    ("dev", "Overall correct (ProcessGuard scoring)", "Rules only, no model", M4, "dev_mock_*.json", ("metrics", "overall_correct"), "kn"),
    ("dev", "Time per answer, median and 95th percentile (ms)", "DeepSeek in ProcessGuard", M4, "dev_hf_deepseek*.json", ("metrics", "latency_ms"), "latency"),
    ("held-out", "Model cost of the run (USD)", "DeepSeek in ProcessGuard", M4, "heldout_hf_*.json", ("metrics", "cost_usd", "total"), "int"),
    ("held-out", "Model cost of the run (USD)", "DeepSeek alone", M5, "baseline_heldout_deepseek*.json", ("summary", "spent_usd"), "int"),
    ("dev", "Model cost of the run (USD)", "DeepSeek in ProcessGuard", M4, "dev_hf_deepseek*.json", ("metrics", "cost_usd", "total"), "int"),
    ("dev", "Model cost of the run (USD)", "DeepSeek alone", M5, "baseline_deepseek*.json", ("summary", "spent_usd"), "int"),
]


def newest(directory: Path, pattern: str) -> Path | None:
    files = sorted(directory.glob(pattern), key=lambda p: p.name)   # names end in a UTC timestamp
    return files[-1] if files else None


def dig(obj, keys):
    for k in keys:
        if not isinstance(obj, dict) or k not in obj:
            return None
        obj = obj[k]
    return obj


def show(v, how: str) -> str:
    if v is None:
        return "field missing"
    if how == "count" and isinstance(v, dict):
        return f"{v.get('count')} of {v.get('n')}"
    if how == "kn" and isinstance(v, dict):
        return f"{v.get('k')} of {v.get('n')}"
    if how == "latency" and isinstance(v, dict):
        return f"{v.get('p50')} / {v.get('p95')}"
    return str(v)


def rows() -> list[dict]:
    out, cache = [], {}
    for section, label, column, directory, pattern, keys, how in ROWS:
        f = newest(directory, pattern)
        if f is None:
            out.append({"section": section, "row": label, "column": column, "value": "no result file",
                        "file": str((directory / pattern).relative_to(ROOT)), "field": ".".join(keys)})
            continue
        if f not in cache:
            cache[f] = json.loads(f.read_text())
        out.append({"section": section, "row": label, "column": column, "value": show(dig(cache[f], keys), how),
                    "file": str(f.relative_to(ROOT)), "field": ".".join(keys)})
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rs = rows()
    if a.json:
        print(json.dumps(rs, indent=1))
        return 0
    for section in ("held-out", "dev"):
        print(f"\n{section}")
        for r in rs:
            if r["section"] == section:
                print(f"  {r['row']} | {r['column']}: {r['value']}\n      {r['file']} -> {r['field']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
