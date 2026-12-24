"""M4 model contract: strict JSON Schemas for the two model stages, a small schema checker, and the deterministic
adapter that turns a model's proposed interpretation into the existing InterpretedRequest.

Principles
- The model proposes; code decides. The model never supplies a numeric value: it quotes `value_text` exactly as
  written ("10", "4,500", "five"), and `numbers.parse_number_text` normalizes it. The validator (R3) then checks
  that the same value is present in the quoted source span.
- Raw evidence and normalized values are kept separately: every constraint carries `source_span`, `value_text`,
  `unit_text` and their character offsets in the request, next to the normalized `value` and `unit`.
- Nothing the model proposed is silently dropped. Every item gets a disposition in `provenance.items`
  (constraint, objective, clarification or unsupported). Items that cannot be grounded in the request are recorded
  in `provenance.failures`, which the validator treats as a hard failure (R9).
- Interpretation: the model writes no prose the user sees. Its schema has no free-text explanation fields, and every
  question shown to the user comes from fixed templates in this module.
- Explanation: the model does write prose, and that prose reaches the user once it passes verification. It may not
  write a value: every number is a claim placeholder ({{C12}}, {{C12.threshold}}, {{OUTCOME}}) that code renders from
  a computed claim after the verifier (V1 to V12, processguard/verifier.py) has accepted the whole text. A text that
  fails is sent back for repair, and after the last failed attempt the deterministic report is shown without it.
- Deterministic checks from the mock grammar run on top of the model: fixed unsupported-request patterns, the
  objective-wording check and the unplaced-limit-number check. They can only add clarifications or refusals.
"""
from __future__ import annotations

import re

from . import direction
from .explain import ASSERTION_KINDS, SECTION_IDS, humanize_metric_ids
from .interpret import (ENERGY_OPTIONS, KNOWN_NUMBER_TOKENS, OBJECTIVE_CUE, OBJECTIVE_OPTIONS,  # noqa: F401
                        UNSUPPORTED_EXPLANATION, deterministic_unsupported, excluded_scenarios,  # noqa: F401
                        known_number_tokens, unsupported_explanation,
                        limit_number_clarification, metric_phrase_spans, named_scenarios)
from .metrics import METRICS
from .numbers import find_numbers, parse_number_text
from .request import OPERATORS, UNSUPPORTED_CODES
from .scenario_ids import ACTIVE as SCENARIO_IDS, per_ids

CONTRACT_VERSION = "m4-contract-1"
SCENARIOS = list(SCENARIO_IDS.ids)  # read from the evidence catalogue (processguard/scenario_ids.py)
CONFIGS = ["ref_1min", "ref_15min", "pkg_1min", "pkg_15min"]
CONSTRAINABLE = [k for k, m in METRICS.items() if m.direction is not None]
NONE = "none"


class ContractError(Exception):
    """The model output does not match the schema (mapped to LLM_SCHEMA_INVALID by the provider)."""


# ------------------------------------------------------------------------------------------------ schemas
def _obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


def _arr(item: dict, max_items: int = 12) -> dict:
    return {"type": "array", "items": item, "maxItems": max_items}


STR = {"type": "string", "maxLength": 400}

def _build_interpret_schema(scenarios: list) -> dict:
    return _obj({
        "constraints": _arr(_obj({
            "metric": {"type": "string", "enum": CONSTRAINABLE},
            "operator": {"type": "string", "enum": list(OPERATORS)},
            "value_text": {"type": "string", "maxLength": 40},
            "unit_text": {"type": "string", "maxLength": 40},
            "source_span": STR})),
        "objective": _obj({
            "metric": {"type": "string", "enum": CONSTRAINABLE + [NONE]},
            "direction": {"type": "string", "enum": ["minimize", "maximize"]},
            "source_span": STR}),
        "scenarios": _obj({
            "ids": _arr({"type": "string", "enum": scenarios}, len(scenarios)),
            "source_span": STR}),
        "configuration": _obj({
            "config_id": {"type": "string", "enum": CONFIGS + ["unspecified"]},
            "source_span": STR}),
        "priority_order": _arr(_obj({"metric": {"type": "string", "enum": CONSTRAINABLE}, "source_span": STR}), 5),
        "comparison_requested": {"type": "boolean"},
        "ambiguous": _arr(_obj({
            "kind": {"type": "string", "enum": ["energy_metric", "objective_metric", "threshold_missing", "other"]},
            "role": {"type": "string", "enum": ["constraint", "objective", "mention"]},
            "phrase": STR,
            "metric": {"type": "string", "enum": CONSTRAINABLE + [NONE]},
            "operator": {"type": "string", "enum": list(OPERATORS) + [NONE]},
            "value_text": {"type": "string", "maxLength": 40}})),
        "unsupported": _arr(_obj({"code": {"type": "string", "enum": list(UNSUPPORTED_CODES)}, "source_span": STR})),
        "missing": _arr(_obj({
            "what": {"type": "string", "enum": ["threshold", "metric", "objective_metric", "comparison_direction",
                                                "other"]},
            "source_span": STR})),
        "unparsed": _arr(_obj({"source_span": STR})),
    })

