#!/usr/bin/env bash
# Real-model run for the Zyrelyx entry, on the development set only (the held-out set is never touched here).
# Run from the repository root on your Mac:   bash tools/run_real_model.sh
# Paid: worst case about 1.5 USD in total. Every call is reserved in a SQLite ledger first and the run stops
# before the ledger's limit. The token is read from HF_TOKEN if exported, otherwise typed silently here; it is
# never printed or saved.
set -uo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
PY="${PY:-$(command -v /opt/homebrew/bin/python3.11 || command -v python3.11 || command -v python3)}"
mkdir -p data
SUMMARY="data/real_model_summary.txt"
if [ -z "${HF_TOKEN:-}" ]; then
  printf "Paste your Hugging Face token (nothing will show), then press Return: "
  read -rs HF_TOKEN; echo
fi
export HF_TOKEN
[ -n "$HF_TOKEN" ] || { echo "No token given, stopping."; exit 1; }
: > "$SUMMARY"
say() { echo "$*" | tee -a "$SUMMARY"; }

say "ProcessGuard real-model run $(date -u +%Y-%m-%dT%H:%M:%SZ)"
PASSED=()
for pair in qwen deepseek; do
  out="$("$PY" evals/m4/probe_structured_output.py --live --pair "$pair" 2>&1)"
  say "probe $pair: $out"
  if printf '%s' "$out" | "$PY" -c "import sys,json; l=sys.stdin.read().split(' -> ')[0]; d=json.loads(l); sys.exit(0 if d.get('$pair')==[] else 1)" 2>/dev/null; then
    PASSED+=("$pair")
  fi
done
[ ${#PASSED[@]} -gt 0 ] || { say "Neither model passed the structured-output probe. Stopping here."; exit 1; }

for pair in "${PASSED[@]}"; do
  say "--- ProcessGuard with $pair (dev set, 40 items)"
  "$PY" evals/m4/run_m4_eval.py --set dev --provider hf --model "$pair" --live 2>&1 | tail -3 | tee -a "$SUMMARY"
  say "--- Same model alone, no ProcessGuard ($pair)"
  "$PY" evals/m5/baseline_compare.py --model "$pair" --live 2>&1 | sed -n '/^{/,$p' | tee -a "$SUMMARY"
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
echo "Done. Copy everything from the line 'ProcessGuard real-model run' down, or the file $SUMMARY, and paste it to Claude."
