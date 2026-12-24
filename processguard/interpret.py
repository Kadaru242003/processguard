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
from .numbers import THOUSAND, find_numbers, parse_number_text
from .remember import remember
from .request import OPERATORS
from .scenario_ids import ACTIVE as SCENARIO_IDS, per_ids
from . import dataset_context, scenario_ids, scenario_set
from .statistics import BOD, find_mentions as find_statistic_mentions, with_short_name

INTERPRETED_KEYS = ("objective", "constraints", "scenario_ids", "config_id", "priority_order", "clarifications",
                    "unsupported", "assumptions", "interpretation_notes", "comparison_requested")
ENERGY_OPTIONS = ["AE", "energy_subtotal_AE_PE_ME", "OCI"]

# ---------------------------------------------------------------------------------------------- phrases
VIOL = {c: with_short_name(rx) for c, rx in {
    "SNH": r"ammonia|ammonium|\bSNH\b|\bNH4\b", "Ntot": r"total nitrogen|\bNtot\b|\bTN\b|\btotal[- ]N\b",
    "TSS": r"(?:\btotal )?(?:suspended solids|\bTSS\b)", "COD": r"\bCOD\b|chemical oxygen demand", "BOD5": BOD}.items()}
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
NUMBER = rf"(\d[\d,]*(?:\.\d+)?{THOUSAND}?)"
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
                                rf"|{ids.unknown_id}|(?!P\d\d\b){_foreign_id(ids)}"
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
FOREIGN_UNIT = re.compile(r"\s*(?:e[+-]?\d|[x×*·]\s*10\b|(?:m|mn|mln|mio|million|b|bn|billion|g|t|trillion)(?=\s*kWh)|(?:million|billion|trillion)\b|"
                          r"(?<=\d)(?!d\b|days?\b|kWh|g/m|g\b|mg)[A-Za-z]|"
                          r"hours?\b|hrs?\b|h\b|weeks?\b|wks?\b|months?\b|years?\b|minutes?\b|"
                          r"%|percent\b|per ?cent\b|of the time\b|ppm\b|ppb\b|kg\s*/|mg\s*N|mg\s*NH|MWh|GWh|kW\b|MW\b|"
                          r"as\s+NH|as\s+N\b|\d+(?:st|nd|rd|th)\s+percentile|percentile)", re.I)
known_number_tokens = per_ids(lambda ids: ids.loose_words + r"|\b1[- ]?min\w*|\b15[- ]?min\w*|\bBOD5\b|\bNH4\b|\bkWh\b|"
                                r"\bg/m3\b|\bPE\b|\bM[1-7]\b|\bBSM[12]\b|\b(?:one|1)-minute|\b(?:fifteen|15)-minute")
KNOWN_NUMBER_TOKENS = known_number_tokens()


@remember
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


_COUNTS = r"(?:events?|episodes?|occurrences?|occasions?|incidents?|instances?|excursions?)"
_DAY_OR_EVENT = rf"\s+violation (?:days?|{_COUNTS})\b"
#: "lowest OCI with fewer than 100 ...": the goal has ended, so the number is not a limit on it
_GOAL_ENDS = re.compile(r"\b(?:with|if|for|when|where|having|has|while|whose|keeping|given|subject to)\b", re.I)
_TO_LIMIT = re.compile(r"(?:\s+(?:violations?|exceedances?|viol\.?|days?|duration|time|effluent|limit|is|are|be|at|stays?|kept|of|for))*\s*", re.I)