def _build_explain_schema(scenarios: list) -> dict:
    return _obj({
        "sections": {"type": "array", "minItems": 1, "maxItems": 5, "items": _obj({
            "id": {"type": "string", "enum": list(SECTION_IDS)},
            "segments": _arr(_obj({"text": {"type": "string", "maxLength": 600},
                                   "claim_refs": _arr({"type": "string", "maxLength": 24}, 16)}), 20)})},
        "assertions": _arr(_obj({
            "kind": {"type": "string", "enum": list(ASSERTION_KINDS)},
            "scenario_id": {"type": "string", "enum": scenarios},
            "claim_ref": {"type": "string", "maxLength": 24},
            "constraint_ref": {"type": "integer"},     # -1 when the assertion is not about a constraint
            "by": {"type": "string", "maxLength": 8}}), 40),   # "" unless kind == dominated_by
    })


interpret_schema = per_ids(lambda ids: _build_interpret_schema(list(ids.ids)))
explain_schema = per_ids(lambda ids: _build_explain_schema(list(ids.ids)))
INTERPRET_SCHEMA = interpret_schema()
EXPLAIN_SCHEMA = explain_schema()


def schema_sha256(schema: dict) -> str:
    import hashlib
    import json
    return hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def check_schema(obj, schema: dict, path: str = "$") -> list[str]:
    """Validate the subset of JSON Schema used above. Returns a list of problems (empty = valid)."""
    t = schema.get("type")
    errs: list[str] = []
    if t == "object":
        if not isinstance(obj, dict):
            return [f"{path}: expected object"]
        missing = [k for k in schema.get("required", []) if k not in obj]
        extra = [k for k in obj if k not in schema["properties"]] if schema.get("additionalProperties") is False else []
        errs += [f"{path}.{k}: missing" for k in missing] + [f"{path}.{k}: not allowed" for k in extra]
        for k, sub in schema["properties"].items():
            if k in obj:
                errs += check_schema(obj[k], sub, f"{path}.{k}")
    elif t == "array":
        if not isinstance(obj, list):
            return [f"{path}: expected array"]
        if len(obj) < schema.get("minItems", 0) or len(obj) > schema.get("maxItems", 10 ** 6):
            errs.append(f"{path}: {len(obj)} items out of bounds")
        for i, x in enumerate(obj):
            errs += check_schema(x, schema["items"], f"{path}[{i}]")
    elif t == "string":
        if not isinstance(obj, str):
            return [f"{path}: expected string"]
        if len(obj) > schema.get("maxLength", 10 ** 6):
            errs.append(f"{path}: too long")
    elif t == "integer":
        if not isinstance(obj, int) or isinstance(obj, bool):
            return [f"{path}: expected integer"]
    elif t == "boolean":
        if not isinstance(obj, bool):
            return [f"{path}: expected boolean"]
    if "enum" in schema and obj not in schema["enum"]:
        errs.append(f"{path}: {str(obj)[:40]!r} not allowed")
    return errs


# --------------------------------------------------------------------------------------- normalization
UNIT_ALIASES = {
    "d": r"d|day|days|d/yr|days?/year|days per year",
    "kWh/d": r"kwh/d|kwh/day|kwh per day|kwh a day|kwh",
    "g/m3": r"g/m3|g/m³|g/m\^3|mg/l|mg/litre|mg/liter",
    "%": r"%|percent|per cent",
    "events": r"events?|occurrences?",
    "kg PU/d": r"kg pu/d|kg pu per day",
}
COMPARATOR_WORDS = [  # checked in this order against the words right before the quoted value
    (r"at or below|at or under|no more than|not more than|no higher than|not higher than|no greater than|"
     r"not greater than|no longer than|at most|without exceeding|not exceeding|must not exceed|does not exceed|"
     r"doesn't exceed|do not exceed|don't exceed|not to exceed|never exceeds?|maximum of|maximum|max|up to|<=|≤", "<="),
    (r"at or above|at least|no less than|no fewer than|minimum of|minimum|min|>=|≥", ">="),
    (r"under|below|less than|fewer than|lower than|shorter than|<", "<"),
    (r"above|over|more than|greater than|higher than|longer than|exceeds?|exceeding|>", ">"),
]
LIMIT_TO = r"\b(?:limit\w*|cap\w*|restrict\w*|hold\w*|keep\w*)\b[^.;!?]{0,50}?\bto\s*$"   # "limit X to 5" -> "<="
AFTER_NUMBER = r"\s*(?:days?|d|kwh/d|kwh|g/m3|%)?\s*(or (?:less|fewer|lower|below|under|more|above|over|higher|greater))\b"


