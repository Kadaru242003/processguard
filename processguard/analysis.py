"""Deterministic planner and analysis pipeline (M1).

request -> deterministic plan -> tools -> outcome -> claims -> deterministic report.
No language model is involved anywhere in this module.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import tools as T
from .catalog import Catalog
from .claims import Claim, ClaimBuilder, concern_metrics, constraint_display, render
from .metrics import METRICS
from .outcome import Outcome, decide_outcome
from .planner import STANDARD_METRICS, make_plan, metric_set  # noqa: F401
from .request import AnalysisRequest

@dataclass
class AnalysisResult:
    request: AnalysisRequest
    plan: list[str]
    results: dict
    outcome: Outcome
    claims: list[Claim]
    metrics: tuple[str, ...]

    def claims_of(self, type_: str) -> list[Claim]:
        return [c for c in self.claims if c.type == type_]


def _stability_of_sets(fs: dict[str, list[str]]) -> str:
    def differ(x, y):  # Dec 19: only pairs whose configs both exist (an upload has A and B)
        return x in fs and y in fs and fs[x] != fs[y]
    t = differ("A", "B") or differ("C", "D")
    r = differ("A", "C") or differ("B", "D")
    return {(False, False): "STABLE_ACROSS_TESTED_CONFIGS", (True, False): "SENSITIVE_TO_TIMESTEP",
            (False, True): "SENSITIVE_TO_ROUTING", (True, True): "SENSITIVE_TO_BOTH"}[(t, r)]


def plan_names(plan) -> list[str]:
    out = []
    for c in plan:
        if c.tool == "get_ranking_robustness":
            out.append(f"get_ranking_robustness({c.args['metric']})")
        elif c.key == "compare_feasible":
            out.append("compare_scenarios(feasible)")
        else:
            out.append(c.tool)
    return out


def run_analysis(cat: Catalog, request: AnalysisRequest, on_event=None) -> AnalysisResult:
    """Execute the deterministic plan. `on_event(type, payload)` receives plan and tool events."""
    emit = on_event or (lambda *_: None)
    req = request.validated(cat)
    plan = make_plan(req)
    emit("plan.created", {"steps": [c.to_dict() for c in plan]})
    R: dict = {"robustness": {}}
    executed: list = []
    out = None
    claims: list = []
    ms = metric_set(req)
    ranked = tuple(m for m in ms if METRICS[m].direction is not None)

    def resolve(v):
        if v == "$constraints":
            return req.constraints
        if v == "$feasible_set":
            return R["evaluate_constraints"].output["feasible_set"]
        if isinstance(v, str) and v.startswith("$best:"):
            return R["compare_scenarios"].output[v[6:]]["best"]
        return tuple(v) if isinstance(v, list) else v

    for call in plan:
        if call.when == "feasible_count>=2" and len(R["evaluate_constraints"].output["feasible_set"]) < 2:
            emit("tool.skipped", {"seq": call.seq, "tool": call.tool, "key": call.key, "reason": call.when})
            continue
        executed.append(call)
        emit("tool.started", {"seq": call.seq, "tool": call.tool, "key": call.key})
        if call.tool == "decide_outcome":
            out = decide_outcome(req, R, lambda m, a, b: T.delta(cat, m, a, b))
            emit("outcome.decided", {"class": out.cls, "feasible_set": out.feasible_set, "best": out.best,
                                     "flags": out.flags})
            continue
        if call.tool == "build_claims":
            claims = build_claims(cat, req, R, out, ms, ranked)
            emit("claims.built", {"count": len(claims)})
            continue
        args = {k: resolve(v) for k, v in call.args.items()}
        res = getattr(T, call.tool)(cat, **args)
        res.result_id = f"T{call.seq}"  # deterministic per analysis, so a replay reproduces identical claims
        if call.tool == "get_ranking_robustness":
            R["robustness"][call.args["metric"]] = res
        else:
            R[call.key] = res
        emit("tool.completed", {"seq": call.seq, "tool": call.tool, "key": call.key, "result_id": res.result_id,
                                "duration_ms": res.duration_ms, "n_json_paths": len(res.json_paths)})
    if out is None:
        out = decide_outcome(req, R, lambda m, a, b: T.delta(cat, m, a, b))
        emit("outcome.decided", {"class": out.cls, "feasible_set": out.feasible_set, "best": out.best,
                                 "flags": out.flags})
        ms = ()
    if not R["robustness"]:
        R.pop("robustness")
    return AnalysisResult(req, plan_names(executed), R, out, claims, ms)


def build_claims(cat, req, R, out, ms, ranked) -> list[Claim]:
    b = ClaimBuilder(cat, req)
    sids = req.scenario_ids
    ev = R["retrieve_simulation_evidence"].result_id
    for s in sids:
        for m in ms:
            b.metric_value(s, m, ev)

    sens = R["check_sensitivity"].output
    if req.constraints:
        er = R["evaluate_constraints"]
        for row in er.output["rows"]:
            srow = next(x for x in sens["constraints"] if x["scenario_id"] == row["scenario_id"]
                        and x["constraint_index"] == row["constraint_index"])
            b.constraint_result(row, srow, er.result_id)
        fs = sens["feasible_set_by_config"]
        b.set_claim("feasibility", list(er.output["feasible_set"]),
                    ", ".join(er.output["feasible_set"]) or "none", sids, er.json_paths, er.result_id,
                    stability=_stability_of_sets(fs), detail={"feasible_set_by_config": fs}, all_configs=True)
        for row in sens["constraints"]:
            if row["stability"] != "STABLE_ACROSS_TESTED_CONFIGS":
                c = req.constraints[row["constraint_index"]]
                paths = [p for p in R["check_sensitivity"].json_paths
                         if p.endswith("/" + c.metric) and f"/{row['scenario_id']}~1" in p]
                b.set_claim("sensitivity", row["stability"], row["stability"].replace("_", " ").lower(),
                            [row["scenario_id"]], paths, R["check_sensitivity"].result_id, metric_id=c.metric,
                            stability=row["stability"], scenario_id=row["scenario_id"], all_configs=True,
                            detail={"constraint_index": row["constraint_index"],
                                    "per_config": row["per_config"],
                                    "rendered_per_config": {k: constraint_display(c.metric, v["value"], c.value,
                                                                                  c.operator, v["pass"])["observed"]
                                                            for k, v in row["per_config"].items()}})

    cmp_ = R["compare_scenarios"]
    for m in ranked:
        e = cmp_.output[m]
        paths = [p for p in cmp_.json_paths if p.endswith("/" + m)] or \
            [p for p in cmp_.json_paths if any(p.endswith("/" + x) for x in ("AE", "PE", "ME"))]
        b.set_claim("ranking", e["best"], e["best"], sids, paths, cmp_.result_id, metric_id=m,
                    detail={"order": e["order"], "tied_with_best": e["tied_with_best"],
                            "best_is_material": e["best_is_material"]})

    if "identify_pareto_front" in R:
        pr = R["identify_pareto_front"]
        b.set_claim("pareto", pr.output["front"], "{" + ", ".join(pr.output["front"]) + "}", sids,
                    pr.json_paths, pr.result_id, detail={"objectives": pr.output["objectives"],
                                                         "dominance": pr.output["dominance"],
                                                         "catalog_pareto_set": cat.robustness["pareto"]["sets"].get(
                                                             cat.config(req.config_id)["results_key"])})
        for d in pr.output["dominance"]:
            for m in pr.output["objectives"]:
                b.difference(d["dominated"], d["by"], m, pr.result_id)

    of_interest = list(out.feasible_set) + ([out.closest_under_priority] if out.closest_under_priority else [])
    constrained = {c.metric for c in req.constraints}
    for s in dict.fromkeys(of_interest):
        for m in concern_metrics():
            if m not in constrained and cat.value(s, req.config_id, m).value > 0:
                b.unconstrained_concern(s, m, ev)

    src = R.get("evaluate_constraints") or cmp_
    oc = b.set_claim("outcome", out.cls, out.cls, sids, src.json_paths, src.result_id,
                     detail={"headline": out.headline, "feasible_set": out.feasible_set, "best": out.best,
                             "closest_under_priority": out.closest_under_priority})
    if out.comparison is not None:
        _bounded_comparison_claims(b, out, cmp_, oc)
    return b.claims


def _bounded_comparison_claims(b: ClaimBuilder, out: Outcome, cmp_, outcome_claim: Claim) -> None:
    """Attach claim references to the bounded comparison (M4 review 3 P0-B): the value claim of every compared
    scenario, the ranking claim, and, for a winner, a difference claim (runner-up minus winner, so it is positive
    when lower is better). The difference claim is appended after every other claim so existing claim ids keep
    their numbers (a Pareto difference claim for the same pair and metric is reused)."""
    c = out.comparison
    m = c["metric"]
    vals = {x.scenario_id: x for x in b.claims if x.type == "metric_value" and x.metric_id == m}
    rank = next((x for x in b.claims if x.type == "ranking" and x.metric_id == m), None)
    refs = {"values": {s: vals[s].claim_id for s in c["scenarios"] if s in vals},
            "ranking": rank.claim_id if rank else None, "outcome": outcome_claim.claim_id, "difference": None}
    c["rendered_values"] = {s: vals[s].rendered for s in c["scenarios"] if s in vals}
    if c["status"] == "WINNER":
        # reuse the Pareto difference claim when it is the same quantity, otherwise add one
        d = next((x for x in b.claims if x.type == "difference" and x.metric_id == m
                  and x.scenario_id == c["runner_up"] and x.detail.get("minus") == c["winner"]), None)
        if d is None:
            d = b.difference(c["runner_up"], c["winner"], m, cmp_.result_id)
            d.detail["purpose"] = "bounded_comparison"
        refs["difference"] = d.claim_id
        c["rendered_difference"] = d.rendered
    c["claim_refs"] = refs
    outcome_claim.detail["comparison"] = {k: c[k] for k in ("scope", "global_optimum", "metric", "scenarios",
                                                            "better", "status", "winner", "runner_up", "tied")}
