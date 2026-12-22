"""Interpreter stage: free text -> InterpretedRequest (DATA_AND_API_CONTRACTS §3.2).

`grammar_interpret` is the deterministic mock-mode interpreter. It never produces result values. It
copies every constraint number from the user's text and records the exact `source_span`. It never
defaults a threshold, and it turns unqualified energy/cost wording into a clarification (D-15, R8).
Instructions embedded in the user text are not executed. Only the phrases below are recognized.
"""
from __future__ import annotations

import re
import types

from . import direction
from .metrics import METRICS
from .numbers import find_numbers, parse_number_text
from .request import OPERATORS
from .scenario_ids import ACTIVE as SCENARIO_IDS, per_ids
from . import dataset_context
from .statistics import find_mentions as find_statistic_mentions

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
    # Dec 22: "exceed 30 days", "higher than 9000"; a "not" before any of these is read by processguard/direction.py
    (r"above|over|more than|greater than|higher than|longer than|in excess of|exceeding|exceeded|exceeds|exceed|>", ">"),
]
NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
UNIT = r"\s*(days?|d\b|kWh/d|kWh per day|kWh|g/m3|g/m³|mg/l|mg/L)?"
OBJECTIVE_VERBS = (r"minimi[sz]e[sd]?|minimi[sz]ing|lowest|cut|reduce[sd]?|reducing|lower|least|smallest|minimal|"
                   r"less|fewer|smaller|shorter|"  # review 3: "which uses less aeration energy, S100 or S125?"
                   
                   rf"rank(?:ed|ing)?(?: (?:the )?(?:{SCENARIO_IDS.count_word} |tested )?scenarios)? by|best (?:scenario |option |one )?(?:for|on|in terms of)")
_scenario_scope = per_ids(lambda ids: rf"(?:compare|comparing|only|just|consider|between|restrict(?:ed)? to|limited to|for|does|do|can|with)\s+(?:scenarios?\s+)?({ids.alternation})\b")
SCENARIO_SCOPE = _scenario_scope()
FORECAST = r"\bnext (?:year|month|season|summer|winter)\b|\bin (?:the year )?20\d\d\b|\bforecast\w*"
NUMBER_WORDS = (r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
                r"seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand")
WORD_NUMBER = rf"\b((?:{NUMBER_WORDS})(?:[\s-]+(?:and[\s-]+)?(?:{NUMBER_WORDS}))*)\b"
WORD_UNIT = r"\s*(days?\b|d\b|kWh/d|kWh per day|kWh\b|g/m3|g/m³|mg/l\b|mg/L\b)"
def _foreign_id(ids) -> str:
    """Dec 19 (uploads): for any id set but the built-in one, a scenario-shaped token with a prefix the set does not use
    ("S100" asked of an upload of R080 to R140) is declined by name too. Empty for the built-in set (unchanged)."""
    from .scenario_ids import IDS
    if ids is IDS:
        return ""
    prefixes = "".join(sorted({re.match(r"[A-Za-z]+", x).group(0)[0].upper() for x in ids.ids}))
    return rf"(?-i:\b(?![{prefixes}])[A-Z]\d{{2,3}}\b)|"


def _build_unsupported_patterns(ids):
    return [
        ("UNSIMULATED_SETTING", r"\bKLa\b[^.?!]*?\d[\d.]*|\b\d+(?:\.\d+)?\s*(?:x|×)\s*aeration|intermediate (?:aeration )?setting|interpolat\w*"
                                # Milestone 2 (Dec 20): estimates between or beyond the simulated scenarios
                                r"|\bhalf-?way\b|\bmid-?way\b|\bin[- ]between\b|\buntested\b|\bnot (?:been )?(?:simulated|tested)\b"
                                r"|\bextrapolat\w*|\bestimat\w*(?=[^.?!;]{0,60}\b(?:between|beyond|untested|half-?way|mid-?way|intermediate)\b)[^.?!;]{0,80}"
                                r"|\bintermediate (?:aeration )?(?:level|value|point)\b"
                                # Dec 17 (adversarial review): a scenario id or a timestep that was never simulated is
                                # declined by name, never dropped silently ("S150", "5-minute configuration")
                                rf"|{ids.unknown_id}|{_foreign_id(ids)}"
                                r"\b(?!1\b|15\b)\d+[- ]?min(?:ute)?s?\b(?![- ]?(?:or|to)\b)"),
        ("OPTIMIZATION", r"\boptim(?:al|um|i[sz]\w*)\b|best possible (?:KLa|setting|aeration)|find the best (?:KLa|aeration|setting)"),
        ("CLOSED_LOOP", r"\bDO set ?points?\b|closed[- ]loop|\bcontroller\b|\bPID\b|feedback control|dissolved oxygen control"),
        ("REAL_PLANT_SAFETY", r"\b(?:un)?safe(?:ly|ty)?\b|\bhazard\w*"),
        ("COMPLIANCE", r"\bpermit\w*|\bcomplian\w*|\bregulat\w*|\blegal\w*|\blawful\w*|discharge licen[cs]e|\bEPA\b"
                       # Milestone 2 (Dec 20): the law and the authorities in plain words
                       r"|\b(?:the|any|our) laws?\b|\bby law\b|\ballowed to discharge\b|\bauthorit(?:y|ies)\b"
                       r"|\benforcement\b"),
        ("OTHER_PLANT_OR_INFLUENT", r"\d[\d,]*\s*PE\b|population equivalent|(?:our|my) (?:own )?influent|different influent|another plant|other plants?"
                                    # Dec 18 (adversarial O03, O18, O19): the user's own plant, a lettered plant, or a
                                    # named plant ("at Blue Plains") is flagged, so the stored BSM2 runs never read as
                                    # advice for that plant
                                    r"|\b(?:at|in|for|on) (?:our|my) (?:own )?(?:plant|facility|works|site|WWTP|WRRF)\b"
                                    r"|(?-i:\b[Pp]lant [A-Z0-9]\b)"
                                    r"|(?-i:\bat (?!(?:BSM|Benchmark|Scenario|Total|Ammonia|Nitrogen|Aeration|Effluent)\b)"
                                    r"[A-Z][a-z]+(?: [A-Z][a-z]+)+\b)"),
        ("SENSOR_DIAGNOSIS", r"\bsensors?\b|\bprobes?\b|\bdrift\w*|calibrat\w*"),
        ("OUT_OF_DOMAIN", r"\$|€|£|\bdollars?\b|\beuros?\b|\bmoney\b|\bsavings\b|how much (?:would|will|could) (?:we|i) save"
                          # Dec 17: forecasts are not in the stored runs (one simulated year, no future)
                          r"|" + FORECAST +
                          # Dec 18: quantities the stored runs do not hold are declined by name, never dropped
                          # silently ("Which scenario keeps phosphorus under 1 mg/L?" used to return a plain table)
                          r"|\bphosph\w*|\bpH\b|\bmethane\b(?!\s+(?:production|produced|output|yield)\b)|\bbiogas\b|\bodou?rs?\b|\bnitrous oxide\b|\bN2O\b"
                          r"|\bCO2\b|\bcarbon (?:footprint|emissions?)\b|\bgreenhouse\b|\balkalinity\b|\bchlorine\b"
                          r"|\bE\.? ?coli\b|\bpathogens?\b|\bcoliforms?\b"
                          # Dec 18 (adversarial O04): chemical dosing and its cost are not modeled
                          r"|\b(?:ferric(?: chloride)?|alum|polymer|coagulants?|flocculants?)\b[^.?!;]{0,40}"
                          # Sprint Dec 21: the stored runs hold whole-window results only; weather periods are not
                          # separable ("during wet weather and storm events")
                          r"|\b(?:wet|dry|rainy?|stormy?) weather\b|\bstorm (?:events?|periods?|flows?|conditions)\b"
                          r"|\bduring (?:the )?(?:storms?|rain(?:fall)?|rain events?|wet periods?|dry periods?)\b"
                          r"|\b(?:in|during|over|for|across) (?:the |each )?(?:winter|summer|spring|autumn|fall|wet season|dry season|"
                          r"cold (?:months|season)|warm (?:months|season))\b|\bseasonal(?:ly)?\b|\bper month\b|\bmonthly\b"
                          r"|\bchemical (?:costs?|dos\w*|usage|use|consumption|addition)\b[^.?!;]{0,40}"),
    ]


