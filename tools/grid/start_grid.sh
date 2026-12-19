#!/usr/bin/env bash
# Starts the 21-level aeration grid in the background (about 3 to 5 hours, no money, no network).
# Check progress:  bash tools/grid/grid_status.sh      Stop safely:  bash tools/grid/stop_grid.sh
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p data/grid
if [ -f data/grid/pid ] && kill -0 "$(cat data/grid/pid)" 2>/dev/null; then
  echo "The grid is already running (pid $(cat data/grid/pid)). Check it with: bash tools/grid/grid_status.sh"; exit 0
fi
PY=""
for c in ../ProcessGuard-Feasibility/.venv/bin/python ../ProcessGuard-Feasibility/venv/bin/python \
         /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import bsm2_python as b, sys; sys.exit(0 if getattr(b,"__version__","").startswith("0.0.16") else 1)' 2>/dev/null; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "No Python with bsm2-python 0.0.16 was found, so nothing was started. Paste this message to Claude."; exit 1
fi
FREE_GB=$(( $(sysctl -n hw.memsize) / 1073741824 ))
WORKERS=2; [ "$FREE_GB" -lt 16 ] && WORKERS=1
echo "Using $PY with $WORKERS parallel runs. The Mac stays awake while it runs (plugged in is best)."
nohup caffeinate -is "$PY" tools/grid/grid_run.py --workers "$WORKERS" > data/grid/console.log 2>&1 &
sleep 3
echo "Started. First a 5-minute check against the stored results, then the 21 levels."
echo "Check progress any time with: bash tools/grid/grid_status.sh"
