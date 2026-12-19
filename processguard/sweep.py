"""Read-only view of the 21-level aeration sweep for the app (GET /api/sweep).

The sweep (tools/grid/grid_run.py) simulated aeration from 0.50x to 1.50x after the evaluation was frozen. It is
shown beside the app for context only: the decision engine, the verifier and every measured result still answer from
the three stored runs in evidence/ (0.75x, 1.00x, 1.25x). Nothing here is read by the pipeline.

The file is data/grid/grid_results.json, or PG_SWEEP_FILE when set (the Space copies it to /app/sweep/). If the file
is missing, unreadable or not in the expected shape, the endpoint says so and shows nothing. Numbers are rendered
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
        "The app does not answer from these rows: answers, rankings and verified numbers come only from the three "
        "stored runs, which is why a question about 1.10x is still declined.")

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
            "rows": rows, "sha256": hashlib.sha256(raw).hexdigest(), "used_for_answers": False, "note": NOTE}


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