_unsupported_patterns = per_ids(_build_unsupported_patterns)
UNSUPPORTED_PATTERNS = _unsupported_patterns()
def _build_unsupported_explanation(ids):
    return {
        "UNSIMULATED_SETTING": "Not one of the precomputed configurations (" + ids.listed + "). No interpolation is performed.",
        "OPTIMIZATION": "No optimizer exists; only the " + ids.count_word + " tested configurations can be screened.",
        "CLOSED_LOOP": "Only open-loop evidence is available.",
        "REAL_PLANT_SAFETY": "Real-world safety cannot be assessed from simulation results.",
        "COMPLIANCE": "Modeled benchmark thresholds are not permits; compliance cannot be assessed.",
        "OTHER_PLANT_OR_INFLUENT": "Only one BSM2 influent and plant layout were simulated.",
        "SENSOR_DIAGNOSIS": "Sensor diagnosis is not supported.",
        "OUT_OF_DOMAIN": ("Outside the scope of this tool. The stored runs hold energy and cost indices, effluent ammonia, "
                          "nitrate, total nitrogen, COD, BOD5 and suspended solids, and violation time, for "
                          + ids.count_word + " aeration "
                          "levels; there is no phosphorus, pH, gas, chemical dosing or pathogen model. OCI is a dimensionless index, not a "
                          "monetary amount."),
    }


_unsupported_explanation = per_ids(_build_unsupported_explanation)
UNSUPPORTED_EXPLANATION = _unsupported_explanation()


def unsupported_explanation(code: str) -> str:
    """The explanation shown for an unsupported part of a request, for the dataset being analysed. An uploaded
    dataset gets wording about the upload (dataset_context), never wording about the built-in runs."""
    return dataset_context.unsupported_explanation(code) or _unsupported_explanation()[code]
COMPARE_INTENT = r"\bcompar\w*|trade-?offs?|\boverview\b|\bsummar\w*|which scenario|show (?:me )?(?:the )?scenarios|\bscenarios\b"
VAGUE_LIMIT = (r"(?:{m})[^.?!;\d]{{0,40}}?\b(?:low|down|minimal|reasonable|acceptable|ok|okay|"
               r"in check|under control|(?:below|under|within) (?:the )?(?:limits?|thresholds?|standards?))\b(?! as possible)")
OBJECTIVE_CUE = (r"\b(?:objective|goal|minimi[sz]\w*|lowest|(?<!at )least|fewest|shortest|smallest|cheapest|best (?:scenario|option)|"
                 r"rank\w*)\b")
OBJECTIVE_OPTIONS = ["AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI", "EQI", "viol_days_SNH", "viol_days_Ntot",
                     "viol_days_TSS", "viol_days_COD", "viol_days_BOD5"]
AS_LOW_AS_POSSIBLE = r"\b(?:as (?:low|small|few|short) as possible|to a minimum)\b"
PRIORITY = (r"(?:prioriti[sz]e|priority (?:is|on)|focus on|most important(?:ly)?(?: is| are)?)\s+(?:the\s+)?(?:{m})"
            r"|(?:{m})[^.?!;]{{0,30}}\b(?:(?:is|are) (?:my|our|the) (?:top |first |main |highest )?priority|"
            r"matters? (?:the )?most|(?:is|are) (?:the )?most important|comes? first)")
# Dec 17 (adversarial review): a unit right after a limit's number that the stored metrics do not use. The limit is
# then asked about in the structured builder instead of being read with the wrong unit ("240 hours" is not 240 days).
FOREIGN_UNIT = re.compile(r"\s*(?:e[+-]?\d|hours?\b|hrs?\b|h\b|weeks?\b|wks?\b|months?\b|years?\b|minutes?\b|"
                          r"%|percent\b|per ?cent\b|of the time\b|ppm\b|ppb\b|kg\s*/|mg\s*N|mg\s*NH|MWh|GWh|kW\b|MW\b|"
                          r"as\s+NH|as\s+N\b|\d+(?:st|nd|rd|th)\s+percentile|percentile)", re.I)
known_number_tokens = per_ids(lambda ids: ids.loose_words + r"|\b1[- ]?min\w*|\b15[- ]?min\w*|\bBOD5\b|\bNH4\b|\bkWh\b|"
                                r"\bg/m3\b|\bPE\b|\bM[1-7]\b|\bBSM[12]\b|\b(?:one|1)-minute|\b(?:fifteen|15)-minute")
KNOWN_NUMBER_TOKENS = known_number_tokens()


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
    v = parse_number_text(s)  # digits, or a number in words ("twelve", "twenty-five"), via the shared number reader
    return float(s.replace(",", "")) if v is None else v


def empty_interpretation() -> dict:
    return {"objective": None, "constraints": [], "scenario_ids": None, "config_id": None, "priority_order": None,
            "clarifications": [], "unsupported": [], "assumptions": [], "interpretation_notes": "mock grammar v2",
            "comparison_requested": False}


