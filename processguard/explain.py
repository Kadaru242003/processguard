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
    return re.sub(r"\d", "", m.label).strip().lower() if metric_id not in ("EQI", "OCI") else \
        {"EQI": "effluent quality index (EQI)", "OCI": "operating cost index (OCI)"}[metric_id]


def claim_table(claims: list[Claim]) -> list[dict]:
    """Non-numeric descriptors only. No value, rendered string, threshold or margin is included."""
    rows = []
    for c in claims:
        r = {"id": c.claim_id, "type": c.type, "scenario": c.scenario_id, "metric": c.metric_id,
             "config": c.config_id}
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
        rows.append(r)
    return rows


def explain_payload(cat: Catalog, req: AnalysisRequest, out: Outcome, claims: list[Claim], attempt: int = 1,
                    errors: list | None = None) -> dict:
    return {
        "outcome": {"class": out.cls, "feasible_set": out.feasible_set, "best": out.best, "tied": out.tied,
                    "closest_under_priority": out.closest_under_priority},
        "request": {"constraints": [{"index": i, "metric": c.metric, "operator": c.operator,
                                     "label": prose_label(c.metric)} for i, c in enumerate(req.constraints)],
                    "objective": req.objective.metric if req.objective else None,
                    "objective_label": prose_label(req.objective.metric) if req.objective else None,
                    "scenario_ids": list(req.scenario_ids or ()), "config_id": req.config_id,
                    "config_phrase": CONFIG_PHRASE[req.config_id],
                    "unsupported": [u.code for u in req.unsupported],
                    "priority_order": list(req.priority_order)},
        "claims": claim_table(claims),
        "attempt": attempt,
        "verifier_errors": errors or [],
    }


# ------------------------------------------------------------------------------- mock template explainer
def template_explanation(p: dict) -> dict:
    """Deterministic explanation built only from the claim table (used by MockProvider)."""
    out, rq, rows = p["outcome"], p["request"], p["claims"]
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
        sec["robustness"].append({"text": f"For {r['scenario']}, the {con['label']} result is "
                                          f"{{{{{r['id']}}}}} across the tested configurations.",
                                  "claim_refs": [r["id"]]})
        asserts.append({"kind": "sensitive", "scenario_id": r["scenario"], "claim_ref": r["id"]})

    obj = rq["objective"]
    if out["class"] == "FEASIBLE_BEST" and oc:
        sec["tradeoffs"].append({"text": f"{out['best']} ranks best on the {rq['objective_label']} among the scenarios "
                                         "that satisfy your constraints.", "claim_refs": [oc[0]["id"]]})
        asserts.append({"kind": "ranks_best", "scenario_id": out["best"], "claim_ref": oc[0]["id"]})
    elif out["class"] == "FEASIBLE_TIE":
        sec["tradeoffs"].append({"text": f"The scenarios that satisfy your constraints are tied on the "
                                         f"{rq['objective_label']} within the materiality threshold.",
                                 "claim_refs": [oc[0]["id"]] if oc else []})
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
    for r in by(type="unconstrained_concern"):
        sec["robustness"].append({"text": f"Not constrained in your request: {r['scenario']} has {{{{{r['id']}}}}} "
                                          f"of modeled {prose_label(r['metric'])}.", "claim_refs": [r["id"]]})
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
