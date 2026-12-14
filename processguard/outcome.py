"""Deterministic outcome decision. Code, not a language model, decides feasibility."""
from __future__ import annotations

from dataclasses import dataclass, field

from .request import AnalysisRequest

HEADLINES = {
    "NOT_ANSWERABLE": "This request cannot be answered from the tested scenarios.",
    "INFEASIBLE": "None of the tested operating scenarios satisfies all selected constraints.",
    "FEASIBLE_UNIQUE": "Among the tested scenarios, only {s} satisfies all selected constraints in the {config} configuration.",
    "FEASIBLE_BEST": "Among the tested scenarios that satisfy your constraints, {s} ranks best on {objective}.",
    "FEASIBLE_TIE": "Several tested scenarios satisfy your constraints and are tied on {objective} within the materiality threshold.",
    "FEASIBLE_NO_OBJECTIVE": "Several tested scenarios satisfy your constraints; no objective was selected.",
    "COMPARISON_ONLY": "Comparison of tested scenarios (no constraints selected).",
}


@dataclass
class Outcome:
    cls: str
    headline: str
    feasible_set: list[str]
    best: str | None = None
    tied: list[str] = field(default_factory=list)
    closest_under_priority: str | None = None
    flags: list[dict] = field(default_factory=list)


def decide_outcome(req: AnalysisRequest, results: dict) -> Outcome:
    cfg = req.config_id
    if req.only_unsupported:
        return Outcome("NOT_ANSWERABLE", HEADLINES["NOT_ANSWERABLE"], [])
    if not req.constraints:
        o = Outcome("COMPARISON_ONLY", HEADLINES["COMPARISON_ONLY"], list(req.scenario_ids))
    else:
        feas = results["evaluate_constraints"].output["feasible_set"]
        if not feas:
            o = Outcome("INFEASIBLE", HEADLINES["INFEASIBLE"], [])
            if req.priority_order:
                o.closest_under_priority = _closest_under_priority(req, results)
        elif len(feas) == 1:
            o = Outcome("FEASIBLE_UNIQUE", HEADLINES["FEASIBLE_UNIQUE"].format(s=feas[0], config=cfg), feas,
                        best=feas[0])
        elif req.objective is None:
            o = Outcome("FEASIBLE_NO_OBJECTIVE", HEADLINES["FEASIBLE_NO_OBJECTIVE"], feas)
        else:
            m = req.objective.metric
            cmp_ = results["compare_feasible"].output[m]
            if cmp_["best_is_material"]:
                o = Outcome("FEASIBLE_BEST", HEADLINES["FEASIBLE_BEST"].format(s=cmp_["best"], objective=m), feas,
                            best=cmp_["best"])
            else:
                o = Outcome("FEASIBLE_TIE", HEADLINES["FEASIBLE_TIE"].format(objective=m), feas,
                            tied=cmp_["tied_with_best"])
    # flags
    if "evaluate_constraints" in results:
        for r in results["evaluate_constraints"].output["rows"]:
            if r["near_threshold"]:
                o.flags.append({"code": "NEAR_THRESHOLD", "scenario_id": r["scenario_id"],
                                "constraint_index": r["constraint_index"]})
    if "check_sensitivity" in results:
        for r in results["check_sensitivity"].output["constraints"]:
            if r["stability"] != "STABLE_ACROSS_TESTED_CONFIGS":
                o.flags.append({"code": r["stability"], "scenario_id": r["scenario_id"],
                                "constraint_index": r["constraint_index"]})
    return o


def _closest_under_priority(req: AnalysisRequest, results: dict) -> str | None:
    """Only when the user states a priority order: the scenario passing the highest-priority constraint
    with the largest margin. Always labelled 'still violates a selected constraint'."""
    rows = results["evaluate_constraints"].output["rows"]
    for pm in req.priority_order:
        idx = [i for i, c in enumerate(req.constraints) if c.metric == pm]
        if not idx:
            continue
        cand = [r for r in rows if r["constraint_index"] == idx[0] and r["pass"]]
        if cand:
            return sorted(cand, key=lambda r: (-r["margin"], r["scenario_id"]))[0]["scenario_id"]
    return None
