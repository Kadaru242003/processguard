"""Screen an analysis against the 21-level aeration sweep, offline, from its evidence bundle.

    python3.11 tools/sweep_screen.py processguard-an_xxxx.json [--json]

Reads the request and outcome from the bundle (the file "Download evidence bundle" gives), the sweep from
data/grid/grid_results.json in this repository, and runs the same code as the sweep card on the analysis page
(processguard/sweep.py). No network, no model and no server. The output names the sweep file's SHA-256, so it can be
compared with the card.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard import sweep  # noqa: E402
from processguard.catalog import Catalog  # noqa: E402


def summary(r: dict) -> list[str]:
    if r["status"] != "ready":
        return [f"No sweep screen: {r.get('message', r['status'])}"]
    lines = [f"Sweep file SHA-256 {r['sha256']}", f"Configuration: {r['config_label']}, {r['levels']} levels"]
    for a in r["asked"]:
        lines.append(f"Asked about {a['rendered_level']}: " + ("simulated in the sweep" if a["simulated"]
                                                                  else "not simulated, nothing estimated"))
    if r["passing"] is not None:
        lines.append(f"Levels meeting every limit: {r['rendered_passing']}")
    if r["best"]:
        best = next(x for x in r["rows"] if x["level_id"] == r["best"])
        lines.append(f"Best passing level on the goal: {best['rendered_level']} "
                     f"({best['rendered'][r['objective']]})")
    c = r["compared_with_stored"]
    if c:
        lines.append(f"Stored-run answer {c['stored_best']}: {c['stored_value']}; sweep best: {c['sweep_value']}, "
                     f"{c['difference']} ({c['percent']}) {'lower' if c['lower_in_sweep'] else 'higher'}")
    o = r["other_step"]
    if o:
        lines.append(f"At the other step ({o['config_label']}), {o['rendered_level']} "
                     + ("still meets every limit" if o["meets_all"] else "does not meet every limit"))
    for x in r["rows"]:
        if any(x["level_id"] == a["level_id"] for a in r["asked"]) or x["level_id"] in (r["best"], r["lowest_passing"]):
            vals = ", ".join(f"{m}={x['rendered'][m]}" for m in x["values"])
            lines.append(f"  {x['rendered_level']}: {vals}")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("bundle", type=Path)
    ap.add_argument("--json", action="store_true", help="print the full screen as JSON")
    ap.add_argument("--sweep-file", type=Path, default=ROOT / "data" / "grid" / "grid_results.json")
    a = ap.parse_args(argv)
    b = json.loads(a.bundle.read_text())
    r = sweep.screen_file(Catalog.load(), b.get("request") or {}, b.get("outcome"), a.sweep_file)
    print(json.dumps(r, indent=2) if a.json else "\n".join(summary(r)))
    return 0 if r["status"] in ("ready", "nothing_to_screen", "config_not_swept", "metric_not_swept") else 1


if __name__ == "__main__":
    sys.exit(main())