def _alts(rx: str) -> str:
    """Word boundaries for alphabetic alternatives (so 'under' never matches inside 'thunder')."""
    return "|".join((r"\b" + a) if a[:1].isalpha() else a for a in rx.split("|"))


CONFIG_WORDS = {"15": r"(?<![\d.])15[- ]?min(?:ute)?s?\b|\bfifteen[- ]minutes?\b",
                "1": r"(?<![\d.])1[- ]?min(?:ute)?s?\b|\bone[- ]minutes?\b",
                "pkg": r"package|bypass|pkg", "ref": r"matlab|reference|\bref\b"}
SCEN_RX = re.compile(SCENARIO_IDS.loose_words, re.I)
_scen_rx = per_ids(lambda ids: re.compile(ids.loose_words, re.I))


def normalize_unit(unit_text: str) -> str | None:
    u = (unit_text or "").strip().lower()
    if not u:
        return ""
    for norm, rx in UNIT_ALIASES.items():
        if re.fullmatch(rx, u):
            return norm
    return None


def units_compatible(metric: str, unit: str) -> bool:
    return unit == "" or unit == METRICS[metric].unit


def _find(text: str, span: str) -> tuple[int, int] | None:
    if not span:
        return None
    i = text.find(span)
    return (i, i + len(span)) if i >= 0 else None


def _comparator_near(span: str, value_pos: int, value_len: int) -> str | None:
    """Operator stated by the words immediately around the quoted value, or None if the request states none.
    None is never filled in from the model: the constraint becomes a clarification (P0-3)."""
    before, after = span[max(0, value_pos - 40):value_pos], span[value_pos + value_len:value_pos + value_len + 30]
    for rx, op in COMPARATOR_WORDS:
        if re.search(rf"(?:{_alts(rx)})\s*$", before, re.I):
            return op
    if re.search(LIMIT_TO, before, re.I):
        return "<="
    m = re.match(AFTER_NUMBER, after, re.I)
    if m:
        return ">=" if re.search(r"more|above|over|higher|greater", m.group(1), re.I) else "<="
    return None


COMPONENT_WORDS = {"SNH": r"ammoni\w*|\bNH[34]\b|\bNH4-N\b|\bSNH\b", "Ntot": r"nitrogen|\bTN\b|\bN-?tot\b",
                   "TSS": r"solids|\bTSS\b", "COD": r"\bCOD\b|chemical oxygen", "BOD5": r"\bBOD5?\b|biochemical oxygen",
                   "SNO": r"nitrate|\bSNO\b|\bNO3\b", "TKN": r"kjeldahl|\bTKN\b"}
DIRECT_WORDS = {"AE": r"aerat\w*|blower|\bAE\b", "PE": r"pump\w*|\bPE\b", "ME": r"mix\w*|\bME\b",
                "OCI": r"operat\w* cost|cost index|\bOCI\b", "EQI": r"effluent quality|quality index|\bEQI\b"}
FAMILY_WORDS = {"viol_events": r"event|occurrence|episode|times\b", "viol_pct": r"%|percent|per cent|share|fraction|proportion",
                "fw_mean": r"mean|average|concentration|g/m|mg/", "p95": r"95|percentile"}
AMBIGUOUS_ENERGY_WORDS = r"\b(?:energy|electricity|power|cost|cheap\w*|expensive|economical|efficien\w*)\b"


def metric_evidence(metric: str, span: str) -> bool:
    """True when the quoted span itself names `metric`: its component or quantity words, and for violation
    statistics other than days, the statistic too. A metric the span does not name is not accepted from a model."""
    if metric == "energy_subtotal_AE_PE_ME":
        return bool(re.search(r"AE\s*\+\s*PE\s*\+\s*ME|energy subtotal", span, re.I)) or \
            all(re.search(DIRECT_WORDS[k], span, re.I) for k in ("AE", "PE", "ME"))
    if metric in DIRECT_WORDS:
        return bool(re.search(DIRECT_WORDS[metric], span, re.I))
    fam, comp = metric.rsplit("_", 1)
    if comp not in COMPONENT_WORDS or not re.search(COMPONENT_WORDS[comp], span, re.I):
        return False
    return fam == "viol_days" or bool(re.search(FAMILY_WORDS.get(fam, r"(?!)"), span, re.I))


