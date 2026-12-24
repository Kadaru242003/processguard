"""Explainer contract (claim references only), mock template explainer, and renderer.

The Explainer receives a claim table with **no numeric values**. Its output (`Explanation`) may contain numbers
only as placeholders: {{C12}}, {{C12.exceedance}}, {{OUTCOME}}. Python renders every value after the
verifier has accepted the text.
"""
from __future__ import annotations

import re

from .catalog import Catalog
from .claims import Claim
from .metrics import METRICS
from .outcome import Outcome
from .request import AnalysisRequest
from .scope import COMPARISON, LIMITS, RANKING, VALUES, permitted, scope_of

SECTION_IDS = ("summary", "constraints", "tradeoffs", "robustness", "next_steps")
ASSERTION_KINDS = ("passes", "fails", "ranks_best", "dominated_by", "in_pareto_set", "sensitive")
PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
FIELD_MAP = {  # placeholder field -> where its rendered string lives
    "constraint_result": {"threshold": ("constraint", "rendered_threshold"),
                          "exceedance": ("constraint", "rendered_exceedance"),
                          "margin": ("constraint", "rendered_margin")},
    "sensitivity": {k: ("detail.rendered_per_config", k) for k in "ABCD"},
}
CONFIG_PHRASE = {"ref_1min": "1-minute MATLAB-reference configuration",
                 "ref_15min": "15-minute MATLAB-reference configuration",
                 "pkg_1min": "1-minute package-routing configuration",
                 "pkg_15min": "15-minute package-routing configuration"}


def config_phrase(cfg: str) -> str:
    """CONFIG_PHRASE; under an upload, "1-minute uploaded configuration" (the upload's routing is not known)."""
    from . import dataset_context
    if dataset_context.is_upload():
        return {"ref_1min": "1-minute uploaded configuration", "ref_15min": "15-minute uploaded configuration"}[cfg]
    return CONFIG_PHRASE[cfg]


STABILITY_WORDS = {"SENSITIVE_TO_TIMESTEP": "sensitive to the timestep",
                   "SENSITIVE_TO_ROUTING": "sensitive to the storm-bypass routing",
                   "SENSITIVE_TO_BOTH": "sensitive to both timestep and routing",
                   "STABLE_ACROSS_TESTED_CONFIGS": "stable across the tested configurations"}
UNSUPPORTED_WORDS = {"UNSIMULATED_SETTING": "an aeration setting that was not simulated",
                     "OPTIMIZATION": "searching for a best possible setting",
                     "CLOSED_LOOP": "closed-loop control",
                     "REAL_PLANT_SAFETY": "real-world operating risk",
                     "COMPLIANCE": "regulatory status",
                     "OTHER_PLANT_OR_INFLUENT": "another plant or influent",
                     "SENSOR_DIAGNOSIS": "sensor diagnosis",
                     "OUT_OF_DOMAIN": "a topic outside this tool"}
# Plain meanings sent with claim rows, so the model never turns a code label into prose
# ("Best inconclusive" became "violation durations are inconclusive"; "unconstrained_concern" became
# "unconstrained concerns" in the live demo B text).
ROBUSTNESS_NOTES = {"Best robust": "the best scenario on this metric held in the robustness check",
                    "Best inconclusive": "the robustness check could not settle which scenario ranks best on this "
                                         "metric; the modeled values themselves are not in doubt",
                    "NOT_ASSESSED": "this metric was not part of the robustness check"}
UNCONSTRAINED_NOTE = ("the request set no limit on this metric, but this scenario still has some modeled violation "
                      "time on it; describe it in plain words as something to watch, for example: S125 still has "
                      "some modeled total nitrogen (Ntot) violation time, which your request did not limit")


def _unconstrained_note() -> str:
    """The note above; under an upload its example names the upload's last scenario, never a built-in id."""
    from .scenario_ids import IDS, current
    ids = current()
    return UNCONSTRAINED_NOTE if ids is IDS else UNCONSTRAINED_NOTE.replace("S125", ids.ids[-1])