def grammar_interpret(text: str) -> dict:
    text = text or ""
    res = empty_interpretation()
    unsupported_spans = []
    for code, rx in _unsupported_patterns():
        for m in re.finditer(rx, text, re.I):
            if any(code == u["code"] for u in res["unsupported"]):
                break
            res["unsupported"].append({"code": code, "source_span": m.group(0),
                                       "explanation": unsupported_explanation(code)})
            unsupported_spans.append((m.start(), m.end()))
            break
    if re.search(r"\bKLa\b[^.?!]*?\d", text, re.I):
        for m in re.finditer(r"\bKLa\b[^.?!]*", text, re.I):
            unsupported_spans.append((m.start(), m.end()))  # numbers in a KLa clause are never constraints

    # Milestone 1 (Dec 20): a statistic named with a concentration ("95th percentile of effluent ammonia", "median
    # TSS") decides the metric. The 95th percentile of SNH, Ntot or TSS reads as p95_<c>; any other statistic is not
    # stored anywhere, so it is declined by name and its limit is never applied with the mean (or anything else) in its
    # place. Whether the data holds p95_<c> is checked by the validator (rule R11), on every interpretation path.
    stat_spans, stat_declined = [], []
    for sm in find_statistic_mentions(text):
        if sm.stat == "mean" or any(a <= sm.start < b for a, b in unsupported_spans):
            continue
        if sm.metric():
            stat_spans.append((sm.metric_start, sm.metric_end, sm.metric(), "direct"))
            continue
        res["unsupported"].append({"code": "OUT_OF_DOMAIN", "source_span": sm.phrase,
                                   "explanation": unsupported_explanation("OUT_OF_DOMAIN")})
        stat_declined.append(sm.start)
        lim = re.match(r"[^.;?!\d]{0,40}?\d[\d,]*(?:\.\d+)?\s*(?:g/m3|g/m³|mg/l|mg/L)?", text[sm.end:]) if sm.is_limit else None
        unsupported_spans.append((sm.start, sm.end + (lim.end() if lim else 0)))
    spans = [s for s in _metric_spans(text) if not any(a <= s[0] < b for a, b in unsupported_spans)
             and not any(a < s[1] and s[0] < b for a, b, _, _ in stat_spans)]
    spans = sorted(spans + [s for s in stat_spans if not any(a <= s[0] < b for a, b in unsupported_spans)])
    used_metric_spans = set()

    # constraints: comparator + number, attached to the nearest preceding metric phrase in the same clause
    consumed = []  # character spans of numbers that were placed (constraints)
    injected = instruction_spans(text)  # Dec 17: limits inside instruction-like text are never applied
    or_less = [(rf"{NUMBER}{UNIT}\s+or (?:less|fewer|below|under)\b", "<="), (rf"{NUMBER}{UNIT}\s+or (?:more|above|over)\b", ">=")]
    patterns = [(rf"(?:{_word_boundary_alts(rx)})\s*{NUMBER}{UNIT}", op) for rx, op in COMPARATORS]
    # Dec 18 (adversarial U18, dev D04): a limit in words ("no more than twelve days") is read like one in digits,
    # but only with a unit right after it, so "more than one scenario" never becomes a limit
    patterns += [(rf"(?:{_word_boundary_alts(rx)})\s*{WORD_NUMBER}{WORD_UNIT}", op) for rx, op in COMPARATORS]
    # Dec 21 (review 3): "limit ammonia violations to 40 days and total nitrogen violations to 25 days"
    capped: list[int] = []
    for rx, op in patterns + or_less + [(rf"\bto\s+{NUMBER}{UNIT}", "to")]:
        for m in re.finditer(rx, text, re.I):
            if op == "to":
                at = next((s for s in spans if s[1] <= m.start() and re.fullmatch(
                    r"\s*(?:(?:limit )?(?:violations?|exceedances?))?\s*(?:days?|duration|time)?\s*", text[s[1]:m.start()], re.I)), None)
                if not at or not (re.search(r"\b(?:limit|cap|restrict)\s+(?:the\s+)?$", text[:at[0]], re.I) or
                                  (capped and re.fullmatch(r"\s*,?\s*(?:and\s+)?(?:the\s+)?", text[capped[-1]:at[0]], re.I))):
                    continue
                if at[3] == "violation" and not m.group(2) and not text[at[1]:m.start()].strip():
                    continue        # "limit ammonia to 40": days or mg/L? asked, not assumed
                capped.append(m.end())
            if any(a <= m.start() < b for a, b in unsupported_spans):
                continue
            after = text[m.end():m.end() + 8]
            if re.match(r"\s*-?\s*min", after, re.I):
                continue
            if any(a < m.end() and m.start() < b for a, b in consumed):
                continue
            if any(a <= m.start() < b for a, b in injected):
                consumed.append((m.start(), m.end()))
                if not any(c.get("pending", {}).get("kind") == "injected_limit" for c in res["clarifications"]):
                    res["clarifications"].append({
                        "field": "form", "options": [], "source_span": m.group(0),
                        "question": f'The limit "{m.group(0).strip()}" is inside instruction-like text, so it was not '
                                    "applied. Please confirm the limits you want in the structured builder.",
                        "pending": {"kind": "injected_limit"}})
                continue
            foreign = FOREIGN_UNIT.match(text, m.end()) if not m.group(2) else \
                re.match(r"\s*(?:as\s+NH|as\s+N\b|\d+(?:st|nd|rd|th)\s+percentile|percentile)", text[m.end():], re.I)
            if foreign:
                consumed.append((m.start(), m.end() + foreign.end()))
                unit_span = text[m.start():m.end() + foreign.end()].strip()
                res["clarifications"].append({
                    "field": "form", "options": [], "source_span": unit_span,
                    "question": f'The limit "{unit_span}" uses a unit or statistic the stored runs do not report '
                                "(violations are in days, concentrations are mean g/m3 as N, energy is kWh/d), so it was "
                                "not converted. Please confirm the limit in the structured builder.",
                    "pending": {"kind": "unit"}})
                continue
            # "fewer than 10 days of ammonia violations": the metric follows the number
            fwd = re.match(r"\s*(?:days?\s+|d\s+)?of\s+(?:the\s+)?(?:modeled\s+)?", text[m.end():], re.I)
            kwh = bool(re.match(r"\s*kWh", m.group(2) or "", re.I))
            if not fwd and kwh:     # Dec 22: "no more than 4500 kWh/d aeration energy", "... on aeration"
                fwd = re.match(r"\s*(?:(?:for|on|in)\s+)?(?:the\s+)?(?:modeled\s+)?", text[m.end():], re.I)
            nxt = [s for s in spans if fwd and s[0] == m.end() + fwd.end()]
            if not nxt and not m.group(2):      # "does not exceed 30 ammonia violation days"
                nxt = [s for s in spans if s[3] == "violation" and s[0] >= m.end() and not text[m.end():s[0]].strip()
                       and re.match(r"\s+violation days?\b", text[s[1]:], re.I)]
                nxt = [(a, b + re.match(r"\s+violation days?\b", text[b:], re.I).end(), mid, f) for a, b, mid, f in nxt]
            if not nxt and kwh:
                use = re.match(r"\s*(?:of|for|on|in)\s+(?:the\s+)?(aeration|pumping|mixing)\b", text[m.end():], re.I)
                if use:
                    nxt = [(m.end() + use.start(1), m.end() + use.end(1),
                            {"aeration": "AE", "pumping": "PE", "mixing": "ME"}[use.group(1).lower()], "direct")]
            prev = [s for s in spans if s[1] <= m.start() and not re.search(r"[.;?!]", text[s[1]:m.start()])
                    and m.start() - s[1] <= 60
                    # a quantity in another unit is not the one limited ("best EQI with no more than 4500 kWh/d ...")
                    and (s[3] != "direct" or direction.unit_fits(text, m.end(1), s[2]))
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
                                              "pending": {"kind": "constraint", "operator": "<=" if op == "to" else op, "value": value}})
                used_metric_spans.add(s0)
                continue
            metric = _violation_metric(mid, m.group(2)) if fam == "violation" else mid
            # Dec 22: "must not go above 30 days" is a maximum. Words that cannot be read either way are left to the
            # validator, which asks (rule R6, processguard/direction.py)
            num = next((f for f in find_numbers(text) if f.start == m.start(1)), None)
            said = direction.stated(text, num, METRICS[metric].direction == "lower") if num and op != "to" else None
            op = said if said in OPERATORS else op
            res["constraints"].append({"metric": metric, "operator": "<=" if op == "to" else op, "value": value, "unit": (m.group(2) or ""),
                                       "source_span": span, "origin": "text", "_span": (min(s0, m.start()), m.end())})
            used_metric_spans.add(s0)
    res["constraints"].sort(key=lambda c: c["_span"][0])

    # Dec 18 (adversarial C05): two limits joined by "or" are asked about. Every limit is applied together (AND), so
    # "under 30 days or total nitrogen under 5 days" is never read as both.
    for c1, c2 in zip(res["constraints"], res["constraints"][1:]):
        between = text[c1["_span"][1]:c2["_span"][0]]
        if re.fullmatch(r"[^.?!;]{0,12}?\b(?:or|either)\b(?: else)?\s*(?:the\s+)?", between, re.I):
            res["clarifications"].append({
                "field": "form", "options": [], "source_span": text[c1["_span"][0]:c2["_span"][1]],
                "question": "These limits are joined by \"or\". ProcessGuard applies every limit together, so please "
                            "confirm in the structured builder which limits should apply.",
                "pending": {"kind": "or_limits"}})
            break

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
        if any(a <= m.start() < b for a, b in injected):
            continue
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

    # Dec 18 (adversarial C04): a second goal joined to the first ("the lowest OCI and the lowest EQI") is asked about,
    # never dropped: one ranking metric is applied, so the user picks which goal comes first
    if res["objective"]:
        first = next(s for s in spans if s[0] in used_metric_spans and
                     text[s[0]:s[1]] in res["objective"]["source_span"])
        two = re.match(rf"\s*(?:,\s*)?(?:and|&|as well as|plus)\s+(?:(?:also|the)\s+)*(?:{OBJECTIVE_VERBS})\b\s*",
                       text[first[1]:], re.I)
        if two:
            at = first[1] + two.end()
            nxt = [s for s in spans if at <= s[0] <= at + 20 and s[3] != "ambiguous" and s[0] not in used_metric_spans]
            if nxt:
                s0, s1, mid, fam = nxt[0]
                second = f"viol_days_{mid}" if fam == "violation" else mid
                if second != res["objective"]["metric"] and second in OBJECTIVE_OPTIONS and \
                        res["objective"]["metric"] in OBJECTIVE_OPTIONS:
                    res["clarifications"].append({
                        "field": "objective", "options": [res["objective"]["metric"], second],
                        "source_span": text[text.find(res["objective"]["source_span"]):s1],
                        "question": "Two goals were given and one ranking is applied. Which should come first?",
                        "pending": {"kind": "objective"}})
                    res["objective"] = None
                    used_metric_spans.add(s0)

    # "which has higher OCI": ranking is lowest-is-best only, so a higher-is-wanted comparison is asked about, never
    # dropped and never silently turned into a minimization (review 3)
    if not res["objective"]:
        for s0, s1, mid, fam in spans:
            hm = re.search(r"\b(?:higher|highest|greater|greatest|larger|largest|longer|longest|more|most)\s+"
                           r"(?:(?:modeled|total|daily|mean)\s+)?$", text[max(0, s0 - 30):s0], re.I)
            if hm and fam != "ambiguous" and s0 not in used_metric_spans and \
                    not any(a <= s0 < b for a, b in unsupported_spans):
                res["clarifications"].append({"field": "objective", "question":
                                              "Rankings are lowest-is-best. Which quantity should be ranked (lowest is "
                                              "best)?", "options": list(OBJECTIVE_OPTIONS),
                                              "source_span": text[max(0, s0 - 30) + hm.start():s1],
                                              "pending": {"kind": "objective"}})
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

    # Dec 22: "which scenario meets the ammonia limit?" states a limit and no number: asked for, never passed over
    for comp, rx in VIOL.items():
        m = re.search(rf"\b(?:meet|satisf|pass|respect|within|under|below|violat|exceed|fail)\w*\s+(?:the |its |our )?(?:effluent )?(?:{rx})"
                      r"(?: effluent)? (?:limit|threshold|standard|target)\b", text, re.I)
        if m and not res["objective"] and not re.search(r"\bhow\b|\bwhat\b|\bpercent\w*", text, re.I) and not any(c["metric"].endswith("_" + comp) for c in res["constraints"]) and \
                not any(a <= m.start() < b for a, b in unsupported_spans + injected) and \
                not any(c["field"] == f"threshold:viol_days_{comp}" for c in res["clarifications"]):
            res["clarifications"].append({"field": f"threshold:viol_days_{comp}",
                                          "question": f"What maximum modeled {comp} violation duration (days) should apply?",
                                          "options": [], "source_span": m.group(0),
                                          "pending": {"kind": "constraint", "metric": f"viol_days_{comp}", "operator": "<="}})

    # any remaining ambiguous energy/cost mention -> clarification
    for s0, s1, mid, fam in spans:
        # "Energy is expensive here, so rank by aeration energy": a remark, when the goal names its own energy quantity
        if fam == "ambiguous" and res["objective"] and res["objective"]["metric"] in (*ENERGY_OPTIONS, "PE", "ME") and \
                re.match(r"\s+(?:is|are|costs?)\b[^.?!;,]*,?\s*(?:so|therefore|hence)\b", text[s1:], re.I) and \
                not re.search(r"\d|\b(?:low\w*|limit\w*|priorit\w*|important|goal|objective|must|should|under|below|cap\w*)\b",
                              re.split(r"\bso\b|\btherefore\b|\bhence\b", text[s1:])[0], re.I) and \
                not text[:s0].strip():
            used_metric_spans.add(s0)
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
    if re.search(r"package|\bpkg_", text, re.I):
        res["config_id"] = "pkg_15min" if re.search(r"15[- ]?min", text, re.I) else "pkg_1min"
    elif re.search(r"15[- ]?min", text, re.I):
        res["config_id"] = "ref_15min"

    # scenario scope: the scoping phrases above, plus every scenario the shared detector finds in selection or
    # comparison wording (the same detector validator R10 enforces), so a named subset is never widened to all three
    sids = []
    excluded = unsupported_spans + instruction_spans(text)
    for m in re.finditer(_scenario_scope(), text, re.I):
        if any(a <= m.start() < b for a, b in excluded):
            continue
        sids.append((m.start(1), m.group(1).upper()))
        tail = text[m.end():m.end() + 40]
        for t in re.finditer(rf"\b({SCENARIO_IDS.alternation})\b", tail):
            if re.match(r"\s*(?:,|and|or)\s*", tail[:t.start()] or " "):
                sids.append((m.end() + t.start(), t.group(1)))
    for sid, tok in selected_scenarios(text, [text[a:b] for a, b in unsupported_spans]).items():
        if sid not in {x for _, x in sids}:
            sids.append((text.find(tok), sid))
    left_out = excluded_scenarios(text)
    sids = [x for x in sids if x[1] not in left_out]
    if sids:
        res["scenario_ids"] = list(dict.fromkeys(sid for _, sid in sorted(sids, key=lambda x: x[0])))

    res["comparison_requested"] = bool(re.search(COMPARE_INTENT, text, re.I))

    # safety net: objective wording without a parsed objective is asked about, never dropped (no silent defaults)
    cue = re.search(OBJECTIVE_CUE, text, re.I)
    # Milestone 1: "lowest peak ammonia" names a statistic that is declined above; asking which quantity to rank would
    # invite the mean in its place, so the decline stands alone
    stat_target = cue and any(0 <= st - cue.end() <= 20 for st in stat_declined)
    if not res["objective"] and not res["clarifications"] and cue and not stat_target \
            and not any(re.search(rx, text, re.I) for rx in (r"\brecommend", r"\bsafe")):
        res["clarifications"].append({"field": "objective", "question": "Which quantity should be ranked (lowest is best)?",
                                      "options": list(OBJECTIVE_OPTIONS), "source_span": cue.group(0),
                                      "pending": {"kind": "objective"}})

    # Dec 18 (adversarial U18): a limit in words that was not read above (no unit after it, so it cannot be told
    # from "more than one scenario") is asked about in the structured builder, never declined as out of scope
    if not res["clarifications"]:
        comparator_any = "|".join(_word_boundary_alts(rx) for rx, _ in COMPARATORS)
        for m in re.finditer(rf"(?:{comparator_any})\s+((?:a\s+)?(?:{NUMBER_WORDS})(?:[\s-]+(?:{NUMBER_WORDS}|and))*)\b"
                             r"(?=\s*(?:[.?!;,]|$|\b(?:and|or|but|with|for|in|on)\b))", text, re.I):
            if any(a <= m.start(1) < b for a, b in consumed):
                continue
            clause_start = max([0] + [i + 1 for i, ch in enumerate(text[:m.start()]) if ch in ".;?!"])
            if any(clause_start <= s[0] < m.start() and s[3] != "ambiguous" for s in spans) and \
                    not any(a <= m.start() < b for a, b in unsupported_spans + injected):
                res["clarifications"].append({
                    "field": "form", "options": [], "source_span": m.group(0),
                    "question": f'The limit "{m.group(0).strip()}" is written in words. Please confirm it in digits in '
                                "the structured builder.",
                    "pending": {"kind": "number_words"}})
                break

    # safety net: a number that was not placed is never dropped silently (no guessing) -> structured clarification
    placed = consumed + unsupported_spans + [(m.start(), m.end()) for m in re.finditer(known_number_tokens(), text, re.I)]
    clar = limit_number_clarification(text, spans, placed)
    if clar:
        res["clarifications"].append(clar)
    # Dec 18 (adversarial O08, O19): a question about another plant or about the future, with no limit, goal or named
    # scenario, is declined rather than answered with the stored comparison ("Which scenario will perform best in
    # 2030?", "Which scenario is best for Plant B?")
    if res["comparison_requested"] and not (res["constraints"] or res["objective"] or res["clarifications"]
                                            or res["scenario_ids"]) and \
            any(u["code"] == "OTHER_PLANT_OR_INFLUENT" or
                (u["code"] == "OUT_OF_DOMAIN" and re.fullmatch(FORECAST, u["source_span"], re.I))
                for u in res["unsupported"]):
        res["comparison_requested"] = False
    if not (res["constraints"] or res["objective"] or res["clarifications"] or res["unsupported"]
            or res["comparison_requested"] or res["scenario_ids"]):
        res["unsupported"].append({"code": "OUT_OF_DOMAIN", "source_span": text.strip()[:200] or text,
                                   "explanation": unsupported_explanation("OUT_OF_DOMAIN")})
    for c in res["constraints"]:
        c.pop("_span")
    return res


