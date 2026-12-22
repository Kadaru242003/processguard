"""Runs every red-team experiment with its recorded seed, and compares the counts with the recorded ones.

    python3.11 tools/redteam/run_all.py                     # this code, compared with recorded.json
    python3.11 tools/redteam/run_all.py --code PATH --as fbbaecd   # another checkout of ProcessGuard
    python3.11 tools/redteam/run_all.py --write             # record what this run printed

No network, no model call, no file written except recorded.json with --write. Exit code 1 when a count differs.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: name: (script, arguments after the path of the code under test)
JOBS = {"values": ("values.py", ()), "values_second": ("values_second.py", ()), "pass_fail": ("pass_fail.py", ()),
        "quantities": ("quantities.py", ()), "rankings": ("rankings.py", ()),
        **{f"questions seed {s}": ("questions.py", (str(s), str(n), "0")) for s, n in ((1, 500), (2, 500), (3, 500), (7, 300), (21, 300))},
        **{f"conversations seed {s}": ("conversations.py", (str(s), str(n))) for s, n in ((1, 350), (2, 350), (3, 350), (4, 350), (9, 150))},
        "recorded_sections": ("recorded_sections.py", ()), "recorded_pass_fail": ("recorded_pass_fail.py", ())}


def run(job, code):
    script, args = JOBS[job]
    env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "PG_LLM_MODE")} | {"PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, str(HERE / script), str(code), *args], capture_output=True, text=True, env=env, cwd=code)
    lines = r.stdout.splitlines()
    if job.startswith("recorded_"):
        lines = lines[:1]
    return lines if r.returncode == 0 else ["DID NOT RUN: " + (r.stderr.strip().splitlines() or ["?"])[-1]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", type=Path, default=HERE.parents[1])
    ap.add_argument("--as", dest="name", default="this code")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    a = ap.parse_args()
    with ThreadPoolExecutor(a.workers) as ex:
        got = dict(zip(JOBS, ex.map(lambda j: run(j, a.code.resolve()), JOBS)))
    scripts = {s: hashlib.sha256((HERE / s).read_bytes()).hexdigest() for s in sorted({s for s, _ in JOBS.values()})}
    f = HERE / "recorded.json"
    rec = json.loads(f.read_text()) if f.exists() else {"scripts": {}, "runs": {}}
    differ = [j for j in JOBS if rec["runs"].get(a.name, {}).get(j) != got[j]]
    for j, lines in got.items():
        print(f"== {j}{'  (differs from the record)' if j in differ and not a.write else ''}")
        print("\n".join("   " + x[:220] for x in lines[:26]))
    if a.write:
        rec["scripts"] = scripts
        rec["runs"][a.name] = got
        f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n")
        return 0
    if rec["scripts"] != scripts:
        print("NOTE: a script changed since the record was made")
    print(f"{len(JOBS) - len(differ)} of {len(JOBS)} experiments print exactly what was recorded")
    return 1 if differ else 0


if __name__ == "__main__":
    sys.exit(main())
