"""What is shown when a model explanation did not pass as a whole (Dec 21, 2026, red-team audit; provenance Dec 22).

One refused sentence used to withhold the whole explanation. Here each section of it is tried in place of the same section
of the fixed template text, and stays only when the complete explanation then passes every check of the verifier. The
result is therefore always a verified explanation. No check is relaxed, and no sentence is edited or dropped from inside
a section: a section stays as written or is replaced whole.

`compose` also says, for every section the model wrote, what became of it, so that nothing shown is credited to the wrong
writer and no refused section is called verified (live smoke test, Dec 22: a page said that the model wrote five of five
sections and that fixed text replaced "the others").
"""
from __future__ import annotations

import copy

from .explain import explain_payload, template_explanation
from .verifier import verify

KEPT, REPLACED, SAME, OMITTED = "kept", "replaced", "same_as_fixed", "omitted"


def compose(expl, cat, req, outcome, claims) -> dict | None:
    """{explanation, kept, verification, provenance}: a verified explanation, or None when even the fixed text fails.

    provenance.sections, one entry per section written by the model:
      kept           passed in place of the fixed section, shown as the model wrote it
      same_as_fixed  word for word the fixed section; counted as the fixed text, not credited to the model
      replaced       refused; the fixed section is shown instead
      omitted        refused or unusable, and there is no fixed section to show instead
    """
    best = template_explanation(explain_payload(cat, req, outcome, claims, 1, []))
    report = verify(best, claims, outcome, req, cat)
    if report.status != "pass":
        return None
    fixed, kept, told = {s["id"]: s for s in best["sections"]}, [], []
    written = expl.get("sections") if isinstance(expl, dict) else None
    for s in written if isinstance(written, list) else []:
        sid = s.get("id") if isinstance(s, dict) else None
        if sid not in fixed or any(t["id"] == sid for t in told):
            told.append({"id": str(sid), "status": OMITTED, "codes": ["NO_FIXED_SECTION" if sid not in fixed else "WRITTEN_TWICE"]})
            continue        # a section the template does not have holds nothing the results call for
        if s.get("segments") == fixed[sid]["segments"]:
            told.append({"id": sid, "status": SAME, "codes": []})
            continue
        trial = copy.deepcopy(best)
        trial["sections"] = [{"id": sid, "segments": s["segments"]} if x["id"] == sid else x for x in trial["sections"]] \
            if isinstance(s.get("segments"), list) and s["segments"] else []
        r = verify(trial, claims, outcome, req, cat)
        if r.status == "pass":
            best, report = trial, r
            kept.append(sid)
        told.append({"id": sid, "status": KEPT if r.status == "pass" else REPLACED, "codes": sorted(set(r.codes))})
    n = lambda *st: sum(1 for t in told if t["status"] in st)  # noqa: E731
    whole = verify(expl, claims, outcome, req, cat) if told else None
    return {"explanation": best, "kept": kept, "verification": report.to_dict(), "provenance": {
        "sections": told, "shown": len(best["sections"]), "generated": len(told), "verified": n(KEPT, SAME),
        "rejected": n(REPLACED, OMITTED), "replaced": n(REPLACED), "shown_as_written": n(KEPT),
        "fixed_text": len(best["sections"]) - n(KEPT), "whole_passed": bool(whole and whole.status == "pass"),
        # every section passed on its own: what failed is the separate list of machine-readable statements beside them
        "only_statements_failed": bool(told) and n(REPLACED, OMITTED) == 0 and whole.status != "pass"}}


def keep_verified_sections(expl, cat, req, outcome, claims) -> tuple[dict, list[str], dict] | None:
    """(explanation, ids of the sections the model wrote, verification report), or None when no section can be kept."""
    out = compose(expl, cat, req, outcome, claims)
    return (out["explanation"], out["kept"], out["verification"]) if out and out["kept"] else None
