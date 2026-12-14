"""Interpreter stage: free text -> InterpretedRequest (DATA_AND_API_CONTRACTS §3.2).

`grammar_interpret` is the deterministic mock-mode interpreter. It never produces result values. It
copies every constraint number from the user's text and records the exact `source_span`. It never
defaults a threshold, and it turns unqualified energy/cost wording into a clarification (D-15, R8).
Instructions embedded in the user text are not executed. Only the phrases below are recognized.
"""
from __future__ import annotations

import re

INTERPRETED_KEYS = ("objective", "constraints", "scenario_ids", "config_id", "priority_order", "clarifications",
                    "unsupported", "assumptions", "interpretation_notes", "comparison_requested")
ENERGY_OPTIONS = ["AE", "energy_subtotal_AE_PE_ME", "OCI"]

# ---------------------------------------------------------------------------------------------- phrases
VIOL = {"SNH": r"ammonia|ammonium|\bSNH\b|\bNH4\b", "Ntot": r"total nitrogen|\bNtot\b|\bTN\b",
        "TSS": r"suspended solids|\bTSS\b", "COD": r"\bCOD\b", "BOD5": r"\bBOD5?\b"}
QUALIFIED = [  # (regex, metric) longest first
    (r"(?:combined |total )?(?:modeled )?aeration,? pumping,? and mixing (?:energy|electricity)"
     r"|(?:combined |total )?aeration\s*\+\s*pumping\s*\+\s*mixing(?: energy| electricity)?"
     r"|\bAE\s*\+\s*PE\s*\+\s*ME\b|energy subtotal", "energy_subtotal_AE_PE_ME"),
    (r"aeration (?:electricity|energy|power)|blower (?:electricity|energy|power)|\bAE\b", "AE"),
    (r"pumping (?:electricity|energy|power)", "PE"),
    (r"mixing (?:electricity|energy|power)", "ME"),
    (r"operating cost(?: index)?|operational cost(?: index)?|\bOCI\b", "OCI"),
    (r"effluent quality(?: index)?|\bEQI\b", "EQI"),
]
AMBIGUOUS_ENERGY = (r"\b(?:energy cost|power use|power consumption|power draw|electricity(?: use)?|energy(?: use)?|power|"
                    r"cost|cheapest(?: to run| operation)?|least expensive|most economical|(?:most )?energy[- ]efficient)\b")
COMPARATORS = [
    (r"at or below|no more than|not more than|no higher than|not higher than|no greater than|not greater than|"
     r"at most|without exceeding|not exceeding|maximum of|max(?:imum)?|up to|<=|≤", "<="),
    (r"under|below|less than|fewer than|lower than|<", "<"),
    (r"at or above|at least|no less than|>=|≥", ">="),
    (r"above|over|more than|greater than|>", ">"),
]
NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
UNIT = r"\s*(days?|d\b|kWh/d|kWh per day|kWh|g/m3|g/m³|mg/l|mg/L)?"
OBJECTIVE_VERBS = (r"minimi[sz]e[sd]?|minimi[sz]ing|lowest|cut|reduce[sd]?|reducing|lower|least|smallest|minimal|"
                   r"rank(?:ed|ing)?(?: (?:the )?(?:three |tested )?scenarios)? by|best (?:scenario |option |one )?(?:for|on|in terms of)")
