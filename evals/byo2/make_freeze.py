"""Write evals/byo2/FREEZE.json: SHA-256 of every set file, the scoring rules and the runner, plus the code commit.

Run once, before any sealed run. run_fresh.py refuses to start if any of these hashes later differ.
"""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FILES = ["set/dev.json", "set/sealed.json", "set/files/F1_three_levels.json", "set/files/F2_six_levels.json",
         "set/files/F3_builtin_with_p95.json", "set/files/F4_six_levels_hostile.json", "set/SCORING.md",
         "set/BEHAVIOR.md", "set/WORDING_CHANGES.json", "set/ORIGINAL_HASHES.txt", "run_fresh.py"]


def main() -> int:
    code_commit = sys.argv[1]
    out = {"set": "byo-fresh-1", "frozen_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "code_commit": subprocess.run(["git", "-C", str(ROOT), "rev-parse", code_commit], capture_output=True,
                                         text=True, check=True).stdout.strip(),
           "code_bundle": {"name": "pg-byo-m2h-fix.bundle",
                           "sha256": "c03102e871454f9518e6c93dede1410791858c75257d6aa57eaf30cb32084dba"},
           "files": {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest() for f in FILES}}
    (HERE / "FREEZE.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
