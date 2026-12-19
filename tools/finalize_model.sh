#!/usr/bin/env bash
# Final model step for the Zyrelyx entry. Run from the repository root on your Mac:   bash tools/finalize_model.sh
#
# What it does, in order, and where it stops:
#   1. Reruns ProcessGuard on the development set with both pinned models, on the current code.
#   2. Runs the structured-output probe for both.
#   3. Picks the model with tools/select_model.py (rule fixed in that file) and records it in model_config.py.
#      If no model qualifies, it stops here and the held-out set stays locked.
#   4. Freezes prompts, model, adapter, validator, verifier and scoring (evals/m4/freeze.py) and commits only
#      the frozen files, the freeze manifest, the probe and the new development results.
#   5. Runs ProcessGuard on the held-out set once, then the same models alone on the same held-out questions.
# Paid: about 0.30 USD in total, every call reserved in a SQLite ledger first (caps 10 USD and 3 USD).
# The token is read from HF_TOKEN if exported, otherwise typed silently here; it is never printed or saved.
set -uo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
PY="${PY:-$(command -v /opt/homebrew/bin/python3.11 || command -v python3.11 || command -v python3)}"
mkdir -p data
SUMMARY="data/finalize_summary.txt"
if [ -z "${HF_TOKEN:-}" ]; then
  printf "Paste your Hugging Face token (nothing will show), then press Return: "
  read -rs HF_TOKEN; echo
fi
export HF_TOKEN
[ -n "$HF_TOKEN" ] || { echo "No token given, stopping."; exit 1; }
: > "$SUMMARY"
say() { echo "$*" | tee -a "$SUMMARY"; }
newest() { ls -t evals/m4/results/$1 2>/dev/null | head -1; }

say "ProcessGuard finalize $(date -u +%Y-%m-%dT%H:%M:%SZ)"
[ -e evals/m4/FREEZE.json ] && { say "evals/m4/FREEZE.json already exists, so the model was already frozen. Stopping."; exit 1; }

say "1/5 Development reruns on the current code"
for pair in qwen deepseek; do
  "$PY" evals/m4/run_m4_eval.py --set dev --provider hf --model "$pair" --live 2>&1 | tail -1 | tee -a "$SUMMARY"
done
DEV_Q="$(newest 'dev_hf_qwen_*.json')"; DEV_D="$(newest 'dev_hf_deepseek_*.json')"
[ -n "$DEV_Q" ] && [ -n "$DEV_D" ] || { say "A development run did not finish. Stopping."; exit 1; }

say "2/5 Structured-output probe"
"$PY" evals/m4/probe_structured_output.py --live 2>&1 | head -1 | tee -a "$SUMMARY"
PROBE="$(newest 'probe_*.json')"
[ -n "$PROBE" ] || { say "No probe result was written. Stopping."; exit 1; }

say "3/5 Selecting the model"
SEL="$("$PY" tools/select_model.py --qwen "$DEV_Q" --deepseek "$DEV_D" --probe "$PROBE" --write)"; rc=$?
say "$SEL"
[ $rc -eq 0 ] || { say "No model qualified, so nothing was frozen and the held-out set stays locked. Stopping."; exit 1; }
MODEL="$(printf '%s' "$SEL" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["selected"])')"

say "4/5 Freezing and committing"
"$PY" evals/m4/freeze.py --write --probe "$PROBE" 2>&1 | tee -a "$SUMMARY"
FILES="$("$PY" -c 'import json; print("\n".join(json.load(open("evals/m4/FREEZE.json"))["files"]))')"
# shellcheck disable=SC2086
git add evals/m4/FREEZE.json "$PROBE" "$DEV_Q" "$DEV_D" $FILES tools/select_model.py tools/finalize_model.sh \
  || { say "git add failed. Stopping before the held-out run."; exit 1; }
git commit -qm "M4: select $MODEL from the development runs and freeze model, prompts and scoring" \
  || { say "git commit failed. Stopping before the held-out run."; exit 1; }
"$PY" evals/m4/freeze.py --check >/dev/null 2>&1 || { say "The freeze check failed after the commit. Stopping."; exit 1; }
say "    frozen at commit $(git rev-parse --short HEAD) with $MODEL"

say "5/5 Held-out set, once"
"$PY" evals/m4/run_m4_eval.py --set heldout --provider hf --live 2>&1 | tail -1 | tee -a "$SUMMARY"
for pair in qwen deepseek; do
  say "--- $pair alone on the held-out questions"
  "$PY" evals/m5/baseline_compare.py --model "$pair" --live --set heldout 2>&1 | sed -n '/^{/,$p' | tee -a "$SUMMARY"
done

say "--- Spend so far (ledgers)"
"$PY" - <<'PY' 2>&1 | tee -a "$SUMMARY"
import sqlite3, os
for f in ("data/m4_usage_ledger.sqlite", "data/m5_baseline_ledger.sqlite"):
    if os.path.exists(f):
        c = sqlite3.connect(f)
        n, usd = c.execute("SELECT COUNT(*), COALESCE(SUM(COALESCE(cost_usd, reserved_usd)),0) FROM usage").fetchone()
        print(f"{f}: {n} calls, {usd:.4f} USD")
PY
echo
echo "Done. Copy everything from the line 'ProcessGuard finalize' down, or the file $SUMMARY, and paste it to Claude."