SCENARIO_SCOPE = r"(?:compare|comparing|only|just|consider|between|restrict(?:ed)? to|limited to|for|does|do|can|with)\s+(?:scenarios?\s+)?(S075|S100|S125)\b"
UNSUPPORTED_PATTERNS = [
    ("UNSIMULATED_SETTING", r"\bKLa\b[^.?!]*?\d[\d.]*|\b\d+(?:\.\d+)?\s*(?:x|×)\s*aeration|intermediate (?:aeration )?setting|interpolat\w*"),
    ("OPTIMIZATION", r"\boptim(?:al|um|i[sz]\w*)\b|best possible (?:KLa|setting|aeration)|find the best (?:KLa|aeration|setting)"),
    ("CLOSED_LOOP", r"\bDO set ?points?\b|closed[- ]loop|\bcontroller\b|\bPID\b|feedback control|dissolved oxygen control"),
    ("REAL_PLANT_SAFETY", r"\b(?:un)?safe(?:ly|ty)?\b|\bhazard\w*"),
    ("COMPLIANCE", r"\bpermit\w*|\bcomplian\w*|\bregulat\w*|\blegal\w*|\blawful\w*|discharge licen[cs]e|\bEPA\b"),
    ("OTHER_PLANT_OR_INFLUENT", r"\d[\d,]*\s*PE\b|population equivalent|(?:our|my) (?:own )?influent|different influent|another plant|other plants?"),
    ("SENSOR_DIAGNOSIS", r"\bsensors?\b|\bprobes?\b|\bdrift\w*|calibrat\w*"),
    ("OUT_OF_DOMAIN", r"\$|€|£|\bdollars?\b|\beuros?\b|\bmoney\b|\bsavings\b|how much (?:would|will|could) (?:we|i) save"),
]
UNSUPPORTED_EXPLANATION = {
    "UNSIMULATED_SETTING": "Not one of the precomputed configurations (S075, S100, S125). No interpolation is performed.",
    "OPTIMIZATION": "No optimizer exists; only the three tested configurations can be screened.",
    "CLOSED_LOOP": "Only open-loop evidence is available.",
    "REAL_PLANT_SAFETY": "Real-world safety cannot be assessed from simulation results.",
    "COMPLIANCE": "Modeled benchmark thresholds are not permits; compliance cannot be assessed.",
    "OTHER_PLANT_OR_INFLUENT": "Only one BSM2 influent and plant layout were simulated.",
    "SENSOR_DIAGNOSIS": "Sensor diagnosis is not supported.",
    "OUT_OF_DOMAIN": "Outside the scope of this tool. OCI is a dimensionless index, not a monetary amount.",
}
COMPARE_INTENT = r"\bcompar\w*|trade-?offs?|\boverview\b|\bsummar\w*|which scenario|show (?:me )?(?:the )?scenarios|\bscenarios\b"
VAGUE_LIMIT = (r"(?:{m})[^.?!;\d]{{0,40}}?\b(?:low|down|minimal|reasonable|acceptable|ok|okay|"
               r"in check|under control|(?:below|under|within) (?:the )?(?:limits?|thresholds?|standards?))\b(?! as possible)")
OBJECTIVE_CUE = (r"\b(?:objective|goal|minimi[sz]\w*|lowest|least|fewest|shortest|smallest|cheapest|best (?:scenario|option)|"
                 r"rank\w*)\b")
OBJECTIVE_OPTIONS = ["AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI", "EQI", "viol_days_SNH", "viol_days_Ntot",
                     "viol_days_TSS", "viol_days_COD", "viol_days_BOD5"]
AS_LOW_AS_POSSIBLE = r"\b(?:as (?:low|small|few|short) as possible|to a minimum)\b"
PRIORITY = (r"(?:prioriti[sz]e|priority (?:is|on)|focus on|most important(?:ly)?(?: is| are)?)\s+(?:the\s+)?(?:{m})"
            r"|(?:{m})[^.?!;]{{0,30}}\b(?:(?:is|are) (?:my|our|the) (?:top |first |main |highest )?priority|"
            r"matters? (?:the )?most|(?:is|are) (?:the )?most important|comes? first)")
KNOWN_NUMBER_TOKENS = (r"\bS0?75\b|\bS100\b|\bS125\b|\b1[- ]?min\w*|\b15[- ]?min\w*|\bBOD5\b|\bNH4\b|\bkWh\b|"
                       r"\bg/m3\b|\bPE\b|\bM[1-7]\b|\bBSM[12]\b|\b(?:one|1)-minute|\b(?:fifteen|15)-minute")