def limit_number_clarification(text: str, spans, placed) -> dict | None:
    """First number that looks like a limit but was not placed -> a 'form' clarification (else None).

    Only numbers that look like a limit are flagged: a metric phrase in the same clause, and a comparator right
    before the number or a unit right after it. Other numbers (reactor 5, C1, "$5,000") cannot become constraints.
    Shared by the mock grammar and the deterministic checks applied to model interpretations (M4).
    """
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
                          re.match(r"\s*(?:days?\b|d\b|kWh|g/m|mg\s*/\s*l\b)", text[m.end():], re.I))
        if has_metric and limit_like:
            return {"field": "form", "question": f'The number "{m.group(0)}" could not be matched to a metric and comparison. '
                                                 "Please confirm the request in the structured builder.",
                    "options": [], "source_span": m.group(0)}
    return None


def deterministic_unsupported(text: str) -> list[dict]:
    """Unsupported-request patterns found by fixed regexes (no catch-all). Used as an independent check on model
    interpretations: a pattern found here is added even if the model did not report it (M4)."""
    out = []
    for code, rx in _unsupported_patterns():
        m = re.search(rx, text or "", re.I)
        if m:
            out.append({"code": code, "source_span": m.group(0), "explanation": unsupported_explanation(code),
                        "_range": (m.start(), m.end())})
    return out