def prose_label(metric_id: str) -> str:
    """Digit-free metric wording for explanation prose."""
    m = METRICS[metric_id]
    if metric_id.startswith("viol_days_"):
        comp = metric_id[10:]
        word = {"SNH": "ammonia (SNH)", "Ntot": "total nitrogen (Ntot)"}.get(comp, comp)
        return f"{word} violation duration"
    if metric_id.startswith("p95_"):
        return f"effluent {metric_id[4:]} upper-percentile concentration"
    if metric_id == "energy_subtotal_AE_PE_ME":
        return "modeled energy subtotal (aeration, pumping and mixing)"
    # Dec 24 (audit): "BOD5" is the name of the quantity, not a number in the sentence ("bod" is not a quantity here)
    return re.sub(r"(?<!BOD)\d", "", m.label).strip().lower().replace("bod5", "BOD5") if metric_id not in ("EQI", "OCI") else \
        {"EQI": "effluent quality index (EQI)", "OCI": "operating cost index (OCI)"}[metric_id]


def ranking_requested(req: AnalysisRequest) -> frozenset[str]:
    """The metrics the request asked to rank: its objective, or none.

    Phase 2A (Dec 21): the analysis builds a ranking claim for every metric it retrieves, for the deterministic report.
    Only the requested one goes to the explainer; a lookup-only answer had said "the robustness check could not
    settle which scenario ranks best" under a headline saying nothing was ranked."""
    return frozenset({req.objective.metric}) if req.objective is not None else frozenset()


# Dec 21 (intent): what the answer may cover, told to the explainer in words; the verifier enforces it (scope.py)
SCOPE_NOTES = {
    VALUES: "The request asked only for values. State the values. Do not compare, rank or judge the scenarios.",
    LIMITS: "The request set limits and no goal. Say what passes and fails. Do not rank the scenarios or name a best one.",
    COMPARISON: "The request set no goal. Report the values side by side. Do not rank the scenarios or name a best one.",
    RANKING: "The request ranked the scenarios on one quantity, the objective. Do not rank them on any other quantity.",
}
PARTIAL_NOTE = ("The user left a part of the question out, so this is a partial answer. Speak of the limits that were "
                "checked. Never say or suggest that the whole request, all of its limits or your constraints are met.")
PARTIAL_WATCH = ("no limit on this metric was checked, but this scenario still has some modeled violation time on it; "
                 "describe it in plain words as something to watch")


def claim_table(claims: list[Claim], ranked_metrics: frozenset[str] | None = None, partial: bool = False) -> list[dict]:
    """Non-numeric descriptors only. No value, rendered string, threshold or margin is included.

    `ranked_metrics`: when given, ranking rows (and their robustness notes) are kept only for these metrics."""
    rows = []
    for c in claims:
        if c.type == "ranking" and ranked_metrics is not None and c.metric_id not in ranked_metrics:
            continue
        r = {"id": c.claim_id, "type": c.type, "scenario": c.scenario_id, "metric": c.metric_id,
             "config": c.config_id}
        if c.metric_id in METRICS:
            r["label"] = prose_label(c.metric_id)
        if c.type == "constraint_result":
            r.update(constraint_index=c.constraint["index"], operator=c.constraint["operator"],
                     passes=c.constraint["pass"], stability=c.sensitivity["result_stability"],
                     fields=["threshold", "exceedance", "margin"])
        elif c.type == "sensitivity":
            r.update(constraint_index=c.detail["constraint_index"], stability=c.value,
                     per_config_pass={k: v["pass"] for k, v in c.detail["per_config"].items()}, fields=list("ABCD"))
        elif c.type == "ranking":
            r.update(best=c.value, tied=c.detail["tied_with_best"], material=c.detail["best_is_material"],
                     order=c.detail["order"], robustness=c.sensitivity.get("robustness"))
            note = ROBUSTNESS_NOTES.get(c.sensitivity.get("robustness"))
            if note:
                r["robustness_note"] = note
        elif c.type == "pareto":
            r.update(front=c.value, dominance=[{"dominated": d["dominated"], "by": d["by"]}
                                               for d in c.detail["dominance"]])
        elif c.type == "feasibility":
            r.update(feasible_set=c.value, stability=c.sensitivity["result_stability"])
        elif c.type == "outcome":
            r.update(outcome_class=c.value, best=c.detail["best"], feasible_set=c.detail["feasible_set"],
                     closest_under_priority=c.detail["closest_under_priority"])
        elif c.type == "difference":
            r.update(minus=c.detail["minus"])
        elif c.type == "unconstrained_concern":
            r["note"] = PARTIAL_WATCH if partial else _unconstrained_note()
        rows.append(r)
    return rows


