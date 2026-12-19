#!/usr/bin/env bash
cd "$(dirname "$0")/../.."
[ -f data/grid/status.json ] || { echo "The grid has not started yet."; exit 0; }
/usr/bin/env python3 - <<'PY'
import json, os
s = json.load(open("data/grid/status.json"))
done = s.get("done", [])
pid = open("data/grid/pid").read().strip() if os.path.exists("data/grid/pid") else ""
alive = bool(pid) and os.system(f"kill -0 {pid} 2>/dev/null") == 0
words = {"gate": "checking against the stored results", "running_1min": "running the 1-minute levels",
         "running_15min": "running the quick 15-minute levels", "finished": "finished",
         "gate_failed": "stopped: the check against the stored results failed",
         "check_failed": "stopped: the 1-minute check failed"}
print(f"State: {words.get(s.get('state'), s.get('state'))}{'' if alive or s.get('state') == 'finished' else ' (not running now)'}")
print(f"Runs done: {len(done)} of {s.get('total', 42)}   last update {s.get('updated')}")
PY
echo "--- last log lines"; tail -n 4 data/grid/run.log 2>/dev/null
