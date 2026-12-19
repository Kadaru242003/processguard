#!/usr/bin/env bash
# Stops the grid safely. Finished levels are kept; starting it again skips them.
cd "$(dirname "$0")/../.."
if [ -f data/grid/pid ] && kill -0 "$(cat data/grid/pid)" 2>/dev/null; then
  PID=$(cat data/grid/pid)
  pkill -TERM -P "$PID" 2>/dev/null; kill -TERM "$PID" 2>/dev/null
  sleep 2; pkill -f "tools/grid/grid_run.py" 2>/dev/null
  echo "Stopped. Finished levels are kept. To continue later: bash tools/grid/start_grid.sh"
else
  echo "The grid is not running."
fi