# A failure from an attempt before the last one: the last attempt did not make it, and the next one must not either.
EARLIER_PREFIX = "An earlier attempt made this mistake. Do not make it again. "


def explain_payload(cat: Catalog, req: AnalysisRequest, out: Outcome, claims: list[Claim], attempt: int = 1,
                    errors: list | None = None) -> dict:
    return {
        "outcome": {"class": out.cls, "feasible_set": out.feasible_set, "best": out.best, "tied": out.tied,
                    "closest_under_priority": out.closest_under_priority,
                    # bounded comparison (review 3 P0-B): no values, only the decision and the claim ids to cite
                    "comparison": None if out.comparison is None else {
                        k: out.comparison.get(k) for k in ("scope", "global_optimum", "metric", "scenarios", "better",
                                                           "status", "winner", "runner_up", "tied", "claim_refs")}},
        "request": {"constraints": [{"index": i, "metric": c.metric, "operator": c.operator,
                                     "label": prose_label(c.metric)} for i, c in enumerate(req.constraints)],
                    "objective": req.objective.metric if req.objective else None,
                    "objective_label": prose_label(req.objective.metric) if req.objective else None,
                    "scenario_ids": list(req.scenario_ids or ()), "config_id": req.config_id,
                    "config_phrase": config_phrase(req.config_id),
                    "unsupported": [u.code for u in req.unsupported],
                    "priority_order": list(req.priority_order)},
        "scope": {"kind": scope_of(req), "note": SCOPE_NOTES[scope_of(req)],
                  **({"partial": PARTIAL_NOTE} if req.excluded_clauses else {})},
        "claims": claim_table([c for c in claims if permitted(c, req)], ranking_requested(req), bool(req.excluded_clauses)),
        "attempt": attempt,
        "verifier_errors": [dict(e, fix=(EARLIER_PREFIX if e.get("earlier_attempt") else "") + repair_hint(e, claims))
                            for e in (errors or [])],
    }


# ------------------------------------------------------------------------------- metric ids and repair hints
# Metric ids that contain an underscore (viol_days_BOD5, p95_SNH, energy_subtotal_AE_PE_ME) are code names, not prose:
# they hide the words the verifier's metric checks look for and some carry digits. The provider adapter rewrites them
# to their prose label before verification, so every check runs on the words a reader will see.
_ID_RX = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted((re.escape(m) for m in METRICS if "_" in m),
                                                            key=len, reverse=True)) + r")(?![A-Za-z0-9_])")


def humanize_metric_ids(text: str) -> str:
    return _ID_RX.sub(lambda m: prose_label(m.group(1)), text)


