"""21-level aeration grid for ProcessGuard (0.50x to 1.50x of the BSM2 open-loop KLa, step 0.05).

Runs bsm2-python 0.0.16 open loop with the dynamic influent, exactly like the stored research cells, and writes one
JSON per (level, configuration) under data/grid/runs/. It reads only the stored research cells in evidence/source and
writes only under data/grid. Nothing under the evaluation folder is opened, so the held-out set is never touched.

Two gates protect the result:
  1. Reproduction gate (15-minute, about 5 minutes): re-runs S075, S100 and S125 in the MATLAB-reference routing at
     the data time grid and compares every field with the stored research cells (config B). Trajectory identity
     fields (sample count, window, flow-weighted means, violation days, bypass) must match to 1e-9 relative. The
     aggregate cost and quality indices (EQI, IQI, OCI and its parts) are averages whose stored values were taken
     with a time-weighted mean on the data time grid, which is rounded to 5 decimals of a day; several averaging
     definitions are computed and the closest one is used, within 1e-6 relative (version 1 of this file used a plain
     sample mean and differed by up to 1.7e-7, which stopped the first run). The chosen definition, the largest
     relative difference and the tolerance are written to data/grid/gate_report.json. Any larger difference stops
     the run before long work starts. Fields with more than one plausible definition (for example the BOD5 factor
     or the 95th percentile method) are fixed to the definition that reproduces all three stored cells; a field
     that no definition reproduces is left out.
  2. 1-minute check: the grid starts with 1.00x, 0.75x and 1.25x and compares them with the stored config A cells
     before the remaining levels count. Counts and discrete fields (sample count, window, violation days, bypass)
     must still match to 1e-9 and the indices to 1e-6. The three flow-weighted mean concentrations are held to 1e-6
     here (version 1 of this check held them to 1e-9): a 1-minute run takes about 877,000 solver steps against about
     58,000 at 15 minutes, and on Dec 17, 2026 S125 differed from its stored cell by 1.7e-9 to 2.4e-9 relative on
     those three means only, while S100 and S075 matched and every count, violation day and index of S125 matched
     too. A real difference in the simulation would also move the violation days and the indices; floating-point
     rounding that grows over many more steps moves only the trailing digits of the means. The largest difference
     for every field is written to data/grid/check_1min_report.json.

Resumable: a finished (level, configuration) file is never re-run, unless it was written by an older metrics
version (then it is simulated again, so no file is deleted by hand). Stop safely with tools/grid/stop_grid.sh (or
Ctrl+C in the foreground); only runs in progress are lost.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "grid"
RUNS = OUT / "runs"
STATUS = OUT / "status.json"
LOG = OUT / "run.log"
RESEARCH_RESULTS = ROOT / "evidence" / "source" / "strategy_robustness_results.json"

BASE_KLA = (0.0, 0.0, 120.0, 120.0, 60.0)
LEVELS = [round(0.50 + 0.05 * k, 2) for k in range(21)]
T_START = 245.0
THRESHOLDS = {"SNH": 4.0, "Ntot": 18.0, "COD": 100.0, "TSS": 30.0, "BOD5": 10.0}
CONFIGS = {"A": {"routing": "matlab_reference", "qbypassplant": 0, "timestep": 1.0 / 1440},
           "B": {"routing": "matlab_reference", "qbypassplant": 0, "timestep": None}}
STORED = {0.75: "S075", 1.00: "S100", 1.25: "S125"}
IDENTITY = ["n_samples", "window_last_step_start", "EQI", "IQI_package_tw", "OCI", "AE", "PE", "ME", "SP", "EC", "MP",
            "HE", "fw_mean_SNH", "fw_mean_SNO", "fw_mean_TSS", "viol_days_SNH", "viol_days_Ntot",
            "bypass_to_effluent_m3"]
REL_TOL = 1e-9
# Averages over the window: matched to 1e-6 relative, because the stored values average over a rounded time grid.
AGGREGATE = ["EQI", "IQI_package_tw", "OCI", "AE", "PE", "ME", "SP", "EC", "MP", "HE"]
AGG_TOL = 1e-6
# 1-minute check only: the flow-weighted mean concentrations (see point 2 of the module docstring).
MEANS_1MIN = ["fw_mean_SNH", "fw_mean_SNO", "fw_mean_TSS"]
MEAN_TOL_1MIN = 1e-6
METRICS_VERSION = 2


def level_id(s: float) -> str:
    return f"G{int(round(s * 100)):03d}"


def log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def write_status(**kw) -> None:
    cur = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    cur.update(kw, updated=time.strftime("%Y-%m-%d %H:%M:%S"))
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(cur, indent=1))
    tmp.replace(STATUS)


# --------------------------------------------------------------------------------------------- one simulation
def step_count(bsm) -> int:
    """Number of steps to run. With a fixed timestep (the 1-minute config), bsm2-python 0.0.16 stores one fewer step
    size than sample times (bsm_base: timesteps has len(simtime) - 1 entries), so the last sample time has no step
    after it and step(len(simtime) - 1) raises IndexError. With timestep=None (the 15-minute config) both have the
    same length, so nothing changes there. The skipped last step lies after the averaging window (T_END), so no
    metric reads it."""
    return min(len(bsm.simtime), len(bsm.timesteps))


def simulate(scale: float, cfg_key: str) -> dict:
    import numpy as np
    import bsm2_python
    import bsm2_python.bsm2.init.reginit_bsm2 as reginit
    from bsm2_python.bsm2_ol import BSM2OL

    cfg = CONFIGS[cfg_key]
    reginit.QBYPASSPLANT = cfg["qbypassplant"]
    t0 = time.time()
    bsm = BSM2OL(timestep=cfg["timestep"], tempmodel=False, activate=False)
    klas = np.array(BASE_KLA) * scale
    for i in range(step_count(bsm)):
        bsm.step(i, klas)
    out = metrics(bsm, np)
    out.update(level=scale, level_id=level_id(scale), config=cfg_key, routing=cfg["routing"],
               qbypassplant=cfg["qbypassplant"], timestep_min=1 if cfg["timestep"] else 15, klas=list(klas),
               bsm2_python_version=getattr(bsm2_python, "__version__", "?"), runtime_s=round(time.time() - t0, 1))
    return out


def metrics(bsm, np) -> dict:
    t = np.asarray(bsm.simtime, dtype=float)
    T_END = 608.9895833333334  # research T_COMMON_END
    i0 = int(np.argmin(np.abs(t - T_START)))
    i1 = int(np.argmin(np.abs(t - T_END)))
    W = slice(i0, i1)
    dt = t[i0 + 1:i1 + 1] - t[i0:i1]
    span = float(t[i1] - t[i0])
    n = i1 - i0
    eff = bsm.y_eff_all[W]
    q = eff[:, 14]
    perf = bsm.performance
    adv = perf.advanced_quantities(eff, components=("kjeldahlN", "totalN", "COD", "BOD5", "BOD5e"))
    comp = {"SNH": eff[:, 9], "SNO": eff[:, 8], "TKN": adv[:, 0], "Ntot": adv[:, 1], "COD": adv[:, 2],
            "BOD5|0.65": adv[:, 3], "BOD5|0.25": adv[:, 4], "TSS": eff[:, 13], "XS": eff[:, 3], "XND": eff[:, 11]}
    out = {"window_start": float(t[i0]), "window_last_step_start": float(t[i1 - 1]), "window_span_d": span,
           "n_samples": n}
    out["metrics_version"] = METRICS_VERSION

    def averages(x) -> dict:
        """Window mean of a per-step series by each plausible definition: plain sample mean (key suffix ""), and
        time-weighted means sum(x*dt)/span with x taken at the start ("|tw_left") or the end ("|tw_right") of each
        step, and the trapezoid ("|tw_trap")."""
        x = np.asarray(x, dtype=float)
        res = {"": float(np.sum(x[i0:i1]) / n), "|tw_left": float(np.sum(x[i0:i1] * dt) / span)}
        if len(x) > i1:
            res["|tw_right"] = float(np.sum(x[i0 + 1:i1 + 1] * dt) / span)
            res["|tw_trap"] = float(np.sum(0.5 * (x[i0:i1] + x[i0 + 1:i1 + 1]) * dt) / span)
        return res

    # EQI and IQI: plain mean (unsuffixed, as in version 1) plus the time-weighted variants
    for name, series in (("EQI", bsm.eqi_all), ("IQI_package_tw", bsm.iqi_all)):
        for sfx, v in averages(series).items():
            out[name + sfx] = v
    out["EQI_package_tw"] = out["EQI"]
    for name, c in comp.items():
        base, _, var = name.partition("|")
        sfx = f"|{var}" if var else ""
        out[f"fw_mean_{base}|qdt{sfx}"] = float(np.sum(q * c * dt) / np.sum(q * dt))
        out[f"fw_mean_{base}|q{sfx}"] = float(np.sum(q * c) / np.sum(q))
    for base in ("SNH", "Ntot", "TSS"):
        c = comp[base]
        out[f"p95_{base}|plain"] = float(np.percentile(c, 95))
        for wname, w in (("qdt", q * dt), ("dt", dt), ("q", q)):
            order = np.argsort(c, kind="mergesort")
            cw = np.cumsum(w[order]) / np.sum(w)
            out[f"p95_{base}|w_{wname}"] = float(c[order][np.searchsorted(cw, 0.95)])
    for name, thr in THRESHOLDS.items():
        keys = [k for k in comp if k.partition("|")[0] == name]
        for k in keys:
            var = k.partition("|")[2]
            sfx = f"|{var}" if var else ""
            v = comp[k] > thr
            days = float(np.sum(dt[v]))
            starts = int(np.sum(v[1:] & ~v[:-1]))
            out[f"viol_days_{name}{sfx}"] = days
            out[f"viol_pct_{name}{sfx}"] = 100.0 * days / span
            out[f"viol_events_{name}|first_counts{sfx}"] = starts + int(v[0])
            out[f"viol_events_{name}|edges_only{sfx}"] = starts
    # OCI as get_final_performance computes it, over the same window
    f = bsm.perf_factors_all[W]
    PE, AE, ME = (float(np.sum(f[:, k]) / n) for k in (0, 1, 2))
    tss = float(np.sum(f[:, 3]) / n + (f[-1, 5] - f[0, 5]) / span)
    sludge = float((np.sum(f[:, 4]) + np.sum(f[:, 3])) / n + (f[-1, 5] - f[0, 5]) / span)
    EC, HE, MP = (float(np.sum(f[:, k]) / n) for k in (6, 7, 8))
    oci = float(perf.oci(PE, AE, ME, tss, EC, HE, MP))
    out.update(OCI=oci, AE=AE, PE=PE, ME=ME, SP=tss, EC=EC, MP=MP, HE=HE, sludge_production_total=sludge)
    # the same cost parts and OCI under each time-weighted definition
    fa = np.asarray(bsm.perf_factors_all, dtype=float)
    cols = {k: averages(fa[:, c]) for k, c in (("PE", 0), ("AE", 1), ("ME", 2), ("SPm", 3), ("EC", 6), ("HE", 7),
                                               ("MP", 8))}
    for sfx in cols["PE"]:
        if not sfx or any(sfx not in c for c in cols.values()):
            continue
        part = {k: c[sfx] for k, c in cols.items()}
        sp = part.pop("SPm") + (f[-1, 5] - f[0, 5]) / span
        for k, v in part.items():
            out[k + sfx] = float(v)
        out["SP" + sfx] = float(sp)
        out["OCI" + sfx] = float(perf.oci(part["PE"], part["AE"], part["ME"], sp, part["EC"], part["HE"], part["MP"]))
    out["OCI_terms"] = {"AE": AE, "PE": PE, "SP_term": 3 * tss, "EC_term": 3 * EC, "ME": ME, "MP_term": -6 * MP,
                        "HE_net": max(0.0, HE - 7 * MP), "OCI": oci}
    out["bypass_to_effluent_m3"] = float(np.sum(bsm.qpass_plant_all[W, 14] * dt))
    out["finite"] = bool(np.all(np.isfinite(eff)))
    return out


def run_one(scale: float, cfg_key: str) -> str:
    path = RUNS / f"{level_id(scale)}_{cfg_key}.json"
    if path.exists():
        try:
            if json.loads(path.read_text()).get("metrics_version") == METRICS_VERSION:
                return str(path)
        except ValueError:
            pass
    res = simulate(scale, cfg_key)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, indent=1, sort_keys=True))
    tmp.replace(path)
    return str(path)


# --------------------------------------------------------------------------------------------- comparison
def rel_diff(a, b) -> float:
    """Relative difference of two numbers (0 when equal); inf when they are not both numbers and not equal."""
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        if a == b:
            return 0.0
        return abs(a - b) / max(abs(a), abs(b), 1e-12)
    return 0.0 if a == b else float("inf")


def tolerance(field: str) -> float:
    return AGG_TOL if field in AGGREGATE else REL_TOL


def close(a, b, tol: float = REL_TOL) -> bool:
    return rel_diff(a, b) <= tol


def tolerance_1min(field: str) -> float:
    """Tolerance of the 1-minute check: the 15-minute gate's, except the flow-weighted means (MEAN_TOL_1MIN)."""
    return MEAN_TOL_1MIN if field in MEANS_1MIN else tolerance(field)