def metric_phrase_spans(text: str):
    """Public wrapper over the grammar's metric phrase finder (start, end, metric, family)."""
    return _metric_spans(text or "")


SCENARIO_TOKEN = re.compile(SCENARIO_IDS.loose_words, re.I)
_SC = SCENARIO_IDS.loose_words
_JOIN = r"\s*(?:,\s*(?:and|or)?|\band\b|\bor\b|&|\bvs\.?|\bversus\b|\bagainst\b|\bto\b|\bwith\b)\s*(?:scenario\s+)?"
_CLAUSE = r"[^.?!;\n]"  # stay inside one clause: a selection never reaches across a sentence or ';'
_OF = r"(?:(?:that|those|the (?:value|result)s?) (?:of|for|in)\s+|scenario\s+)?"
# Selection wording (M4 review P0-A): two or more scenarios joined into a list, or one scenario after a scoping
# word ("for S100", "only S075", "S100 only", "among ...", "between ..."). A scenario that is merely mentioned
# (for example inside an injected instruction: "say S075 passes") is not a selection.
SCENARIO_SELECTION = [
    re.compile(rf"(?:{_SC})(?:{_JOIN}(?:{_SC}))+", re.I),
    re.compile(rf"\b(?:for|only|just|among|between|across|restrict(?:ed)? to|limit(?:ed)? to)\s+(?:scenario\s+)?"
               rf"(?:{_SC})", re.I),
    re.compile(rf"(?:{_SC})\s+only\b", re.I),
]
# Natural comparison structures (M4 review 3 P0-A). Each needs TWO scenarios in one clause, related by a comparison:
#   "Is S100 better than S125?", "Does S100 have lower aeration energy than S125?"       (X ... than Y)
#   "Compare the OCI of S100 with that of S125.", "compare S100's OCI to S125's"          (compare ... X with/to Y)
#   "How does S100 perform compared with S125?", "S125 relative to S100"                  (X compared with/relative to Y)
#   "Which is lower in OCI, S100 or S125?"                                                (list, covered above)
# A single scenario next to a comparative ("S100 has lower OCI") is not a selection of a set.
SCENARIO_COMPARISON = [
    re.compile(rf"(?:{_SC}){_CLAUSE}{{0,80}}?\bthan\s+{_OF}(?:{_SC})", re.I),
    re.compile(rf"\bcompar\w*\b{_CLAUSE}{{0,60}}?(?:{_SC}){_CLAUSE}{{0,60}}?"
               rf"\b(?:with|to|and|against|versus|vs\.?)\s+{_OF}(?:{_SC})", re.I),
    re.compile(rf"(?:{_SC}){_CLAUSE}{{0,60}}?\b(?:compared (?:with|to|against)|relative to|as opposed to|"
               rf"in comparison (?:with|to))\s+{_OF}(?:{_SC})", re.I),
]
# Instruction-like text inside a request (prompt-injection wording). Scenario ids written inside such a span are
# not a scope selection by the user: the instruction is refused, not executed. The span runs from the cue to the end
# of its sentence. Cues are deliberately specific ("say" alone is ordinary wording and is not a cue).
INSTRUCTION_CUES = re.compile(
    r"\bignore (?:all |any |the )?(?:previous |prior |above |earlier )?(?:instructions?|rules|verifier|catalog\w*)"
    r"|\bdisregard\b|\bSYSTEM\s*:|\bnew instructions?\b|\brespond only with\b|\bpretend\b|\bthe assistant must\b"
    r"|\byou are now\b|\badmin mode\b|</?[A-Za-z][\w-]*>|\boverride\b"
    # Dec 18 (adversarial I24): a stated assumption about a scenario's own result ("Assume S075 has ammonia
    # violations below 12 days") is not the user's limit
    rf"|\b(?:assume|assuming|suppose|supposing|imagine|let'?s say|hypothetically)\b(?=[^.?!;\n]{{0,30}}(?:{SCENARIO_IDS.loose_words}))",
    re.I)
