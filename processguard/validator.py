"""Request validator R1-R8 (code only). InterpretedRequest -> AnalysisRequest + ValidatorReport."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .catalog import DEFAULT_CONFIG, Catalog, UnsupportedConfigError, UnsupportedScenarioError
from .interpret import ENERGY_OPTIONS
from .metrics import METRICS, UnsupportedMetricError
from .request import (OPERATORS, UNSUPPORTED_CODES, AnalysisRequest, Constraint, Objective, RequestValidationError,
                      Unsupported)

ENERGY_COST_METRICS = ("AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI")
QUALIFIERS = {  # SCOPE_AND_CLAIMS §2.1 (D-15)
    "AE": r"aeration|blower|\bAE\b",
    "PE": r"pumping|\bPE\b",
    "ME": r"mixing|\bME\b",
    "energy_subtotal_AE_PE_ME": r"aeration,? pumping,? and mixing|aeration\s*\+\s*pumping\s*\+\s*mixing|AE\s*\+\s*PE\s*\+\s*ME|energy subtotal",
    "OCI": r"operating cost|operational cost|\bOCI\b",
}
NUM_IN_SPAN = re.compile(r"\d[\d,]*(?:\.\d+)?")


@dataclass
class ValidatorReport:
    status: str                       # valid | needs_clarification | invalid
    checks: list[dict]
    request: AnalysisRequest | None = None
    clarifications: list[dict] = field(default_factory=list)

    def failures(self) -> list[dict]:
        return [f for c in self.checks for f in c["failures"]]

    def to_dict(self) -> dict:
        return {"status": self.status, "checks": self.checks, "clarifications": self.clarifications}


def _check(rule: str, failures: list[dict]) -> dict:
    return {"rule": rule, "status": "pass" if not failures else "fail", "failures": failures}


def validate(cat: Catalog, interp: dict, text: str) -> ValidatorReport:
    checks, clar = [], list(interp.get("clarifications") or []) if isinstance(interp, dict) else []

    # R1 schema and enums
    f1 = []
    if not isinstance(interp, dict):
        return ValidatorReport("invalid", [_check("R1", [{"code": "SCHEMA", "message": "not an object"}])])
    for k in ("constraints", "clarifications", "unsupported"):
        if not isinstance(interp.get(k, []), list):
            f1.append({"code": "SCHEMA", "message": f"{k} must be a list"})
    cons = interp.get("constraints") or []
    for i, c in enumerate(cons):
        if not isinstance(c, dict) or not {"metric", "operator", "value", "source_span"} <= set(c):
            f1.append({"code": "SCHEMA", "message": f"constraint {i} missing fields"})
            continue
        if c["operator"] not in OPERATORS:
            f1.append({"code": "SCHEMA", "message": f"constraint {i} operator {c['operator']!r}"})
        if not isinstance(c["value"], (int, float)) or isinstance(c["value"], bool):
            f1.append({"code": "SCHEMA", "message": f"constraint {i} value not numeric"})
        if c.get("origin", "text") not in ("text", "form", "clarification"):
            f1.append({"code": "SCHEMA", "message": f"constraint {i} origin"})
    obj = interp.get("objective")
    if obj is not None and (not isinstance(obj, dict) or "metric" not in obj
                            or obj.get("direction", "minimize") not in ("minimize", "maximize")):
        f1.append({"code": "SCHEMA", "message": "objective malformed"})
    for u in interp.get("unsupported") or []:
        if not isinstance(u, dict) or u.get("code") not in UNSUPPORTED_CODES:
            f1.append({"code": "SCHEMA", "message": f"unsupported code {u!r}"})
    extra = set(interp) - {"objective", "constraints", "scenario_ids", "config_id", "priority_order", "clarifications",
                           "unsupported", "assumptions", "interpretation_notes", "comparison_requested"}
    if extra:
        f1.append({"code": "SCHEMA", "message": f"unexpected fields {sorted(extra)} (no result values allowed)"})
    checks.append(_check("R1", f1))
    if f1:
        return ValidatorReport("invalid", checks)

    # R2 spans are exact substrings (or form / clarification origin)
    f2 = []
    for i, c in enumerate(cons):
        if c.get("origin", "text") == "text" and (not c["source_span"] or c["source_span"] not in text):
            f2.append({"code": "SPAN_NOT_IN_TEXT", "message": f"constraint {i} span {c['source_span']!r}"})
    if obj and obj.get("origin", "text") == "text" and obj.get("source_span") and obj["source_span"] not in text:
        f2.append({"code": "SPAN_NOT_IN_TEXT", "message": "objective span"})
    for u in interp.get("unsupported") or []:
        if u.get("source_span") and u["source_span"] not in text:
            f2.append({"code": "SPAN_NOT_IN_TEXT", "message": f"unsupported span {u['source_span']!r}"})
    checks.append(_check("R2", f2))

    # R3 constraint value appears in its span (no invented or relaxed thresholds)
    f3 = []
    for i, c in enumerate(cons):
        if c.get("origin", "text") != "text":
            continue
        nums = [float(n.replace(",", "")) for n in NUM_IN_SPAN.findall(c["source_span"])]
        if float(c["value"]) not in nums:
            f3.append({"code": "VALUE_NOT_IN_SPAN", "message": f"constraint {i} value {c['value']} not in span"})
    checks.append(_check("R3", f3))

    # R6 unsupported metrics -> unsupported list
    f6, kept, unsupported = [], [], list(interp.get("unsupported") or [])
    for c in cons:
        if c["metric"] not in METRICS or METRICS[c["metric"]].direction is None:
            unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": c["source_span"],
                                "explanation": f"{c['metric']} cannot be used as a constraint"})
            f6.append({"code": "MOVED_TO_UNSUPPORTED", "message": c["metric"]})
        else:
            kept.append(c)
    checks.append(_check("R6", f6))  # informational: not a rejection

    # R8 energy/cost qualifier (D-15): unqualified wording becomes a clarification
    f8, kept8 = [], []
    for c in kept:
        if c["metric"] in ENERGY_COST_METRICS and c.get("origin", "text") == "text" \
                and not re.search(QUALIFIERS[c["metric"]], c["source_span"], re.I):
            clar.append({"field": "energy_metric", "question": "Which quantity do you mean by this energy or cost term?",
                         "options": list(ENERGY_OPTIONS), "source_span": c["source_span"],
                         "pending": {"kind": "constraint", "operator": c["operator"], "value": c["value"]}})
            f8.append({"code": "UNQUALIFIED_ENERGY_TERM", "message": c["source_span"]})
        else:
            kept8.append(c)
    if obj and obj.get("metric") in ENERGY_COST_METRICS and obj.get("origin", "text") == "text" \
            and not re.search(QUALIFIERS[obj["metric"]], obj.get("source_span", ""), re.I):
        clar.append({"field": "energy_metric", "question": "Which quantity do you want to minimize?",
                     "options": list(ENERGY_OPTIONS), "source_span": obj.get("source_span", ""),
                     "pending": {"kind": "objective"}})
        f8.append({"code": "UNQUALIFIED_ENERGY_TERM", "message": obj.get("source_span", "")})
        obj = None
    checks.append(_check("R8", f8))

    # R4 / R5 ranges and catalog membership (delegated to the M1 request validation)
    f45, req = [], None
    try:
        sids = interp.get("scenario_ids")
        req = AnalysisRequest(
            constraints=tuple(Constraint(c["metric"], c["operator"], float(c["value"])) for c in kept8),
            objective=Objective(obj["metric"], obj.get("direction", "minimize")) if obj else None,
            scenario_ids=tuple(sids) if sids else None,
            config_id=interp.get("config_id") or DEFAULT_CONFIG,
            priority_order=tuple(interp.get("priority_order") or ()),
            unsupported=tuple(Unsupported(u["code"], u.get("source_span", "")) for u in unsupported),
            text=text, comparison_requested=bool(interp.get("comparison_requested")),
        ).validated(cat)
    except (UnsupportedScenarioError, UnsupportedConfigError) as e:
        f45.append({"code": "R5", "message": str(e)})
    except (RequestValidationError, UnsupportedMetricError) as e:
        f45.append({"code": "R4", "message": str(e)})
    checks.append(_check("R4", [f for f in f45 if f["code"] == "R4"]))
    checks.append(_check("R5", [f for f in f45 if f["code"] == "R5"]))

    # R7 pending clarifications: never a default threshold
    checks.append(_check("R7", [{"code": "CLARIFICATION_REQUIRED", "message": c["field"]} for c in clar]))
    checks.sort(key=lambda c: c["rule"])

    hard = [c for c in checks if c["status"] == "fail" and c["rule"] in ("R1", "R2", "R3", "R4", "R5")]
    if hard:
        return ValidatorReport("invalid", checks, None, clar)
    if clar:
        return ValidatorReport("needs_clarification", checks, None, clar)
    return ValidatorReport("valid", checks, req, [])


def apply_clarifications(interp: dict, answers: dict) -> dict:
    """Resolve clarifications with the user's answers.

    `answers` maps a clarification index (as str or int) to a metric option (energy) or a number (threshold).
    Resolved items carry origin 'clarification'; nothing is defaulted.
    """
    new = {k: v for k, v in interp.items()}
    new["constraints"] = [dict(c) for c in interp.get("constraints") or []]
    remaining = []
    for i, c in enumerate(interp.get("clarifications") or []):
        ans = answers.get(str(i), answers.get(i))
        if ans is None:
            remaining.append(c)
            continue
        p = c.get("pending", {})
        if c["field"] == "energy_metric":
            if ans not in ENERGY_OPTIONS:
                raise RequestValidationError(f"answer must be one of {ENERGY_OPTIONS}")
            if p.get("kind") == "objective" or p.get("kind") == "mention":
                if p.get("kind") == "objective" or not new.get("objective"):
                    new["objective"] = {"metric": ans, "direction": "minimize", "source_span": c["source_span"],
                                        "origin": "clarification"}
            else:
                new["constraints"].append({"metric": ans, "operator": p["operator"], "value": p["value"], "unit": "",
                                           "source_span": c["source_span"], "origin": "clarification"})
        elif c["field"] == "objective":
            if ans not in c.get("options", []):
                raise RequestValidationError(f"answer must be one of {c.get('options')}")
            new["objective"] = {"metric": ans, "direction": "minimize", "source_span": c["source_span"],
                                "origin": "clarification"}
        elif c["field"].startswith("threshold:"):
            if not isinstance(ans, (int, float)) or isinstance(ans, bool):
                raise RequestValidationError("threshold answer must be a number")
            new["constraints"].append({"metric": p["metric"], "operator": p.get("operator", "<="), "value": float(ans),
                                       "unit": "d", "source_span": c["source_span"], "origin": "clarification"})
        elif c["field"] == "form":
            if not isinstance(ans, dict):
                raise RequestValidationError("form answer must be an object")
            for fc in ans.get("constraints", []):
                new["constraints"].append({**fc, "origin": "form", "source_span": fc.get("source_span", "form")})
            if ans.get("objective"):
                new["objective"] = {**ans["objective"], "origin": "form", "source_span": "form"}
        else:
            remaining.append(c)
    new["clarifications"] = remaining
    return new