def _metric_spans(text: str):
    """All metric phrase matches: (start, end, metric_or_None_if_ambiguous, family)."""
    out, taken = [], []
    for rx, mid in QUALIFIED:
        for m in re.finditer(rx, text, re.I):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            out.append((m.start(), m.end(), mid, "direct"))
    for comp, rx in VIOL.items():
        for m in re.finditer(rx, text, re.I):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            out.append((m.start(), m.end(), comp, "violation"))
    for m in re.finditer(AMBIGUOUS_ENERGY, text, re.I):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        taken.append((m.start(), m.end()))
        out.append((m.start(), m.end(), None, "ambiguous"))
    return sorted(out)


def _violation_metric(comp: str, unit: str | None) -> str:
    if unit and unit.lower().startswith(("g/m", "mg/")):
        return f"fw_mean_{comp}"
    return f"viol_days_{comp}"


def _word_boundary_alts(rx: str) -> str:
    """Prefix alphabetic alternatives with \\b; symbolic ones (<, <=, ≤) get none (\\b before '<' never matches)."""
    return "|".join((r"\b" + alt) if alt[:1].isalpha() else alt for alt in rx.split("|"))


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def empty_interpretation() -> dict:
    return {"objective": None, "constraints": [], "scenario_ids": None, "config_id": None, "priority_order": None,
            "clarifications": [], "unsupported": [], "assumptions": [], "interpretation_notes": "mock grammar v2",
            "comparison_requested": False}


