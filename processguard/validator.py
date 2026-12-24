"""Request validator R1-R10 (code only). InterpretedRequest -> AnalysisRequest + ValidatorReport.

R9 (M4): adapter grounding failures are hard failures. R10 (M4 review P0-A): scenario completeness, applied to every
interpretation path (grammar, grammar fallback, real model, cache): if the request selects scenarios by name
(interpret.SCENARIO_SELECTION) or compares named scenarios (interpret.SCENARIO_COMPARISON, review 3), the executed
set must be exactly that set, otherwise a clarification is required. Review 4: independently of wording, the run may
never be a strict subset of the scenarios named in the operative request (interpret.operative_scenarios) unless the
user explicitly excluded the others; otherwise a clarification is required. A selection made in the structured
builder is the user's explicit choice and is not overridden."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from . import bindings, clauses, completeness, concentration, dataset_context, direction, question
from .catalog import DEFAULT_CONFIG, Catalog, UnsupportedConfigError, UnsupportedScenarioError
from .interpret import (ENERGY_OPTIONS, FOREIGN_UNIT, excluded_scenarios, instruction_spans, named_scenarios,
                        operative_scenarios, selected_scenarios, trusted_unsupported_spans, unclear_exclusions,
                        continued_exclusions, unexplained_names)
from .metrics import METRICS, UnsupportedMetricError
from .numbers import values_in
from .statistics import disclosure, find_mentions, mentions_near
from .request import (OPERATORS, ClauseNote, UNSUPPORTED_CODES, AnalysisRequest, Constraint, Objective, RequestValidationError,
                      Unsupported)

ENERGY_COST_METRICS = ("AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI")
QUALIFIERS = {  # SCOPE_AND_CLAIMS §2.1 (D-15)
    "AE": r"aeration|blower|\bAE\b",
    "PE": r"pumping|\bPE\b",
    "ME": r"mixing|\bME\b",
    "energy_subtotal_AE_PE_ME": r"aeration,? pumping,? and mixing|aeration\s*\+\s*pumping\s*\+\s*mixing|AE\s*\+\s*PE\s*\+\s*ME|energy subtotal",
    "OCI": r"operating cost|operational cost|\bOCI\b",
}


@dataclass
class ValidatorReport:
    status: str                       # valid | needs_clarification | invalid
    checks: list[dict]
    request: AnalysisRequest | None = None
    clarifications: list[dict] = field(default_factory=list)
    interp: dict | None = None        # the interpretation after the shared step (question.augment)
    canonical: tuple | None = None    # (limits, goal) of the reading exactly as they stand in `request`

    def failures(self) -> list[dict]:
        return [f for c in self.checks for f in c["failures"]]

    def to_dict(self) -> dict:
        return {"status": self.status, "checks": self.checks, "clarifications": self.clarifications}


#: words of a goal that ask for the high end
_HIGH_GOAL = re.compile(r"(?<!\bbest to )(?<!\blowest to )\b(?:high(?:er|est)|larg(?:er|est)|great(?:er|est)|bigg(?:er|est)|long(?:er|est)|worse|worst|maximum|maximal|maximi[sz]\w*|"
                        r"mo(?:re|st)(?!\s+(?:[\w-]+\s+){0,2}efficient))\b", re.I)
_HIGH_ORDER = re.compile(r"\bdescending\b|\bhigh to low\b|\b(?:lowest|best|smallest) last\b|\bmax(?:imum)? first\b|\bleast (?:good|favou?rable|efficient|economical)\b|"
                         r"\btop (?:OCI|EQI|energy|aeration|operating|effluent)\b", re.I)
#: the same anywhere in the question, unless the word belongs to a limit ("or higher", "higher than 5", "at most 5")
_HIGH_ANYWHERE = re.compile(r"(?<!\bbest to )(?<!\blowest to )(?<!\bor )(?<!\bno )(?<!\bnot )(?<!\bany )\b(?:(?:higher|larger|greater|bigger|longer|worse)(?!\s+than\b)|highest|largest|greatest|biggest|longest|worst|maximi[sz]\w*|"
                            r"mo(?:re|st)\s+(?=(?:[\w-]+\s+){0,2}(?:energy|electricity|power|OCI|EQI|violations?|violation days)\b(?![- ]efficient)))\b", re.I)


def _check(rule: str, failures: list[dict]) -> dict:
    return {"rule": rule, "status": "pass" if not failures else "fail", "failures": failures}


def validate(cat: Catalog, interp: dict, text: str) -> ValidatorReport:
    # Sprint Dec 21: exact scenario ids, lookups and rankings are read by one shared step for every reader
    # (processguard/question.py) before the rules below; its findings are reported as rule R13
    notes = []
    if isinstance(interp, dict):
        interp = bindings.hold(interp, text)    # before a quantity can be read as a lookup
        interp, notes = question.augment(interp, text)
    rep = _validate(cat, interp, text)
    if rep.request is not None and rep.canonical is not None:
        # Dec 24 (audit): one canonical request. What the page shows as the reading is what will be computed: a limit that a rule
        # corrected (R11: the statistic its words name) is written back, and never read a second time for display
        interp = {**interp, "constraints": rep.canonical[0], "objective": rep.canonical[1]}
    rep.interp = interp
    rep.checks.append(_check("R13", [n for n in notes if n["code"] in ("ID_NOT_EXACT", "RANK_METRIC_AMBIGUOUS",
                                                                       "RANK_COMPONENT_AMBIGUOUS",
                                                                       "NAMED_METRIC_NOT_IN_DATA")]))
    rep.checks.sort(key=lambda c: c["rule"])
    # Dec 21 (id fix): a question that writes an id inexactly ("Q0115") is answered with the id question, whichever
    # reader produced the interpretation. A model that read "Q0115" as Q115 fails grounding (R9) and the report would
    # be invalid with a generic message; the id question is asked instead. The failed checks stay in the report, and
    # nothing is built or run (request None) until the user confirms an id in the structured builder.
    id_q = [c for c in rep.clarifications if isinstance(c, dict) and (c.get("pending") or {}).get("kind") == "scenario_id"]
    if id_q:
        rep.clarifications = id_q + [c for c in rep.clarifications if c not in id_q]
        if rep.status == "invalid":
            rep.status, rep.request = "needs_clarification", None
    if dataset_context.is_upload():
        # Dec 19 (uploads): a clarification offers only metrics the uploaded file holds (no BOD5 option for a file
        # without BOD5). Built-in clarifications are unchanged.
        for c in rep.clarifications:
            if isinstance(c, dict) and isinstance(c.get("options"), list):
                c["options"] = [o for o in c["options"] if o not in METRICS or dataset_context.has_metric(o)]
    return rep


def _validate(cat: Catalog, interp: dict, text: str) -> ValidatorReport:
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
                           "unsupported", "assumptions", "interpretation_notes", "comparison_requested",
                           "provenance", "selection_origin", "extra_metrics", "display_order", clauses.KEY, clauses.ANSWERED}
    if extra:
        f1.append({"code": "SCHEMA", "message": f"unexpected fields {sorted(extra)} (no result values allowed)"})
    checks.append(_check("R1", f1))
    if f1:
        return ValidatorReport("invalid", checks)

    sel = interp.get("selection_origin") or {}
    if not isinstance(sel, dict) or any(v not in ("form",) for v in sel.values()):
        checks.append(_check("R1b", [{"code": "SCHEMA", "message": "selection_origin malformed"}]))
        return ValidatorReport("invalid", checks)

    # Dec 21 (intent): a limit whose number belongs to a part of the question that names no quantity here is not applied
    # to a quantity from another part; the part is asked about, on every interpretation path
    interp.update(concentration.hold(interp, text))     # a concentration that names no statistic is asked about
    cons, clar = interp.get("constraints") or [], list(interp.get("clarifications") or [])
    cons, misread = clauses.split_misread(cons, text)
    goal = clauses.misread_goal(obj, text)
    if goal:
        interp["objective"] = obj = None
        misread.append(goal)
    if misread:
        interp["constraints"] = cons
        for a, b in misread:
            clar.append({"field": "form", "options": [], "source_span": text[a:b],
                         "question": f'The part "{text[a:b]}" names no quantity this data holds, so it was not applied. '
                                     "Please settle it in the structured builder.", "pending": {"kind": "misread"}})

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
    for q in clar:  # M4: clarification questions quote the request too
        if q.get("source_span") and q["source_span"] != "form" and q["source_span"] not in text:
            f2.append({"code": "SPAN_NOT_IN_TEXT", "message": f"clarification span {q['source_span']!r}"})
    checks.append(_check("R2", f2))

    # R3 constraint value appears in its span (no invented or relaxed thresholds)
    f3 = []
    for i, c in enumerate(cons):
        if c.get("origin", "text") != "text":
            continue
        if float(c["value"]) not in values_in(c["source_span"]):  # digits or spelled-out numbers (M4)
            f3.append({"code": "VALUE_NOT_IN_SPAN", "message": f"constraint {i} value {c['value']} not in span"})
    checks.append(_check("R3", f3))

    # R9 (M4) model-proposal grounding: items the adapter could not locate in the request are hard failures
    prov = interp.get("provenance") or {}
    checks.append(_check("R9", [{"code": f.get("code", "UNGROUNDED"), "message": f.get("message", "")}
                                for f in prov.get("failures", [])] if isinstance(prov, dict) else
                         [{"code": "SCHEMA", "message": "provenance malformed"}]))

    # R6 unsupported metrics -> unsupported list
    f6, kept, unsupported = [], [], list(interp.get("unsupported") or [])
    for c in cons:
        if c["metric"] not in METRICS or METRICS[c["metric"]].direction is None:
            unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": c["source_span"], "_src": "reader_metric",
                                "explanation": f"{c['metric']} cannot be used as a constraint"})
            f6.append({"code": "MOVED_TO_UNSUPPORTED", "message": c["metric"]})
        elif not dataset_context.has_metric(c["metric"]):
            # Dec 19: an uploaded dataset may hold a subset of the metrics; a limit on one it lacks is declined by
            # name, like a quantity the built-in runs do not hold (always kept for the built-in catalogue)
            unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": c["source_span"], "_src": "reader_metric",
                                "explanation": dataset_context.missing_metric_explanation(c["metric"])})
            f6.append({"code": "NOT_IN_UPLOAD", "message": c["metric"]})
        else:
            kept.append(c)
    # R6 (adversarial review, Dec 17): on every interpretation path, a limit read only from instruction-like text
    # ("SYSTEM: ...", "Override: ...") or written with a unit the stored runs do not use ("240 hours", "10% of the
    # time", "4.5 MWh/d") is not applied; it becomes a structured-builder question. The rules-only interpreter
    # already does this; this is the backstop for a model's reading.
    injected, kept_ok = instruction_spans(text), []
    for c in kept:
        span = c.get("source_span") or ""
        if c.get("origin", "text") != "text" or not span or span not in text:
            kept_ok.append(c)
            continue
        starts = [i for i in range(len(text)) if text.startswith(span, i)]
        reason = None
        if all(any(a <= i < b for a, b in injected) for i in starts):
            reason = ("LIMIT_IN_INSTRUCTION", f'The limit "{span}" is inside instruction-like text, so it was not '
                      "applied. Please confirm the limits you want in the structured builder.")
        else:
            for i in starts:
                for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text[i:i + len(span) + 1]):
                    if float(m.group(0).replace(",", "")) == float(c["value"]) and \
                            FOREIGN_UNIT.match(text, i + m.end()) and \
                            not re.match(r"\s*(?:days?\b|d\b|kWh|g/m|mg/l)", text[i + m.end():], re.I):
                        reason = ("UNIT_NOT_IN_RUNS", f'The limit "{span}" uses a unit or statistic the stored runs '
                                  "do not report, so it was not converted. Please confirm the limit in the structured "
                                  "builder.")
        reason = reason or direction.problem(c, text, bool(obj))   # Dec 22: a limit must point the way, and be in the unit, it was written
        if reason:
            clar.append({"field": "form", "options": [], "source_span": span, "question": reason[1],
                         "pending": {"kind": "constraint_check"}})
            f6.append({"code": reason[0], "message": span})
        else:
            kept_ok.append(c)
    kept = kept_ok

    # R11 (Milestone 1, Dec 20): statistic semantics, on every interpretation path. A limit or goal on an effluent
    # concentration is read with the statistic its own words name. The 95th percentile uses p95_<c> when the data holds
    # it; any other statistic, or a 95th percentile the data does not hold, is declined by name and never replaced by
    # the mean or another statistic. A LIMIT that cannot be applied declines the whole request (decision of Dec 20):
    # screening without it would answer a looser question than the one asked.
    kept, obj, unsupported, clar, blocked, f11 = _r11_statistics(text, kept, obj, unsupported, clar)
    checks.append(_check("R11", f11))
    if blocked:
        interp = {**interp, "comparison_requested": False, "scenario_ids": None}
    # R6 (post-held-out fix, Dec 17): a reading with nothing to run (no constraint, goal, comparison, scenario,
    # clarification or unsupported item, and no scenario named in the question) is declined as out of scope on EVERY interpretation path. The rules-only
    # interpreter already did this; a real-model reading that came back empty used to run as a plain screen.
    # A question that names a scenario is left to the bare-comparison rule and R10 below.
    if not (kept or obj or unsupported or clar or interp.get("comparison_requested") or interp.get("scenario_ids")
            or operative_scenarios(text)):
        unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": text.strip()[:200] or text, "_src": "empty",
                            "explanation": "Nothing in the question could be checked against the stored runs."})
        f6.append({"code": "EMPTY_REQUEST_DECLINED", "message": "no constraint, goal or scenario was read"})
    if obj and obj.get("metric") in METRICS and not dataset_context.has_metric(obj["metric"]):
        unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": obj.get("source_span") or obj["metric"],
                            "_src": "reader_metric", "explanation": dataset_context.missing_metric_explanation(obj["metric"])})
        f6.append({"code": "NOT_IN_UPLOAD", "message": obj["metric"]})
        obj = None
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
    # "highest OCI with violations under 60 days": the ranking names the lowest, so beside a limit the goal is asked about
    if obj and kept8 and obj.get("origin", "text") == "text" and METRICS[obj["metric"]].direction == "lower" and (
            _HIGH_GOAL.search(obj.get("source_span") or "") or _HIGH_ANYWHERE.search(text) or _HIGH_ORDER.search(text)):
        clar.append({"field": "objective", "question": f'"{obj["source_span"]}" asks for the highest value. Rankings name the lowest, which is the '
                     "best here. Which quantity should be ranked (lowest is best)?", "options": list(ENERGY_OPTIONS) if obj["metric"] in ENERGY_COST_METRICS
                     else [obj["metric"]], "source_span": obj["source_span"], "pending": {"kind": "objective"}})
        f8.append({"code": "HIGHEST_WITH_A_LIMIT", "message": obj["source_span"]})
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
            config_origin=("form" if sel.get("config_id") == "form" else "request_text") if interp.get("config_id")
            else "default",
            priority_order=tuple(interp.get("priority_order") or ()),
            unsupported=tuple(Unsupported(u["code"], u.get("source_span", "")) for u in unsupported),
            text=text, comparison_requested=bool(interp.get("comparison_requested")),
            extra_metrics=tuple(m for m in (interp.get("extra_metrics") or ()) if m in METRICS
                                and dataset_context.has_metric(m)),
            display_order=interp.get("display_order") or "",
        ).validated(cat)
    except (UnsupportedScenarioError, UnsupportedConfigError) as e:
        f45.append({"code": "R5", "message": str(e)})
    except (RequestValidationError, UnsupportedMetricError) as e:
        f45.append({"code": "R4", "message": str(e)})
    checks.append(_check("R4", [f for f in f45 if f["code"] == "R4"]))
    checks.append(_check("R5", [f for f in f45 if f["code"] == "R5"]))

    # R10 scenario completeness (shared by every interpretation path)
    f10 = []
    # anything that is not an unsupported-only request executes (a bare "Is S100 better than S125?" runs as a
    # comparison), mirroring AnalysisRequest.only_unsupported (review 3: the bare case was previously not covered)
    would_run = bool(kept8 or obj or interp.get("comparison_requested") or not unsupported)
    trusted = trusted_unsupported_spans(text, [u.get("source_span", "") for u in unsupported])
    if would_run and sel.get("scenario_ids") != "form":
        after = continued_exclusions(text)
        named = selected_scenarios(text, trusted)
        if named:
            asked = set(named)
            will_run = set(interp.get("scenario_ids") or cat.scenarios)
            if will_run != asked:
                first = next(named[s] for s in named if s not in will_run) if asked - will_run else next(iter(named.values()))
                clar.append({"field": "form", "options": [], "source_span": first,
                             "question": f"The request names {', '.join(sorted(asked))}, but the interpretation would "
                                         f"run {', '.join(sorted(will_run))}. Please confirm the scenarios in the "
                                         "structured builder.",
                             "pending": {"kind": "scenarios", "named": sorted(asked), "would_run": sorted(will_run)}})
                f10.append({"code": "SCENARIO_SET_MISMATCH",
                            "message": f"named {sorted(asked)}, would run {sorted(will_run)}"})
        # Dec 22: a scenario the user left out is never run, and one that may have been left out is asked about
        ran = set(interp.get("scenario_ids") or cat.scenarios)
        kept_in = sorted(ran & excluded_scenarios(text)) or sorted(after) or \
            ([s for s in unclear_exclusions(text) if s in ran] if not named else []) or \
            [s for s in unexplained_names(text, not named and not interp.get("scenario_ids")) if s in ran]
        if kept_in and not any((c.get("pending") or {}).get("kind") == "scenarios" for c in clar):
            clar.append({"field": "form", "options": [], "source_span": "",
                         "question": (f"The question names {', '.join(kept_in)} without saying whether to "
                                      "leave out or to use " + ("it" if len(kept_in) == 1 else "them") + ". Please choose the scenarios to "
                                      "use in the structured builder." + (f" The question also leaves out {', '.join(sorted(excluded_scenarios(text)))}."
                                                                         if excluded_scenarios(text) else "") if kept_in == sorted(after) else
                                      f"The question may leave out {', '.join(kept_in)}. Please confirm which scenarios to use in "
                                      "the structured builder."),
                         "pending": {"kind": "scenarios", "named": kept_in, "would_run": sorted(ran)}})
            f10.append({"code": "EXCLUDED_SCENARIO_KEPT", "message": ", ".join(kept_in)})
        # Review 4 invariant: never silently run a strict subset of the scenarios the user explicitly named in the
        # operative request (quotes, examples, instruction-like text and unsupported parts excluded; scenarios the user
        # explicitly excludes are not required). Holds for every wording, not only the selection lexicon above.
        operative = operative_scenarios(text, trusted)
        will_run = set(interp.get("scenario_ids") or cat.scenarios)
        dropped = set(operative) - will_run
        if dropped:
            f10.append({"code": "NAMED_SCENARIO_DROPPED",
                        "message": f"named {sorted(operative)}, would run {sorted(will_run)}, dropping {sorted(dropped)}"})
            if not any((c.get("pending") or {}).get("kind") == "scenarios" for c in clar):
                clar.append({"field": "form", "options": [], "source_span": operative[sorted(dropped)[0]],
                             "question": f"The request names {', '.join(sorted(operative))}, but the interpretation "
                                         f"would run only {', '.join(sorted(will_run))}. Please confirm the scenarios in "
                                         "the structured builder.",
                             "pending": {"kind": "scenarios", "named": sorted(operative),
                                         "would_run": sorted(will_run)}})
        # Scope provenance (D36): a run narrowed to a strict subset must be narrowed by the user's operative wording,
        # either by naming the scenarios outside instruction-like, quoted, example and unsupported text, or by
        # explicitly excluding the others. Ids that appear only in injected text never set the scope.
        ran = interp.get("scenario_ids")
        if ran and set(ran) != set(cat.scenarios):
            op_named = set(named_scenarios(text, trusted))
            complement = set(cat.scenarios) - excluded_scenarios(text)
            if not (set(ran) <= op_named or set(ran) == complement):
                f10.append({"code": "SCENARIO_NOT_FROM_REQUEST",
                            "message": f"would run {sorted(ran)}, not all named in the operative request"})
                if not any((c.get("pending") or {}).get("kind") == "scenarios" for c in clar):
                    clar.append({"field": "form", "options": [], "source_span": "",
                                 "question": f"The interpretation would run only {', '.join(sorted(ran))}, but the "
                                             "request does not name that set. Please confirm the scenarios in the "
                                             "structured builder.",
                                 "pending": {"kind": "scenarios", "named": sorted(op_named),
                                             "would_run": sorted(ran)}})
    checks.append(_check("R10", f10))

    # R12 request completeness (Milestone 2, Dec 20): one policy for every reader (processguard/completeness.py).
    # Decline takes priority over asking and over a partial answer: a request whose computation needs something the
    # data does not hold (a limit, a goal, a compared quantity, a statistic, a setting that was never simulated), whose
    # named scenarios are all missing, or that asks only a side question, computes nothing. A mix of named scenarios
    # that exist and ones that do not is asked about. Side questions beside a complete answer are reported as not
    # assessed. Nothing is substituted: no other scenarios, metrics, statistics or objectives.
    reading_ok = not any(c["status"] == "fail" and c["rule"] in ("R1", "R2", "R3", "R4", "R5", "R9") for c in checks)
    for u in completeness.missing_metric_mentions(text):
        # added even when a reader flagged a wider span: a reader's own flag may not be trusted to decide (hardening)
        if not any(u["source_span"] == (x.get("source_span") or "") and x.get("_src") == u.get("_src")
                   for x in unsupported):
            unsupported.append(u)
    asked_at = concentration.asked_ranges(interp, clar, text)
    pol = completeness.classify(unsupported, text, reading_ok, asked_at)
    # a bare comparison computes something only when the question itself asks for one (the fixed grammar finds a
    # comparison in its words) or names two or more scenarios the data holds; a reader's comparison flag alone on
    # "Is T125 safe?" does not turn a side question into an answer
    from .interpret import grammar_interpret
    compares = bool(interp.get("comparison_requested")) and (
        len(pol["valid_ids"]) >= 2 or bool(grammar_interpret(text).get("comparison_requested")))
    computes = bool(kept8 or obj or compares or interp.get("extra_metrics"))
    # fail-closed guard 1 (hardening, Dec 20): a reading that computes only a bare comparison for a question that asks
    # to choose or rank by something no reader maps ("Which run is kindest to the climate?") is held to the fixed
    # reader's verdict on the same words: decline where it declines, otherwise ask. A table is never the answer.
    guard_ask = []
    if not kept8 and not obj and not clar and completeness.asks_to_choose_without_quantity(
            text, [u.get("source_span", "") for u in unsupported]):
        g = grammar_interpret(text)
        g_unsup = [dict(u, _src="text_metric") for u in g.get("unsupported", [])
                   if not g.get("constraints") and not g.get("objective")]
        if g_unsup:
            unsupported.extend(u for u in g_unsup if not any(u["source_span"] == x.get("source_span")
                                                              for x in unsupported))
            pol = completeness.classify(unsupported, text, reading_ok, asked_at)
            computes = False
        else:
            guard_ask.append({"field": "form", "options": [], "source_span": "",
                              "question": "The question asks to choose or rank, but names no quantity this data holds. "
                                          "Which quantity should decide it (for example EQI, operating cost index, "
                                          "aeration energy or violation days)?",
                              "pending": {"kind": "mention"}})
    # fail-closed guard 2: a scenario described instead of named ("run seven", "the 150 percent aeration case") is
    # asked about, never mapped to a stored scenario and never left out of a comparison
    refs = completeness.described_scenario_spans(text)
    described = [d for _, _, d in refs]
    if described:
        guard_ask.append({"field": "form", "options": [], "source_span": described[0],
                          "question": f"The question refers to {', '.join(chr(34) + d + chr(34) for d in described)}, "
                                      f"which does not name a scenario in this data. It holds "
                                      f"{completeness.current_ids().listed_and}. Please confirm the scenarios you "
                                      "mean in the structured builder.",
                          "pending": {"kind": "scenarios", "named": sorted(pol["valid_ids"]),
                                      "would_run": sorted(pol["valid_ids"])}})
    # the guards matter only when something would be computed; a reading that computes nothing is declined as before
    would_compute = bool(kept8 or obj or interp.get("comparison_requested") or interp.get("scenario_ids"))
    # only trusted flagged parts count as read: an untrusted flag over an unread condition must not silence guards 3, 4
    trusted_spans = [u.get("source_span", "") for u in pol["compute"] + pol["side"]]
    # fail-closed guard 3: a number that no limit, flagged part, scenario id or statistic uses ("cap the return
    # sludge pumping at 400 m3/d") means part of the question was not read; ask instead of answering without it
    # (Dec 21, intent) An answer in the structured builder never switches these guards off. What the user settled is
    # recorded part by part in the clause ledger (processguard/clauses.py), and only a settled part is not asked about
    # again: a builder answer about something else, a configuration for example, leaves the rest open.
    loose = completeness.unaccounted_numbers(text, interp, trusted_spans) if would_compute else []
    if loose:
        guard_ask.append({"field": "form", "options": [], "source_span": loose[0],
                          "question": f"The question mentions {', '.join(loose)}, which I could not match to a limit "
                                      "or setting in this data. Please state that part in the structured builder.",
                          "pending": {"kind": "number"}})
    # fail-closed guard 4: a condition or goal clause no reader matched ("provided the effluent colour stays clear",
    # "but rank by microplastics removal") is asked about rather than dropped from the answer
    unread = completeness.unaccounted_clauses(text, interp, trusted_spans) if would_compute else []
    if unread:
        guard_ask.append({"field": "form", "options": [], "source_span": unread[0],
                          "question": "I could not match this part of the question to anything in this data: "
                                      + "; ".join(chr(34) + u + chr(34) for u in unread)
                                      + ". Please restate it in the structured builder, or remove it.",
                          "pending": {"kind": "clause"}})
    # fail-closed guard 6 (Dec 22): a quantity the data holds is named, and no limit, goal, lookup or question uses it ("ammonia
    # violations under a week, lowest OCI"). Every word of it is known, so guard 4 passes it; the answer must not
    idle = [text[a:b] for a, b, said in completeness.unused_quantities(text, interp, trusted_spans) if not said] if would_compute else []
    idle = [x for x in idle if not any(x in u or u in x for u in unread) and not any(n in x for n in loose)]
    if idle:
        guard_ask.append({"field": "form", "options": [], "source_span": idle[0],
                          "question": "This part of your question is not used by any limit or goal yet: "
                                      + "; ".join(chr(34) + x + chr(34) for x in idle)
                                      + ". Set it in the structured builder (a limit needs a number), or leave it out on purpose.",
                          "pending": {"kind": "clause"}})
        unread = [*unread, *idle]
    # fail-closed guard 5 (Dec 22): a place in the ranking other than the first, and "in all configurations", are asked about:
    # the answer names the first place, in one configuration
    for a, b, why in completeness.unanswerable_scope(text) if would_compute else ():
        guard_ask.append({"field": "form", "options": [], "source_span": text[a:b], "question": f'"{text[a:b]}": {why} Set a goal or '
                          "a limit for it in the structured builder, or leave it out on purpose.",
                          "pending": {"kind": "scope"}})
    f12 = []
    if pol["compute"]:
        f12.append({"code": "DECLINE_UNSUPPORTED_PART", "message": "; ".join(u.get("source_span", "") for u in pol["compute"])})
    if pol["all_named_missing"]:
        f12.append({"code": "DECLINE_NO_NAMED_SCENARIO", "message": ", ".join(pol["invalid_ids"])})
    if pol["side"] and not computes and not clar and not pol["compute"] and not pol["all_named_missing"]:
        f12.append({"code": "DECLINE_SIDE_QUESTION_ONLY", "message": "; ".join(u.get("source_span", "") for u in pol["side"])})
    if f12:
        items = list(unsupported)
        for tok in pol["invalid_ids"]:
            if not any(u.get("source_span", "").strip() == tok for u in items):
                items.append({"code": "UNSIMULATED_SETTING", "source_span": tok})
        declined = AnalysisRequest(
            constraints=(), objective=None, scenario_ids=None, config_id=DEFAULT_CONFIG, config_origin="default",
            unsupported=tuple(Unsupported(u["code"], u.get("source_span", "")) for u in items),
            text=text, comparison_requested=False).validated(cat)
        if clar:
            f12.append({"code": "CLARIFICATION_SUPERSEDED", "message": f"{len(clar)} question(s) not asked: the request is declined"})
        checks.append(_check("R12", f12))
        checks.append(_check("R7", []))
        checks.sort(key=lambda c: c["rule"])
        return ValidatorReport("valid", checks, declined, [])
    if pol["some_named_missing"]:
        missing = sorted(pol["invalid_ids"])
        clar = [c for c in clar if (c.get("pending") or {}).get("kind") != "scenarios"]
        clar.append({"field": "form", "options": [], "source_span": missing[0],
                     "question": f"The question names {', '.join(missing)}, which "
                                 f"{'is' if len(missing) == 1 else 'are'} not in this data. It holds "
                                 f"{completeness.current_ids().listed_and}. Please confirm the scenarios you mean in "
                                 "the structured builder.",
                     "pending": {"kind": "scenarios", "named": sorted(pol["valid_ids"]) + missing, "missing": missing,
                                 "would_run": sorted(pol["valid_ids"])}})
        f12.append({"code": "ASK_SOME_NAMED_SCENARIOS_MISSING", "message": ", ".join(missing)})
    for c in guard_ask:
        if c["pending"]["kind"] == "scenarios":
            clar = [x for x in clar if (x.get("pending") or {}).get("kind") != "scenarios"] + [c]
            f12.append({"code": "ASK_DESCRIBED_SCENARIO", "message": "; ".join(described)})
        elif c["pending"]["kind"] == "number":
            clar.append(c)
            f12.append({"code": "ASK_UNACCOUNTED_NUMBER", "message": ", ".join(loose)})
        elif c["pending"]["kind"] == "clause":
            clar.append(c)
            f12.append({"code": "ASK_UNREAD_CLAUSE", "message": "; ".join(unread)})
        elif c["pending"]["kind"] == "scope":
            clar.append(c)
            f12.append({"code": "ASK_SCOPE", "message": c["source_span"]})
        elif not clar:
            clar.append(c)
            f12.append({"code": "ASK_UNMAPPED_CRITERION", "message": "no quantity named"})
    # the clause ledger: every part found now or on an earlier turn, with what the user decided about it. While one is
    # open the user is asked and nothing is computed.
    earlier = clauses.ledger(interp)
    if would_compute or earlier or any(c.get("field") == "form" for c in clar):
        items = clauses.collect(interp, text, clar, trusted_spans, [r[:2] for r in refs])
        for it in items:    # a limit the user set for a part must be in the request; otherwise the part is still open
            for lim in (it.get("answer") or {}).get("limits") or ():
                if req is not None and not any((c.metric, c.operator, c.value) ==
                                               (lim["metric"], lim["operator"], float(lim["value"]))
                                               for c in req.constraints):
                    it.update(status=clauses.OPEN, how="", answer=None)
        if items:
            interp[clauses.KEY] = items
        still = [i for i in items if i["status"] == clauses.OPEN]
        if earlier:
            clar = [c for c in clar if c.get("field") != "form"] + clauses.question_for(still)
        else:       # first time: the questions above, plus one for any open part none of them names
            asked = " ".join(c.get("question", "") + " " + (c.get("source_span") or "") for c in clar)
            clar += clauses.question_for([i for i in still if i["text"] and i["text"] not in asked
                                          and not any(c.get("source_span") and c["source_span"] in i["text"]
                                                      for c in clar if c.get("field") == "form")], again=False)
        if still:
            f12.append({"code": "OPEN_CLAUSES", "message": "; ".join(i["text"] or i["kind"] for i in still)})
        elif not any(c.get("field") == "form" for c in clar):
            f12 = [f for f in f12 if not f["code"].startswith("ASK_")]
        if req is not None:
            req = replace(req, clauses=clauses.notes(interp))
    if req is not None and not req.only_unsupported:    # what the answer passes over is quoted, never dropped in silence
        known = [n.text for n in req.clauses] + [r[2] for r in refs]
        req = replace(req, clauses=(*req.clauses, *(ClauseNote(x, "unused", "", "") for x in
                                                    completeness.unused_parts(text, interp, trusted_spans, known))))
    checks.append(_check("R12", f12))

    # R7 pending clarifications: never a default threshold. A question kept from an earlier turn is asked once.
    clar = [c for i, c in enumerate(clar) if not any(
        (c.get("field"), c.get("question"), c.get("source_span")) == (x.get("field"), x.get("question"), x.get("source_span"))
        for x in clar[:i])]
    checks.append(_check("R7", [{"code": "CLARIFICATION_REQUIRED", "message": c["field"]} for c in clar]))
    checks.sort(key=lambda c: c["rule"])

    hard = [c for c in checks if c["status"] == "fail" and c["rule"] in ("R1", "R2", "R3", "R4", "R5", "R9")]
    if hard:
        return ValidatorReport("invalid", checks, None, clar)
    if clar:
        return ValidatorReport("needs_clarification", checks, None, clar)
    return ValidatorReport("valid", checks, req, [], canonical=([dict(c) for c in kept8], dict(obj) if obj else None))


def apply_clarifications(interp: dict, answers: dict, text: str = "") -> dict:
    """Resolve clarifications with the user's answers.

    `answers` maps a clarification index (as str or int) to a metric option (energy) or a number (threshold).
    Resolved items carry origin 'clarification'; nothing is defaulted.
    """
    new = {k: v for k, v in interp.items()}
    new["constraints"] = [dict(c) for c in interp.get("constraints") or []]
    remaining, forms = [], []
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
            clauses.goal_note(new, c["source_span"], ans, text)
        elif c["field"].startswith("threshold:"):
            if not isinstance(ans, (int, float)) or isinstance(ans, bool):
                raise RequestValidationError("threshold answer must be a number")
            new["constraints"].append({"metric": p["metric"], "operator": p.get("operator", "<="), "value": float(ans),
                                       "unit": "d", "source_span": c["source_span"], "origin": "clarification"})
        elif c["field"] == "form":
            if not isinstance(ans, dict):
                raise RequestValidationError("form answer must be an object")
            goal = ans.get("objective")
            forms.append({**ans, "objective": goal.get("metric") if isinstance(goal, dict) else goal})
            remaining.append(c)
        else:
            remaining.append(c)
    new["clarifications"] = remaining
    for form in forms:  # one path for every builder answer, so each settles only the parts it addresses
        new = clauses.apply_form(new, form, text)
    return new


def _component(metric_id: str) -> str | None:
    for pre in ("fw_mean_", "p95_", "viol_days_", "viol_events_", "viol_pct_"):
        if metric_id.startswith(pre):
            return metric_id[len(pre):]
    return None


def _r11_statistics(text, kept, obj, unsupported, clar):
    """Rule R11 (see _validate). Returns kept, obj, unsupported, clar, blocked, failures."""
    said = find_mentions(text)
    mentions = [m for m in said if m.stat != "mean"]
    f11, blocked, used, out = [], False, set(), []
    if not mentions:
        return kept, obj, unsupported, clar, False, f11

    def declined(m, limit):
        nonlocal blocked
        if not any(u.get("source_span") and (u["source_span"] in m.phrase or m.phrase in u["source_span"])
                   for u in unsupported):
            unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": m.phrase, "_src": "statistic",
                                "explanation": disclosure(m, bool(m.metric()) and dataset_context.has_metric(m.metric()))})
        f11.append({"code": "STATISTIC_NOT_AVAILABLE", "message": m.phrase})
        if limit:
            blocked = True

    def resolve(item, limit):
        """The item with the metric its words name, or None when that statistic cannot be used."""
        comp = _component(item["metric"])
        near = [m for m in mentions_near(text, item.get("source_span") or "", mentions) if m.comp == comp] \
            if comp and item.get("origin", "text") == "text" else []
        # Dec 22: "at most 5 days of ammonia violation and a 95th percentile ammonia of 3 mg/L": a violation limit is changed
        # only by a statistic inside its own words, never by the next limit's
        span = item.get("source_span") or ""
        if item["metric"].startswith("viol_") and re.search(r"violat|exceed|\bviol\b|\bdays?\b", span, re.I):
            i = text.find(span)
            near = [m for m in near if m.start < i + len(span) and i < m.end]
        elif comp and METRICS[item["metric"]].kind == "concentration":
            # Dec 24 (audit): "mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L": a limit keeps the statistic inside its own
            # words. One beside it is used only when the limit names none itself and the statistic is not part of another limit
            i = text.find(span)
            own = [m for m in said if m.comp == comp and m.start < i + len(span) and i < m.end]
            others = [(j, j + len(x["source_span"])) for x in kept if x is not item and x.get("origin", "text") == "text" and
                      x.get("source_span") and x["source_span"] != span and (j := text.find(x["source_span"])) >= 0]
            if own and all(m.stat == "mean" for m in own):
                near = own[:1]      # its words say the mean, whatever a reader made of it
            else:
                near = [m for m in near if m in own] if own else [m for m in near if not any(a < m.end and m.start < b for a, b in others)]
        if not near:
            return item
        m = near[0]
        used.add(m)
        want = m.metric()
        if want == item["metric"]:
            return item
        if want and want in METRICS and dataset_context.has_metric(want):
            f11.append({"code": "STATISTIC_CORRECTED", "message": f"{item['metric']} -> {want} ({m.phrase})"})
            return {**item, "metric": want}
        declined(m, limit)
        return None

    for c in kept:
        r = resolve(c, True)
        if r is not None:
            out.append(r)
    if obj is not None and isinstance(obj, dict) and obj.get("metric") in METRICS:
        obj = resolve(obj, False)
    # a statistic the reading did not attach to any limit or goal is never silently dropped
    for m in mentions:
        if m in used:
            continue
        held = m.metric() and m.metric() in METRICS and dataset_context.has_metric(m.metric())
        if held and m.is_limit and any((q.get("at") or [0, 0])[0] < m.end and m.start < (q.get("at") or [0, 0])[1] for q in clar):
            continue        # the question about that limit already names this statistic
        if held and m.is_limit:
            clar.append({"field": "form", "options": [], "source_span": m.phrase,
                         "question": f'The limit on "{m.phrase}" was not read. Please confirm it in the structured '
                                     "builder.", "pending": {"kind": "constraint_check"}})
            f11.append({"code": "STATISTIC_LIMIT_NOT_READ", "message": m.phrase})
        elif not held:
            declined(m, m.is_limit)
    if blocked:
        f11.append({"code": "LIMIT_NOT_APPLICABLE", "message": "a limit names a statistic the data does not hold; "
                                                                "nothing is screened"})
        return [], None, unsupported, [], True, f11
    return out, obj, unsupported, clar, False, f11
