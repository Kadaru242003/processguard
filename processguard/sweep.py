"""The 21-level aeration sweep: a read-only table (GET /api/sweep) and a per-analysis screen
(GET /api/analyses/<id>/sweep).

The sweep (tools/grid/grid_run.py) simulated aeration from 0.50x to 1.50x after the evaluation was frozen, at the
1-minute and 15-minute steps with MATLAB-reference routing. The decision engine, the model explanation, the verifier
and every measured result still answer from the three stored runs in evidence/ (0.75x, 1.00x, 1.25x, each in four
configurations); nothing in the pipeline imports this module.

screen() then takes an analysis's own limits and goal and checks them, in code, against all 21 sweep levels: which
levels meet every limit, which passing level is best on the goal, how that compares with the stored-run answer, and
whether it still holds at the other timestep. A metric is screened only when it is present at every level and the
sweep reproduces the stored runs on it at 0.75x, 1.00x and 1.25x in both swept configurations (relative difference
at most REL_TOL); otherwise the screen names the metric and screens nothing. Every value carries its JSON pointer into
the sweep file and the file's SHA-256, and tools/sweep_screen.py recomputes the same screen offline from an evidence
bundle. There is no interpolation: a level that was not simulated is named as such.

The file is data/grid/grid_results.json, or PG_SWEEP_FILE when set (the Space copies it to /app/sweep/). If the file
is missing, unreadable or not in the expected shape, both endpoints say so and show nothing. Numbers are rendered
here, so the UI never formats or rounds a value, the same rule as every other result.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 4_000_000
STORED = {"G075": "S075", "G100": "S100", "G125": "S125"}
# (field, label, unit, decimals). Only fields present at every 1-minute level are shown.
COLUMNS = [("AE", "Aeration energy", "kWh/d", 0), ("OCI", "OCI", "index", 0), ("EQI", "EQI", "kg PU/d", 0),
           ("viol_days_SNH", "Ammonia violation days", "days", 2),
           ("viol_days_Ntot", "Total nitrogen violation days", "days", 2)]
NOTE = ("Simulated after the evaluation was frozen, with the same model, influent and days as the stored runs. "
        "Each analysis screens your limits and goal against these 21 levels in a separate card, in code. The verified "
        "answer and its explanation still come from the three stored runs, which is why it declines 1.10x while the "
        "sweep card shows the simulated 1.10x row.")

_lock = threading.Lock()
_cache: dict = {}


def sweep_file(env=os.environ) -> Path:
    return Path(env.get("PG_SWEEP_FILE") or ROOT / "data" / "grid" / "grid_results.json")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def build(raw: bytes) -> dict:
    """Turn grid_results.json bytes into the response. Raises ValueError when the shape is wrong."""
    grid = json.loads(raw)
    cells = grid.get("cells") if isinstance(grid, dict) else None
    if not isinstance(cells, dict) or not cells:
        raise ValueError("no cells")
    ids = sorted({k.split("/")[0] for k in cells if re.fullmatch(r"G\d{3}/[AB]", k)}, key=lambda i: int(i[1:]))
    one = [i for i in ids if isinstance(cells.get(f"{i}/A"), dict)]
    if not one:
        raise ValueError("no 1-minute levels")
    cols = [c for c in COLUMNS if all(_num(cells[f"{i}/A"].get(c[0])) for i in one)]
    if not cols:
        raise ValueError("no complete column")
    rows = []
    for i in one:
        a = cells[f"{i}/A"]
        level = a.get("level") if _num(a.get("level")) else int(i[1:]) / 100
        b = cells.get(f"{i}/B") if isinstance(cells.get(f"{i}/B"), dict) else {}
        ts = None
        if _num(a.get("OCI")) and _num(b.get("OCI")) and a["OCI"]:
            ts = f"{100 * abs(b['OCI'] - a['OCI']) / abs(a['OCI']):.2f}%"
        rows.append({"level_id": i, "level": level, "rendered_level": f"{level:.2f}x",
                     "stored_scenario": STORED.get(i),
                     "values": {f: a[f] for f, _, _, _ in cols},
                     "rendered": {f: f"{a[f]:,.{d}f}" for f, _, _, d in cols},
                     "timestep_oci_change": ts})
    return {"status": "ready", "levels": len(rows), "levels_15min": sum(f"{i}/B" in cells for i in ids),
            "columns": [{"id": f, "label": lab, "unit": u} for f, lab, u, _ in cols],
            "rows": rows, "sha256": hashlib.sha256(raw).hexdigest(), "used_for_answers": False,
            "screened_per_analysis": True, "note": NOTE}


def load(path: Path | None = None) -> dict:
    """The /api/sweep body. Cached by file size and modification time."""
    path = path or sweep_file()
    try:
        st = path.stat()
    except OSError:
        return {"status": "not_ready", "used_for_answers": False,
                "message": "The 21-level sweep is not published in this deployment."}
    key = (str(path), st.st_size, st.st_mtime_ns)
    with _lock:
        if _cache.get("key") == key:
            return _cache["body"]
    if st.st_size > MAX_BYTES:
        body = {"status": "unavailable", "used_for_answers": False, "message": "The sweep file is too large to show."}
    else:
        try:
            body = build(path.read_bytes())
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            body = {"status": "unavailable", "used_for_answers": False,
                    "message": "The sweep file could not be read, so nothing from it is shown."}
    with _lock:
        _cache.update(key=key, body=body)
    return body


# ------------------------------------------------------------------------------------------------ per-analysis screen
SCREEN_KEYS = {"ref_1min": "A", "ref_15min": "B"}
KEY_LABEL = {"A": "MATLAB reference routing, 1-minute step", "B": "MATLAB reference routing, 15-minute step"}
REL_TOL = 1e-6
SHOWN_WITHOUT_LIMITS = ("AE", "OCI", "EQI", "viol_days_SNH", "viol_days_Ntot")
_LEVEL = re.compile(r"(?<![\w.])(\d(?:\.\d{1,3})?)\s*(?:x\b|×|times\b)", re.I)
SCOPE = ("Screened in code against 21 levels simulated after the evaluation was frozen (0.50x to 1.50x in steps of "
         "0.05x, MATLAB-reference routing, 1-minute and 15-minute steps). The verified answer and its explanation "
         "above come only from the three stored runs. A setting between two sweep levels was not simulated and is "
         "never estimated. Simulation only: not evidence of permit compliance or of how a real plant would behave.")


def asked_levels(text: str) -> list[float]:
    """Aeration levels written in the question as multiples of the default ("1.10x", "1.1 times"), 0.3x to 2.0x."""
    out = []
    for m in _LEVEL.finditer(text or ""):
        v = round(float(m.group(1)), 3)
        if 0.3 <= v <= 2.0 and v not in out:
            out.append(v)
    return out


def _pointer(level_id: str, key: str, field: str) -> str:
    return f"/cells/{level_id}~1{key}/{field}"


def _levels(cells: dict, key: str) -> list[str]:
    ids = {k.split("/")[0] for k in cells if re.fullmatch(rf"G\d{{3}}/{key}", k) and isinstance(cells[k], dict)}
    return sorted(ids, key=lambda i: int(i[1:]))


def _level_value(cell: dict, level_id: str) -> float:
    return cell["level"] if _num(cell.get("level")) else int(level_id[1:]) / 100


def _metric(cell: dict, metric: str, level_id: str, key: str):
    """(value, json pointers) for a metric in one cell, summing the parts of a derived metric. None when missing."""
    from .metrics import DERIVED_INPUTS
    parts = DERIVED_INPUTS.get(metric, (metric,))
    if not all(_num(cell.get(p)) for p in parts):
        return None
    total = 0.0
    for p in parts:
        total += cell[p]
    return total, [_pointer(level_id, key, p) for p in parts]


def _check_metric(cat, cells: dict, metric: str) -> tuple[bool, float | None]:
    """Is the metric present at every swept level, and does the sweep reproduce the stored runs on it?"""
    worst = 0.0
    for key in ("A", "B"):
        for lid in _levels(cells, key):
            if _metric(cells[f"{lid}/{key}"], metric, lid, key) is None:
                return False, None
    for lid, sid in STORED.items():
        for key, cid in (("A", "ref_1min"), ("B", "ref_15min")):
            cell = cells.get(f"{lid}/{key}")
            got = _metric(cell, metric, lid, key) if isinstance(cell, dict) else None
            if got is None:
                return False, None
            ref = cat.value(sid, cid, metric).value
            worst = max(worst, abs(got[0] - ref) / max(abs(ref), 1e-12))
    return worst <= REL_TOL, worst


def _passes(value: float, op: str, limit: float) -> bool:
    return {"<=": value <= limit, "<": value < limit, ">=": value >= limit, ">": value > limit}[op]


def _row(cells, lid, key, metrics, constraints):
    from .claims import constraint_display, render
    cell = cells[f"{lid}/{key}"]
    level = _level_value(cell, lid)
    vals, rendered, paths = {}, {}, {}
    for m in metrics:
        v, ptrs = _metric(cell, m, lid, key)
        vals[m], rendered[m], paths[m] = v, render(m, v), ptrs
    checks = []
    for i, c in enumerate(constraints):
        v = vals[c["metric"]]
        ok = _passes(v, c["operator"], c["value"])
        d = constraint_display(c["metric"], v, c["value"], c["operator"], ok)
        checks.append({"constraint_index": i, "metric": c["metric"], "pass": ok, "observed": d["observed"],
                       "threshold": d["threshold"], "margin": d["margin"], "verdict": d["verdict"]})
    return {"level_id": lid, "level": level, "rendered_level": f"{level:.2f}x", "stored_scenario": STORED.get(lid),
            "values": vals, "rendered": rendered, "json_paths": paths, "checks": checks,
            "meets_all": all(x["pass"] for x in checks) if constraints else None}


def _join_levels(rows) -> str:
    """'1.05x to 1.25x' for a run of consecutive levels, comma-joined runs otherwise."""
    if not rows:
        return "none"
    runs, cur = [], [rows[0]]
    for r in rows[1:]:
        if int(r["level_id"][1:]) - int(cur[-1]["level_id"][1:]) == 5:
            cur.append(r)
        else:
            runs.append(cur)
            cur = [r]
    runs.append(cur)
    return ", ".join(x[0]["rendered_level"] if len(x) == 1 else f"{x[0]['rendered_level']} to {x[-1]['rendered_level']}"
                     for x in runs)


def screen(cat, request: dict, outcome: dict | None, raw: bytes) -> dict:
    """Screen one analysis's limits and goal against the sweep. Pure: same inputs, same output."""
    from .claims import render
    from .metrics import METRICS
    grid = json.loads(raw)
    cells = grid.get("cells") if isinstance(grid, dict) else None
    if not isinstance(cells, dict) or not cells:
        raise ValueError("no cells")
    sha = hashlib.sha256(raw).hexdigest()
    base = {"status": "ready", "sha256": sha, "source_file": "data/grid/grid_results.json", "scope": SCOPE}
    constraints = [dict(c) for c in (request or {}).get("constraints") or []]
    objective = ((request or {}).get("objective") or {}).get("metric")
    asked = asked_levels((request or {}).get("text", ""))
    cid = (request or {}).get("config_id") or "ref_1min"
    key = SCREEN_KEYS.get(cid)
    if key is None:
        return {**base, "status": "config_not_swept", "message": (
            "The sweep was simulated with MATLAB-reference routing only, and this analysis uses package routing, so "
            "the sweep is not screened against it.")}
    if not constraints and objective is None and not asked:
        return {**base, "status": "nothing_to_screen", "message": "This question sets no limit or goal to screen."}
    needed = list(dict.fromkeys([c["metric"] for c in constraints] + ([objective] if objective else [])))
    metrics = needed or [m for m in SHOWN_WITHOUT_LIMITS]
    agreement = {}
    for m in metrics:
        ok, worst = _check_metric(cat, cells, m)
        if not ok:
            return {**base, "status": "metric_not_swept", "metric": m, "metric_label": METRICS[m].label,
                    "message": f"{METRICS[m].label} is not in the sweep, or the sweep does not reproduce the stored "
                               "runs on it, so the sweep is not screened against this question."}
        agreement[m] = worst
    other = "B" if key == "A" else "A"
    rows = [_row(cells, lid, key, metrics, constraints) for lid in _levels(cells, key)]
    by_id = {r["level_id"]: r for r in rows}
    passing = [r for r in rows if r["meets_all"]] if constraints else list(rows)
    out = {**base, "config_key": key, "config_label": KEY_LABEL[key], "levels": len(rows),
           "metrics": [{"id": m, "label": METRICS[m].label, "unit": METRICS[m].unit} for m in metrics],
           "constraints": constraints, "objective": objective, "rows": rows,
           "agreement_with_stored_runs": {m: f"{v:.1e}" for m, v in agreement.items()},
           "agreement_worst": f"{max(agreement.values()):.1e}",
           "passing": [r["level_id"] for r in passing] if constraints else None,
           "rendered_passing": _join_levels(passing) if constraints else None,
           "lowest_passing": passing[0]["level_id"] if constraints and passing else None,
           "best": None, "tied": [], "compared_with_stored": None, "other_step": None, "asked": [],
           "stored_feasible": list((outcome or {}).get("feasible_set") or []) if outcome and constraints else None}
    if objective and passing:
        low = min(r["values"][objective] for r in passing)
        tied = [r for r in passing if r["values"][objective] == low]
        out["best"], out["tied"] = tied[0]["level_id"], [r["level_id"] for r in tied]
        stored_best = (outcome or {}).get("best")
        rev = {v: k for k, v in STORED.items()}
        if stored_best in rev and tied[0]["level_id"] != rev[stored_best]:
            s_val = by_id[rev[stored_best]]["values"][objective]
            diff = s_val - low
            out["compared_with_stored"] = {
                "stored_best": stored_best, "sweep_best": tied[0]["level_id"], "metric": objective,
                "stored_value": render(objective, s_val), "sweep_value": render(objective, low),
                "difference": render(objective, abs(diff)), "lower_in_sweep": diff > 0,
                "percent": f"{100 * abs(diff) / abs(s_val):.1f}%" if s_val else None}
    focus = out["best"] or out["lowest_passing"]
    if constraints and focus:
        o = _row(cells, focus, other, metrics, constraints)
        out["other_step"] = {"config_key": other, "config_label": KEY_LABEL[other], "level_id": focus,
                             "rendered_level": o["rendered_level"], "meets_all": o["meets_all"], "checks": o["checks"],
                             "json_paths": o["json_paths"]}
    for a in asked:
        lid = f"G{round(a * 100):03d}"
        hit = by_id.get(lid) if abs(a * 100 - round(a * 100)) < 1e-9 else None
        out["asked"].append({"level": a, "rendered_level": f"{a:.2f}x", "level_id": hit["level_id"] if hit else None,
                             "simulated": hit is not None, "stored_scenario": STORED.get(lid) if hit else None})
    return out


def screen_file(cat, request: dict, outcome: dict | None, path: Path | None = None) -> dict:
    """The /api/analyses/<id>/sweep body, or a status saying why there is none."""
    path = path or sweep_file()
    try:
        st = path.stat()
    except OSError:
        return {"status": "not_ready", "message": "The 21-level sweep is not published in this deployment."}
    if st.st_size > MAX_BYTES:
        return {"status": "unavailable", "message": "The sweep file is too large to read."}
    try:
        return screen(cat, request, outcome, path.read_bytes())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"status": "unavailable", "message": "The sweep file could not be read, so nothing from it is shown."}
