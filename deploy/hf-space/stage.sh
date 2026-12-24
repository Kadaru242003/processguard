#!/usr/bin/env bash
# Builds the folder to upload to the Hugging Face Space, from an allowlist only.
# Never copies evals/ (the sealed held-out set lives there), docs/, tests/, evidence zips, data/ (except the sweep
# summary data/grid/grid_results.json) or .git.
# Usage (from the repository root):  bash deploy/hf-space/stage.sh /path/to/empty/space-folder
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"
OUT="${1:?usage: stage.sh /path/to/empty/space-folder}"
mkdir -p "$OUT"
if [ -n "$(ls -A "$OUT" | grep -v '^\.git$' || true)" ]; then echo "refusing: $OUT is not empty" >&2; exit 1; fi
cd "$ROOT"
tar --exclude='__pycache__' --exclude='node_modules' --exclude='dist' --exclude='test-results' --exclude='e2e' \
    -cf - processguard evidence pyproject.toml web | tar -xf - -C "$OUT"
# The 21-level aeration sweep, shown in the app for context only (processguard/sweep.py). Only its summary file is
# copied, never the per-run files; the folder always exists so the Docker COPY works before the sweep finishes.
mkdir -p "$OUT/sweep"
if [ -f data/grid/grid_results.json ]; then cp data/grid/grid_results.json "$OUT/sweep/grid_results.json"
else echo "The 21-level sweep has not finished; the app shows nothing for it." > "$OUT/sweep/README.txt"; fi
cp deploy/hf-space/Dockerfile "$OUT/Dockerfile"
cp deploy/hf-space/SPACE_README.md "$OUT/README.md"
[ -f LICENSE ] && cp LICENSE "$OUT/LICENSE"
# Which commit this copy is made from, shown by /healthz and /api/version. "-modified" when a staged file differs from that commit.
if COMMIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null)" && [ "$(git -C "$ROOT" rev-parse --show-toplevel)" = "$ROOT" ]; then
  [ -z "$(git -C "$ROOT" status --porcelain -- processguard evidence pyproject.toml web deploy/hf-space LICENSE data/grid/grid_results.json)" ] || COMMIT="$COMMIT-modified"
  printf '{"commit": "%s"}\n' "$COMMIT" > "$OUT/processguard/_build.json"
fi
# Safety checks: nothing sealed, nothing secret.
if find "$OUT" -name 'dataset_heldout*' | grep -q .; then echo "refusing: held-out file staged" >&2; exit 1; fi
if grep -rIlE 'hf_[A-Za-z0-9]{30,}' "$OUT" | grep -q .; then echo "refusing: something that looks like an HF token" >&2; exit 1; fi
echo "staged $(find "$OUT" -type f -not -path '*/.git/*' | wc -l) files in $OUT"
