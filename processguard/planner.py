"""Deterministic tool planner (no language model).

The same validated request always yields the same ordered plan. Arguments that depend on earlier results
are symbolic ("$feasible_set", "$best:<metric>") and are resolved by the executor; conditional steps carry
a `when` guard. The plan is logged as a `plan.created` event before any tool runs.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from . import dataset_context
from .metrics import METRICS
from .request import AnalysisRequest

STANDARD_METRICS = ("EQI", "OCI", "AE", "PE", "ME", "viol_days_SNH", "viol_days_Ntot", "viol_days_TSS",
                    "viol_days_COD", "viol_days_BOD5")


@dataclass(frozen=True)
class ToolCall:
    seq: int
    key: str            # result key used by outcome and claim stages
    tool: str
    args: dict
    when: str | None = None
    planned_by: str = "deterministic_planner"

    def to_dict(self) -> dict:
        return asdict(self)


def metric_set(req: AnalysisRequest) -> tuple[str, ...]:
    # Dec 19: an uploaded dataset may hold a subset of the standard metrics (the full list for the built-in runs)
    ms = [m for m in STANDARD_METRICS if dataset_context.has_metric(m)]
    extra = list(req.extra_metrics) + [c.metric for c in req.constraints]
    if req.objective:
        extra.insert(0, req.objective.metric)
    for m in extra:
        if m not in ms:
            ms.append(m)
    return tuple(ms)


def make_plan(req: AnalysisRequest) -> list[ToolCall]:
    """`req` must already be validated (scenario ids resolved)."""
    steps: list[tuple] = []
    if req.only_unsupported:
        steps.append(("list_supported_scenarios", "list_supported_scenarios", {}, None))
    else:
        sids, cfg = list(req.scenario_ids), req.config_id
        ms = metric_set(req)
        ranked = [m for m in ms if METRICS[m].direction is not None]
        steps.append(("retrieve_simulation_evidence", "retrieve_simulation_evidence",
                      {"scenario_ids": sids, "config_id": cfg, "metrics": list(ms)}, None))
        if req.constraints:
            steps.append(("evaluate_constraints", "evaluate_constraints",
                          {"scenario_ids": sids, "config_id": cfg, "constraints": "$constraints"}, None))
        steps.append(("compare_scenarios", "compare_scenarios",
                      {"scenario_ids": sids, "config_id": cfg, "metrics": ranked}, None))
        if req.objective and req.constraints:
            steps.append(("compare_feasible", "compare_scenarios",
                          {"scenario_ids": "$feasible_set", "config_id": cfg, "metrics": [req.objective.metric]},
                          "feasible_count>=2"))
        if len(sids) >= 2:
            steps.append(("identify_pareto_front", "identify_pareto_front",
                          {"scenario_ids": sids, "config_id": cfg, "objectives": ["EQI", "OCI"]}, None))
        ref_metric = req.objective.metric if req.objective else "EQI"
        steps.append(("calculate_tradeoffs", "calculate_tradeoffs",
                      {"scenario_ids": sids, "config_id": cfg, "from_id": f"$best:{ref_metric}", "metrics": ranked},
                      None))
        for m in ranked:
            steps.append((f"robustness:{m}", "get_ranking_robustness", {"metric": m}, None))
        sens = list(dict.fromkeys(([req.objective.metric] if req.objective else [])
                                  + [c.metric for c in req.constraints] + ["EQI", "OCI"]))
        steps.append(("check_sensitivity", "check_sensitivity",
                      {"scenario_ids": sids, "metrics": sens, "constraints": "$constraints"}, None))
        steps.append(("decide_outcome", "decide_outcome", {}, None))
        steps.append(("build_claims", "build_claims", {}, None))
    return [ToolCall(i + 1, k, t, a, w) for i, (k, t, a, w) in enumerate(steps)]
