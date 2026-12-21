"""Deterministic outcome decision. Code, not a language model, decides feasibility."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .metrics import METRICS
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
# Dec 21 (intent): the user chose to leave a part of the question out, so the answer never reads as the answer to all of it
PARTIAL_PREFIX = "Partial answer: "


def partial_prefix(req) -> str:
    """The first sentence of a partial answer. It names what was left out, wherever the headline is shown."""
    from .completeness import _q
    parts = [f'"{_q(n.text).rstrip(".")}"' for n in req.excluded_clauses if n.text]
    what = " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts) or "part of your question"
    was = "were" if len(parts) > 1 else "was"
    return f"{PARTIAL_PREFIX}{what} {was} left out by your choice and not checked, so this does not answer the whole question. "


def _checked_limits(headline: str) -> str:
    """The headline of a partial answer: it speaks of the limits that were checked, never of all of them."""
    for a, b in (("satisfies all selected constraints", "passes the limits that were checked"),
                 ("satisfy your constraints", "pass the limits that were checked")):
        headline = headline.replace(a, b)
    return headline


# Plain names for the configurations in headlines (the live demo showed "in the ref_1min configuration"). Spelled out
# so the headline carries no digit that the untraced-number checks would have to explain.
CONFIG_WORDS = {"ref_1min": "one-minute MATLAB-reference", "ref_15min": "fifteen-minute MATLAB-reference",
                "pkg_1min": "one-minute package-routing", "pkg_15min": "fifteen-minute package-routing"}


def config_words(cfg: str) -> str:
    """The headline name of a configuration; under an upload, "one-minute uploaded" (no routing is claimed)."""
    from . import dataset_context
    if dataset_context.is_upload():
        return {"ref_1min": "one-minute uploaded", "ref_15min": "fifteen-minute uploaded"}.get(cfg, cfg)
    return CONFIG_WORDS.get(cfg, cfg)


# Bounded comparison (M4 review 3 P0-B): a comparison request with an objective and no constraints is answered by
# ranking ONLY the scenarios in the request. The class stays COMPARISON_ONLY (no constraint was evaluated, so no
# feasibility claim and no recommendation are made); `best` names the scenario that ranks first among them.
BOUNDED_HEADLINES = {
    "WINNER": "Of the scenarios compared ({scen}), {s} has the {word} {label}. Only these tested scenarios were ranked; "
              "this is not a global best.",
    "TIE": "The scenarios compared ({scen}) are tied on {label} within the materiality threshold; none is ranked ahead.",
    "MISSING_VALUE": "No ranking on {label}: a value is missing for {missing}.",
    "INVALID_SCOPE": "No ranking on {label}: a comparison needs at least two scenarios, and {scen} was selected.",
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
    comparison: dict | None = None  # bounded comparison detail (COMPARISON_ONLY with an objective), else None


def _join(sids) -> str:
    sids = list(sids)
    return sids[0] if len(sids) == 1 else ", ".join(sids[:-1]) + " and " + sids[-1]


def bounded_comparison(values: dict, scenarios, better: str, materiality) -> dict:
    """Rank exactly `scenarios` on one metric. Pure and deterministic.

    values: scenario -> value, for exactly the requested scenarios (anything else is an INVALID_SCOPE input).
    better: "lower" (lower is better) or "higher". materiality(a, b) -> the largest difference still counted as a tie.
    Status WINNER (unique first place beyond materiality), TIE, MISSING_VALUE (None or non-finite) or INVALID_SCOPE
    (fewer than two scenarios, or values not for exactly the requested scenarios). Only WINNER names a winner.
    """
    sids = list(dict.fromkeys(scenarios))
    res = {"scope": "bounded_comparison", "global_optimum": False, "scenarios": sids, "better": better,
           "values": {s: values.get(s) for s in sids}, "status": None, "winner": None, "runner_up": None,
           "tied": [], "missing": [], "difference": None}
    if better not in ("lower", "higher"):
        raise ValueError(f"unknown comparison direction {better!r}")
    if len(sids) < 2 or set(values) != set(sids):
        res["status"] = "INVALID_SCOPE"
        return res
    miss = [s for s in sids if not isinstance(values[s], (int, float)) or isinstance(values[s], bool)
            or not math.isfinite(values[s])]
    if miss:
        res.update(status="MISSING_VALUE", missing=miss)
        return res
    sign = 1 if better == "lower" else -1
    order = sorted(sids, key=lambda s: (sign * values[s], s))
    first = order[0]
    tied = [s for s in order if abs(values[s] - values[first]) <= materiality(values[s], values[first])]
    if len(tied) > 1:
        res.update(status="TIE", tied=tied)
        return res
    res.update(status="WINNER", winner=first, runner_up=order[1], order=order,
               difference=abs(values[order[1]] - values[first]))
    return res


def decide_outcome(req: AnalysisRequest, results: dict, materiality=None) -> Outcome:
    """materiality(metric, a, b): tie tolerance (tools.delta); required for a bounded comparison."""
    cfg = req.config_id
    if req.only_unsupported:
        # Milestone 2: a decline says why, naming every unsupported part in the user's own words
        from .completeness import decline_sentence
        return Outcome("NOT_ANSWERABLE", decline_sentence(req.unsupported, req.text or ""), [])
    if not req.constraints:
        o = Outcome("COMPARISON_ONLY", HEADLINES["COMPARISON_ONLY"], list(req.scenario_ids))
        if req.objective is not None and "compare_scenarios" in results:
            _bounded(o, req, results, materiality)
        elif req.objective is None and req.extra_metrics:
            # Sprint Dec 21: a lookup states what was looked up; the values are listed under "Requested values"
            labels = [f"{METRICS[m].label} ({m})" if METRICS[m].label != m else m for m in req.extra_metrics]
            o.headline = (f"Requested values for {_join(req.scenario_ids)}: {_join(labels)}. Each value is listed "
                          "below as the data gives it, with its source; nothing was ranked.")
    else:
        feas = results["evaluate_constraints"].output["feasible_set"]
        if not feas:
            o = Outcome("INFEASIBLE", HEADLINES["INFEASIBLE"], [])
            if req.priority_order:
                o.closest_under_priority = _closest_under_priority(req, results)
        elif len(feas) == 1:
            o = Outcome("FEASIBLE_UNIQUE", HEADLINES["FEASIBLE_UNIQUE"].format(s=feas[0], config=config_words(cfg)), feas,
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
    if req.excluded_clauses:
        o.headline = partial_prefix(req) + _checked_limits(o.headline)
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


def _bounded(o: Outcome, req: AnalysisRequest, results: dict, materiality) -> None:
    m = req.objective.metric
    entry = results["compare_scenarios"].output.get(m)
    sids = list(req.scenario_ids)
    values = dict((entry or {}).get("values") or {})
    if materiality is None:
        raise ValueError("a bounded comparison needs the materiality rule")
    c = bounded_comparison(values, sids, METRICS[m].direction, lambda a, b: materiality(m, a, b))
    c["metric"] = m
    o.comparison = c
    label = f"{METRICS[m].label} ({m})" if METRICS[m].label != m else m
    if c["status"] in ("WINNER", "TIE") and c["better"] == "lower":
        # Sprint Dec 21: the full order, lowest first (lower is better), and the highest value when the question
        # asked for it. Ties keep their tie; the order only lists the scenarios by value.
        c["order"] = c.get("order") or sorted(sids, key=lambda s: (c["values"][s], s))
        c["highest"] = c["order"][-1]
        top = c["values"][c["highest"]]
        c["highest_tied"] = [s for s in reversed(c["order"])
                             if abs(c["values"][s] - top) <= materiality(m, c["values"][s], top)]
    disp = getattr(req, "display_order", "") or ""
    if c["status"] == "WINNER":
        o.best = c["winner"]
        o.headline = BOUNDED_HEADLINES["WINNER"].format(scen=_join(sids), s=c["winner"], label=label,
                                                        word=c["better"] if len(sids) == 2 else
                                                        {"lower": "lowest", "higher": "highest"}[c["better"]])
        if disp in ("highest", "both") and len(c.get("highest_tied") or []) > 1:
            o.headline += (f" At the high end, {_join(c['highest_tied'])} are tied on {label} within the materiality "
                           "threshold.")
        elif disp in ("highest", "both") and c.get("highest") and c["highest"] != c["winner"]:
            hi_word = "higher" if len(sids) == 2 else "highest"
            if disp == "highest":
                o.headline = (f"Of the scenarios compared ({_join(sids)}), {c['highest']} has the {hi_word} {label}. "
                              f"Lower is better, so {c['winner']} ranks first. Only these tested scenarios were ranked.")
            else:
                o.headline = (f"Of the scenarios compared ({_join(sids)}), {c['winner']} has the "
                              f"{'lower' if len(sids) == 2 else 'lowest'} {label} and {c['highest']} the {hi_word} "
                              "(lower is better). Only these tested scenarios were ranked; this is not a global best.")
    elif c["status"] == "TIE":
        o.tied = list(c["tied"])
        o.headline = BOUNDED_HEADLINES["TIE"].format(scen=_join(sids), label=label)
        if len(c["tied"]) < len(sids):   # Sprint Dec 21: only the tied scenarios are called tied
            o.headline = (f"Of the scenarios compared ({_join(sids)}), {_join(c['tied'])} are tied for the lowest "
                          f"{label} within the materiality threshold; no single scenario is ranked first.")
        if disp in ("highest", "both") and c.get("highest_tied") and \
                not set(c["highest_tied"]) & set(c["tied"]):
            hi = c["highest_tied"]
            o.headline += (f" {_join(hi)} {'has' if len(hi) == 1 else 'are tied for'} the highest {label} (lower is "
                           "better).")
    elif c["status"] == "MISSING_VALUE":
        o.headline = BOUNDED_HEADLINES["MISSING_VALUE"].format(missing=_join(c["missing"]), label=label)
    else:
        o.headline = BOUNDED_HEADLINES["INVALID_SCOPE"].format(scen=_join(sids) if sids else "none", label=label)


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
