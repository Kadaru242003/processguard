"""Freeze the bring-your-own challenge set before any run.

    python3 evals/byo/freeze.py --write     # once, after the user's review; then commit FREEZE.json with the set
    python3 evals/byo/freeze.py --check     # what run_challenge.py does before it opens anything

FREEZE.json records the SHA-256 of the questions, the expected answers, the three upload files and the code that
answers them (the git tree hash of processguard/ and of the prompts), plus the commit it was written on. The runner
refuses to start unless every hash matches, FREEZE.json is committed, and the working tree has no change to any of
those files. Nothing in this script calls a model.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "evals" / "byo"
FILES = ["evals/byo/questions.json", "evals/byo/expected.json", "evals/byo/expected_answers.py",
         "evals/byo/make_questions.py", "evals/byo/run_challenge.py", "evals/byo/UPLOADS_SHA256.json",
         "evals/byo/uploads/sweep_four_levels.json", "evals/byo/uploads/sweep_five_levels.json",
         "evals/byo/uploads/sweep_four_levels_hostile.json"]
TREES = ["processguard"]


class FreezeError(RuntimeError):
    pass


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def sha(path: str) -> str:
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def current() -> dict:
    return {"files": {f: sha(f) for f in FILES}, "trees": {t: _git("rev-parse", f"HEAD:{t}") for t in TREES}}


def check() -> dict:
    fz_path = HERE / "FREEZE.json"
    if not fz_path.exists():
        raise FreezeError("evals/byo/FREEZE.json does not exist: the set is not frozen")
    if _git("status", "--porcelain", "--", "evals/byo", *TREES):
        raise FreezeError("uncommitted changes under evals/byo or processguard/: commit or discard them first")
    if _git("ls-files", "evals/byo/FREEZE.json") == "":
        raise FreezeError("FREEZE.json is not committed")
    fz = json.loads(fz_path.read_text())
    now = current()
    bad = [f for f in FILES if fz["files"].get(f) != now["files"][f]] + \
          [t for t in TREES if fz["trees"].get(t) != now["trees"][t]]
    if bad:
        raise FreezeError(f"changed since the freeze: {bad}")
    return fz


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    ap.add_argument("--reviewer", default="none")
    a = ap.parse_args()
    if a.write:
        if (HERE / "FREEZE.json").exists():
            print("refusing: FREEZE.json already exists; the set is frozen once")
            return 2
        if _git("status", "--porcelain", "--", *TREES):
            print("refusing: commit the code first, so the tree hashes name a commit")
            return 2
        out = {**current(), "written_on_commit": _git("rev-parse", "HEAD"), "reviewer": a.reviewer,
               "note": "Written before any run of ProcessGuard on these questions."}
        (HERE / "FREEZE.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
        print("wrote evals/byo/FREEZE.json; commit it before running")
        return 0
    try:
        fz = check()
    except FreezeError as e:
        print(f"not frozen: {e}")
        return 1
    print(f"frozen at {fz['written_on_commit'][:12]}; every hash matches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
