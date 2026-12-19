#!/usr/bin/env bash
# Builds the folder for the ProcessGuard evidence dataset on the Hugging Face Hub, from an allowlist only.
# Copies the evidence catalogue, the 21-level aeration sweep (if finished), the development and held-out RESULTS,
# the freeze manifest and the baseline results. Never copies the held-out QUESTIONS file, the ledgers or .env.
# Usage (from the repository root):  bash deploy/hf-dataset/stage_dataset.sh /path/to/empty/folder
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:?usage: stage_dataset.sh /path/to/empty/folder}"
mkdir -p "$OUT"
if [ -n "$(ls -A "$OUT" | grep -v '^\.git' || true)" ]; then echo "refusing: $OUT is not empty" >&2; exit 1; fi
cd "$ROOT"
copy() { mkdir -p "$OUT/$2"; cp "$1" "$OUT/$2/"; }
copy evidence/catalog.v1.json evidence
for f in evidence/source/*.json; do [ -f "$f" ] && copy "$f" evidence/source; done
[ -f data/grid/grid_results.json ] && copy data/grid/grid_results.json aeration_sweep
[ -f data/grid/gate_report.json ] && copy data/grid/gate_report.json aeration_sweep
copy evals/m4/dataset_dev.json questions
[ -f evals/m4/FREEZE.json ] && copy evals/m4/FREEZE.json results
for f in evals/m4/results/dev_hf_*.json evals/m4/results/heldout_*.json evals/m4/results/probe_*.json \
         evals/m5/results/baseline_*.json; do
  [ -f "$f" ] && copy "$f" results
done
cp deploy/hf-dataset/DATASET_README.md "$OUT/README.md"
# Safety checks: no held-out questions file, nothing that looks like a token, no ledgers.
if find "$OUT" -name 'dataset_heldout*' | grep -q .; then echo "refusing: held-out questions staged" >&2; exit 1; fi
if find "$OUT" -name '*.sqlite' -o -name '.env*' | grep -q .; then echo "refusing: ledger or env file staged" >&2; exit 1; fi
if grep -rIlE 'hf_[A-Za-z0-9]{30,}' "$OUT" | grep -q .; then echo "refusing: something that looks like an HF token" >&2; exit 1; fi
echo "staged $(find "$OUT" -type f -not -path '*/.git/*' | wc -l) files in $OUT"
