"""What is kept of a model explanation that did not pass as a whole (Dec 21, 2026, red-team audit).

One refused sentence used to withhold the whole explanation. Here each section of it is tried in place of the same section
of the fixed template text, and stays only when the complete explanation then passes every check of the verifier. The
result is therefore always a verified explanation. No check is relaxed, and no sentence is edited or dropped from inside
a section: a section stays as written or is replaced whole.
"""
from __future__ import annotations

import copy

from .explain import explain_payload, template_explanation
from .verifier import verify


def keep_verified_sections(expl, cat, req, outcome, claims) -> tuple[dict, list[str], dict] | None:
    """(explanation, ids of the sections the model wrote, verification report), or None when no section can be kept."""
    best = template_explanation(explain_payload(cat, req, outcome, claims, 1, []))
    report = verify(best, claims, outcome, req, cat)
    if report.status != "pass" or not isinstance(expl, dict) or not isinstance(expl.get("sections"), list):
        return None
    fixed, kept = {s["id"]: s for s in best["sections"]}, []
    for s in expl["sections"]:
        if not isinstance(s, dict) or s.get("id") not in fixed or s["id"] in kept or s.get("segments") == fixed[s["id"]]["segments"]:
            continue        # a section the template does not have holds nothing the results call for
        trial = copy.deepcopy(best)
        trial["sections"] = [{"id": s["id"], "segments": s["segments"]} if x["id"] == s["id"] else x for x in trial["sections"]] \
            if isinstance(s.get("segments"), list) and s["segments"] else []
        r = verify(trial, claims, outcome, req, cat)
        if r.status == "pass":
            best, report = trial, r
            kept.append(s["id"])
    return (best, kept, report.to_dict()) if kept else None