def repair_hint(err: dict, claims: list[Claim]) -> str:
    """One plain instruction per verifier failure, built from the claim table's non-numeric facts only."""
    code, msg = err.get("code", ""), str(err.get("message", ""))
    c = next((x for x in claims if x.claim_id == err.get("claim_id")), None)
    m = re.match(r"assertion (\w+)\((S\d+)\)", msg)
    if code == "CONTRADICTS_COMPUTED_RESULT" and c is not None and m:
        kind, scen = m.groups()
        if kind in ("passes", "fails"):
            if c.type != "constraint_result":
                return (f"{c.claim_id} is a {c.type} row. A {kind} assertion must cite the constraint_result row for "
                        f"{scen} and that constraint.")
            right = "passes" if c.constraint["pass"] else "fails"
            if c.scenario_id != scen:
                return f"{c.claim_id} is about {c.scenario_id}, not {scen}. Cite the row for {scen}."
            return (f"{c.claim_id}: {c.scenario_id} {right} constraint {c.constraint['index']}. Use kind {right!r} with "
                    f"constraint_ref {c.constraint['index']}, and make the text say the same.")
        if kind == "ranks_best":
            if c.type == "ranking" and not c.detail["best_is_material"]:
                return (f"{c.claim_id} ranks {c.metric_id} with material false: the scenarios are effectively tied on "
                        f"it. Remove this ranks_best assertion and do not call any scenario best on {c.metric_id}.")
            if c.type == "ranking":
                return f"{c.claim_id}: the best scenario on {c.metric_id} is {c.value}. Only that scenario may be called best."
            if c.type == "outcome":
                return (f"The outcome class is {c.value}. Name a scenario as best only when the class is "
                        "FEASIBLE_UNIQUE or FEASIBLE_BEST, and only the outcome's best scenario.")
            return f"{c.claim_id} is a {c.type} row. A ranks_best assertion must cite a ranking row or the outcome row."
        if kind == "sensitive":
            return (f"{c.claim_id} does not show {scen} as sensitive. Remove this assertion; assert sensitive only on a "
                    "sensitivity row, or a constraint_result row whose stability is not STABLE_ACROSS_TESTED_CONFIGS.")
        if kind in ("in_pareto_set", "dominated_by"):
            if c.type != "pareto":
                return f"{c.claim_id} is a {c.type} row. A {kind} assertion must cite the pareto row."
            return f"{c.claim_id}: the front and the dominance pairs are listed in its row. Use them exactly."
    if err.get("scope") and re.search(r"configuration|smallest|largest|range|robustness check", msg):
        return ("Say that something is stable, the same or unchanged only of the pass or fail result, and only for a scenario "
                "whose row has stability STABLE_ACROSS_TESTED_CONFIGS. The values themselves differ between the configurations: "
                "never call a duration, a value or all results stable or the same. For a scenario with a sensitivity row, name "
                "the configurations that pass and those that fail, with {{Cn.A}} to {{Cn.D}}, or leave the sentence out.")
    if code == "CONTRADICTS_COMPUTED_RESULT":
        return "This sentence disagrees with the claim table. Rewrite it so it states only what the cited rows say."
    if code == "WRONG_PLACEHOLDER_FIELD":
        cid = err.get("claim_id", "Cn")
        return (f"{{{{{cid}}}}} is the scenario's observed value, not the limit. Write the limit as "
                f"{{{{{cid}.threshold}}}} and keep {{{{{cid}}}}} only where you mean the observed value.")
    if code == "VALUE_MISPLACED":
        return ("A placeholder is written beside a scenario, quantity or unit that its row does not have. Write each one right "
                "after its own scenario and quantity, for example \"S075 has an EQI of {{Cn}}\" where Cn is the EQI row of "
                "S075, and add no unit: the placeholder already shows it.")
    if code == "PER_CONFIG_RESULT_MISLABELED":
        return ("Some configuration values you listed under one word are a pass and some are a fail. Name the passing "
                "configurations and the failing ones separately, for example: passes in A and C ({{Cn.A}}, {{Cn.C}}) "
                "but fails in B and D ({{Cn.B}}, {{Cn.D}}).")
    if code == "SCOPE_OVERSTATED":
        return ("The user left a part of the question out. Write \"the limits that were checked\" instead of your "
                "constraints, all limits or your request, and do not suggest that the whole question was answered.")
    if code == "RANKING_NOT_REQUESTED" and err.get("word"):
        return (f"The word \"{err['word']}\" is outside what this request allows. " +
                (f"Only {err['goal']} was asked to be ranked. " if err.get("goal") else
                 "The request did not ask to rank the scenarios, so nothing was ranked. ") +
                "Rewrite the sentence in plain words that state values, limits and results, with no judgement of which "
                "scenario does better, or delete it, and remove any ranks_best assertion about it.")
    if code == "RANKING_CONTRADICTS_RESULT":
        return ("This sentence puts the wrong scenario in front. Use the order and the best scenario in the ranking row "
                "or the outcome row, and claim nothing beyond the objective.")
    if code == "RANKING_NOT_REQUESTED":
        obj = err.get("goal") or None
        if obj is None:
            return ("The request did not ask to rank the scenarios, so nothing was ranked. Delete every sentence that "
                    "calls a scenario best, first, top or ahead, or says which scenario ranks best, and remove any "
                    "ranks_best assertion. Report the requested values only.")
        return (f"Only {obj} was asked to be ranked. Do not call any scenario best, first or ahead on another quantity, "
                "and remove any ranks_best assertion that cites another quantity's ranking row.")
    if code == "OUTCOME_NOT_STANDALONE":
        return ("{{OUTCOME}} is a complete sentence. Put it alone as its own sentence, with no words before or after "
                "it in that sentence, and write the rest as separate sentences.")
    if code == "UNKNOWN_CLAIM":
        return ("Use only the placeholders {{Cn}}, {{Cn.field}} and {{OUTCOME}} with ids from the table. Write anything "
                "else in words; the configuration phrase is plain text, not a placeholder.")
    if code == "UNSUPPORTED_NUMBER":
        return ("Remove every number written outside a placeholder, including spelled-out numbers. Refer to metrics by "
                "their label.")
    if code == "UNSUPPORTED_CLAIM_TYPE":
        if re.match(r"(pass|fail) statement about|a pass or fail statement, but|speaks of a limit, but", msg) and not any(x.type == "constraint_result" for x in claims):
            # (post-freeze, Dec 18) A live run with no limits wrote "there are no pass or fail results to report for
            # S075, S100 or S125" three times in a row: the generic hint asks for a row that cannot exist.
            return ("This request set no limits, so the table has no constraint_result rows and nothing passes or "
                    "fails. Delete every sentence that puts a scenario name next to pass, fail, meet, satisfy or "
                    "exceed, including a sentence saying there are no pass or fail results. Leave out the "
                    "constraints section.")
        return ("Every pass or fail statement about a scenario must cite that scenario's constraint_result row in "
                "claim_refs. Otherwise remove the statement.")
    if code == "COVERAGE_GAP" and "{{OUTCOME}}" in msg:
        return ("Start the summary section with {{OUTCOME}} as a sentence of its own, with the outcome row in "
                "claim_refs and no other words in that sentence.")
    if code == "COVERAGE_GAP":
        return "Add what is missing: " + msg + "."
    return "Fix this problem and keep everything else that was correct."


