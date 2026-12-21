"""Deterministic tool engine: pure, read-only functions over the evidence catalog.

No tool runs a simulation, interpolates between scenarios, or searches for an optimum.
Every tool returns a ToolResult with full-precision values and the JSON paths they came from.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from itertools import count

from . import dataset_context
from .catalog import Catalog
from .metrics import METRICS, metric
from .request import Constraint

_ids = count(1)

RESULT_STABILITY = ("STABLE_ACROSS_TESTED_CONFIGS", "SENSITIVE_TO_TIMESTEP", "SENSITIVE_TO_ROUTING",
                    "SENSITIVE_TO_BOTH")


@dataclass
class ToolResult:
    result_id: str
    tool: str
    args: dict
    output: dict
    json_paths: tuple[str, ...]
    duration_ms: float
    catalog_manifest_sha256: str
    status: str = "ok"
    error: str | None = None
    extra: dict = field(default_factory=dict)


def _run(cat: Catalog, tool: str, args: dict, fn) -> ToolResult:
    t0 = time.perf_counter()
    output, paths = fn()
    return ToolResult(f"T{next(_ids)}", tool, args, output, tuple(paths),
                      round((time.perf_counter() - t0) * 1000, 3), cat.manifest_sha256)


def delta(cat: Catalog, metric_id: str, a: float, b: float) -> float:
    """Materiality threshold from the robustness study rules: 1.0 d for violation days, else 1 % of the pair mean."""
    rules = cat.robustness["rules"]
    if METRICS[metric_id].kind == "violation_days":
        return rules["DAYS_DELTA"]
    return rules["REL_DELTA"] * 0.5 * (abs(a) + abs(b))


def near_threshold_band(cat: Catalog, metric_id: str, threshold: float) -> float:
    rules = cat.robustness["rules"]
    if METRICS[metric_id].kind == "violation_days":
        return rules["DAYS_DELTA"]
    return rules["REL_DELTA"] * abs(threshold)


def passes(value: float, c: Constraint) -> bool:
    return {"<=": value <= c.value, "<": value < c.value, ">=": value >= c.value, ">": value > c.value}[c.operator]


# ------------------------------------------------------------------------------------------ tools
def list_supported_scenarios(cat: Catalog) -> ToolResult:
    def f():
        return {
            "scenarios": [dict(s) for s in cat.scenarios.values()],
            "configs": [dict(c) for c in cat.configs.values()],
            "metrics": [{"id": m.id, "label": m.label, "unit": m.unit,
                         "definition": dataset_context.metric_definition(m.id) or m.definition,
                         "not_to_be_read_as": m.not_to_be_read_as, "derived": m.derived}
                        for m in METRICS.values() if dataset_context.has_metric(m.id)],
            "statement": "Precomputed configurations only; no simulation, interpolation or optimization.",
        }, ()
    return _run(cat, "list_supported_scenarios", {}, f)


def retrieve_simulation_evidence(cat: Catalog, scenario_ids, config_id, metrics) -> ToolResult:
    def f():
        out, paths = {}, []
        for s in scenario_ids:
            out[s] = {}
            for m in metrics:
                cv = cat.value(s, config_id, m)
                out[s][m] = {"value": cv.value, "json_paths": list(cv.json_paths), "formula": cv.derived_formula}
                paths += cv.json_paths
        return out, paths
    return _run(cat, "retrieve_simulation_evidence",
                {"scenario_ids": list(scenario_ids), "config_id": config_id, "metrics": list(metrics)}, f)


def compare_scenarios(cat: Catalog, scenario_ids, config_id, metrics, baseline_id=None) -> ToolResult:
    def f():
        out, paths = {}, []
        for m in metrics:
            if metric(m).direction is None:
                continue
            vals = {}
            for s in scenario_ids:
                cv = cat.value(s, config_id, m)
                vals[s] = cv.value
                paths += cv.json_paths
            order = sorted(vals, key=lambda s: (vals[s], s))
            best = order[0]
            tied = [s for s in order if abs(vals[s] - vals[best]) <= delta(cat, m, vals[s], vals[best])]
            entry = {"values": vals, "order": order, "best": best, "tied_with_best": tied,
                     "best_is_material": len(tied) == 1}
            if baseline_id:
                entry["delta_vs_baseline"] = {s: vals[s] - vals[baseline_id] for s in scenario_ids}
            out[m] = entry
        return out, paths
    return _run(cat, "compare_scenarios", {"scenario_ids": list(scenario_ids), "config_id": config_id,
                                            "metrics": list(metrics), "baseline_id": baseline_id}, f)


def evaluate_constraints(cat: Catalog, scenario_ids, config_id, constraints) -> ToolResult:
    def f():
        rows, paths = [], []
        for s in scenario_ids:
            for i, c in enumerate(constraints):
                cv = cat.value(s, config_id, c.metric)
                v = cv.value
                ok = passes(v, c)
                margin = (c.value - v) if c.operator in ("<=", "<") else (v - c.value)
                exceed = 0.0 if ok else max(0.0, -margin)
                rows.append({"scenario_id": s, "constraint_index": i, "metric": c.metric, "operator": c.operator,
                             "threshold": c.value, "observed": v, "pass": ok, "margin": margin,
                             "exceedance": exceed,
                             "near_threshold": abs(margin) < near_threshold_band(cat, c.metric, c.value),
                             "json_paths": list(cv.json_paths)})
                paths += cv.json_paths
        feasible = [s for s in scenario_ids
                    if all(r["pass"] for r in rows if r["scenario_id"] == s)]
        best_per = {}
        for i, c in enumerate(constraints):
            rs = [r for r in rows if r["constraint_index"] == i]
            best_per[i] = sorted(rs, key=lambda r: (-r["margin"], r["scenario_id"]))[0]["scenario_id"]
        return {"rows": rows, "feasible_set": feasible, "per_constraint_best": best_per}, paths
    return _run(cat, "evaluate_constraints", {"scenario_ids": list(scenario_ids), "config_id": config_id,
                                               "constraints": [c.text() for c in constraints]}, f)


def identify_pareto_front(cat: Catalog, scenario_ids, config_id, objectives=("EQI", "OCI")) -> ToolResult:
    """Materiality-aware non-dominance, identical in rule to analyse_matrix.pareto_set for two objectives."""
    def f():
        vals, paths = {}, []
        for s in scenario_ids:
            vals[s] = {}
            for m in objectives:
                cv = cat.value(s, config_id, m)
                vals[s][m] = cv.value
                paths += cv.json_paths
        front, dominance = [], []
        for s in scenario_ids:
            dominated_by = None
            for t in scenario_ids:
                if t == s:
                    continue
                better_any, notworse_all = False, True
                for m in objectives:
                    d = delta(cat, m, vals[s][m], vals[t][m])
                    if vals[t][m] < vals[s][m] - d:
                        better_any = True
                    if not vals[t][m] <= vals[s][m] + d:
                        notworse_all = False
                if better_any and notworse_all:
                    dominated_by = t
                    break
            if dominated_by is None:
                front.append(s)
            else:
                dominance.append({"dominated": s, "by": dominated_by,
                                  "deltas": {m: vals[s][m] - vals[dominated_by][m] for m in objectives}})
        return {"objectives": list(objectives), "values": vals, "front": sorted(front), "dominance": dominance}, paths
    return _run(cat, "identify_pareto_front", {"scenario_ids": list(scenario_ids), "config_id": config_id,
                                                "objectives": list(objectives)}, f)


def calculate_tradeoffs(cat: Catalog, scenario_ids, config_id, from_id, metrics) -> ToolResult:
    def f():
        out, paths = {}, []
        for s in scenario_ids:
            if s == from_id:
                continue
            out[s] = {}
            for m in metrics:
                a, b = cat.value(from_id, config_id, m), cat.value(s, config_id, m)
                out[s][m] = {"from": a.value, "to": b.value, "change": b.value - a.value}
                paths += a.json_paths + b.json_paths
        return {"from": from_id, "changes": out}, paths
    return _run(cat, "calculate_tradeoffs", {"scenario_ids": list(scenario_ids), "config_id": config_id,
                                              "from_id": from_id, "metrics": list(metrics)}, f)


def get_ranking_robustness(cat: Catalog, metric: str) -> ToolResult:
    metric_id = metric
    def f():
        hit = cat.decision_for_metric(metric_id)
        if hit is None:
            return {"metric": metric_id, "decision": None, "class": "NOT_ASSESSED"}, ()
        did, d = hit
        return {"metric": metric_id, "decision": did, "class": d["best"]["class"], "best_at_A": d["best"]["best_at_A"],
                "best_per_config": d["best_per_config"],
                "pairs": {k: {"cls": v["cls"], "label": v["label"]} for k, v in d["pairs"].items()}}, \
            (f"/decisions/{did}/best", f"/decisions/{did}/pairs")
    return _run(cat, "get_ranking_robustness", {"metric": metric_id}, f)


def classify_stability(pass_by_key: dict[str, bool]) -> str:
    # Dec 19: an uploaded dataset has configs A (1-minute) and B (15-minute) only; a pair is compared only when both
    # of its configs exist, so the built-in four-config result is unchanged
    k = pass_by_key

    def differ(x, y):
        return x in k and y in k and k[x] != k[y]
    t = differ("A", "B") or differ("C", "D")
    r = differ("A", "C") or differ("B", "D")
    return {(False, False): "STABLE_ACROSS_TESTED_CONFIGS", (True, False): "SENSITIVE_TO_TIMESTEP",
            (False, True): "SENSITIVE_TO_ROUTING", (True, True): "SENSITIVE_TO_BOTH"}[(t, r)]


def check_sensitivity(cat: Catalog, scenario_ids, metrics, constraints=()) -> ToolResult:
    def f():
        vals, paths = {}, []
        for s in scenario_ids:
            vals[s] = {}
            for m in metrics:
                vals[s][m] = {}
                for cfg in cat.configs.values():
                    cv = cat.value(s, cfg["id"], m)
                    vals[s][m][cfg["results_key"]] = cv.value
                    paths += cv.json_paths
        cons = []
        for i, c in enumerate(constraints):
            for s in scenario_ids:
                per = {}
                for cfg in cat.configs.values():
                    cv = cat.value(s, cfg["id"], c.metric)
                    per[cfg["results_key"]] = {"value": cv.value, "pass": passes(cv.value, c)}
                    paths += cv.json_paths
                cons.append({"constraint_index": i, "scenario_id": s, "per_config": per,
                             "stability": classify_stability({k: v["pass"] for k, v in per.items()})})
        feas = {}
        for cfg in cat.configs.values():
            k = cfg["results_key"]
            feas[k] = [s for s in scenario_ids
                       if all(r["per_config"][k]["pass"] for r in cons if r["scenario_id"] == s)]
        return {"values": vals, "constraints": cons, "feasible_set_by_config": feas}, paths
    return _run(cat, "check_sensitivity", {"scenario_ids": list(scenario_ids), "metrics": list(metrics),
                                            "constraints": [c.text() for c in constraints]}, f)
