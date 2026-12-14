"""Build the read-only evidence pack from the research directory.

Reads (never writes) the research directory, copies the robustness results.json byte-for-byte into
evidence/source/, and writes evidence/catalog.v1.json with values copied verbatim, full SHA-256 for
every source file, and a manifest hash. Usage:

    python3.11 tools/build_evidence_pack.py --research-dir ../ProcessGuard-Feasibility
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard.catalog import (  # noqa: E402
    CATALOG_VERSION, CONFIGS, LIMITATIONS, SCENARIOS, content_hash,
)
from processguard.metrics import CATALOG_METRIC_IDS, THRESHOLDS_G_M3  # noqa: E402

SR_REL = "phase2_validation/strategy_robustness"
RESULTS_REL = f"{SR_REL}/results.json"
SUPPORTING_REL = [f"{SR_REL}/{n}" for n in (
    "RESULTS.md", "RUN_LOG.md", "RESUME_STATE.md", "EXPERIMENT_DESIGN.md", "routing_signature.json",
    "analyse_matrix.py", "run_matrix.py")]
VENDORED = ROOT / "evidence" / "source" / "strategy_robustness_results.json"
CATALOG_OUT = ROOT / "evidence" / "catalog.v1.json"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_artifact_dir(source: str) -> str:
    return f"{SR_REL}/outputs" if source.startswith("R") else "phase2_validation/outputs"


def build(research: Path) -> dict:
    results_path = research / RESULTS_REL
    raw = results_path.read_bytes()
    R = json.loads(raw)

    # B3: every cell must have passed the robustness acceptance checks
    bad = [k for k, v in R["acceptance"].items() if v.get("accepted") is not True]
    if bad:
        raise SystemExit(f"acceptance failed for {bad}")

    resume_hashes = set(re.findall(r"\b[0-9a-f]{64}\b", (research / SR_REL / "RESUME_STATE.md").read_text()))

    source_files = [{"path": RESULTS_REL, "sha256": sha256(results_path), "role": "authoritative results",
                     "hash_recorded": "build_time"}]
    for rel in SUPPORTING_REL:
        source_files.append({"path": rel, "sha256": sha256(research / rel), "role": "supporting record",
                             "hash_recorded": "build_time"})

    values, provenance = {}, {}
    influent_sha = None
    for cfg in CONFIGS:
        for s in SCENARIOS:
            cell_key = f"{s['id']}/{cfg['results_key']}"
            cell = R["cells"][cell_key]
            out = {}
            for m in CATALOG_METRIC_IDS:
                v = cell[m]
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    raise SystemExit(f"non-numeric {cell_key}.{m}")
                out[m] = v  # B1: verbatim copy
            values[f"{s['id']}/{cfg['id']}"] = out

            src = R["acceptance"][cell_key]["source"]
            d = run_artifact_dir(src)
            npz, js = research / d / f"{src}.npz", research / d / f"{src}.json"
            npz_sha, json_sha = sha256(npz), sha256(js)
            recorded = "at_run" if (npz_sha in resume_hashes and json_sha in resume_hashes) else "post_hoc"
            meta = json.loads(js.read_text())
            if meta.get("influent_sha256"):
                if influent_sha and influent_sha != meta["influent_sha256"]:
                    raise SystemExit("influent hash differs between runs")
                influent_sha = meta["influent_sha256"]
            provenance[f"{s['id']}/{cfg['id']}"] = {
                "run_id": src, "run_npz_path": f"{d}/{src}.npz", "run_json_path": f"{d}/{src}.json",
                "run_npz_sha256": npz_sha, "run_json_sha256": json_sha, "hash_recorded": recorded,
                "results_key": cell_key, "json_pointer_prefix": "/cells/" + cell_key.replace("~", "~0").replace("/", "~1"),
                "window_start_d": cell["window_start"], "window_span_d": cell["window_span_d"],
                "runtime_s": R["acceptance"][cell_key].get("runtime_s"),
                "peak_rss_mb": R["acceptance"][cell_key].get("peak_rss_mb"),
                "finished_utc": meta.get("finished_utc"),
            }

    # IC-14: 1-min cells report span 363.98958333..., 15-min cells 363.98958000... (difference ~3.3e-6 d,
    # 15-min influent timestamps stored to 5 decimals). Both are recorded per cell; agreement is checked to 1e-5 d.
    spans = [v["window_span_d"] for v in provenance.values()]
    if max(spans) - min(spans) > 1e-5:
        raise SystemExit(f"evaluation windows differ by more than 1e-5 d: {sorted(set(spans))}")

    cat = {
        "catalog_version": CATALOG_VERSION,
        "nature": "precomputed simulation results; the simulator is not executed at request time",
        "source_files": source_files,
        "simulator": {"package": "bsm2-python", "version": "0.0.16", "license": "BSD-3-Clause",
                      "mode": "open loop", "tempmodel": False},
        "influent": {"file": "dyninfluent_bsm2.csv", "sha256": influent_sha},
        "evaluation_window": {"start_d": 245.0, "end_d": R["rules"]["T_COMMON_END"],
                              "span_d": provenance["S100/ref_1min"]["window_span_d"],
                              "span_d_by_config": {c["id"]: provenance[f"S100/{c['id']}"]["window_span_d"]
                                                   for c in CONFIGS},
                              "note": "IC-14: 1-min and 15-min spans differ by ~3.3e-6 d; each claim carries its cell's span."},
        "thresholds": {**THRESHOLDS_G_M3, "unit": "g/m3", "rule": "strictly above"},
        "scenarios": SCENARIOS,
        "configs": CONFIGS,
        "values": values,
        "provenance": provenance,
        "robustness": {"decisions": R["decisions"], "pareto": R["pareto"], "rules": R["rules"]},
        "acceptance": {k: {"accepted": v["accepted"], "source": v["source"]} for k, v in R["acceptance"].items()},
        "limitations": LIMITATIONS,
    }
    h = content_hash(cat)  # excludes build_metadata (D-31); includes every source checksum
    cat["content_sha256"] = h
    cat["manifest_sha256"] = h  # backward-compatible alias
    cat["build_metadata"] = {"built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "builder": "tools/build_evidence_pack.py",
                             "note": "generated metadata; excluded from content_sha256"}
    return cat, raw


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research-dir", required=True, type=Path)
    a = ap.parse_args()
    research = a.research_dir.resolve()
    cat, raw = build(research)
    VENDORED.parent.mkdir(parents=True, exist_ok=True)
    VENDORED.write_bytes(raw)  # byte-for-byte copy; the original is only read
    if sha256(VENDORED) != cat["source_files"][0]["sha256"]:
        raise SystemExit("vendored copy hash mismatch")
    CATALOG_OUT.write_text(json.dumps(cat, indent=1, sort_keys=True) + "\n")
    print(f"catalog {CATALOG_OUT.relative_to(ROOT)}  content_sha256={cat['content_sha256']}")
    print(f"results.json sha256={cat['source_files'][0]['sha256']}")
    for k, p in sorted(cat["provenance"].items()):
        print(f"  {k:16s} {p['run_id']:24s} {p['hash_recorded']:9s} npz={p['run_npz_sha256'][:12]}")


if __name__ == "__main__":
    main()