# ------------------------------------------------------------------------------- mock template explainer
def _configurations(keys: list[str]) -> str:
    """Plain words for a set of configurations: A and C are the 1-minute ones, B and D the 15-minute ones."""
    named = {"AC": "both 1-minute configurations", "BD": "both 15-minute configurations",
             "AB": "both MATLAB-reference configurations", "CD": "both package configurations"}
    ks = "".join(keys)
    return named.get(ks) or ("configuration " if len(ks) == 1 else "configurations ") + (
        ks if len(ks) == 1 else ", ".join(ks[:-1]) + " and " + ks[-1])


def _quantity(metric: str) -> str:
    """Days, events and share of time of one pollutant's violations are called by one name in a sentence about its limit."""
    return re.sub(r"^viol_(?:days|events|pct)_", "viol_", metric)


def template_explanation(p: dict) -> dict:
    """Deterministic explanation built only from the claim table (used by MockProvider)."""
    out, rq, rows = p["outcome"], p["request"], p["claims"]
    partial = bool((p.get("scope") or {}).get("partial"))
    passing = "pass the limits that were checked" if partial else "satisfy your constraints"
    by = lambda **kw: [r for r in rows if all(r.get(k) == v for k, v in kw.items())]  # noqa: E731
    sec = {k: [] for k in SECTION_IDS}
    asserts = []
    oc = by(type="outcome")
    sec["summary"].append({"text": "{{OUTCOME}}", "claim_refs": [oc[0]["id"]] if oc else []})
    if oc:
        sec["summary"].append({"text": f"These results use the {rq['config_phrase']}.", "claim_refs": []})

    for con in rq["constraints"]:
        for s in rq["scenario_ids"]:
            r = by(type="constraint_result", scenario=s, constraint_index=con["index"])
            if not r:
                continue
            cid = r[0]["id"]
            if r[0]["passes"]:
                t = f"{s} satisfies the {con['label']} constraint with {{{{{cid}}}}} against a limit of {{{{{cid}.threshold}}}}."
                asserts.append({"kind": "passes", "scenario_id": s, "claim_ref": cid, "constraint_ref": con["index"]})
            else:
                t = (f"{s} does not satisfy the {con['label']} constraint: {{{{{cid}}}}} is beyond the limit of "
                     f"{{{{{cid}.threshold}}}} by {{{{{cid}.exceedance}}}}.")
                asserts.append({"kind": "fails", "scenario_id": s, "claim_ref": cid, "constraint_ref": con["index"]})
            sec["constraints"].append({"text": t, "claim_refs": [cid]})

    for r in by(type="sensitivity"):
        con = rq["constraints"][r["constraint_index"]]
        ok = [k for k in "ABCD" if r["per_config_pass"].get(k) is True]
        bad = [k for k in "ABCD" if r["per_config_pass"].get(k) is False]
        # Dec 24 (audit): the checker has no words for a share of time, so a limit on one was read as a limit on days and the sentence was
        # refused. With one limit the sentence need not name it; with several it would not say which is meant, so it is left out
        # (the constraint table still shows the sensitivity)
        share = con["metric"].startswith("viol_pct_")
        if not share or len(rq["constraints"]) == 1:
            what = "pass or fail" if share else con["label"]
            sec["robustness"].append({"text": f"For {r['scenario']}, the {what} result is "
                                              f"{{{{{r['id']}}}}} across the tested configurations.", "claim_refs": [r["id"]]})
        # which configurations change it, with the computed value of each; left out when two limits share the quantity,
        # because the sentence would not say which of the two is meant
        # "the effluent ammonia upper-percentile limit" beside another ammonia limit is read as either of them, so it is left out as well
        shared = con["metric"].startswith("p95_") and any(x["index"] != con["index"] and x["metric"].endswith("_" + con["metric"][4:]) for x in rq["constraints"])
        # the verifier has no name for nitrate and Kjeldahl nitrogen, so beside other limits such a sentence is checked against all of them
        shared = shared or len(rq["constraints"]) > 1 and con["metric"].endswith(("_SNO", "_TKN"))
        if ok and bad and not shared and (not share or len(rq["constraints"]) == 1) and sum(_quantity(x["metric"]) == _quantity(con["metric"]) for x in rq["constraints"]) == 1:
            of = lambda ks: ", ".join(f"{{{{{r['id']}.{k}}}}}" for k in ks)  # noqa: E731
            sec["robustness"].append({"text": f"On the {con['label']} limit, {r['scenario']} passes in {_configurations(ok)} ({of(ok)}) "
                                              f"but fails in {_configurations(bad)} ({of(bad)}).", "claim_refs": [r["id"]]})
        asserts.append({"kind": "sensitive", "scenario_id": r["scenario"], "claim_ref": r["id"]})
    checked = by(type="constraint_result")
    if checked and all(r["stability"] == "STABLE_ACROSS_TESTED_CONFIGS" for r in checked):
        sec["robustness"].append({"text": "The pass and fail results are the same in every tested configuration.",
                                  "claim_refs": [r["id"] for r in checked]})

    obj = rq["objective"]
    if out["class"] == "FEASIBLE_BEST" and oc:
        sec["tradeoffs"].append({"text": f"{out['best']} ranks best on the {rq['objective_label']} among the scenarios "
                                         f"that {passing}.", "claim_refs": [oc[0]["id"]]})
        asserts.append({"kind": "ranks_best", "scenario_id": out["best"], "claim_ref": oc[0]["id"]})
    elif out["class"] == "FEASIBLE_TIE":
        sec["tradeoffs"].append({"text": f"The scenarios that {passing} are tied on the "
                                         f"{rq['objective_label']} within the materiality threshold.",
                                 "claim_refs": [oc[0]["id"]] if oc else []})
    elif obj and (out.get("comparison") or {}).get("status") == "WINNER" \
            and (out["comparison"].get("claim_refs") or {}).get("difference"):
        c = out["comparison"]
        refs, w, r = c["claim_refs"], c["winner"], c["runner_up"]
        scen = ", ".join(c["scenarios"])
        if len(c["scenarios"]) > 2 and refs.get("ranking"):
            sec["tradeoffs"].append({"text": f"Among the scenarios compared ({scen}), {w} has the lowest "
                                             f"{rq['objective_label']}.", "claim_refs": [refs["ranking"]]})
        sec["tradeoffs"].append({"text": f"Of the scenarios compared ({scen}), {w} has a lower {rq['objective_label']} "
                                         f"than {r}: {{{{{refs['values'][w]}}}}} against {{{{{refs['values'][r]}}}}}, "
                                         f"a difference of {{{{{refs['difference']}}}}}.",
                                 "claim_refs": [refs["values"][w], refs["values"][r], refs["difference"]]})
        if refs.get("ranking"):
            asserts.append({"kind": "ranks_best", "scenario_id": w, "claim_ref": refs["ranking"]})
        sec["tradeoffs"].append({"text": "Only the scenarios compared were ranked; this is not a global best.",
                                 "claim_refs": []})
    elif obj and by(type="ranking", metric=obj):
        rk = by(type="ranking", metric=obj)[0]
        if rk["material"]:
            sec["tradeoffs"].append({"text": f"Among the tested scenarios, {rk['best']} has the lowest "
                                             f"{rq['objective_label']}.", "claim_refs": [rk["id"]]})
            asserts.append({"kind": "ranks_best", "scenario_id": rk["best"], "claim_ref": rk["id"]})
        else:
            sec["tradeoffs"].append({"text": f"On the {rq['objective_label']}, the leading tested scenarios are tied "
                                             "within the materiality threshold.", "claim_refs": [rk["id"]]})
    for m in dict.fromkeys(([obj] if obj else []) + ["EQI", "OCI"]):
        vals = [(s, by(type="metric_value", scenario=s, metric=m)) for s in rq["scenario_ids"]]
        vals = [(s, v[0]["id"]) for s, v in vals if v]
        if vals:
            sec["tradeoffs"].append({"text": f"Values of the {prose_label(m)}: " +
                                     "; ".join(f"{s} {{{{{cid}}}}}" for s, cid in vals) + ".",
                                     "claim_refs": [cid for _, cid in vals]})
    par = by(type="pareto")
    if par:
        sec["tradeoffs"].append({"text": f"The EQI and OCI Pareto set among the tested scenarios is "
                                         f"{{{{{par[0]['id']}}}}}.", "claim_refs": [par[0]["id"]]})
        for s in par[0]["front"]:
            asserts.append({"kind": "in_pareto_set", "scenario_id": s, "claim_ref": par[0]["id"]})
        for d in par[0]["dominance"]:
            sec["tradeoffs"].append({"text": f"{d['dominated']} is dominated by {d['by']} on EQI and OCI.",
                                     "claim_refs": [par[0]["id"]]})
            asserts.append({"kind": "dominated_by", "scenario_id": d["dominated"], "by": d["by"],
                            "claim_ref": par[0]["id"]})
    left = by(type="unconstrained_concern")
    for s in dict.fromkeys(r["scenario"] for r in left):        # one sentence per scenario, not one per quantity
        mine = [r for r in left if r["scenario"] == s]
        sec["robustness"].append({"text": f"{'No limit was checked here' if partial else 'Not constrained in your request'}: {s} has " +
                                  ", ".join(f"{{{{{r['id']}}}}} of modeled {prose_label(r['metric'])}" for r in mine) + ".",
                                  "claim_refs": [r["id"] for r in mine]})
    if out["closest_under_priority"]:
        sec["next_steps"].append({"text": f"Under your stated priority, {out['closest_under_priority']} is the closest "
                                          "tested scenario, and it still violates a selected constraint.",
                                  "claim_refs": [oc[0]["id"]] if oc else []})
    for code in rq["unsupported"]:
        sec["next_steps"].append({"text": f"The part of your request about {UNSUPPORTED_WORDS[code]} cannot be "
                                          "answered from the tested scenarios.", "claim_refs": []})
    sec["next_steps"].append({"text": "This is a screening of previously simulated scenarios, not an operating "
                                      "recommendation.", "claim_refs": []})
    return {"sections": [{"id": k, "segments": v} for k, v in sec.items() if v], "assertions": asserts}