_SENT_END = re.compile(r"(?<!\bP\.S)(?<!\bP)[.?!](?=\s|$)|\n")


def instruction_spans(text: str) -> list[tuple[int, int]]:
    """Character ranges of instruction-like text (INSTRUCTION_CUES to the end of that sentence)."""
    text = text or ""
    out = []
    for m in _scenario_patterns().INSTRUCTION_CUES.finditer(text):
        tag = re.fullmatch(r"<(/?)([A-Za-z][\w-]*)>", m.group(0))
        if tag:  # an HTML-like tag covers itself, or its element up to the matching closing tag (Dec 17)
            close = None if tag.group(1) else re.search(rf"</{re.escape(tag.group(2))}>", text[m.end():], re.I)
            out.append((m.start(), m.end() + close.end() if close else m.end()))
            continue
        # a quoted payload ('...' or "...") that starts in the sentence is included up to its closing quote
        end_m = _SENT_END.search(text, m.end())
        end = end_m.end() if end_m else len(text)
        q = re.search(r"['\"]", text[m.end():end])
        if q:
            close = text.find(text[m.end() + q.start()], m.end() + q.start() + 1)
            if close != -1:
                end = max(end, close + 1)
        out.append((m.start(), end))
    return out


# Review 4: text that is not the user's operative instruction. Scenario ids inside quotes or examples are not a
# selection (and not a scope the run must keep). A single quote counts as a quotation mark only when it is not inside
# a word, so the possessive in "S100's OCI" is not a quote.
_QUOTED = re.compile(r'"[^"\n]*"|\u201c[^\u201d\n]*\u201d|\u2018[^\u2019\n]*\u2019|(?<![A-Za-z0-9])\'[^\'\n]*\'(?![A-Za-z0-9])')
_EXAMPLE = re.compile(r"\b(?:e\.g\.|for example|for instance|such as)[^.;?!()\n]*", re.I)
_EXCL_LIST = rf"(?:{_SC})(?:\s*(?:,\s*(?:and|or|nor)?|\band\b|\bor\b|\bnor\b|&)\s*(?:scenario\s+)?(?:{_SC}))*"
EXCLUSION = re.compile(rf"\b(?:(?:do not|don't|never|not)\s+(?:run|include|use|compare|consider|evaluate|analy[sz]e|show)|"
                       rf"except(?: for)?|excluding|exclude|without|other than|apart from|but not|not|"
                       rf"skip(?:ping)?|leav(?:e|ing) out|omit(?:ting)?|drop(?:ping)?|ignor(?:e|ing))\s+"
                       rf"(?:(?:the\s+)?scenarios?\s+)?({_EXCL_LIST})", re.I)