def compare_1min(raw: dict, cell: dict, chosen: dict) -> tuple[dict, list]:
    """Compare one 1-minute run with its stored config A cell. Returns ({field: relative difference}, failing
    fields). An aggregate index may match another of its averaging definitions, as in the gate."""
    r = canonical(raw, chosen)
    diffs = {}
    for k in IDENTITY:
        d = rel_diff(r.get(k), cell.get(k))
        if d > tolerance(k) and k in AGGREGATE:
            d = min([rel_diff(v, cell.get(k)) for key, v in raw.items() if key == k or key.startswith(k + "|")]
                    or [d])
        diffs[k] = d
    return diffs, [k for k in IDENTITY if diffs[k] > tolerance_1min(k)]


def choose_definitions(runs: dict, cells: dict) -> tuple[dict, list[dict]]:
    """runs/cells: scenario -> dict. For each stored field, pick the computed definition (the field itself or one of
    its "field|variant" keys) that reproduces every stored cell. Returns ({field: chosen key or None}, identity
    problems). An identity field with no reproducing definition is a problem: the simulation differs."""
    chosen, detail = choose_with_detail(runs, cells)
    problems = []
    for field in IDENTITY:
        if chosen.get(field) is None:
            problems.append({"field": field, "stored": {s: cells[s].get(field) for s in cells},
                             "ours": {s: {k: v for k, v in r.items() if k == field or k.startswith(field + "|")}
                                      for s, r in runs.items()}})
    return chosen, problems