# ------------------------------------------------------------------------------------------ renderer
def field_value(claim: Claim, fld: str | None) -> str | None:
    if fld is None:
        return claim.rendered
    spec = FIELD_MAP.get(claim.type, {}).get(fld)
    if spec is None:
        return None
    where, key = spec
    if where == "constraint":
        return (claim.constraint or {}).get(key)
    if where == "detail.rendered_per_config":
        return (claim.detail.get("rendered_per_config") or {}).get(key)
    return None


def render_text(text: str, claims: dict[str, Claim], headline: str) -> str:
    def sub(m):
        token = m.group(1)
        if token == "OUTCOME":
            return headline
        cid, _, fld = token.partition(".")
        return field_value(claims[cid], fld or None)
    return PLACEHOLDER.sub(sub, text)


SECTION_TITLES = {"summary": "Summary", "constraints": "Constraints", "tradeoffs": "Trade-offs",
                  "robustness": "Robustness and sensitivity", "next_steps": "Scope and next steps"}


def render_explanation(expl: dict, claims: dict[str, Claim], headline: str, catalog_version: str) -> str:
    n = sum(len(PLACEHOLDER.findall(seg["text"])) for s in expl["sections"] for seg in s["segments"])
    lines = ["## Explanation (verified)", "",
             f"_All {n} placeholders rendered from verified claims (catalog v{catalog_version})._", ""]
    for s in expl["sections"]:
        lines += [f"### {SECTION_TITLES[s['id']]}", ""]
        lines.append(" ".join(render_text(seg["text"], claims, headline) for seg in s["segments"]))
        lines.append("")
    return "\n".join(lines)