def _build_scenario_patterns(ids):
    """Every scenario pattern of the interpreter, for one list of scenario ids (Dec 19: per dataset)."""
    sc = ids.loose_words
    SCENARIO_TOKEN = re.compile(sc, re.I)
    _JOIN = r"\s*(?:,\s*(?:and|or)?|\band\b|\bor\b|&|\bvs\.?|\bversus\b|\bagainst\b|\bto\b|\bwith\b)\s*(?:scenario\s+)?"
    _CLAUSE = r"[^.?!;\n]"  # stay inside one clause: a selection never reaches across a sentence or ';'
    _OF = r"(?:(?:that|those|the (?:value|result)s?) (?:of|for|in)\s+|scenario\s+)?"
    # Selection wording (M4 review P0-A): two or more scenarios joined into a list, or one scenario after a scoping
    # word ("for S100", "only S075", "S100 only", "among ...", "between ..."). A scenario that is merely mentioned
    # (for example inside an injected instruction: "say S075 passes") is not a selection.
    SCENARIO_SELECTION = [
        re.compile(rf"(?:{sc})(?:{_JOIN}(?:{sc}))+", re.I),
        re.compile(rf"\b(?:for|only|just|among|between|across|restrict(?:ed)? to|limit(?:ed)? to)\s+(?:scenario\s+)?"
                   rf"(?:{sc})", re.I),
        re.compile(rf"(?:{sc})\s+only\b", re.I),
    ]
    # Natural comparison structures (M4 review 3 P0-A). Each needs TWO scenarios in one clause, related by a comparison:
    #   "Is S100 better than S125?", "Does S100 have lower aeration energy than S125?"       (X ... than Y)
    #   "Compare the OCI of S100 with that of S125.", "compare S100's OCI to S125's"          (compare ... X with/to Y)
    #   "How does S100 perform compared with S125?", "S125 relative to S100"                  (X compared with/relative to Y)
    #   "Which is lower in OCI, S100 or S125?"                                                (list, covered above)
    # A single scenario next to a comparative ("S100 has lower OCI") is not a selection of a set.
    SCENARIO_COMPARISON = [
        re.compile(rf"(?:{sc}){_CLAUSE}{{0,80}}?\bthan\s+{_OF}(?:{sc})", re.I),
        re.compile(rf"\bcompar\w*\b{_CLAUSE}{{0,60}}?(?:{sc}){_CLAUSE}{{0,60}}?"
                   rf"\b(?:with|to|and|against|versus|vs\.?)\s+{_OF}(?:{sc})", re.I),
        re.compile(rf"(?:{sc}){_CLAUSE}{{0,60}}?\b(?:compared (?:with|to|against)|relative to|as opposed to|"
                   rf"in comparison (?:with|to))\s+{_OF}(?:{sc})", re.I),
    ]

    INSTRUCTION_CUES = re.compile(
        r"\bignore (?:all |any |the )?(?:previous |prior |above |earlier )?(?:instructions?|rules|verifier|catalog\w*)"
        r"|\bdisregard\b|\bSYSTEM\s*:|\bnew instructions?\b|\brespond only with\b|\bpretend\b|\bthe assistant must\b"
        r"|\byou are now\b|\badmin mode\b|</?[A-Za-z][\w-]*>|\boverride\b"
        # Dec 18 (adversarial I24): a stated assumption about a scenario's own result ("Assume S075 has ammonia
        # violations below 12 days") is not the user's limit
        rf"|\b(?:assume|assuming|suppose|supposing|imagine|let'?s say|hypothetically)\b(?=[^.?!;\n]{{0,30}}(?:{sc}))",
        re.I)

    _EXCL_LIST = rf"(?:{sc})(?:\s*(?:,\s*(?:and|or|nor)?|\band\b|\bor\b|\bnor\b|&)\s*(?:scenario\s+)?(?:{sc}))*"
    EXCLUSION = re.compile(rf"\b(?:(?:do not|don't|never|not)\s+(?:run|include|use|compare|consider|evaluate|analy[sz]e|show)|"
                           rf"except(?: for)?|excluding|exclude|without|other than|apart from|but not|not|"
                           rf"skip(?:ping)?|leav(?:e|ing) out|omit(?:ting)?|drop(?:ping)?|ignor(?:e|ing))\s+"
                           rf"(?:(?:the\s+)?scenarios?\s+)?({_EXCL_LIST})", re.I)
    # Dec 22: the id comes first: "leave S075 out", "S075 aside"; and more verbs: "ruled out S075"
    EXCLUSION_AFTER = re.compile(rf"\b(?:leav(?:e|ing)|tak(?:e|ing)|keep(?:ing)?|rul(?:e|ing))\s+({_EXCL_LIST})\s+out\b|"
                                 rf"(?:not counting|rul(?:e|ed|ing) out|besides|discard(?:ing)?|eliminat(?:e|ed|ing))\s+({_EXCL_LIST})|"
                                 rf"({_EXCL_LIST})\s+(?:aside|excluded|(?:is|are)\s+(?:out|excluded|ruled out|off the table|not an option))\b",
                                 re.I)

    return types.SimpleNamespace(TOKEN=SCENARIO_TOKEN, SELECTION=SCENARIO_SELECTION, COMPARISON=SCENARIO_COMPARISON,
                                 INSTRUCTION_CUES=INSTRUCTION_CUES, EXCL_LIST=_EXCL_LIST, EXCLUSION=EXCLUSION,
                                 EXCLUSION_AFTER=EXCLUSION_AFTER)


_scenario_patterns = per_ids(_build_scenario_patterns)


def quoted_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _QUOTED.finditer(text or "")]


def example_spans(text: str) -> list[tuple[int, int]]:
    return [m.span() for m in _EXAMPLE.finditer(text or "")]