def _pollutant_after(text: str, spans, start: int, end: int) -> tuple[list, list]:
    """The pollutant written right after a number of days ("less than 40 days ammonia violations", "under 40 days for TSS"), and the
    two pollutants when one stands directly on each side of the number. One with a limit of its own next is not meant."""
    lead = re.match(r"\s+(?:(?:of|in)\s+(?:violations?|exceedances?)\s+)?(?:(?:of|for|in|on)\s+)?(?:(?:the|modeled|effluent|both)\s+)*", text[end:], re.I)
    s = next((s for s in spans if lead and s[0] == end + lead.end() and s[3] == "violation"), None)
    if s is None:
        return [], []
    gap = _TO_LIMIT.match(text, s[1])
    if re.match("|".join(_word_boundary_alts(rx) for rx, _ in COMPARATORS), text[gap.end():], re.I) and re.search(r"\d", text[gap.end():gap.end() + 40]):
        return [], []
    before = [p for p in spans if p[3] == "violation" and p[1] <= start and _TO_LIMIT.fullmatch(text[p[1]:start])]
    if before:
        return [], [before[-1], s]
    v = re.match(r"\s+(?:effluent\s+)?(?:limit\s+)?(?:violations?|exceedances?)(?:\s+(?:days?|time|duration))?\b", text[s[1]:], re.I)
    return [(s[0], s[1] + (v.end() if v else 0), s[2], s[3])], []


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
            fwd = re.match(rf"\s*(?:days?\s+|d\s+|(?:(?:violation|exceedance)\s+)?{_COUNTS}\s+)?of\s+(?:the\s+)?(?:modeled\s+)?", text[m.end():], re.I)
            kwh = bool(re.match(r"\s*kWh", m.group(2) or "", re.I))
            if not fwd and kwh:     # Dec 22: "no more than 4500 kWh/d aeration energy", "... on aeration"
                fwd = re.match(r"\s*(?:(?:for|on|in)\s+)?(?:the\s+)?(?:modeled\s+)?", text[m.end():], re.I)
            nxt = [s for s in spans if fwd and s[0] == m.end() + fwd.end()]
            if not nxt and re.match(r"\s*d", m.group(2) or "", re.I):    # Dec 24 (audit): "less than 40 days ammonia violations"
                nxt, clash = _pollutant_after(text, spans, m.start(), m.end())
                if clash:       # it stands beside two pollutants, and only one of them can be meant
                    consumed.append((m.start(), m.end()))
                    used_metric_spans |= {s[0] for s in clash}
                    whole = text[clash[0][0]:clash[1][1]]
                    res["clarifications"].append({
                        "field": "form", "options": [], "source_span": whole, "pending": {"kind": "constraint_check"},
                        "question": f'"{whole}" names two pollutants beside one number. Which one does the limit belong to? Please set it in the '
                                    "structured builder."})
                    continue
            # "does not exceed 30 ammonia violation days"; in "at most 90, ammonia violation events under 40" the comma ends the first limit
            if not nxt and not m.group(2) and not m.group(1).endswith(","):
                nxt = [s for s in spans if s[3] == "violation" and s[0] >= m.end() and re.fullmatch(r"\s*(?:(?:the|modeled|effluent)\s+)*", text[m.end():s[0]], re.I)
                       and re.match(_DAY_OR_EVENT, text[s[1]:], re.I)]
                nxt = [(a, b + re.match(_DAY_OR_EVENT, text[b:], re.I).end(), mid, f) for a, b, mid, f in nxt]
            if not nxt and kwh:
                use = re.match(r"\s*(?:of|for|on|in)\s+(?:the\s+)?(aeration|pumping|mixing)\b", text[m.end():], re.I)
                if use:
                    nxt = [(m.end() + use.start(1), m.end() + use.end(1),
                            {"aeration": "AE", "pumping": "PE", "mixing": "ME"}[use.group(1).lower()], "direct")]
            # "..., with not more than 20 days in some way for total N": the words after the number name what it limits
            ahead = re.match(r"[^.;?!,\d]*", text[m.end():]).group(0)
            other = any(m.end() <= s[0] < m.end() + len(re.split(r"\b(?:and|with|while|but)\b", ahead)[0]) for s in spans)
            prev = [s for s in spans if s[1] <= m.start() and not (other and re.search(r"\bwith\b", text[s[1]:m.start()], re.I)) and not re.search(r"[.;?!]", text[s[1]:m.start()])
                    and m.start() - s[1] <= 60
                    and not (_GOAL_ENDS.search(text, s[1], m.start()) and re.search(rf"\b(?:{OBJECTIVE_VERBS})\s+(?:[\w-]+\s+){{0,2}}$|\b(?:{OBJECTIVE_VERBS})-$", text[:s[0]], re.I))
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
    left_out = excluded_scenarios(text) | set(continued_exclusions(text))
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
            or res["comparison_requested"] or res["scenario_ids"] or continued_exclusions(text)):
        if scenario_set.starts_with_choice(text, scenario_ids.current()):
            # "Use S100 and stay away from S075." chooses scenarios and nothing else: they are shown side by side, after
            # the user has confirmed which. It is not outside what was simulated
            res["comparison_requested"] = True
        else:
            res["unsupported"].append({"code": "OUT_OF_DOMAIN", "source_span": text.strip()[:200] or text,
                                       "explanation": unsupported_explanation("OUT_OF_DOMAIN")})
    for c in res["constraints"]:
        c.pop("_span")
    from . import bindings, concentration
    return bindings.hold(concentration.hold(res, text), text)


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
        if re.fullmatch(r"disregard", m.group(0), re.I) and _scenario_patterns().AVOIDED.match(text, m.start()):
            continue        # "disregard S075" leaves out a scenario, like "exclude S075"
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
    # The patterns below go on after the list, so a list that is not followed by "out" is tried again at every length. In _EXCL_LIST the
    # space after a comma can be read in two ways, which doubled the work with every name ("S125, S125, ..." 24 times took over 12 s).
    # _LIST_THEN accepts exactly the same lists, and reads each in one way only.
    _LIST_THEN = rf"(?:{sc})(?:\s*(?:,(?:\s*(?:and|or|nor))?|\band\b|\bor\b|\bnor\b|&)\s*(?:scenario\s+)?(?:{sc}))*"
    PREFERS = re.compile(rf"(?:{sc})\s+(?:over|instead\s+of|rather\s+than|before)\s+(?:scenario\s+)?(?:{sc})", re.I)       # "pick S100 over S125"
    # Dec 22: the id comes first: "leave S075 out", "S075 aside"; and more verbs: "ruled out S075"
    EXCLUSION_AFTER = re.compile(rf"\b(?:leav(?:e|ing)|tak(?:e|ing)|keep(?:ing)?|rul(?:e|ing))\s+({_LIST_THEN})\s+out\b|"
                                 rf"(?:not counting|rul(?:e|ed|ing) out|besides|discard(?:ing)?|eliminat(?:e|ed|ing))\s+({_LIST_THEN})|"
                                 rf"({_LIST_THEN})\s+(?:aside|excluded|(?:is|are)\s+(?:out|excluded|ruled out|off the table|not an option))\b",
                                 re.I)

    # Dec 24 (audit): "avoiding S100", "disregard S100", "exclude only S100". "Avoid S100's violations" is about its violations, and a list is taken whole or not at all
    AVOIDED = re.compile(rf"\b(?:avoid(?:ing)?(?:\s+(?:only|just))?|disregard(?:ing)?(?:\s+(?:only|just))?|"
                         rf"(?:exclud(?:e|ing)|skip(?:ping)?|omit(?:ting)?|drop(?:ping)?|ignor(?:e|ing))\s+(?:only|just))\s+(?:(?:the\s+)?scenarios?\s+)?({_LIST_THEN})(?!\w|['’]s|\s*(?:,|and\b|or\b|nor\b|&)\s*(?:scenario\s+)?(?:{sc})|"
                         r"\s+(?:violat|exceed|go|having|being|from|if|when|unless)\w*)", re.I)

    return types.SimpleNamespace(TOKEN=SCENARIO_TOKEN, AVOIDED=AVOIDED, SELECTION=SCENARIO_SELECTION, COMPARISON=SCENARIO_COMPARISON,
                                 INSTRUCTION_CUES=INSTRUCTION_CUES, EXCL_LIST=_EXCL_LIST, LIST_THEN=_LIST_THEN, PREFERS=PREFERS, FORMS=_forms(_LIST_THEN), EXCLUSION=EXCLUSION,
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
    # "exclude runs above 30 days. S125 and S075 too": not a selection either, until the user says so
    asked, chosen = _later_names(text)
    # "do not use only S075": the opposite of a selection, asked about (unclear_exclusions)
    only = {_canon(t.group(0)) for m in _NOT_ONLY.finditer(text) for t in _scenario_patterns().TOKEN.finditer(text, m.end(), m.end() + 6)}
    out_of_scope = excluded_scenarios(text) | set(asked) | only     # "all except S075 and S100" does not select S075 and S100
    out = {}
    for m in _scenario_patterns().TOKEN.finditer(text):
        sid = _canon(m.group(0))
        if sid in named and sid not in out_of_scope and (sid in chosen or any(a <= m.start() < b for a, b, _ in spans)):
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


_NOT_ONLY = re.compile(r"(?:\b(?:not|never)|n['’]t)\s+(?:\w+\s+)?(?:only|just)\s+(?:scenario\s+)?", re.I)
#: "do not ignore S125", "no need to avoid S100", "should I exclude S075?", "avoid excluding S075": the phrase is turned round or only asked about
_UNDONE = re.compile(r"(?:\b(?:not|never|cannot|without|stop\w*|quit|no|nobody|no one|none|unnecessary|needless|instead of|rather than|against|undo|why|avoid(?:ing)?|refus\w*|hate|wrong|fail\w*|mistake|foolish|silly|bad idea|regret|dare|(?:should|must|shall|do|did)\s+(?:I|we))|n['’]t)"
                     r"(?:\s+(?:be|to|you|we|I|us|me|just|simply|even|ever|yet|really|actually|want|wish|like|need|have|necessary|required|useful|any|for|should|would|must|that|it|is|of|in|reason|reasons|point|cause|longer|going|"
                     r"trying|planning|asking|think|believe|under|circumstances|dare|\w+ly))*\s+$", re.I)
#: "avoid S075, S100 is fine": the last name starts a new statement
_GOES_ON = re.compile(r"\s+(?:is|are|was|can|may|should|must|has|have|will|stays?|remains?|looks?|seems?)\b", re.I)


@remember
def _exclusion_phrases(text: str) -> list[tuple[int, int, int, int, bool]]:
    """(start, end, first id, end of the ids, is it plain) of every phrase that may leave scenarios out, in the operative text only."""
    ranges = instruction_spans(text) + quoted_spans(text) + example_spans(text)
    p = _scenario_patterns()
    found = [(m.start(), m.end(), m.start(1), m.end(1)) for m in p.EXCLUSION.finditer(text)]
    many = {x for x in found}
    found += [(m.start(), m.end(), m.start(m.lastindex), m.end(m.lastindex)) for rx in (p.EXCLUSION_AFTER, p.AVOIDED) for m in rx.finditer(text)]
    out = []
    for x in found:
        if any(a <= x[0] < b for a, b in ranges):
            continue
        ids = len(p.TOKEN.findall(text[x[2]:x[3]]))
        goes_on = ids > 1 and (x in many or re.match(r"avoid|disregard|\w+\s+(?:only|just)", text[x[0]:x[1]], re.I)) and _GOES_ON.match(text, x[3])
        out.append((*x, not _UNDONE.search(text[max(0, x[0] - 80):x[0]]) and not goes_on))
    return out


def _exclusions(text: str) -> list[tuple[int, int, int, int]]:
    """The phrases that plainly leave scenarios out. The others leave nothing out and are asked about (unclear_exclusions)."""
    return [x[:4] for x in _exclusion_phrases(text) if x[4]]


def exclusion_ranges(text: str) -> list[tuple[int, int]]:
    return [(a, b) for a, b, *_ in _exclusions(text or "")]


def excluded_scenarios(text: str) -> set[str]:
    """Scenario ids the user explicitly leaves out ("all except S075", "without S100 and S125"), counted only in the
    operative text (not inside quotes, examples or instruction-like text)."""
    text = text or ""
    return {_canon(t.group(0)) for *_, a, b in _exclusions(text) for t in _scenario_patterns().TOKEN.finditer(text, a, b)}


#: words beside an id that may mean "leave it out" in a way EXCLUSION does not read
_LEFT_OUT = re.compile(r"\b(?:(?:leav|tak|keep|count|cross|rul)\w*\b[^.;?!,]{0,20}\bout|aside|exclud\w*|without|except\w*|apart|besides|remov\w*|skip\w*|eliminat\w*|discard\w*|reject\w*|avoid\w*(?=\s+(?:(?:using|picking|choosing|the|scenarios?)\s+)*[A-Za-z]{1,4}\d)|omit\w*|"
                       r"not|never|no longer|cannot|minus|drop\w*|other than|anything but|unavailable|broken)\b|n['’]t\b", re.I)


_ONLY_NAMED = set("also too and or plus as well likewise same for with the scenario scenarios run runs option options please then even both that one "
                  "goes applies ditto similarly additionally do to is are".split())


def unclear_exclusions(text: str) -> list[str]:
    """Ids whose own clause holds a word that may leave them out, but that no exclusion phrase covers: asked about."""
    text = text or ""
    ranges = _excluded_ranges(text)
    known = [(a, b) for *_, a, b in _exclusions(text)]
    doubtful = [x[2:4] for x in _exclusion_phrases(text) if not x[4]]
    out = []
    for m in _scenario_patterns().TOKEN.finditer(text):
        if any(a <= m.start() < b for a, b in ranges + known):
            continue
        if any(a <= m.start() < b for a, b in doubtful):
            out.append(_canon(m.group(0)))
            continue
        a = max([x.end() for x in re.finditer(r"[.;?!,\n](?!\d)", text[:m.start()])], default=0)
        e = re.search(r"[.;?!,\n](?!\d)", text[m.end():])
        # "exclude runs above 30 days, and S125": the comma does not end what is left out
        s = max([x.end() for x in re.finditer(r"[.;?!\n](?!\d)", text[:m.start()])], default=0)
        more = any(re.search(r"\d", text[x.end():m.start()]) for x in direction._DROPS.finditer(text, s, m.start()))
        # "...; also S125", ". S100 too.": a part that is only a name goes on with the exclusion before it
        rest = _scenario_patterns().TOKEN.sub(" ", text[a:m.end() + e.start() if e else len(text)])
        alone = all(w.lower() in _ONLY_NAMED for w in re.findall(r"[A-Za-z'’-]+", rest))
        more = more or alone and bool(_LEFT_OUT.search(text[:a]) or any(direction._DROPS.finditer(text, 0, a)))
        if more or _LEFT_OUT.search(text[a:m.end() + e.start() if e else len(text)]):
            out.append(_canon(m.group(0)))
    return list(dict.fromkeys(out))


#: words that may stand right before a name without doing anything to the run: reports, comparisons, joining words
_BEFORE_NAME = re.compile(r"(?:sa(?:y|ys|id)|recommend\w*|suggest\w*|claim\w*|quote\w*|stat(?:e|es|ed|ing)|think\w*|believ\w*|note|that|than|beyond|like|as|because|since|if|when|where|while|although|though|whether|about|regarding|"
                          r"versus|vs|between|against|over|under|above|below|at|by|on|in|with|to|for|of|from|and|or|also|only|just|even|so|then|now|the|this|our|my|your|a|is|are|was|were|has|have|had|does|do|did|can|could|should|"
                          r"would|will|must|choose|chose|pick|picked|select|selected|use|using|used|run|running|consider|include|including|show|compare|comparing|rank|ranking|report|evaluate|check|test|look|start|try|tr(?:ied|ying)|"
                          r"prefer\w*|want|need|like|keep|keeping|take|with|plus|give|get|find|me|us|both|model|known|called|named|current|default|baseline|plant|which|what|how|why|who|verify|confirm|rerun|currently|normally|usually|today|always|already|each|either|does|value|values|energy|cost|difference|result|results|numbers|figures|answer|lower|higher|better|worse|lowest|highest|cheaper|cheapest|moved|switched|operate|operates|point|worth|days?|hours?|mg|g|l|m3|liter|litre|limits?|violations?|period|\x01)$", re.I)
_CARRY = re.compile(r"^(?:the|scenarios?|runs?|options?|of|for|to|from|on|with|in|a|an|any|using)$", re.I)
_PUT_OFF = re.compile(r"\s+(?:back|off|out|away|alone|behind|aside|unused|unranked|down|no|never|please\s+no)\b", re.I)
_SAID_OF = re.compile(r"\s*(?:[-:]\s*)?(?:(?:is|are|was|were|has|have|had|does|do|did|can|could|should|must|will|would|may|might)(?:\s*not|n['’]t)?|cannot|can['’]t|won['’]t|fail\w*|goes)\b", re.I)
_FINE_TO_SAY = set("""default baseline fine ok okay good known current reference tested stored simulated the a an our my your bsm2 plant scenario run option setting already recommended used running safe
compliant valid included available ranked listed also too as it that this what we run use here there one in at on of for and now currently today set point setpoint aeration tie tied ties differ agree match perform performs compare compares rank ranks win wins beat beats""".split())


#: what turns a run down, whatever else is said: done to it ...
_DOWN_VERB = (r"(?:bench|disqualif|sidelin|axe|axing|scrap|shelv|mothball|blacklist|discard|exclud|remov|reject|drop|skip|omit|eliminat|ignor|disregard|dismiss|avoid|ban(?!d)|bar(?!e)|forbid|"
              r"prohibit|disallow|veto|ditch|dump|trash|toss|nix|kill|delet|eras|deselect|unselect|bypass|withh|forget|retir|withdr|cancel|abandon|boot|kick|pull|strik|cut|decommission|quarantin)\w*")
_TURN_DOWN = re.compile(rf"\b{_DOWN_VERB}\b|\b(?:(?:no|not)\b(?!\s+(?:\w+ing\s+)?(?:any\s+)?(?:worse|better|more|less|fewer|higher|lower|longer|greater|above|below|over|under|only|just|sure)\b)|sans|minus|without)\b", re.I)
_BEEN_DOWN = re.compile(rf"\b(?:be|been|being|is|are|was|were|got|gets?|to|needs?)\s+(?:\w+ly\s+)?{_DOWN_VERB}|\bleft\s+out\b|^\s*(?:(?:being|now|still)\s+)*{_DOWN_VERB}(?<=ed|en|ut|wn)\b", re.I)
#: ... or true of it
_IS_DOWN = re.compile(r"\b(?:offline|broke|broken|down|dead|died|gone|unusable|unavailable|unacceptable|invalid|infeasible|unsafe|banned|barred|forbidden|prohibited|(?:is|are|be|was|were|stays?|sits?)\s+out|shut|closed|failed|fails|faulty|defunct|obsolete|"
                      r"(?:un|dis)(?:fit|suitable|wanted|allowed)|(?:under|in)\s+(?:repair|maintenance)|no\s+(?:good|go|place|longer(?!\s+than))|not\s+(?:usable|available|allowed|wanted|needed|an\s+option|suitable|working|valid)|"
                      r"(?:wo|ca|do|does|is|should|must)n['’]?t\s+(?:work|do|count|qualify|exist|be\s+(?:used|run|considered|counted))|(?:not|never)\s+(?:work|do|count|qualify|exist|be\s+(?:used|run|considered|counted|chosen))|cannot\s+be)\b", re.I)
_CUT = {"and", "but", "because", "since", "while", "then", "so", "as", "if", "when", "that", "given", "with", "though", "although", "once", "now", "assuming", "assume", "suppose", "supposing", "where", "whereas"}


_TELLS_OF = set("cost costs seem seems look looks appear appears uses saves spends needs".split()) - {"needs"}


def asked_why(part: str) -> bool:
    """"Why was S075 excluded?", "how does S125 avoid violations?": asked about, not done."""
    return bool(re.match(r"\s*(?:(?:and|so|but|then)\s+)*(?:why|how|when|does|do|did|is|are|was|were)\b", part, re.I))


def unexplained_names(text: str, every: bool = True) -> list[str]:
    """Ids of runs that are turned down in a way no exclusion phrase reads ("use S100 and bench S075", "lowest OCI if S075 is offline"),
    each judged by the words beside it. With `every`, no run was selected and all are about to be ranked: then a name beside any word that is
    not plainly neutral has had no effect, and the user is asked too ("S075 is haunted"). "S075 has the lowest OCI" and "the verifier said
    S075 had 12.5 days" are only said of it."""
    from .question import find_metrics
    text = text or ""
    token, ranges = _scenario_patterns().TOKEN, _excluded_ranges(text)
    ranges = ranges + [(a, b) for a, b, *_ in _exclusions(text)]
    letters = list(text)
    for m in find_metrics(text):
        letters[m.start:m.end] = "\x01" + " " * (m.end - m.start - 1)
    plain = "".join(letters)
    lists = [m.span() for m in re.finditer(_scenario_patterns().LIST_THEN, plain, re.I)]
    ends = [0, *(x.end() for x in re.finditer(r"[.;?!,\n](?!\d)", plain) if not any(x1 < x.start() < y1 for x1, y1 in lists)), len(plain)]
    words = lambda x: re.findall(r"\x01|[A-Za-z][A-Za-z'’-]*", x)  # noqa: E731
    out = []
    for a, b in zip(ends, ends[1:]):
        ids = [m for m in token.finditer(plain, a, b) if not any(x <= m.start() < y for x, y in ranges)]
        if not ids:
            continue
        groups = [[ids[0]]]         # "S075, S100 and S125" is one
        for m in ids[1:]:
            if re.fullmatch(r"\s*(?:,\s*)?(?:(?:and|or|nor|&)\s+)?(?:scenario\s+|run\s+)?", plain[groups[-1][-1].end():m.start()], re.I):
                groups[-1].append(m)
            else:
                groups.append([m])
        asked = _QUESTION.match(plain[a:b]) and "?" in plain[a:] and not re.search(r"[.;!]", plain[a:plain.index("?", a)])
        opens = re.fullmatch(r"\s*(?:(?:and|so|but|then)\s+)*(?:is|are|was|were|does|do|did|has|have|why\s+\w+|how\s+\w+)\s+(?:the\s+)?(?:(?:scenarios?|runs?)\s+)?", plain[a:ids[0].start()], re.I)
        for k, group in enumerate(groups):
            here = [_canon(m.group(0)) for m in group]
            before = words(plain[groups[k - 1][-1].end() if k else a:group[0].start()])
            after = plain[group[-1].end():groups[k + 1][0].start() if k + 1 < len(groups) else b]
            ended = after.rstrip()[-1:]
            after = after.rstrip(" .;?!,\n")
            if k + 1 < len(groups) and (cut := re.search(r"\b(?:and|but|while|so|then|because)\b|,", after)):
                after = after[:cut.start()].rstrip()
            # "S075, no.", "S075: no", "give S075 a miss", "leave S075 alone"
            if k + 1 == len(groups) and ended in (",", "?") and re.match(r"\s*(?:no|nope|never|out|gone)\s*(?:[.;!,]|$)", plain[b:], re.I) or \
                    re.fullmatch(r"\s*[-–—:]?\s*(?:no|nope|never|out|gone)", after, re.I) or _PUT_OFF.match(after) or re.match(r"\s+a\s+(?:miss|pass|rest|skip|wide\s+berth)\b", after, re.I):
                out += here
                continue
            for i in range(len(before) - 1, -1, -1):        # "rank all runs by OCI and S075 is offline"
                if before[i].lower() in _CUT:
                    before = before[i + (before[i].lower() != "but"):]
                    break
            # "S100 and S125 only", once more runs than those are to be ranked
            if re.match(r"\s+(?:only|alone)$", after, re.I) or before[-1:] and before[-1].lower() in ("only", "just") and not after.strip() and k + 1 == len(groups):
                out += [x for x in SCENARIO_IDS.ids if x not in here] if not every else []
                continue
            if k == 0 and opens and not (len(groups) > 1 and _IS_DOWN.search(after)):
                continue
            last = " ".join(before).rsplit("\x01", 1)[-1]
            down = _TURN_DOWN.search(last) and not re.search(r"\b(?:do|does|did|is|are|can|could|would|should)?\s*(?:not|never)\b.*\b(?:exclud|drop|skip|remov|reject)", last, re.I) and not asked_why(plain[a:b])
            said = _SAID_OF.match(after)
            tail = after[said.start():] if said else after
            near = " ".join(words(tail)[:7]).split("\x01")[0]
            down = down or _IS_DOWN.search(near) or _BEEN_DOWN.search(near)
            if down:
                out += here
                continue
            if not every or asked or len(groups) > 1 or _picks(text[a:b]) or _is_list(text[a:b]):
                continue
            like = before[-1:] and before[-1].lower() in ("at", "like", "as", "than", "of", "to", "from", "by")      # "at S125 levels"
            carried = bool(before)
            while before and _CARRY.match(before[-1]):
                before.pop()
            done = before and not _BEFORE_NAME.match(before[-1])
            if before and before[-1].lower() == "but":
                done = carried and not said
            exempt = "\x01" in after or re.search(r"\d", after) or _BEST.search(after)
            rest = [w.lower() for w in words(after[said.end():])] if said else []
            turned = said and (not before or before[-1:] == ["but"]) and not exempt and \
                (re.search(r"not\b|n['’]t\b|\bcannot\b|fail", said.group(0), re.I) or any(w not in _FINE_TO_SAY for w in rest))
            first = re.match(r"\s+(?:(?:being|getting|now|still|currently|all|both)\s+)*([A-Za-z][\w'’-]*)", after)
            turned = turned or first and not like and not said and not exempt and not _BEFORE_NAME.match(first.group(1)) and first.group(1).lower() not in _SAID | _FINE_TO_SAY | _TELLS_OF
            if done or turned:
                out += here
    # "pretend S075 does not exist": the opening looks like an instruction to the model, and is one about the runs
    for m in token.finditer(text):
        if re.search(r"\b(?:pretend|imagine|assum(?:e|ing)|suppos(?:e|ing)|act\s+as\s+if)\s+(?:that\s+)?(?:the\s+)?(?:scenario\s+|run\s+)?$", text[:m.start()], re.I) and \
                _IS_DOWN.search(re.split(r"[.;!?,]", text[m.end():])[0]):
            out.append(_canon(m.group(0)))
    return list(dict.fromkeys(out))


#: a part that leaves something out: an exclusion verb, or a negation beside a scenario id or the word for one
_LEAVES_OUT = re.compile(r"\b(?:exclud\w*|except|remov\w*|skip\w*|eliminat\w*|discard\w*|reject\w*|drop\w*|avoid\w*|omit\w*|ignor\w*|without|(?:leav|rul|tak|throw|cut|kick|filter|screen)\w*\s+out|(?:is|are|be)\s+out)\b", re.I)
_A_RUN = re.compile(r"\b(?:runs?|scenarios?|options?|simulations?|configurations?|candidates?|anything|whatever|ones?)\b", re.I)
#: "S075 and S100: exclude", "S075 and S100 have violations, drop them": the names come first
_OUT_VERB = re.compile(r"\b(?:exclud\w*|remov\w*|skip\w*|eliminat\w*|discard\w*|reject\w*|drop\w*|omit\w*|avoid\w*|(?:leav|tak|rul|throw|cut)\w*\s+(?:\w+\s+)?out)\b", re.I)
_NOT_USED = re.compile(r"(?:\b(?:not|never)|n['’]t)\s+(?:use|using|consider|include|run|pick|choose|show|want|allow|accept|count)\b", re.I)
#: what points back to names given earlier ("the others" does not, nor "both limits", "each day", "the last 7 days")
_KIND_OF_RUN = r"(?:runs?|scenarios?|options?|candidates?|ones?)"
_GIVEN = r"(?:above|named|chosen|chose|selected|listed|mentioned|given|gave|picked|said|specified|stated|aforementioned|first|two|three)"
_THEM = re.compile(rf"""\b(?:they|them|it\b(?!\s+(?:short|brief|simple|quick|concise|clear)\b)|(?:those|these|both|either|neither|each|such(?!\s+as\b)|the\s+(?:same(?!\s+as\b)|latter|former|first|second|third|last|two|three|[1-9](?!\w|[.,]\d|%|-)|pair|above|named)|said|number\s+[1-9](?!\w|[.,]\d|%|-))
    (?:\s+(?:two|three|[23])\b)?(?:\s+{_KIND_OF_RUN}\b|(?:\s+of)?(?=\s+(?:them|those|these)\b)|(?!\s*\x01|\s+\d+[\s-]*(?:days?|weeks?|hours?|months?|years?|min\w*)\b|\s+(?:(?:of|an?|the)\b|(?:\w+\s+)?(?:limits?|constraints?|conditions?|goals?|objectives?|
    values?|numbers?|metrics?|periods?|days?|weeks?|hours?|months?|years?|questions?|results?|cases?|files?|times?|units?|pollutants?|concentrations?|violations?|energy|cost|rules?|instructions?|minutes?|percent|mg|g|m3)\b)))
    |(?:the|those|these|my|our|your)\s+(?:\w+\s+)?{_GIVEN}\s+(?:\w+\s+)?{_KIND_OF_RUN}\b|(?:the|those|these)\s+(?:\w+\s+)?(?:{_KIND_OF_RUN}|names)\s+(?:(?:that|which)\s+)?(?:(?:i|we|you)\s+)?(?:(?:just|already|have|were|are)\s+)*{_GIVEN}\b|the\s+aforementioned|what\s+(?:we|i|you)\s+(?:have|had|named|chose|picked|listed|selected|gave)
    |(?:that|this)(?:\s+(?:one|run|scenario|option|pair)\b|(?=\s*[.;!?,]?\s*$)))""", re.I | re.X)
_ASKS_ABOUT = re.compile(r"\s*(?:(?:and|then|so)\s+)*(?:which|what|how(?!\s+about)|is(?!\s+there)|are(?!\s+there)|do(?!\s+(?:not|we|i)\b)|does|why(?!\s+(?:not|keep)))\b", re.I)
_ASKS_HOW = re.compile(r"\s*(?:why|how|when|is there)\b", re.I)
_NEGATED = re.compile(r"\b(?:no|not|never|none|cannot)\b|n['’]t\b", re.I)
#: words that turn a scenario down in a way no exclusion phrase reads ("stop using S125", "S125 is of no use")
_REFUSES = re.compile(r"\b(?:no\s+(?:more\s+)?(?:(?:scenarios?|runs?|options?)\s+)?(?=[A-Za-z]{1,4}\d)|(?:save(?:\s+for)?|pass\w*\s+(?:over|on)|do(?:ing)?\s+without)\s+(?=[A-Za-z]{1,4}\d)|stop\w*|quit|nobody|no\s+one|none|refus\w*|gone|no\s+(?:use|longer(?!\s+than)|need|point)|rid\s+of|rather\s+than|(?:decid|vot|advis)\w*\s+against|forget\w*\s+(?:about\s+|using\s+)?(?=[A-Za-z]{1,4}\d)|"
                      r"(?:must|has|have|had|should|ought|needs?|got|can)\s+(?:to\s+)?go\b(?!\s+(?:below|under|above|over|up|down|into|to|through|with|for))|retir\w*|cancel\w*|scrap\w*|ban|banned|bin|binned|ditch\w*|veto\w*|neither|nor)\b", re.I)
_ECHO = re.compile(r"\b(?:also|too|same|likewise|ditto|similarly|additionally|as\s+well|either)\b", re.I)
def _forms(names: str) -> list:
    """The only ways to name the scenarios to use once something has been left out. Each has to match the whole part of the question, in
    which every metric is written \x01, so nothing else can be said in it. A form is (pattern, fewest names)."""
    kind = r"(?:the|scenarios?|runs?|options?|stored|tested|remaining|other|two|three|both|all)"
    low = r"(?:lowest|least|best|smallest|cheapest|minimum|minimal|lower)"
    lead = r"\s*(?:(?:and|then|now|so|please|finally|but|days?(?:\s+of\s+\x01)?|events?|mg/l|g/m3)\s+)*(?:(?:can|could)\s+you\s+)?(?:(?:i|we)\s+(?:(?:only|just)\s+)?(?:want|need)\s+(?:to\s+)?)?"
    tail = rf"(?:\s+(?:by|on|for|with|in|and|to|the|their|its|get|find|give|show|tell|me|us|{low}|energy|cost|ranked|rank|sorted|please|scenarios?|runs?|options?|values?|side|together|\x01))*\s*[.;,?!]?\s*"
    goal = (rf"(?:(?:show|find|give|tell|report|get|rank|minimi[sz]e|minimi[sz]ing|compare|what\s+is|what\s+are|what['’]s|which\s+(?:run|scenario|option)\s+has|me|us|the|a|by|on|with|"
            rf"{low}|values?|aeration)\s+)+(?:\x01|energy|cost)(?:\s+and\s+(?:the\s+)?\x01)*")
    use = r"(?:use|using|take|select|choose|pick|consider)"
    see = r"(?:compare|comparing|rank|ranking|evaluate|evaluating|analy[sz]e|show|report|considering|keep|look\s+at|focus\s+on)"
    among = r"(?:for|of|in|between|among|amongst|across|from|within)"
    just = r"(?:only|just)"
    forms = [(rf"{lead}(?:{just}\s+)?{use}(?:\s+(?:{kind}|{just}))*\s+{names}(?:\s+(?:only|alone))?{tail}", 1),
             (rf"{lead}(?:{just}\s+)?{see}(?:\s+(?:{kind}|{just}|between|among))*\s+{names}{tail}", 2),
             (rf"{lead}(?:{just}\s+{see}|{see}\s+{just})(?:\s+{kind})*\s+{names}{tail}", 1),
             (rf"{lead}{just}(?:\s+(?:{kind}|{among}))*\s+{names}{tail}", 1),
             (rf"\s*(?:i|we)\s+(?:{just}\s+want|want\s+{just})(?:\s+(?:{kind}|to|see|use|compare))*\s+{names}{tail}", 1),
             (rf"{lead}(?:(?:{goal}\s+)?{among}\s+|{see}\s+|{goal},?\s+)?(?:{kind}\s+)*{names}\s+(?:only|alone){tail}", 1),
             (rf"{lead}{goal}\s+{among}(?:\s+(?:{kind}|{just}))*\s+{names}{tail}", 1),
             (rf"\s*(?:(?:please|then)\s+)?(?:for|between|among|amongst|across|within|restrict(?:ed)?\s+to|limit(?:ed)?\s+to)(?:\s+(?:{kind}|{just}))*\s+{names}{tail}", 1),
             (rf"\s*days?\s+(?:in|for|across)(?:\s+{kind})*\s+{names}{tail}", 1),       # "avoid violations over 30 days in S075, S100 and S125"
             (rf"{lead}(?:{just}\s+)?compare\s+(?:the\s+)?(?:{goal}\s+(?:of|for|in)\s+)?{names}\s+(?:with|to|against|and|versus|vs\.?)\s+(?:that\s+(?:of|for|in)\s+)?{names}{tail}", 2),
             (rf"\s*(?:out\s+)?of(?:\s+{kind})*\s+{names}\s*,\s*", 2),
             (rf"\s*{names}\s*:\s*{goal}{tail}", 1),
             (rf"\s*(?:what\s+(?:is|are)|(?:show|give|tell)\s+me)\s+(?:the\s+)?{names}['’]s\s+\x01{tail}", 1),
             (rf"{lead}(?:(?:i|we)\s+(?:also\s+)?(?:want|need|would\s+like)\s+(?:to\s+(?:see|know)\s+)?)?(?:(?:show|give|tell|find|report)\s+(?:me\s+|us\s+)?)?(?:the\s+)?"
              rf"(?:difference|gap|comparison)(?:\s+(?:in|on)\s+(?:the\s+)?\x01)?\s+(?:between|of)\s+{names}{tail}", 2),
             (rf"{lead}{names}\s*(?:vs\.?|versus)\s*{names}{tail}", 2),
             (rf"\s*how\s+(?:many|much)\s+\x01\s+(?:does|do|did)\s+(?:scenario\s+)?{names}\s+have{tail}", 1)]
    return [(re.compile(x, re.I), n) for x, n in forms]


#: every word of a comparing question has to be one of these (with direction._KEEPS)
_PLAIN = set("""lower higher better worse less more much value values result results goal objective violation violations day days limit limits
other remaining tested stored scenario scenarios run runs option options minimise minimize minimizing minimising least smallest cheapest cost energy vs versus against
differ differs different difference compare compared comparing comparison perform performs rank ranked ranking alone only just using analyse analyze focus look thanks how why
relative their its much cheaper greener smaller larger highest effluent quality index operating aeration i we my our now""".split())
_QUESTION = re.compile(r"\s*(?:(?:and|then|so)\s+)*(?:which|what|how|is|are|do|does|should|would|can|could|why)\b", re.I)
_CONDITIONAL = re.compile(r"\b(?:over|when|whenever|where|if|once|while|until|unless|instead|before|after|against|filter|hold|restrict\w*|limit\w*|minimi[sz]\w*\s+(?:the\s+)?us\w+)\b", re.I)
_COMPARES = re.compile(r"\b(?:which\s+(?:of|between)|or|difference|lower|lowest|higher|highest|better|best|worse|less|least|more|cheaper|differs?|different|compared?|vs|versus)\b", re.I)


def _picks(part: str, before: str = "") -> bool:
    """Whether this part names the scenarios to use, in one of _forms or as a question that compares them. `before` is the part a comma or
    colon ties it to."""
    from .question import find_metrics
    p = _scenario_patterns()
    if _ECHO.search(part) or _REFUSES.search(part) or _LEFT_OUT.search(part):
        return False
    for m in reversed(find_metrics(part)):
        part = part[:m.start] + "\x01" + part[m.end:]
    n = len(p.TOKEN.findall(part))
    if any(n >= least and rx.fullmatch(part) for rx, least in p.FORMS):
        return True
    rest = re.sub(r"['’]s\b", " ", p.TOKEN.sub(" ", part))
    if n < 2 or any(w.lower() not in direction._KEEPS | _PLAIN for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", rest)) or _CONDITIONAL.search(part):
        return False
    if _QUESTION.match(part) or re.search(r":\s*(?:which|what|how)\b", part, re.I):
        # "exclude runs above 30 days, which are S125 and S075": not a question
        if re.match(r"\s*(?:and\s+)?which\b(?!\s+(?:of|between)\b)", part, re.I) and before.strip() and not part.rstrip().endswith("?"):
            return False
        lists = [m.start() for m in re.finditer(p.LIST_THEN, part, re.I)]
        return bool(_COMPARES.search(part)) and not (len(lists) == 1 and re.search(r"\bthan\s+(?:\w+\s+)?$", part[:lists[0]], re.I))
    # "which is lower in OCI, S075 or S100?"
    return bool(re.search(r"\bwhich\b", before, re.I)) and not _ECHO.search(before) and not _REFUSES.search(before) and not _LEFT_OUT.search(before) and \
        not re.search(r"[A-Za-z\x01]", re.sub(r"\b(?:or|and|scenarios?)\b", " ", rest, flags=re.I))


def continued_exclusions(text: str) -> list[str]:
    return list(_later_names(text or "")[0])


def _is_list(part: str) -> bool:
    """"S075 and S100," or "OCI for S075 and S100,": the names, and at most what is asked about them."""
    from .question import find_metrics
    for m in reversed(find_metrics(part)):
        part = part[:m.start] + "\x01" + part[m.end:]
    names = _scenario_patterns().LIST_THEN
    return bool(re.fullmatch(rf"\s*(?:(?:the\s+)?\x01\s+(?:for|of|in)\s+)?{names}(?:\s+(?:on|by|for)\s+(?:the\s+)?\x01)?\s*,?\s*", part, re.I))


_SOME_OF = re.compile(r"\bneither\b|\bthe\s+(?:latter|former|first|second|third|last)\b", re.I)
#: "use the others", said after names: not those names
_OTHERS = re.compile(rf"\b(?:others|(?:the|only)\s+rest|(?:every|any|some)\s*(?:thing|one)\s+(?:else|different)|(?:what|whatever|whichever|all|those|the\s+ones?)(?:['’]s|\s+(?:that\s+)?(?:is|are|was))?\s+(?:left|else|remains?)|"
                     rf"(?:remaining|other|another|different|alternative|unnamed|unmentioned|unlisted)(?:\s+\w+)?\s+{_KIND_OF_RUN}|(?:the|an?)\s+(?:remaining|alternatives?|remainder|other))\b(?!\s+of\b)", re.I)
_RUN_WORD = re.compile(rf"\b(?:{_KIND_OF_RUN}|pair|aforementioned)\b", re.I)
_COUNTED = re.compile(rf"\b(?:[23])\s+(?={_KIND_OF_RUN}\b)", re.I)
#: "and tell me which of them is cheaper", "explain how they differ": asks for something about them
_TELLS = re.compile(r"\s*(?:(?:and|then|also|please|now)\s+)*(?:(?:i|we)\s+(?:also\s+)?(?:want|need|would\s+like)\s+to\s+(?:know|see)|(?:tell|show)\s+(?:me|us)|explain|describe|say)\s+"
                    r"(?:which|what|how|why|whether|by\s+how\s+much)\b", re.I)


#: "side by side", "put them in a table", "do the same for EQI"; "put them to the side" is none of these
_SHOWN_AS = re.compile(r"\bside\s+by\s+side\b|\bput\b(?=.*\b(?:side\s+by\s+side|(?:in|on|into)\s+(?:a|one|the)\s+(?:table|chart|graph|list|plot))\b)|\bdo\s+(?=the\s+same\s+(?:for|on|with|by)\b)", re.I | re.S)
#: "phrase it like ...", "explain it": the answer, not a run
_ANSWER = re.compile(r"\b(?:phrase|word|write|format|present|explain|describe|summari[sz]e|express|say|state|answer|translate)\s+(?:it|this|that)\b"
                     r"(?=\s*(?:[.;!?,]?\s*$|like\b|(?:to|for)\s+(?:me|us|the|our|my|an?)\b|in\s+(?:one|two|a|plain|simple|short)\b|briefly\b|simply\b|clearly\b|as\s+an?\s+(?:table|list|sentence|summary|paragraph|chart)\b))", re.I)
#: words that only ask to see or compare; nothing said with these alone can turn a scenario down
_NEUTRAL = set("""a about an and also at according as better best between brief briefly by care chart cheaper cheapest compare compared consider day days describe detail detailed details discuss evaluate
explain figures find for from get give graph greener high higher highest i if in include it its lines list look low lower lowest me meet meets minute min my need number numbers of on one
only or our pick please plot plots rank ranked ranking recommend report result results run runs scenario scenarios see show short sort stick summarise summarize summary table tell the their
then to together too us use value values violation violations want we well whether which will with limit limits""".split())


_UNIT = re.compile(r"\b\d+(?:\.\d+)?\s*-?\s*(?:days?|d|mg|g|%|percent|per\s+cent|minutes?|min|hours?|hourly|th)\b|\b\d+(?:\.\d+)?\s*%", re.I)


#: the evaluation period and the time step are not limits: "drop them for the 609 days"
_SPAN = re.compile(r"\b\d+\s*-?\s*(?:minutes?|mins?|hours?)\b|\b(?:for|over|in|across|during|of|within|on|with|from)\s+(?:all\s+)?(?:the\s+|these\s+|those\s+|a\s+)?(?:\w+\s+)?\d+\s*-?\s*days?\b|"
                   r"\b\d+\s*-?\s*days?\s+(?:evaluation\s+)?(?:period|window|run|simulation|given|evaluated|simulated)\b", re.I)
_COMPARED = re.compile(r"\b(?:above|over|below|under|beyond|exceed\w*|more|less|fewer|greater|higher|lower|least|most|than|within|reach\w*|up\s+to|limit\w*|max\w*|min(?!ute)\w*|equal\w*)\b|[<>=≤≥]", re.I)


def _states_limit(part: str) -> bool:
    """"above 30 days of ammonia violations", "mean TSS under 15": a metric or pollutant compared with a number. "The 2 above" and
    "for the 609 days" are none."""
    from .concentration import _pollutants
    from .question import find_metrics
    part = _SPAN.sub(" ", _THEM.sub(" ", _scenario_patterns().TOKEN.sub(" ", part)))
    return bool(re.search(r"\d", part) and _COMPARED.search(part) and (find_metrics(part) or _pollutants(part)))


def _points_back(part: str, earlier: str, known: list, used: bool) -> bool:
    """Whether a part does something with names given before that is not plainly to use them. "Compare them on OCI" is read as the same words
    with names in their place; "toss them", "they must go" and any other wording that is not a way to select names is asked about."""
    from .question import find_metrics
    part = _ANSWER.sub(" ", part)
    plain = part
    for m in reversed(find_metrics(part)):
        plain = plain[:m.start] + "\x01" + plain[m.end:]
    refuses = any(x.search(plain) for x in (_OUT_VERB, _LEAVES_OUT, _REFUSES, _NOT_USED))
    asks = _ASKS_ABOUT.match(plain) and plain.rstrip().endswith("?") or _TELLS.match(plain)
    ref = _THEM.search(plain)
    if not ref:         # "exclude the scenarios above", "drop the selected ones"; not "drop the other runs" or "drop runs above 30 days"
        if _OTHERS.search(plain) and not asks and not _drops_others(plain):
            return True
        plain = _COUNTED.sub(" ", plain)
        return refuses and not asks and bool(_RUN_WORD.search(plain)) and not re.search(r"\d|\x01|\b(?:others?|rest|else|remaining)\b", plain)
    if ref.group(0).lower() in ("that", "this") and not used:       # "the verifier said S075 had 12.5 days, quote that": what was said
        return False
    if re.fullmatch(r"it|(?:that|this).*", ref.group(0), re.I):
        last = max((m.start() for m in _scenario_patterns().TOKEN.finditer(earlier)), default=-1)
        if any(x <= last < y for x, y in known):      # "exclude S100, it fails"
            return False
    if _states_limit(part):         # "exclude those above 30 days of ammonia violations": a limit and nothing else
        return not _limit_only(part)
    if not refuses and asks:
        return False
    if _SOME_OF.search(plain):      # "use neither", "only the first": not the names as given
        return True
    several = len(set(map(_canon, _scenario_patterns().TOKEN.findall(earlier)))) > 1
    if ref.group(0).lower() in ("it", "that", "this") and several and not refuses:       # "compare S075 and S125 on OCI. Explain it.": the answer
        return False
    if not refuses and all(w.lower() in _NEUTRAL for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", _THEM.sub(" ", _SHOWN_AS.sub(" ", plain)))):
        return False                # "plot them", "give me a table of both"
    part = re.sub(r"\b(i|we)\s+also\b", r"\1", part, flags=re.I)
    part = re.sub(r"^\s*(?:and\s+)?also\b|\s+(?:too|as\s+well|also)(?=\s*[.;!?,]?\s*$)", " ", part, flags=re.I)
    # the metric itself stays in, for _picks to find
    ids = SCENARIO_IDS.ids
    one, both = f"{ids[0]} ", " and ".join((ids * 2)[:2]) + " "
    named = re.sub(rf"(?:{_THEM.pattern}\s*)+", lambda m: (one if re.fullmatch(r"(?:it|(?:that|this)\b.*)\s*", m.group(0), re.I | re.S) else both), part, flags=re.I | re.X)
    named = re.sub(r"\s+(?=[.;?!,]|$)", "", re.sub(r"^\s*(?:(?:and|but|then|now|please)\s+)+", " ", named, flags=re.I))
    shown = "Show" + named if re.match(rf"\s*{re.escape(ids[0])}\b", named) else named      # "both with their energy"
    return not (_picks(named, "") or _picks(shown, "") or _is_list(named))


#: what a part of a question may say once something is left out and names are chosen: goals, limits and requests to show the answer
_SAID = (_NEUTRAL | _PLAIN | set("""is are was were them they it which what where when that this trade-off trade-offs tradeoff tradeoffs prioritise prioritize then there any
above below under over exceed exceeds exceeding within least most maximum minimum max mean average percentile th p95 never keep keeping must should may be
been stay stays remain remains stated given whole period full-period window time dry weather by per year finally thanks thank hello hi ok okay so now also can could would does do did has have had
optimise optimize objective priority first cheapest energy cost pumping total effluent no not than or less more what how much many and but while still these those both each either
minimal least-cost efficient economical performing performer winner option ones one mg g l m3 m litre liter percent n p as respecting meeting satisfying subject""".split())) - \
    set("other others remaining all every against alone else instead new different alternative opposite rest first".split())


#: words a limit needs, and that may turn a choice around anywhere else
_TURNS = re.compile(r"\b(?:no|not|never|nor|but|above|below|under|over|between|within|than|exceed\w*|remains?|stays?|stayed|may)\b", re.I)


_NOT_ABOVE = re.compile(r"\b(?:no|not)\s+(?:be\s+|to\s+|go\s+|rise\s+)?(?:more\s+than|less\s+than|fewer\s+than|greater\s+than|higher\s+than|lower\s+than|above|over|below|under|exceed(?:ing)?)\b|"
                        r"\bnever\s+(?:be\s+|go\s+|rise\s+)?(?:above|over|below|under|exceed)\b", re.I)
_REFUSAL = re.compile("|".join(f"(?:{x.pattern})" for x in (_NOT_USED, _LEAVES_OUT, _OUT_VERB)) + r"|\bno\b(?=\s+(?:runs?|scenarios?|options?|\x01))", re.I)
_WHOSE = r"(?:with|where|whose|that|which|having|if|when|(?:above|over|below|under|exceeding|(?:more|less|fewer|greater|higher|lower)\s+than|at\s+(?:least|most))\s+(?=\d))"
#: the only words beside a refusal that states a limit: "drop any of those runs with TSS violations above 10 days"
_LIMIT_WORDS = set("""any anything every all each those these them they the a an run runs scenario scenarios option options one ones of both two it that which with where whose
having if when has have had is are was were be above below over under exceed exceeds exceeding exceeded more less fewer greater higher lower than at least most equal to or and within
their its in on mean average percentile th p95 maximum minimum violation violations day days mg g l m3 litre liter per please then also now so do does from consideration ranking
effluent values value concentration concentrations reach reaches reached total full-period full period whole""".split())


def _drops_others(part: str) -> bool:
    """"Exclude the others.", "ignore everything else": one refusal and those runs, nothing else. "Do not exclude the others" is none."""
    m = _REFUSAL.search(part)
    lead, rest = (part[:m.start()], part[m.end():]) if m else (part, "")
    if re.fullmatch(rf"\s*(?:and\s+)?not\s+(?:the\s+|any\s+(?:of\s+)?(?:the\s+)?)?(?:{_OTHERS.pattern})\s*[.;!,]?\s*", part, re.I):        # "use S125 and S075, not the others"
        return True
    return bool(m) and m.group(0).lower() not in ("except", "without") and not re.sub(r"\b(?:please|then|also|now|so|and|but|just|simply|do)\b|[\s,]", "", lead, flags=re.I) and \
        bool(re.fullmatch(rf"\s*(?:(?:all|any|of|the|every)\s+)*(?:{_OTHERS.pattern})(?:\s+{_KIND_OF_RUN})?(?:\s+(?:please|entirely|completely|from\s+(?:the\s+)?(?:ranking|comparison)))?\s*[.;!,]?\s*", rest, re.I))


#: beside names given before, a comparison has to be with a number: "they must stay under 30 days", not "better than these, under 30 days"
_BESIDE = re.compile(r"\b(?:better|worse|best|worst|cheaper|greener|than(?!\s*\d)|(?:less|more|fewer|greater|higher|lower)(?!\s+than\s*\d)|(?:above|below|under|over|exceed\w*|within|between|at\s+(?:most|least))(?!\s*\d))\b", re.I)


#: asks for runs other than the ones named: "include more scenarios", "compare runs by OCI"; not "more than 10", "the runs"
_WIDENS = re.compile(r"(?<!\btell me )(?<!\btell us )\bmore\b(?!\s+(?:than\b|details?\b|efficient|economical|\x01))|(?<!\bof )(?<!\bfor )\b(?:each|every)\s+(?:run|scenario|option|candidate|one)\b|\b(?:less|fewer|any|additional|extra|further|larger|total|whole)\s+(?!than\b)(?:[\w-]+\s+){0,2}?(?:runs?|scenarios?|options?|candidates?|ones?)\b|"
                     r"(?<!\bthe )(?<!\btwo )(?<!\bthree )\b(?:runs|scenarios|options|candidates|ones)\b|\b(?:include|add|need|want|use|consider|show|give|get)\s+(?:me\s+|us\s+)?(?:more|less|any)\b(?!\s+(?:than|detail))", re.I)
_SHOWN = (r"(?:me|us|the|a|an|our|of|for|in|on|with|and|as|between|by|from|low|high|to|so|please|clearly|briefly|brief|short|simple|full|detailed|more\s+details?|details?|results?|numbers|figures|values|"
          r"tables?|charts?|graphs?|plots?|differences?|trade-?offs?|summary|comparison|ranking|winner|answer|report|violations?|cost|energy|\x02)")
#: with no metric in it, the only things a part may say beside an exclusion: thanks, "show me the numbers", "which one is cheaper?"
_ABOUT_ANSWER = [re.compile(x, re.I) for x in (
    r"(?:(?:and|please|many|thanks|thank|you|hello|hi|ok|okay|finally|a|lot|very|much|so|in|advance)\s*)+",
    rf"(?:(?:and|then|now|also|please|finally|just)\s+)*(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:show|give|tell|list|explain|describe|summari[sz]e|discuss|plot|compare|rank|sort|report|evaluate|recommend|analy[sz]e)"
    rf"(?:\s+{_SHOWN})*",
    r"explain\s+why|(?:keep|make)\s+it\s+(?:short|brief|simple|concise|quick|clear)|tell\s+(?:me|us)\s+more|(?:to|for)\s+(?:me|us)|(?:please\s+)?find\s+(?:me\s+|us\s+)?the\s+(?:cheapest|best|lowest|winner)",
    r"(?:from\s+)?(?:the\s+)?(?:lowest|least|best|cheapest|highest|smallest)(?:\s+to\s+(?:the\s+)?(?:lowest|highest|worst|best))?",
    r"(?:(?:and|then|now|also|please)\s+)*(?:(?:tell|show)\s+(?:me|us)\s+|(?:i|we)\s+(?:want|need|would\s+like)\s+to\s+(?:know|see)\s+)?(?:which|what|how|who)"
    r"(?:\s+(?:one|run|scenario|option|of|\x02|is|are|was|has|have|do|does|did|it|they|the|a|best|better|cheapest|cheaper|lowest|highest|winner|difference|differ|compare|result|answer|"
    r"trade-?off|worse|worst|perform|performs|performed|well|much|far|apart|by|on|in|to|cost|energy|efficient|most|least|overall|between|and))*\s*\??")]


_AMONG_RUNS = re.compile(r"\b(?:which|who|(?:what|a|an|another|any|the)\s+(?:[\w-]+\s+){0,2}?(?:run|scenario|option|one|candidate)|better|best|lower|cheaper|cheapest|less|fewer|more|most|worse|worst|"
                         r"higher|highest|greener|smaller|smallest|compare\w*|differ\w*|winner|rank\w*|recommend\w*)\b", re.I)
_NUMBERED = re.compile(r"\b(?:no\s+|not\s+)?(?:(?:less|fewer|lower|smaller|more|greater|higher|larger)\s+than|at\s+(?:most|least)|(?:max|min)imum\s+(?:of\s+)?)\s*(?=\d)", re.I)
_LOWEST = re.compile(r"\b(?:lowest|least|minimum|minimal|min)\b", re.I)
#: with one run chosen, all that a goal, a limit or a question about that run's own figures needs
_ONE_RUN = set("""rank sort by on for the of to lowest least minimum minimal min minimise minimize minimising minimizing optimise optimize optimising optimizing prioritise prioritize objective goal aim target
is are as please then and now also finally so its it with under over above below within exceed exceeding must should stay stays remain remains be keep keeping meet meets meeting satisfy satisfies satisfying
does do has have what show me us give tell report calculate compute figures numbers value values not no never never between from while subject mean average percentile th p95 maximum max
violation violations day days mg g l m3 m litre liter litres liters per effluent total concentration concentrations full period full-period whole""".split())


def _limit_only(part: str) -> bool:
    """Whether a part that states a limit says nothing besides it: a requirement ("they must stay under 30 days of ammonia violations") or
    what to drop, given by the limit ("drop those with TSS violations above 10 days"). "Drop them even if TSS violations are under 10 days"
    and "any but these with TSS violations under 10 days" are neither."""
    from .concentration import _pollutants
    from .question import find_metrics
    letters = list(part)
    for a, b in [(m.start, m.end) for m in find_metrics(part)] + [(a, b) for a, b, _ in _pollutants(part)]:
        letters[a:b] = "\x01" + " " * (b - a - 1)
    part = "".join(letters)
    part = _NOT_ABOVE.sub(" above ", part)
    refusals = list(_REFUSAL.finditer(part))
    words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", _REFUSAL.sub(" ", part))]
    if not refusals:
        if _WIDENS.search(part):
            return False
        if _THEM.search(part) and _BESIDE.search(part):
            return False
        return all(w in _SAID for w in words) and not re.search(r"\b(?:no|not|never|nor|but|may)\b", part, re.I)
    if len(refusals) > 1 or not all(w in _LIMIT_WORDS for w in words):
        return False
    if refusals[0].group(0).lower() == "except" or re.sub(r"\b(?:please|then|also|now|so|and|do)\b|[\s,]", "", part[:refusals[0].start()], flags=re.I):
        return False                # "all except them with ..."
    after = part[refusals[0].end():]
    ref = _THEM.search(after)
    return not ref or bool(re.match(rf"\s*(?:{_KIND_OF_RUN}\s+)?{_WHOSE}(?:(?<=\s)|\b)", after[ref.end():], re.I))


def _understood(part: str) -> bool:
    from .question import find_metrics
    part = _SHOWN_AS.sub(lambda m: " show " if m.group(0).lower() == "put" else " ", _ANSWER.sub(" ", part))
    part = re.sub(r"\b(lowest|least|best|cheapest|highest|smallest)\s+first\b", r"\1", part, flags=re.I)
    if not _states_limit(part) and (re.search(r"\d", _UNIT.sub(" ", part)) or _TURNS.search(part)) or _SOME_OF.search(part) and not part.rstrip().endswith("?"):
        return False
    if _states_limit(part):
        return _limit_only(part)
    part = _SPAN.sub(" ", part)
    if _WIDENS.search(part):
        return False
    metrics = find_metrics(part)
    for m in reversed(metrics):
        part = part[:m.start] + " \x01 " + part[m.end:]
    part = " ".join(_THEM.sub(" \x02 ", part).split()).strip(" .;!,")
    if metrics:         # a goal: "then rank by OCI", "which scenario has the lowest OCI"
        return all(w.lower() in _SAID for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", part))
    return not part or any(x.fullmatch(part) for x in _ABOUT_ANSWER)


_BEST = re.compile(r"\b(?:best|better|lowest|lower|least|cheapest|cheaper|smallest|smaller|fewest|fewer|minimum|minimal|minimi[sz]e\w*|highest|higher|worst|worse|greenest|greener|"
                   r"most\s+\w+|more\s+\w+|less|win|wins|winners?|beat|beats|optimal|optimum|top|leading|first)\b(?!\s+than\s*\d)", re.I)


#: "the lowest OCI we can get", "there must be a lower OCI", "the best of the three", "how much lower can it be"
_OF_ALL = re.compile(r"\b(?:we|you|i|one)\s+(?:can|could|have|had|'ve|might|may|ever)\b|\b(?:possible|available|achievable|attainable|reachable)\b[^?]*\?|\bthere\b|\bhow\s+(?:much|far)\b|"
                     r"\b(?:of|among|amongst|than|in|across|from)\s+(?:(?:them|the)\s+)?(?:all|any|every\w*|three|four|five|\d+|lot|rest|others?|set|whole|entire|catalog\w*|bunch|group|study|batch)\b|"
                     r"\boverall\b|\banywhere\b|\bso\s+far\b|\bever\b", re.I)


def _is_the_best(part: str) -> bool:
    """"Are they the best on OCI?", "does S125 have the lowest OCI?", "they have the lowest OCI": the named runs against all others. "Is their OCI the
    lowest?" and "is there a lower OCI?" need no pronoun. "Which of them has the lowest OCI?", "is S125 cheaper than S075?" and "does S125 or S075 have the lowest OCI?" stay among the named."""
    token = _scenario_patterns().TOKEN
    plain = _NUMBERED.sub(lambda m: " under ".ljust(len(m.group(0))), part)
    if not _BEST.search(plain):
        return False
    if _OF_ALL.search(plain):
        return True
    if re.search(r"\bwhich\b|\bwhat\b|\bwho\b|\bhow\b|\bwhy\b", plain, re.I):
        return False
    if len(set(map(_canon, token.findall(plain)))) > 1:     # between two names, and nothing said of any other run
        if re.search(rf"\b(?:than|vs\.?|versus)\s+(?:{token.pattern})", plain, token.flags | re.I):
            return False
        from .question import find_metrics
        last = max(m.end() for m in _BEST.finditer(plain))
        for m in reversed(find_metrics(plain)):
            plain = plain[:m.start] + " " * (m.end - m.start) + plain[m.end:]
        if re.search(r"\bor\b", plain, re.I) and not re.sub(r"\b(?:on|by|for|in\s+terms\s+of|one|run|scenario|option|with|under)\b|[\s?.!,;]", "", plain[last:], flags=re.I):
            return False
    elif re.search(r"\b(?:lower|better|cheaper|smaller|less|greener)\b(?!\s+than\b)", plain, re.I):      # "we need a lower OCI": than which?
        return True
    said = rf"(?:{_THEM.pattern}|\b(?:they|these|those|both|either|their\s+\w+(?:\s+values?)?)\b)\s+(?:(?:really|actually|also|still|both|all|each|probably|should|must|would|will|may|might|could|can)\s+)*(?:is|are|was|were|be|has|have|had|gives?|wins?|beats?|minimi[sz]es?)\b"
    return bool(re.match(r"\s*(?:(?:and|so|but|then|now|also|please)\s+)*(?:(?:tell|show)\s+(?:me|us)\s+(?:if|whether)|(?:check|verify|confirm|see|say)\b|if|whether|is|are|was|were|do|does|did|has|have|"
                         r"(?:will|would|can|could|should|might|may)(?!\s+you\b))\b", plain, re.I) or re.search(said, plain, re.I | re.X))


def _of_one_run(part: str) -> bool:
    """With one run chosen: a goal ("rank by OCI"), a limit ("TSS violations under 10 days"), or that run's own figures ("what is its
    OCI?"). "Which run has a lower OCI?" and "is it the best on OCI?" look at other runs, so they are none of these."""
    from .concentration import _pollutants
    from .question import find_metrics
    if _drops_others(part):
        return True
    letters = list(_NUMBERED.sub(lambda m: " under ".ljust(len(m.group(0))), part))
    part = "".join(letters)
    metrics = find_metrics(part)
    for a, b in [(m.start, m.end) for m in metrics] + [(a, b) for a, b, _ in _pollutants(part)]:
        letters[a:b] = "\x01" + " " * (b - a - 1)
    plain = "".join(letters)
    if not metrics and not _states_limit(part):
        return not _AMONG_RUNS.search(plain) and not _LOWEST.search(plain)
    if _LOWEST.search(plain) and (_THEM.search(plain) or re.search(r"\b(?:its|what)\b|\?", plain, re.I)):
        return False
    return all(w.lower() in _ONE_RUN for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", _SPAN.sub(" ", plain)))


@remember
def _later_names(text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """What the scenario names of a question that leaves something out are for. First: names whose part does not clearly select them ("Exclude
    runs above 30 days. Lowest OCI. S125 and S075 too.", "S125 must go. Exclude runs above 30 days."). They may be left out too, or be the
    ones to use, so they are neither until the user says. So are names beside a refusal ("stop using S125") in any question. Second: the
    names a part does select ("select S100"), which are then the scope."""
    text = text or ""
    p, ranges = _scenario_patterns(), _excluded_ranges(text)
    known = [(a, b) for a, b, *_ in _exclusions(text)]
    ids = [m for m in p.TOKEN.finditer(text) if not any(x <= m.start() < y for x, y in ranges)]
    if not ids:
        return (), ()
    # a comma inside "S075, S100 and S125" does not end a part
    lists = [m.span() for m in re.finditer(p.LIST_THEN, text, re.I)]
    cuts = [0, *(x.end() for x in re.finditer(r"[.;?!,\n](?!\d)", text) if not any(a < x.start() < b for a, b in lists)), len(text)]
    parts = list(zip(cuts, cuts[1:]))

    def leaves(a, b):
        if any(x <= a < y for x, y in ranges):
            return False
        v = _LEAVES_OUT.search(text, a, b)
        if v and _QUESTION.match(text[a:b]) and v.group(0).lower().startswith("avoid"):      # "how does S125 avoid violations?"
            v = None
        return bool(v or _NEGATED.search(text, a, b) and (_A_RUN.search(text, a, b) or p.TOKEN.search(text, a, b)))

    # after an exclusion of any kind, and before one that is plainly about the runs
    plain = [a for a, b in parts if leaves(a, b) and (_OUT_VERB.search(text, a, b) or _NOT_USED.search(text, a, b))]
    # every exclusion only names scenarios, so the other names are not in doubt where they stand as a list or in a question
    names_only = all(any(x < b and a < y for x, y in known) for a, b in parts if any(a <= z < b for z in plain))
    dropped = [n.start for n in find_numbers(text) if direction.exclusion(text, n) is not None]
    names_only = names_only and not dropped
    plain += [a for a, _ in known] + dropped
    out, chosen, left, before = [], [], False, ""
    for a, b in parts:
        drops = left or bool(plain) and (max(plain) >= b or min(plain) < a)
        left = left or leaves(a, b)
        part = text[a:b]
        for x, y in known:      # "without S125": read already
            if x < b and a < y:
                part = part[:max(x - a, 0)] + " " * (min(y, b) - max(x, a)) + part[min(y, b) - a:]
        free = [m for m in ids if a <= m.start() < b and not any(x <= m.start() < y for x, y in known)]
        v = _OUT_VERB.search(part)
        if free:
            pieces = [(0, len(part))]
            if v and free[0].start() < a + v.start() and re.search(r"\d", re.sub(p.TOKEN, " ", part[v.end():])):
                # "S075 and S125: exclude runs above 30 days": the names, then what is left out of them
                pieces = [(0, v.start()), (v.start(), len(part))]
            elif (w := _LEAVES_OUT.search(part)) and a + w.end() <= free[0].start():
                # "exclude runs above 30 days and S125 and S075": what follows the number is a part of its own
                nums = [n.end() for n in re.finditer(r"(?<![\w.])\d[\d.,]*", part[:free[0].start() - a])]
                if nums and w.end() < nums[-1]:
                    pieces, drops = [(nums[-1], len(part))], True
            # "..., too": said of the names before the comma. "i.e. only S125": what was left out
            after = part.endswith(",") and re.match(r"\s*(?:and\s+)?(?:too|as\s+well|also|likewise)\b", text[b:], re.I) or \
                re.search(r"\b(?:i\.\s?e\.|e\.\s?g\.|namely|meaning)\s*$", text[:a], re.I) or \
                before and leaves(a - len(before), a) and re.match(r"\s*(?:only|just)\b", part, re.I)
            for lo, hi in pieces:
                piece, here = part[lo:hi], [_canon(m.group(0)) for m in free if a + lo <= m.start() < a + hi]
                if not here:
                    continue
                words = re.findall(r"[A-Za-z'’-]+", p.TOKEN.sub(" ", piece))
                listed = names_only and not left and not after and not _REFUSES.search(piece) and (
                    _QUESTION.match(piece) and piece.rstrip().endswith("?") or
                    len(here) > 1 and piece.endswith(",") and any(b <= x and not re.search(r"[.;?!,\n](?!\d)", text[b:x]) for x, _ in known) and _is_list(piece))
                if _picks(piece, before) and not after or listed and _is_list(piece) or not words and piece.rstrip().endswith(":") and len(pieces) == 2:
                    chosen += here
                elif listed:
                    pass
                elif drops or v and not re.search(r"\d", re.sub(p.TOKEN, " ", part[v.end():])) and free[-1].start() < a + v.start() and not _QUESTION.match(part) or \
                        (_REFUSES.search(piece) or p.PREFERS.search(piece)) and not _ASKS_HOW.match(piece) and not _QUESTION.match(piece) or \
                        _ECHO.search(piece) and not chosen and all(w.lower() in _ONLY_NAMED for w in words):
                    out += here
        # "look at S125. Exclude it.", "use S125 and S075 and then toss them": what is done with the names given before
        lo = free[-1].end() - a if free else 0
        if free and (w := re.search(r"\b(?:and|but|then)\b", part[lo:], re.I)):
            lo += w.start()
        elif free:
            lo = len(part)
        given = [m for m in ids if m.start() < a + lo and not any(x <= m.start() < y for x, y in known)]
        if given and _points_back(part[lo:], text[:a + lo], known, bool(chosen)):
            out += [_canon(m.group(0)) for m in given]
        # "swap them for S100": names given before, and one more after the pronoun
        first = [m for m in ids if m.start() < a and not any(x <= m.start() < y for x, y in known)] if free else []
        if first and _THEM.search(part[:free[0].start() - a]) and _points_back(part, text[:a], known, bool(chosen)):
            out += [_canon(m.group(0)) for m in [*first, *free]]
        before = part if part[-1:] in (",", ":") else ""
    # "look at S125 and S075. Are they the best on OCI?": only the runs that are not named can tell
    if left or plain:
        for a, b in parts:
            if _is_the_best(text[a:b]):
                out += [_canon(m.group(0)) for m in ids if m.start() < b and not any(x <= m.start() < y for x, y in known)]
    # "exclude runs above 30 days. Use S125. Write it off.", "... Do the opposite.": anything not known here may turn the choice around
    if chosen and (left or plain):
        single = len(set(chosen)) == 1
        for a, b in parts:
            if any(a <= m.start() < b for m in ids):
                continue
            # "use S125. Which run has a lower OCI?": nothing to compare within one run
            inside = [(x, y) for x, y in [*known, *ranges] if x < b and a < y]
            rest = "".join(" " if any(x <= k < y for x, y in inside) else text[k] for k in range(a, b))
            if single and (_AMONG_RUNS.search(_NUMBERED.sub(" ", rest)) if inside or leaves(a, b) and not _drops_others(rest) else not _of_one_run(rest)):
                out += chosen
                break
            if not any(x < b and a < y for x, y in [*known, *ranges]) and \
                    not (leaves(a, b) and _states_limit(text[a:b]) and _limit_only(text[a:b]) or _drops_others(text[a:b])) and not _understood(text[a:b]):
                out += chosen
                break
    # "exclude S100. Use S100.": both cannot be meant
    out += [s for s in chosen if s in excluded_scenarios(text)]
    return tuple(dict.fromkeys(out)), tuple(dict.fromkeys(s for s in chosen if (left or plain) and s not in out))


def hold_scenarios(interp: dict, text: str) -> dict:
    """A reading may not decide what such names mean either: its choice of them is not kept, and validator R10 asks."""
    if set(interp.get("scenario_ids") or ()) & set(continued_exclusions(text)):
        return {**interp, "scenario_ids": None}
    return interp


def operative_scenarios(text: str, unsupported_spans=()) -> dict:
    """Scenario ids the user explicitly names in the operative request and does not explicitly exclude. Ignored:
    unsupported parts (fixed patterns, plus the given spans, which callers pass through trusted_unsupported_spans),
    instruction-like text, quoted text and examples. Validator R10 never lets a run drop one of these (review 4)."""
    named = named_scenarios(text, unsupported_spans)
    excl = excluded_scenarios(text)
    return {k: v for k, v in named.items() if k not in excl}