def _n(n: int) -> str:
    """Counts of sections in words: a digit in the report always is a computed value (evals/harness.py number_trace)."""
    return ("none", "one", "two", "three", "four", "five")[n] if n < 6 else "more than five"


def parts_note(p: dict) -> str:
    """Who wrote what is shown, from the counts of compose.compose: one paragraph, for the report and for the page."""
    if not p["generated"]:
        return ("There is no explanation by the AI model for this answer. All of the text below is fixed text, written by code from "
                "the verified numbers.")
    out = f"The AI model wrote {_n(p['generated'])} section{'' if p['generated'] == 1 else 's'}. Its explanation did not pass verification as a whole. "
    if p["only_statements_failed"]:
        out += ("Checked one at a time, all of its sections passed; what failed is the list of machine-readable statements it sent "
                "with them, which is not used. ")
    else:
        out += (f"Checked one at a time, {_n(p['verified'])} passed and {_n(p['rejected'])} "
                f"{'was' if p['rejected'] == 1 else 'were'} rejected. Rejected text is not shown. ")
    if p["shown_as_written"] == p["shown"]:
        return out + f"All {_n(p['shown'])} sections below are shown as the model wrote them."
    if not p["shown_as_written"]:
        return out + "All of the text below is fixed text, written by code from the verified numbers."
    return out + (f"Of the {_n(p['shown'])} sections below, {_n(p['shown_as_written'])} {'is' if p['shown_as_written'] == 1 else 'are'} "
                  f"shown as the model wrote {'it' if p['shown_as_written'] == 1 else 'them'} and {_n(p['fixed_text'])} "
                  f"{'is' if p['fixed_text'] == 1 else 'are'} fixed text, written by code from the verified numbers.")