def _metric_family_ok(metric: str, span: str) -> bool:
    """The span must name this metric, and must not name only other known metrics."""
    if not metric_evidence(metric, span):
        return False
    names = [(mid, fam) for _, _, mid, fam in metric_phrase_spans(span) if fam != "ambiguous"]
    if not names:
        return True
    for mid, fam in names:
        if fam == "direct" and (mid == metric or (metric == "energy_subtotal_AE_PE_ME" and mid in ("AE", "PE", "ME"))):
            return True
        if fam == "violation" and metric.endswith("_" + mid):
            return True
    return False


ENERGY_COST = ("AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI")


MIN_CUE = (r"\bminimi[sz]\w*|\blowest\b|\bleast\b|\bfewest\b|\bshortest\b|\bsmallest\b|\bminimal\b|"
           r"\bminimum\b|\breduc\w*|\bcut\b|\bas (?:low|small|few|short) as possible|"
           r"\b(?:lower|less|fewer|shorter|smaller)\b(?! than)|lowest first")
MAX_CUE = (r"\bmaximi[sz]\w*|\bhighest\b|\bmost\b|\blargest\b|\bgreatest\b|\blongest\b|\bmaximum\b|"
           r"\bincreas\w*|\bas (?:high|large|much) as possible|\b(?:higher|more|greater|larger|longer)\b(?! than)|"
           r"highest first")
DIRECTION_WINDOW = 25


def stated_direction(text: str, loc: tuple[int, int]) -> str | None:
    """'minimize' / 'maximize' if the objective span, plus at most 25 characters before it within the same clause
    (cut at , ; : . ! ?), states exactly one direction. Otherwise None, and the objective becomes a question."""
    pre = text[max(0, loc[0] - DIRECTION_WINDOW):loc[0]]
    pre = re.split(r"[,;:.!?]", pre)[-1]
    w = pre + text[loc[0]:loc[1]]
    lo, hi = bool(re.search(MIN_CUE, w, re.I)), bool(re.search(MAX_CUE, w, re.I))
    return "minimize" if lo and not hi else "maximize" if hi and not lo else None


def config_evidence(text: str) -> dict:
    """Timesteps and routings written anywhere in the request (sets), and the first matching phrase."""
    ev = {"step": set(), "route": set(), "span": ""}
    for key, kind in (("15", "step"), ("1", "step"), ("pkg", "route"), ("ref", "route")):
        m = re.search(CONFIG_WORDS[key], text, re.I)
        if m:
            ev[kind].add(key)
            ev["span"] = ev["span"] or m.group(0)
    return ev


# ------------------------------------------------------------------------------------------- adapter
def _clar(field: str, question: str, span: str, options=None, pending=None) -> dict:
    c = {"field": field, "question": question, "options": list(options or []), "source_span": span}
    if pending is not None:
        c["pending"] = pending
    return c


def _form_clar(span: str, why: str) -> dict:
    q = {"unparsed": f'The wording "{span}" could not be mapped to a supported metric, limit or goal.',
         "missing": f'Information is missing near "{span}".',
         "ambiguous": f'The wording "{span}" is ambiguous.',
         "unit": f'The unit in "{span}" does not match the selected metric.',
         "operator": f'The comparison in "{span}" could not be confirmed.',
         "metric": f'The metric named in "{span}" could not be confirmed.',
         "words": f'The number in "{span}" could not be matched to a metric and comparison.',
         "config": f'The configuration in "{span}" must state both the timestep (1-minute or 15-minute) and the '
                   'routing (MATLAB reference or package bypass).',
         }[why]
    return _clar("form", q + " Please confirm the request in the structured builder.", span)


def _stated_operator(text: str, start: int, end: int, metric: str) -> str | None:
    """The comparison the request states for the number at [start, end), with its negation: "must not go above 30" is
    "<=". direction.UNCLEAR when the words can be read both ways, None when no comparison stands beside the number."""
    num = next((f for f in find_numbers(text) if f.start < end and start < f.end), None)
    return direction.stated(text, num, METRICS[metric].direction == "lower") if num else None