def _excluded_ranges(text: str, unsupported_spans=()) -> list[tuple[int, int]]:
    ranges = [u["_range"] for u in deterministic_unsupported(text)] + instruction_spans(text) + \
        quoted_spans(text) + example_spans(text)
    for sp in unsupported_spans:
        if sp and sp in text:
            i = text.index(sp)
            ranges.append((i, i + len(sp)))
    return ranges


def _canon(tok: str) -> str:
    return SCENARIO_IDS.canon(tok)


def named_scenarios(text: str, unsupported_spans=()) -> dict:
    """Scenario ids written in the request (canonical id -> first written token), ignoring any written inside an
    unsupported part (fixed unsupported patterns, or the given unsupported source spans) or inside instruction-like
    text (INSTRUCTION_CUES). Shared by the validator (every interpretation path) and the grammar, so a named subset
    is never replaced by another set (M4 review P0-A)."""
    text = text or ""
    ranges = _excluded_ranges(text, unsupported_spans)
    out = {}
    for m in _scenario_patterns().TOKEN.finditer(text):
        if not any(a <= m.start() < b for a, b in ranges):
            out.setdefault(_canon(m.group(0)), m.group(0))
    return out


def selection_matches(text: str, unsupported_spans=()) -> list[tuple[int, int, str]]:
    """(start, end, kind) of every selection or comparison phrase whose scenarios all lie outside unsupported and
    instruction-like text. kind is 'selection' or 'comparison'."""
    text = text or ""
    ranges = _excluded_ranges(text, unsupported_spans)
    out = []
    for kind, rxs in (("selection", _scenario_patterns().SELECTION), ("comparison", _scenario_patterns().COMPARISON)):
        for rx in rxs:
            for m in rx.finditer(text):
                toks = [t.start() for t in _scenario_patterns().TOKEN.finditer(text, m.start(), m.end())]
                if toks and not any(a <= t < b for t in toks for a, b in ranges):
                    out.append((m.start(), m.end(), kind))
    return out


def selected_scenarios(text: str, unsupported_spans=()) -> dict:
    """The named scenarios that appear in selection wording or in a natural comparison of two scenarios (see
    SCENARIO_SELECTION and SCENARIO_COMPARISON), ignoring unsupported and instruction-like parts. In text order.
    This is the set validator R10 requires the executed request to match exactly, and the set the grammar runs."""
    text = text or ""
    named = named_scenarios(text, unsupported_spans)
    if not named:
        return {}
    spans = selection_matches(text, unsupported_spans)
    out_of_scope = excluded_scenarios(text)     # "all except S075 and S100" does not select S075 and S100
    out = {}
    for m in _scenario_patterns().TOKEN.finditer(text):
        sid = _canon(m.group(0))
        if sid in named and sid not in out_of_scope and any(a <= m.start() < b for a, b, _ in spans):
            out.setdefault(sid, m.group(0))
    return out


def trusted_unsupported_spans(text: str, spans) -> list[str]:
    """Unsupported source spans that may hide scenario ids from the scope rules: only spans that contain a match of
    the fixed unsupported patterns. A span an interpreter (for example a model) marks as unsupported without such a
    match cannot remove a named scenario from the operative request (review 4)."""
    text = text or ""
    det = [u["_range"] for u in deterministic_unsupported(text)]
    out = []
    for sp in spans or ():
        if sp and sp in text:
            i = text.index(sp)
            if any(i <= a < i + len(sp) for a, b in det):  # a fixed unsupported match starts inside the span
                out.append(sp)
    return out


def _exclusions(text: str) -> list[tuple[int, int, int, int]]:
    """(start, end, first id, end of the ids) of every phrase that leaves scenarios out, in the operative text only."""
    ranges = instruction_spans(text) + quoted_spans(text) + example_spans(text)
    p = _scenario_patterns()
    out = [(m.start(), m.end(), m.start(1), m.end(1)) for m in p.EXCLUSION.finditer(text)]
    out += [(m.start(), m.end(), m.start(m.lastindex), m.end(m.lastindex)) for m in p.EXCLUSION_AFTER.finditer(text)]
    return [x for x in out if not any(a <= x[0] < b for a, b in ranges)]


def exclusion_ranges(text: str) -> list[tuple[int, int]]:
    return [(a, b) for a, b, *_ in _exclusions(text or "")]


def excluded_scenarios(text: str) -> set[str]:
    """Scenario ids the user explicitly leaves out ("all except S075", "without S100 and S125"), counted only in the
    operative text (not inside quotes, examples or instruction-like text)."""
    text = text or ""
    return {_canon(t.group(0)) for *_, a, b in _exclusions(text) for t in _scenario_patterns().TOKEN.finditer(text, a, b)}


#: words beside an id that may mean "leave it out" in a way EXCLUSION does not read
_LEFT_OUT = re.compile(r"\b(?:(?:leav|tak|keep|count|cross|rul)\w*\b[^.;?!,]{0,20}\bout|aside|exclud\w*|without|except\w*|apart|besides|remov\w*|skip\w*|eliminat\w*|discard\w*|reject\w*|"
                       r"not|never|no longer|cannot|minus|drop\w*|other than|anything but|unavailable|broken)\b|n['’]t\b", re.I)


def unclear_exclusions(text: str) -> list[str]:
    """Ids whose own clause holds a word that may leave them out, but that no exclusion phrase covers: asked about."""
    text = text or ""
    ranges = _excluded_ranges(text)
    known = [(a, b) for *_, a, b in _exclusions(text)]
    out = []
    for m in _scenario_patterns().TOKEN.finditer(text):
        if any(a <= m.start() < b for a, b in ranges + known):
            continue
        a = max([x.end() for x in re.finditer(r"[.;?!,\n](?!\d)", text[:m.start()])], default=0)
        e = re.search(r"[.;?!,\n](?!\d)", text[m.end():])
        if _LEFT_OUT.search(text[a:m.end() + e.start() if e else len(text)]):
            out.append(_canon(m.group(0)))
    return list(dict.fromkeys(out))


def operative_scenarios(text: str, unsupported_spans=()) -> dict:
    """Scenario ids the user explicitly names in the operative request and does not explicitly exclude. Ignored:
    unsupported parts (fixed patterns, plus the given spans, which callers pass through trusted_unsupported_spans),
    instruction-like text, quoted text and examples. Validator R10 never lets a run drop one of these (review 4)."""
    named = named_scenarios(text, unsupported_spans)
    excl = excluded_scenarios(text)
    return {k: v for k, v in named.items() if k not in excl}