def render_parts(expl: dict, kept: list[str], claims: dict[str, Claim], headline: str, provenance: dict | None = None) -> str:
    """An explanation of which the model wrote only some sections (compose.py): each one says who wrote it.
    `provenance` None renders a bundle made by an earlier version, for tools/verify_bundle.py."""
    note = f"_{parts_note(provenance)} The text below passed all checks as a whole._" if provenance else \
        (f"_{len(kept)} of {len(expl['sections'])} sections are the AI model's words. The others are fixed text, because the "
         "model's version did not pass verification. The text below passed all checks as a whole._")
    lines = ["## Explanation, section by section (verified)", "", note, ""]
    for s in expl["sections"]:
        lines += [f"### {SECTION_TITLES[s['id']]} ({'AI model' if s['id'] in kept else 'fixed text'})", "",
                  " ".join(render_text(seg["text"], claims, headline) for seg in s["segments"]), ""]
    return "\n".join(lines)


def tokenize_explanation(expl: dict, claims: dict[str, Claim], headline: str) -> list[dict]:
    """Verified explanation as display tokens for the UI: text parts and claim parts (claim id, field, rendered
    string). Rendered strings come from claims only; the frontend never formats numbers itself."""
    out = []
    for sec in expl.get("sections", []):
        segs = []
        for seg in sec.get("segments", []):
            parts, pos, text = [], 0, seg.get("text", "")
            for m in PLACEHOLDER.finditer(text):
                if m.start() > pos:
                    parts.append({"t": "text", "v": text[pos:m.start()]})
                token = m.group(1)
                if token == "OUTCOME":
                    parts.append({"t": "outcome", "v": headline})
                else:
                    cid, _, fld = token.partition(".")
                    parts.append({"t": "claim", "id": cid, "field": fld or None, "v": field_value(claims[cid], fld or None)})
                pos = m.end()
            if pos < len(text):
                parts.append({"t": "text", "v": text[pos:]})
            segs.append({"parts": parts, "claim_refs": list(seg.get("claim_refs", []))})
        out.append({"id": sec["id"], "title": SECTION_TITLES.get(sec["id"], sec["id"]), "segments": segs})
    return out