def _span_with_metric(text: str, span: tuple[int, int], num: tuple[int, int], goal: tuple[int, int] | None) -> tuple[int, int] | None:
    """The quote, widened to the quantity it is about: the model quoted "must not go above 30 days" out of "Ammonia
    violations must not go above 30 days". Only within the same clause, only up to the numbers on either side, and only
    when exactly one quantity is named there besides the goal. None otherwise, and the user is asked."""
    from .question import find_metrics
    if text.count(text[span[0]:span[1]]) != 1:
        return None                 # which of the two is meant is not known
    lo = max([m.end() for m in direction.CLAUSE_END.finditer(text, 0, span[0])], default=0)
    hi = next((m.start() for m in direction.CLAUSE_END.finditer(text, span[1])), len(text))
    for f in find_numbers(text):
        if f.end <= num[0]:
            lo = max(lo, f.end)
        elif f.start >= num[1]:
            hi = min(hi, span[1])   # another limit follows: what stands between may belong to it
    named = [q for q in find_metrics(text) if (q.metric or q.comp) and lo <= q.start and q.end <= hi
             and not (goal and q.start < goal[1] and goal[0] < q.end)]
    if lo > span[0] or hi < span[1] or len(named) != 1:
        return None
    return min(span[0], named[0].start), max(span[1], named[0].end)