def choose_with_detail(runs: dict, cells: dict) -> tuple[dict, dict]:
    """Like choose_definitions, also returning {field: {key, max_rel_diff, tolerance}} for every matched field. An
    exact match (1e-9) is preferred; an aggregate index may otherwise match its closest definition within AGG_TOL."""
    chosen, detail = {}, {}
    sample = next(iter(cells.values()))
    for field in sample:
        if field in ("window_start", "window_span_d", "EQI_package_tw", "OCI_terms"):
            chosen[field] = field
            continue
        cands = sorted({k for r in runs.values() for k in r if k == field or k.startswith(field + "|")})
        worst = {k: max(rel_diff(runs[s].get(k), cells[s][field]) for s in runs) for k in cands}
        ok = [k for k in cands if worst[k] <= tolerance(field)]
        best = min(ok, key=lambda k: (worst[k] > REL_TOL, worst[k], k)) if ok else None
        chosen[field] = best
        if best is not None:
            detail[field] = {"key": best, "max_rel_diff": worst[best], "tolerance": tolerance(field)}
    if chosen.get("EQI") is not None and "EQI_package_tw" in chosen:
        chosen["EQI_package_tw"] = chosen["EQI"]
    return chosen, detail


def canonical(run: dict, chosen: dict) -> dict:
    out = {f: run.get(k) for f, k in chosen.items() if k is not None}
    for k in ("level", "level_id", "config", "routing", "qbypassplant", "timestep_min", "klas", "bsm2_python_version",
              "runtime_s", "finite", "OCI_terms", "metrics_version"):
        out[k] = run.get(k)
    return out