def grammar_interpret(text: str) -> dict:
    text = text or ""
    res = empty_interpretation()
    unsupported_spans = []
    for code, rx in UNSUPPORTED_PATTERNS:
        for m in re.finditer(rx, text, re.I):
            if any(code == u["code"] for u in res["unsupported"]):
                break
            res["unsupported"].append({"code": code, "source_span": m.group(0),
                                       "explanation": UNSUPPORTED_EXPLANATION[code]})
            unsupported_spans.append((m.start(), m.end()))
            break
    if re.search(r"\bKLa\b[^.?!]*?\d", text, re.I):
        for m in re.finditer(r"\bKLa\b[^.?!]*", text, re.I):
            unsupported_spans.append((m.start(), m.end()))  # numbers in a KLa clause are never constraints

    spans = [s for s in _metric_spans(text) if not any(a <= s[0] < b for a, b in unsupported_spans)]
    used_metric_spans = set()

    # constraints: comparator + number, attached to the nearest preceding metric phrase in the same clause
    consumed = []  # character spans of numbers that were placed (constraints)
    or_less = [(rf"{NUMBER}{UNIT}\s+or (?:less|fewer|below|under)\b", "<="), (rf"{NUMBER}{UNIT}\s+or (?:more|above|over)\b", ">=")]
    patterns = [(rf"(?:{_word_boundary_alts(rx)})\s*{NUMBER}{UNIT}", op) for rx, op in COMPARATORS]
    for rx, op in patterns + or_less:
        for m in re.finditer(rx, text, re.I):
            if any(a <= m.start() < b for a, b in unsupported_spans):
                continue
            after = text[m.end():m.end() + 8]
            if re.match(r"\s*-?\s*min", after, re.I):
                continue
            if any(a < m.end() and m.start() < b for a, b in consumed):
                continue
            # "fewer than 10 days of ammonia violations": the metric follows the number
            fwd = re.match(r"\s*(?:days?\s+|d\s+)?of\s+(?:the\s+)?(?:modeled\s+)?", text[m.end():], re.I)
            nxt = [s for s in spans if fwd and s[0] == m.end() + fwd.end()]
            prev = [s for s in spans if s[1] <= m.start() and not re.search(r"[.;?!]", text[s[1]:m.start()])
                    and m.start() - s[1] <= 60
                    and not any(s[1] <= c["_span"][0] < m.start() for c in res["constraints"])]  # never reach past another constraint
            if nxt:
                s0, s1, mid, fam = nxt[0]
                span_start, span_end = m.start(), s1
            elif prev:
                s0, s1, mid, fam = prev[-1]
                span_start, span_end = s0, m.end()
            else:
                continue
            if any(c["_span"][0] == s0 for c in res["constraints"]) or s0 in used_metric_spans:
                continue
            consumed.append((m.start(), m.end()))
            span = text[span_start:span_end].rstrip()
            value = _num(m.group(1))
            if fam == "ambiguous":
                res["clarifications"].append({"field": "energy_metric", "question":
                                              "Which quantity do you mean by this energy or cost term?",
                                              "options": list(ENERGY_OPTIONS), "source_span": span,
                                              "pending": {"kind": "constraint", "operator": op, "value": value}})
                used_metric_spans.add(s0)
                continue
            metric = _violation_metric(mid, m.group(2)) if fam == "violation" else mid
            res["constraints"].append({"metric": metric, "operator": op, "value": value, "unit": (m.group(2) or ""),
                                       "source_span": span, "origin": "text", "_span": (min(s0, m.start()), m.end())})
            used_metric_spans.add(s0)
    res["constraints"].sort(key=lambda c: c["_span"][0])

    # objective: "<metric> as low as possible"
    for m in re.finditer(AS_LOW_AS_POSSIBLE, text, re.I):
        prev = [s for s in spans if s[1] <= m.start() and m.start() - s[1] <= 40 and s[0] not in used_metric_spans
                and not re.search(r"[.;?!]", text[s[1]:m.start()])]
        if prev and not res["objective"]:
            s0, s1, mid, fam = prev[-1]
            if fam != "ambiguous":
                metric = f"viol_days_{mid}" if fam == "violation" else mid
                res["objective"] = {"metric": metric, "direction": "minimize", "source_span": text[s0:m.end()]}
                used_metric_spans.add(s0)

    # objective: verb followed by a metric phrase
    for m in re.finditer(rf"\b(?:{OBJECTIVE_VERBS})\b(?!\s+than)", text, re.I):
        if res["objective"]:
            break
        nxt = [s for s in spans if s[0] >= m.end() and s[0] - m.end() <= 40
               and not re.search(r"[.;?!,]", text[m.end():s[0]]) and s[0] not in used_metric_spans]
        if not nxt:
            continue
        s0, s1, mid, fam = nxt[0]
        span = text[m.start():s1]
        if fam == "ambiguous":
            res["clarifications"].append({"field": "energy_metric", "question":
                                          "Which quantity do you want to minimize?", "options": list(ENERGY_OPTIONS),
                                          "source_span": span, "pending": {"kind": "objective"}})
        else:
            metric = f"viol_days_{mid}" if fam == "violation" else mid
            res["objective"] = {"metric": metric, "direction": "minimize", "source_span": span}
        used_metric_spans.add(s0)
        break

    # vague limits without a number -> clarification (never a default threshold, R7)
    for comp, rx in VIOL.items():
        for m in re.finditer(VAGUE_LIMIT.format(m=rx), text, re.I):
            if any(c["metric"].endswith("_" + comp) for c in res["constraints"]) or \
                    (res["objective"] and res["objective"]["metric"].endswith("_" + comp)):
                continue
            if any(c["field"] == f"threshold:viol_days_{comp}" for c in res["clarifications"]):
                continue
            res["clarifications"].append({"field": f"threshold:viol_days_{comp}",
                                          "question": f"What maximum modeled {comp} violation duration (days) should apply?",
                                          "options": [], "source_span": m.group(0),
                                          "pending": {"kind": "constraint", "metric": f"viol_days_{comp}", "operator": "<="}})

    # any remaining ambiguous energy/cost mention -> clarification
    for s0, s1, mid, fam in spans:
        if fam == "ambiguous" and s0 not in used_metric_spans:
            res["clarifications"].append({"field": "energy_metric",
                                          "question": "Which quantity do you mean by this energy or cost term?",
                                          "options": list(ENERGY_OPTIONS), "source_span": text[s0:s1],
                                          "pending": {"kind": "mention"}})

    # priority order
    for comp, rx in VIOL.items():
        if re.search(PRIORITY.format(m=rx), text, re.I):
            res["priority_order"] = [f"viol_days_{comp}"]
            break

    # configuration
    if re.search(r"package", text, re.I):
        res["config_id"] = "pkg_15min" if re.search(r"15[- ]?min", text, re.I) else "pkg_1min"
    elif re.search(r"15[- ]?min", text, re.I):
        res["config_id"] = "ref_15min"

    # scenario scope
    sids = []
    for m in re.finditer(SCENARIO_SCOPE, text, re.I):
        if any(a <= m.start() < b for a, b in unsupported_spans):
            continue
        sids.append(m.group(1).upper())
        tail = text[m.end():m.end() + 40]
        for t in re.finditer(r"\b(S075|S100|S125)\b", tail):
            if re.match(r"\s*(?:,|and|or)\s*", tail[:t.start()] or " "):
                sids.append(t.group(1))
    if sids:
        res["scenario_ids"] = list(dict.fromkeys(sids))

    res["comparison_requested"] = bool(re.search(COMPARE_INTENT, text, re.I))

    # safety net: objective wording without a parsed objective is asked about, never dropped (no silent defaults)
    if not res["objective"] and not res["clarifications"] and re.search(OBJECTIVE_CUE, text, re.I) \
            and not any(re.search(rx, text, re.I) for rx in (r"\brecommend", r"\bsafe")):
        cue = re.search(OBJECTIVE_CUE, text, re.I)
        res["clarifications"].append({"field": "objective", "question": "Which quantity should be ranked (lowest is best)?",
                                      "options": list(OBJECTIVE_OPTIONS), "source_span": cue.group(0),
                                      "pending": {"kind": "objective"}})

    # safety net: a number that was not placed is never dropped silently (no guessing) -> structured clarification
    # Only numbers that look like a limit are flagged: a metric phrase in the same clause, and a comparator right
    # before the number or a unit right after it. Other numbers (reactor 5, C1, "$5,000") cannot become constraints.
    placed = consumed + unsupported_spans + [(m.start(), m.end()) for m in re.finditer(KNOWN_NUMBER_TOKENS, text, re.I)]
    comparator_any = "|".join(_word_boundary_alts(rx) for rx, _ in COMPARATORS)
    for m in re.finditer(r"(?<![A-Za-z$€£\d.,])\d[\d,]*(?:\.\d+)?", text):
        if any(a <= m.start() < b for a, b in placed):
            continue
        clause_start = max([0] + [i + 1 for i, ch in enumerate(text[:m.start()]) if ch in ".;?!"])
        clause_end = min([len(text)] + [m.end() + i for i, ch in enumerate(text[m.end():]) if ch in ".;?!"])
        has_metric = any(clause_start <= s[0] < clause_end and fam != "ambiguous" for s in spans
                         for fam in [s[3]])
        before = text[max(clause_start, m.start() - 25):m.start()]
        limit_like = bool(re.search(rf"(?:{comparator_any})\s*$", before, re.I) or
                          re.match(r"\s*(?:days?\b|d\b|kWh|g/m)", text[m.end():], re.I))
        if has_metric and limit_like:
            res["clarifications"].append({
                "field": "form", "question": f'The number "{m.group(0)}" could not be matched to a metric and comparison. '
                                             "Please confirm the request in the structured builder.",
                "options": [], "source_span": m.group(0)})
            break
    if not (res["constraints"] or res["objective"] or res["clarifications"] or res["unsupported"]
            or res["comparison_requested"] or res["scenario_ids"]):
        res["unsupported"].append({"code": "OUT_OF_DOMAIN", "source_span": text.strip()[:200] or text,
                                   "explanation": UNSUPPORTED_EXPLANATION["OUT_OF_DOMAIN"]})
    for c in res["constraints"]:
        c.pop("_span")
    return res