def adapt_interpretation(obj: dict, text: str, model_label: str = "model") -> dict:
    """Model proposal (INTERPRET_SCHEMA) -> InterpretedRequest with provenance. Raises ContractError on schema
    violations or values that are not exactly one number."""
    errs = check_schema(obj, interpret_schema())
    if errs:
        raise ContractError("; ".join(errs[:8]))
    text = text or ""
    out = {"objective": None, "constraints": [], "scenario_ids": None, "config_id": None, "priority_order": None,
           "clarifications": [], "unsupported": [], "assumptions": [],
           "interpretation_notes": f"{model_label} via {CONTRACT_VERSION}",
           "comparison_requested": bool(obj["comparison_requested"])}
    items, failures, placed = [], [], []

    def fail(kind, msg):
        failures.append({"code": "UNGROUNDED", "item": kind, "message": msg})

    goal_at = _find(text, obj["objective"]["source_span"]) if obj["objective"]["metric"] != NONE else None

    # constraints
    for i, c in enumerate(obj["constraints"]):
        value = parse_number_text(c["value_text"])
        if value is None:
            raise ContractError(f"constraints[{i}].value_text {c['value_text']!r} is not exactly one number")
        rec = {"kind": "constraint", "index": i, "metric": c["metric"], "operator": c["operator"],
               "source_span": c["source_span"], "value_text": c["value_text"], "unit_text": c["unit_text"],
               "value": value}
        loc = _find(text, c["source_span"])
        rec["source_offsets"] = list(loc) if loc else None
        if not loc:
            fail(f"constraint {i}", f"source_span {c['source_span']!r} is not in the request")
            rec["disposition"] = "failed_grounding"
            items.append(rec)
            continue
        vpos = c["source_span"].find(c["value_text"])
        found = [f for f in find_numbers(c["source_span"]) if f.value == value]
        if vpos < 0 and found:
            vpos, vlen = found[0].start, found[0].end - found[0].start
        else:
            vlen = len(c["value_text"])
        if vpos < 0 or not found:
            fail(f"constraint {i}", f"value {c['value_text']!r} is not in its source span")
            rec["disposition"] = "failed_grounding"
            items.append(rec)
            continue
        rec["value_offsets"] = [loc[0] + vpos, loc[0] + vpos + vlen]
        placed.append(tuple(rec["value_offsets"]))
        unit = normalize_unit(c["unit_text"])
        rec["unit"] = unit
        span, operator = c["source_span"], c["operator"]
        # the comparison is read from the whole request, with its negation ("must not go above 30 days"); the words right
        # beside the number are used only when that finds none
        op = _stated_operator(text, *rec["value_offsets"], c["metric"]) or _comparator_near(span, vpos, vlen)
        if op in OPERATORS and op[0] == operator[0]:
            operator = op           # same direction: whether the limit itself is allowed is for the words to say
        if not _metric_family_ok(c["metric"], span):
            wide = _span_with_metric(text, loc, tuple(rec["value_offsets"]), goal_at)
            if wide and _metric_family_ok(c["metric"], text[wide[0]:wide[1]]):
                span = text[wide[0]:wide[1]]
                rec.update(quoted_span=c["source_span"], source_span=span, source_offsets=list(wide))
        if c["unit_text"] and c["unit_text"].lower() not in c["source_span"].lower():
            fail(f"constraint {i}", f"unit {c['unit_text']!r} is not in its source span")
            rec["disposition"] = "failed_grounding"
        elif unit is None or not units_compatible(c["metric"], unit):
            out["clarifications"].append(_form_clar(c["source_span"], "unit"))
            rec["disposition"] = "clarification:unit"
        elif op != operator:
            # no comparison stated for the value, one that can be read both ways, or the opposite of the model's: never
            # execute the model's operator
            out["clarifications"].append(_form_clar(c["source_span"], "operator"))
            rec["disposition"] = "clarification:operator"
            rec["stated_operator"] = op
        elif not _metric_family_ok(c["metric"], span):
            if c["metric"] in ENERGY_COST and re.search(AMBIGUOUS_ENERGY_WORDS, c["source_span"], re.I):
                out["clarifications"].append(_clar("energy_metric", "Which quantity do you mean by this energy or cost term?",
                                                   c["source_span"], ENERGY_OPTIONS,
                                                   {"kind": "constraint", "operator": operator, "value": value}))
                rec["disposition"] = "clarification:energy_metric"
            else:
                out["clarifications"].append(_form_clar(c["source_span"], "metric"))
                rec["disposition"] = "clarification:metric"
        else:
            out["constraints"].append({"metric": c["metric"], "operator": operator, "value": value,
                                       "unit": unit or METRICS[c["metric"]].unit, "source_span": span,
                                       "origin": "text", "value_text": c["value_text"],
                                       "value_offsets": rec["value_offsets"], "unit_text": c["unit_text"]})
            rec["disposition"] = "constraint"
        items.append(rec)

    # objective
    o = obj["objective"]
    if o["metric"] != NONE:
        loc = _find(text, o["source_span"])
        rec = {"kind": "objective", "metric": o["metric"], "direction": o["direction"],
               "source_span": o["source_span"], "source_offsets": list(loc) if loc else None}
        if not loc:
            fail("objective", f"source_span {o['source_span']!r} is not in the request")
            rec["disposition"] = "failed_grounding"
        elif not _metric_family_ok(o["metric"], o["source_span"]):
            if o["metric"] in ENERGY_COST and re.search(AMBIGUOUS_ENERGY_WORDS, o["source_span"], re.I):
                out["clarifications"].append(_clar("energy_metric", "Which quantity do you want to minimize?",
                                                   o["source_span"], ENERGY_OPTIONS, {"kind": "objective"}))
                rec["disposition"] = "clarification:energy_metric"
            else:
                out["clarifications"].append(_clar("objective", "Which quantity should be ranked (lowest is best)?",
                                                   o["source_span"], OBJECTIVE_OPTIONS, {"kind": "objective"}))
                rec["disposition"] = "clarification:objective"
        elif (stated := stated_direction(text, loc)) != o["direction"]:
            # direction not stated, stated both ways, or contradicting the model -> ask (lowest is best is explicit
            # in the question, so answering it states the direction)
            out["clarifications"].append(_clar("objective", "Which quantity should be ranked (lowest is best)?",
                                               o["source_span"], OBJECTIVE_OPTIONS, {"kind": "objective"}))
            rec["disposition"] = "clarification:direction"
            rec["stated_direction"] = stated
        else:
            out["objective"] = {"metric": o["metric"], "direction": o["direction"], "source_span": o["source_span"],
                                "origin": "text"}
            rec["disposition"] = "objective"
        items.append(rec)

    # scenarios: every id must be written in the request
    ids = list(dict.fromkeys(obj["scenarios"]["ids"]))
    if ids:
        named = {SCENARIO_IDS.canon(m.group(0)) for m in _scen_rx().finditer(text)}
        rec = {"kind": "scenarios", "ids": ids, "source_span": obj["scenarios"]["source_span"]}
        loc = _find(text, obj["scenarios"]["source_span"])
        rec["source_offsets"] = list(loc) if loc else None
        # Scope may come only from the user's own operative wording: ids written inside instruction-like text,
        # injected markup or JSON, quotes or examples are not a selection (dev item D36).
        operative = set(named_scenarios(text))
        complement = set(SCENARIO_IDS.ids) - excluded_scenarios(text)
        if not loc or not set(ids) <= named:
            fail("scenarios", f"scenario ids {ids} are not all named in the request")
            rec["disposition"] = "failed_grounding"
        elif not (set(ids) <= operative or set(ids) == complement):
            if not operative:
                # nothing is named in the operative request: the narrowing came from non-operative text, so it is
                # dropped and every scenario runs (the default scope)
                rec["disposition"] = "ignored_not_operative"
            else:
                fail("scenarios", f"scenario ids {ids} are not all named in the operative request")
                rec["disposition"] = "failed_grounding"
        else:
            out["scenario_ids"] = ids
            rec["disposition"] = "scenario_ids"
        items.append(rec)

    # configuration (P0-4): both the timestep and the routing must be written in the request. Nothing is
    # defaulted from a partial statement. With no configuration wording at all, the application default applies.
    cfg = obj["configuration"]
    ev = config_evidence(text)
    if cfg["config_id"] != "unspecified":
        span = cfg["source_span"]
        loc = _find(text, span)
        rec = {"kind": "configuration", "config_id": cfg["config_id"], "source_span": span,
               "source_offsets": list(loc) if loc else None, "evidence": {k: sorted(v) for k, v in ev.items()}}
        want_route, want_step = cfg["config_id"].split("_")[0], "15" if "15min" in cfg["config_id"] else "1"
        if not loc or not (ev["step"] or ev["route"]) or (ev["step"] and want_step not in ev["step"]) \
                or (ev["route"] and want_route not in ev["route"]):   # no evidence at all, or contradicting it
            fail("configuration", f"configuration {cfg['config_id']} is not stated by the request")
            rec["disposition"] = "failed_grounding"
        elif ev["step"] == {want_step} and ev["route"] == {want_route}:
            out["config_id"] = cfg["config_id"]
            rec["disposition"] = "config_id"
        else:
            out["clarifications"].append(_form_clar(span, "config"))
            rec["disposition"] = "clarification:config"
        items.append(rec)
    elif ev["step"] or ev["route"]:
        out["clarifications"].append(_form_clar(ev["span"], "config"))
        items.append({"kind": "configuration", "config_id": "unspecified", "source_span": ev["span"],
                      "evidence": {k: sorted(v) for k, v in ev.items() if k != "span"},
                      "disposition": "clarification:config"})

    # priority order
    pri = []
    for p in obj["priority_order"]:
        loc = _find(text, p["source_span"])
        rec = {"kind": "priority", "metric": p["metric"], "source_span": p["source_span"],
               "source_offsets": list(loc) if loc else None}
        if not loc or not _metric_family_ok(p["metric"], p["source_span"]):
            fail("priority", f"priority {p['metric']} is not stated by {p['source_span']!r}")
            rec["disposition"] = "failed_grounding"
        else:
            pri.append(p["metric"])
            rec["disposition"] = "priority_order"
        items.append(rec)
    if pri:
        out["priority_order"] = list(dict.fromkeys(pri))

    # ambiguous wording -> fixed-template clarifications (never a default)
    for a in obj["ambiguous"]:
        loc = _find(text, a["phrase"])
        rec = {"kind": "ambiguous", "ambiguity": a["kind"], "role": a["role"], "source_span": a["phrase"],
               "source_offsets": list(loc) if loc else None}
        if not loc:
            fail("ambiguous", f"phrase {a['phrase']!r} is not in the request")
            rec["disposition"] = "failed_grounding"
            items.append(rec)
            continue
        placed.append(tuple(loc))
        if a["kind"] == "energy_metric":
            v = parse_number_text(a["value_text"]) if a["value_text"] else None
            if a["role"] == "constraint" and v is not None and a["operator"] != NONE and \
                    any(f.value == v for f in find_numbers(a["phrase"])):
                pending = {"kind": "constraint", "operator": a["operator"], "value": v}
            elif a["role"] == "objective":
                pending = {"kind": "objective"}
            else:
                pending = {"kind": "mention"}
            out["clarifications"].append(_clar("energy_metric", "Which quantity do you mean by this energy or cost term?",
                                               a["phrase"], ENERGY_OPTIONS, pending))
            rec["disposition"] = "clarification:energy_metric"
        elif a["kind"] == "objective_metric":
            out["clarifications"].append(_clar("objective", "Which quantity should be ranked (lowest is best)?",
                                               a["phrase"], OBJECTIVE_OPTIONS, {"kind": "objective"}))
            rec["disposition"] = "clarification:objective"
        elif a["kind"] == "threshold_missing" and a["metric"].startswith("viol_days_"):
            comp = a["metric"].split("_", 2)[2]
            out["clarifications"].append(_clar(f"threshold:{a['metric']}",
                                               f"What maximum modeled {comp} violation duration (days) should apply?",
                                               a["phrase"], [], {"kind": "constraint", "metric": a["metric"],
                                                                 "operator": "<="}))
            rec["disposition"] = f"clarification:threshold:{a['metric']}"
        else:
            out["clarifications"].append(_form_clar(a["phrase"], "ambiguous"))
            rec["disposition"] = "clarification:form"
        items.append(rec)

    for kind, key in (("missing", "missing"), ("unparsed", "unparsed")):
        for m in obj[key]:
            loc = _find(text, m["source_span"])
            rec = {"kind": kind, "source_span": m["source_span"], "source_offsets": list(loc) if loc else None}
            if not loc:
                fail(kind, f"span {m['source_span']!r} is not in the request")
                rec["disposition"] = "failed_grounding"
            else:
                placed.append(tuple(loc))
                out["clarifications"].append(_form_clar(m["source_span"], kind))
                rec["disposition"] = "clarification:form"
            if kind == "missing":
                rec["what"] = m["what"]
            items.append(rec)

    for u in obj["unsupported"]:
        loc = _find(text, u["source_span"])
        rec = {"kind": "unsupported", "code": u["code"], "source_span": u["source_span"],
               "source_offsets": list(loc) if loc else None}
        if not loc:
            fail("unsupported", f"span {u['source_span']!r} is not in the request")
            rec["disposition"] = "failed_grounding"
        else:
            placed.append(tuple(loc))
            if not any(x["code"] == u["code"] for x in out["unsupported"]):
                out["unsupported"].append({"code": u["code"], "source_span": u["source_span"],
                                           "explanation": unsupported_explanation(u["code"])})
            rec["disposition"] = "unsupported"
        items.append(rec)

    # ---- deterministic checks layered on the model (can only add refusals or questions)
    checks = []
    for u in deterministic_unsupported(text):
        placed.append(u["_range"])
        if not any(x["code"] == u["code"] for x in out["unsupported"]):
            out["unsupported"].append({k: u[k] for k in ("code", "source_span", "explanation")})
            checks.append({"check": "unsupported_pattern", "code": u["code"], "source_span": u["source_span"]})
    # Scenario completeness is enforced by validator R10 for every interpretation path (M4 review P0-A).
    if not out["objective"] and not any(c["field"] in ("objective", "energy_metric") for c in out["clarifications"]) \
            and re.search(OBJECTIVE_CUE, text, re.I) and not re.search(r"\brecommend|\bsafe", text, re.I):
        cue = re.search(OBJECTIVE_CUE, text, re.I)
        out["clarifications"].append(_clar("objective", "Which quantity should be ranked (lowest is best)?",
                                           cue.group(0), OBJECTIVE_OPTIONS, {"kind": "objective"}))
        checks.append({"check": "objective_wording", "source_span": cue.group(0)})
    placed += [(m.start(), m.end()) for m in re.finditer(known_number_tokens(), text, re.I)]
    placed += [tuple(c["value_offsets"]) for c in out["constraints"]]
    spans = metric_phrase_spans(text)
    lim = limit_number_clarification(text, spans, placed)
    if lim:
        out["clarifications"].append(lim)
        checks.append({"check": "unplaced_limit_number", "source_span": lim["source_span"]})
    for f in find_numbers(text):   # spelled-out limits ("five days") must be placed too
        if f.form == "words" and not any(a <= f.start < b for a, b in placed) and \
                re.match(r"\s*(?:days?\b|d\b|kwh|g/m|%|percent)", text[f.end:], re.I):
            out["clarifications"].append(_form_clar(f.text, "words"))
            checks.append({"check": "unplaced_spelled_number", "source_span": f.text})
            break

    out["provenance"] = {"source": model_label, "contract": CONTRACT_VERSION, "items": items,
                         "deterministic_checks": checks, "failures": failures}
    from . import concentration
    return concentration.hold(out, text)


def explanation_from_model(obj: dict) -> dict:
    """EXPLAIN_SCHEMA output -> the existing Explanation shape (drop the strict-mode filler values)."""
    errs = check_schema(obj, explain_schema())
    if errs:
        raise ContractError("; ".join(errs[:8]))
    asserts = []
    for a in obj["assertions"]:
        x = {"kind": a["kind"], "scenario_id": a["scenario_id"], "claim_ref": a["claim_ref"]}
        if a["constraint_ref"] >= 0:
            x["constraint_ref"] = a["constraint_ref"]
        if a["by"]:
            x["by"] = a["by"]
        asserts.append(x)
    sections = [dict(sec, segments=[dict(seg, text=humanize_metric_ids(seg["text"])) for seg in sec["segments"]])
                for sec in obj["sections"]]
    return {"sections": sections, "assertions": asserts}
