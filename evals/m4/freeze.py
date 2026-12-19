"""M4 evaluation freeze. The held-out set may be run only after the prompts, the model configuration, the adapter,
the validator, the verifier and the scoring code are frozen by this file's manifest and committed.

  python evals/m4/freeze.py --write --probe evals/m4/results/probe_<ts>.json
        # writes evals/m4/FREEZE.json; refuses without a selected model and valid probe evidence for it
  git add evals/m4/FREEZE.json && git commit -m "M4: freeze model, prompts and scoring"
  python evals/m4/run_m4_eval.py --set heldout ...   # verifies the manifest and the commit first
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

M4 = ROOT / "evals" / "m4"
FREEZE = M4 / "FREEZE.json"
HELDOUT = M4 / "dataset_heldout.json"
DATASET_MANIFEST = M4 / "DATASETS.sha256"
CODE_FILES = ["processguard/model_config.py", "processguard/hf_router.py", "processguard/llm_contract.py",
              "processguard/numbers.py", "processguard/interpret.py", "processguard/validator.py",
              "processguard/verifier.py", "processguard/explain.py", "processguard/budget.py",
              "processguard/server/orchestrator.py", "evals/m4/scoring.py", "evals/m4/run_m4_eval.py",
              "evals/m4/freeze.py", "evals/m4/dataset_heldout.json", "evals/m4/dataset_dev.json",
              "evals/m4/DATASETS.sha256", "evals/m4/probe_structured_output.py"]


class FreezeError(RuntimeError):
    pass


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen_files() -> list[str]:
    from processguard.hf_router import PROMPT_VERSIONS
    return CODE_FILES + [f"processguard/prompts/{v}.md" for v in PROMPT_VERSIONS.values()]


PROBE_TEXT = "Keep ammonia violations at or below 5 days and minimize aeration energy."


def _identity_problems(stage: str, r: dict, spec) -> list[str]:
    """Compare the RETURNED identity fields with the configured pin (no recorded verdict is trusted)."""
    from processguard.model_config import returned_model_matches, returned_provider_matches
    probs = []
    rm, rp = r.get("returned_model"), r.get("returned_provider")
    if not isinstance(rm, str) or not rm.strip():
        probs.append(f"{stage}: returned model identifier missing")
    elif not returned_model_matches(spec, rm, r.get("router_layer")):
        probs.append(f"{stage}: returned model {rm!r} is not {spec.model}")
    if not isinstance(rp, str) or not rp.strip():
        probs.append(f"{stage}: returned provider identifier missing")
    elif not returned_provider_matches(spec, rp):
        probs.append(f"{stage}: returned provider {rp!r} is not {spec.provider}")
    return probs


def probe_problems(pr: dict, spec) -> list[str]:
    """Every check recomputed from the recorded evidence: pin, returned identity, schema hashes, the raw output
    (hash, JSON, strict schema, deterministic adapter) and errors. Booleans in the file (if any) are ignored."""
    from processguard.llm_contract import (EXPLAIN_SCHEMA, INTERPRET_SCHEMA, ContractError, adapt_interpretation,
                                           check_schema, explanation_from_model, schema_sha256)
    if not isinstance(pr, dict):
        return ["probe evidence is not an object"]
    probs = []
    if pr.get("schema_sha256") != {"interpret": schema_sha256(INTERPRET_SCHEMA), "explain": schema_sha256(EXPLAIN_SCHEMA)}:
        probs.append("probe was run against different schemas")
    if pr.get("probe_text") != PROBE_TEXT:
        probs.append("probe request text differs from the frozen probe text")
    pair = (pr.get("pairs") or {}).get(spec.key)
    if not isinstance(pair, dict):
        return probs + [f"probe has no result for {spec.key}"]
    for stage, schema in (("interpret", INTERPRET_SCHEMA), ("explain", EXPLAIN_SCHEMA)):
        r = pair.get(stage)
        if not isinstance(r, dict):
            probs.append(f"{stage}: no probe record")
            continue
        if r.get("pinned_id") != spec.pinned_id:
            probs.append(f"{stage}: probe was not sent to the selected pin {spec.pinned_id}")
        if r.get("error"):
            probs.append(f"{stage}: probe error {str(r['error'])[:80]}")
        probs += _identity_problems(stage, r, spec)
        raw = r.get("raw_text")
        if not isinstance(raw, str):
            probs.append(f"{stage}: raw output missing")
            continue
        if r.get("raw_sha256") != hashlib.sha256(raw.encode()).hexdigest():
            probs.append(f"{stage}: raw output hash mismatch")
        try:
            obj = json.loads(raw)
        except ValueError:
            probs.append(f"{stage}: raw output is not JSON")
            continue
        errs = check_schema(obj, schema)
        if errs:
            probs.append(f"{stage}: schema validation failed: {errs[:3]}")
            continue
        try:
            if stage == "interpret":
                adapted = adapt_interpretation(obj, PROBE_TEXT, f"probe {spec.pinned_id}")
                if adapted["provenance"]["failures"]:
                    probs.append(f"{stage}: adapter grounding failures {adapted['provenance']['failures'][:2]}")
            else:
                explanation_from_model(obj)
        except ContractError as e:
            probs.append(f"{stage}: adapter rejected the output: {str(e)[:80]}")
    return probs


def validate_probe(probe_path: Path, spec) -> list[str]:
    """Problems with the recorded structured-output probe for `spec` (empty list = acceptable evidence)."""
    if not probe_path.is_file():
        return [f"probe evidence {probe_path} does not exist"]
    try:
        pr = json.loads(probe_path.read_text())
    except ValueError:
        return ["probe evidence is not JSON"]
    return probe_problems(pr, spec)


def manifest(root: Path = ROOT, probe: str | None = None) -> dict:
    from processguard import model_config
    if not model_config.SELECTED:
        raise FreezeError("no model selected in processguard/model_config.py")
    spec = model_config.CANDIDATES[model_config.SELECTED]
    if not probe:
        raise FreezeError("probe evidence is required (--probe evals/m4/results/probe_<ts>.json)")
    probs = validate_probe(root / probe, spec)
    if probs:
        raise FreezeError("probe evidence rejected: " + "; ".join(probs))
    return {"selected": model_config.SELECTED, "pinned_id": spec.pinned_id,
            "probe": {"path": probe, "sha256": sha(root / probe)},
            "files": {f: sha(root / f) for f in frozen_files()}}


def check_dataset_commitment(root: Path = ROOT) -> None:
    want = dict(line.split()[::-1] for line in (root / "evals/m4/DATASETS.sha256").read_text().split("\n") if line)
    for name, h in want.items():
        if sha(root / "evals/m4" / name) != h:
            raise FreezeError(f"{name} differs from its recorded hash")


def verify_freeze(root: Path = ROOT, git=True) -> dict:
    """Raises FreezeError unless FREEZE.json exists, matches every frozen file, and is committed with them."""
    f = root / "evals/m4/FREEZE.json"
    if not f.exists():
        raise FreezeError("evals/m4/FREEZE.json does not exist: the held-out set is locked until the freeze")
    check_dataset_commitment(root)
    fz = json.loads(f.read_text())
    bad = [p for p, h in fz["files"].items() if not (root / p).exists() or sha(root / p) != h]
    if bad:
        raise FreezeError(f"frozen files changed since the freeze: {bad}")
    probe = (fz.get("probe") or {}).get("path")
    if not probe or not (root / probe).is_file() or sha(root / probe) != fz["probe"].get("sha256"):
        raise FreezeError("probe evidence missing or changed since the freeze")
    now = manifest(root, probe)          # re-validates the probe content against the current pin and schemas
    if now["files"] != fz["files"] or now["pinned_id"] != fz["pinned_id"]:
        raise FreezeError("current configuration does not match the freeze manifest")
    if git:
        dirty = subprocess.run(["git", "status", "--porcelain", "--", "evals/m4/FREEZE.json", probe, *fz["files"]],
                               cwd=root, capture_output=True, text=True).stdout.strip()
        if dirty:
            raise FreezeError(f"uncommitted changes to frozen files:\n{dirty}")
        commit = subprocess.run(["git", "log", "-1", "--format=%H", "--", "evals/m4/FREEZE.json"], cwd=root,
                                capture_output=True, text=True).stdout.strip()
        if not commit:
            raise FreezeError("FREEZE.json is not committed")
        fz["freeze_commit"] = commit
    return fz


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--probe", help="recorded probe result (relative path) for the selected pair")
    a = ap.parse_args()
    if a.write:
        check_dataset_commitment()
        m = manifest(probe=a.probe)
        m["frozen_at_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        m["heldout_sha256"] = m["files"]["evals/m4/dataset_heldout.json"]
        FREEZE.write_text(json.dumps(m, indent=1, sort_keys=True) + "\n")
        print(f"wrote {FREEZE.relative_to(ROOT)}; commit it before running the held-out set")
    if a.check:
        print(json.dumps(verify_freeze(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