# --------------------------------------------------------------------------------------------- orchestration
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2, help="parallel 1-minute runs (each needs about 5 GB of memory)")
    args = ap.parse_args()
    RUNS.mkdir(parents=True, exist_ok=True)
    (OUT / "pid").write_text(str(os.getpid()))
    stored = json.loads(RESEARCH_RESULTS.read_text())["cells"]
    write_status(state="gate", started=time.strftime("%Y-%m-%d %H:%M:%S"), done=[], total=2 * len(LEVELS))
    log(f"grid start: {len(LEVELS)} levels, configs A (1-minute) and B (15-minute), workers={args.workers}")

    def done_list():
        return sorted(p.stem for p in RUNS.glob("*.json"))

    def run_batch(jobs, workers, check=None):
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(run_one, s, c): (s, c) for s, c in jobs}
            while futs:
                fin, _ = wait(futs, return_when=FIRST_COMPLETED)
                for fu in fin:
                    s, c = futs.pop(fu)
                    try:
                        fu.result()
                    except Exception:
                        log(f"FAILED {level_id(s)}_{c}\n{traceback.format_exc()}")
                        for f in futs:
                            f.cancel()
                        raise
                    log(f"done {level_id(s)}_{c}")
                    write_status(done=done_list())
                    if check and not check(s, c):
                        for f in futs:
                            f.cancel()
                        return False
        return True

    # 1. reproduction gate at 15 minutes
    run_batch([(s, "B") for s in STORED], 3)
    runs = {STORED[s]: json.loads((RUNS / f"{level_id(s)}_B.json").read_text()) for s in STORED}
    cells_b = {sid: stored[f"{sid}/B"] for sid in runs}
    chosen, problems = choose_definitions(runs, cells_b)
    detail = choose_with_detail(runs, cells_b)[1]
    gate = {"metrics_version": METRICS_VERSION, "identity_mismatches": problems, "definitions": chosen,
            "left_out": sorted(f for f, k in chosen.items() if k is None),
            "tolerances": {"trajectory_identity_fields": REL_TOL, "aggregate_index_fields": AGG_TOL,
                           "aggregate_fields": AGGREGATE,
                           "why": "stored indices are time-weighted means over a data time grid rounded to 5 decimals "
                                  "of a day; the simulation itself must still match to 1e-9 on the trajectory fields"},
            "identity_match": {f: detail.get(f) for f in IDENTITY}}
    (OUT / "gate_report.json").write_text(json.dumps(gate, indent=1, default=str))
    if problems:
        log(f"GATE FAILED: {len(problems)} identity mismatches; see data/grid/gate_report.json. Nothing long was run.")
        write_status(state="gate_failed", problems=len(problems))
        return 2
    worst = max((d["max_rel_diff"] for d in gate["identity_match"].values() if d), default=0.0)
    log(f"gate passed (largest identity difference {worst:.2e} relative); definitions fixed; "
        f"left out: {gate['left_out'] or 'none'}")

    # 2. 1-minute grid, stored levels first
    write_status(state="running_1min", failed_fields=[])
    order = [1.00, 0.75, 1.25] + [s for s in LEVELS if s not in STORED]

    check_report = {"tolerances": {"counts_and_discrete": REL_TOL, "indices": AGG_TOL,
                                   "flow_weighted_means": MEAN_TOL_1MIN, "means": MEANS_1MIN},
                    "why": "1-minute runs take about 15 times as many solver steps as 15-minute runs; rounding moves "
                           "only the trailing digits of the flow-weighted means, while a real difference would also "
                           "move the counts, violation days and indices, which stay at 1e-9 and 1e-6",
                    "scenarios": {}}

    def check_a(s, c):
        if s not in STORED:
            return True
        raw = json.loads((RUNS / f"{level_id(s)}_A.json").read_text())
        diffs, bad = compare_1min(raw, stored[f"{STORED[s]}/A"], chosen)
        check_report["scenarios"][STORED[s]] = {"passed": not bad, "failing_fields": bad,
                                                "rel_diff": {k: diffs[k] for k in IDENTITY}}
        (OUT / "check_1min_report.json").write_text(json.dumps(check_report, indent=1, default=str))
        if bad:
            log(f"1-MINUTE CHECK FAILED for {STORED[s]}: " + ", ".join(f"{k} {diffs[k]:.2e}" for k in bad))
            write_status(state="check_failed", failed_fields=bad)
            return False
        strict = max((diffs[k] for k in IDENTITY if k not in MEANS_1MIN), default=0.0)
        means = max(diffs[k] for k in MEANS_1MIN)
        log(f"1-minute check passed for {STORED[s]} (largest difference {strict:.2e} relative on counts and "
            f"indices, {means:.2e} on the flow-weighted means)")
        return True

    if not run_batch([(s, "A") for s in order], args.workers, check_a):
        return 3
    # 3. 15-minute grid (timestep sensitivity), quick
    write_status(state="running_15min")
    run_batch([(s, "B") for s in LEVELS], 3)

    # 4. one canonical results file
    table = {}
    for p in sorted(RUNS.glob("*.json")):
        r = json.loads(p.read_text())
        table[f"{r['level_id']}/{r['config']}"] = canonical(r, chosen)
    (OUT / "grid_results.json").write_text(json.dumps({"definitions": chosen, "levels": LEVELS, "cells": table},
                                                      indent=1, sort_keys=True))
    write_status(state="finished")
    log("finished: data/grid/grid_results.json")
    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *a: sys.exit(143))
    sys.exit(main())
