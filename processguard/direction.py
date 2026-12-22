"""Does a limit mean what its words say? Direction and unit of every limit read from the question (Dec 22, 2026).

"Ammonia violations must not go above 30 days" holds the words "above 30 days". Read without the "not", it selects exactly
the scenarios the user wanted to keep out. This module reads the words around a limit's number, for both readers:

- the comparison right before (or after) the number, and whether one negation turns it round;
- the unit written after the number, which must be the unit of the quantity the limit was put on.

A negation is applied only when every word between it and the comparison is on a short list (light verbs, the quantity,
units). Anything else is "unclear": the validator then asks, and nothing is computed. Nothing here guesses.
"""
from __future__ import annotations

import re

from .metrics import METRICS
from .numbers import FoundNumber, find_numbers

FLIP = {">": "<=", ">=": "<", "<": ">=", "<=": ">"}
UNCLEAR = "unclear"

_NEG = re.compile(r"\b(?:not|never|cannot|without|nor|neither|no|avoid\w*|prevent\w*|refus\w*|unable|fail(?:s|ed|ing)?(?=\s+to\b)|"
                  r"reject\w*|exclud\w*|rul(?:e|ed|es|ing)\s+out|eliminat\w*|discard\w*|forbid\w*|"
                  r"(?:ca|do|does|did|wo|should|must|is|are|would|could)nt)\b|n['’]t\b", re.I)
#: words after a limit that refuse it ("over 30 days is unacceptable")
_REFUSED = re.compile(r"\b(?:unacceptable|intolerable|too (?:much|many|high|long|low|few)|deal[- ]?breakers?|off the table|ruled out|"
                      r"out of the question|disqualif\w*|no[- ]go|a problem)\b", re.I)
#: negations that say nothing about a limit
_ASIDE = re.compile(r"\b(?:not (?:sure|certain|only|just)|(?:do not|don['’]?t) know|why not|why don['’]?t (?:we|you)|whether or not|"
                    r"(?:can['’]?t|cannot) (?:tell|decide|figure out|work out))\b", re.I)
#: where the reach of a negation ends: a sentence, a comma, a new statement
_STOP = re.compile(r"[.;:?!\n,](?!\d)|\b(?:but|while|whilst|which|what|whether|then|so|because|although|though)\b|"
                   r"\b(?:and|or)\s+(?=(?:\w+\s+){0,4}?(?:keeps?|stays?|is|are|has|must|should|holds?|picks?|with|uses|minimi[sz]\w*|rank\w*|"
                   r"choose|select)\b)", re.I)
CLAUSE_END = re.compile(r"[.;:?!\n,](?!\d)|\b(?:but|while|whilst|whereas|because|although|though)\b", re.I)
_SENTENCE = re.compile(r"[.;?!\n](?!\d)")
#: the only words that may stand between a negation and the comparison it turns round
_LIGHT = set("""
a an the any all of for in on at to by with that where it its there and or i we you us me our my be is are been being go goes going gone get gets getting
rise rises rising climb run runs running stay stays staying remain remains remaining reach reaches accept accepting tolerate allow allowing permit let letting
want allowed permitted have has having spend spending use uses using consume consuming keep keeps keeping hold holds see show put up ever
violate violates violating breach breaches violation violations exceedance exceedances day days d duration time total effluent modeled
scenario scenarios options runs anything value values level levels energy power kwh mg g m l per
""".split())


def comparison(text: str, num: FoundNumber) -> tuple[str, int] | None:
    """(operator, where the comparison's words start) for this number, before any negation; None when there is none."""
    from .interpret import COMPARATORS, _word_boundary_alts
    head = text[:num.start]
    best = None
    for rx, op in COMPARATORS:
        for m in re.finditer(rf"(?:{_word_boundary_alts(rx)})\s*(?:(?:a|about|of)\s+)?$", head, re.I):
            if best is None or m.start() < best[1]:     # "no more than" before "more than"
                best = (op, m.start())
        m = re.search(rf"(?:{_word_boundary_alts(rx)})\s*(?:(?:a|about|of)\s+)?$", head, re.I)
        if m and (best is None or m.start() < best[1]):
            best = (op, m.start())
    if best:
        return best
    m = re.match(r"\s*(?:days?|d\b|kWh/d|kWh per day|g/m3|mg/l)?\s*or (less|fewer|below|under|more|above|over)\b", text[num.end:], re.I)
    return (("<=" if m.group(1).lower() in ("less", "fewer", "below", "under") else ">="), num.start) if m else None


def _blank(text: str, ranges) -> str:
    for a, b in ranges:
        text = text[:a] + " " * (b - a) + text[b:]
    return text


def _clean(text: str) -> str:
    """The question without the negations that are about something else: "not sure", and scenarios left out by id."""
    from .interpret import exclusion_ranges
    return _blank(text, [m.span() for m in _ASIDE.finditer(text)] + exclusion_ranges(text))


def stated(text: str, num: FoundNumber, lower_is_better: bool = True) -> str | None:
    """The operator the question's words give this number: one of < <= > >=, UNCLEAR, or None when no comparison stands
    beside the number (then the words are no evidence either way)."""
    t = _clean(text)
    found = comparison(t, num)
    s0 = max([m.end() for m in _SENTENCE.finditer(t, 0, num.start)], default=0)
    s1 = next((m.start() for m in _SENTENCE.finditer(t, num.end)), len(t))
    if found is None:
        return None
    op, at = found
    # the "no" of an earlier limit ("no higher than 35 days and total nitrogen no higher than 25 days") is that limit's own
    for f in find_numbers(t):
        c = comparison(t, f) if f.end <= at else None
        if c and c[1] < f.start and _NEG.match(t, c[1]):
            t = _blank(t, [(c[1], f.start)])
    reach = max([m.end() for m in _STOP.finditer(t, s0, at)], default=s0)
    negs = list(_NEG.finditer(t, reach, at))
    tail = t[num.end:s1]
    if re.search(r"\b(?:is|are|would be|was)\s*(?:not|n['’]t)\b", 
                 re.split(r",|\b(?:if|where|when|with|and|but|while|unless|as|so|provided|given|assuming|although|except|for)\b", tail)[0], re.I) or _REFUSED.search(tail):
        return UNCLEAR
    if not negs:
        # "more than 30 violation days" is rarely what anyone wants: with a negation or refusal anywhere in its sentence
        # it is asked about
        doubt = op[0] == ">" and lower_is_better and (_NEG.search(t, s0, at) or _REFUSED.search(t, s0, at))
        return UNCLEAR if doubt else op
    if len(negs) > 1:
        return UNCLEAR
    between = [f for f in find_numbers(t) if negs[0].end() <= f.start and f.end <= at]
    if between:     # "must not exceed 30 days and total nitrogen under 60 days": the second is negated only if it is alike
        first = comparison(t, between[0])
        if first is None or first[1] < negs[0].start():
            return UNCLEAR
        if first[0][0] != op[0]:
            return op
    from .interpret import _metric_spans
    from .statistics import find_mentions
    gap = _blank(t, [(a, b) for a, b, *_ in _metric_spans(t)] 
                 + [(min(f.start, (comparison(t, f) or (0, f.start))[1]), f.end) for f in between]
                 + [(m.start, m.end) for m in find_mentions(t)])[negs[0].end():at]
    if any(w.lower() not in _LIGHT for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", gap)) or \
            re.match(r"\s*(?:scenarios?|runs?|options?)\b", gap, re.I) and negs[0].group(0).lower() == "no":
        return UNCLEAR
    return FLIP[op]


_UNIT = [(re.compile(r"\s*-?\s*(?:days?|d)\b(?!\s*/)", re.I), ("violation_days",)),
         (re.compile(r"\s*kWh\b", re.I), ("energy",)),
         (re.compile(r"\s*(?:mg\s*/\s*l|g\s*/\s*m(?:3|³))", re.I), ("concentration",))]


def unit_fits(text: str, end: int, metric: str) -> bool:
    """Is the unit written after the number (if any) the unit of this quantity? "4500 kWh/d" is not a limit on EQI."""
    kind = METRICS[metric].kind if metric in METRICS else None
    return next((kind in kinds for rx, kinds in _UNIT if rx.match(text, end)), True)


#: "must never exceed 4 mg/L" speaks of every moment; the data holds a mean and a 95th percentile, so it is asked about
_EVERY_MOMENT = re.compile(r"\b(?:never|at any (?:time|point|moment)|at all times|always)\b|\bexceed(?:s|ed)?\b", re.I)


#: a question that asks which scenarios are above something
_ASKS_WHICH = re.compile(r"\b(?:which|what|who|any|are there|is there|list|show|find|how many|name|does|do|is|are)\b", re.I)


def problem(con: dict, text: str, goal: bool = False) -> tuple[str, str] | None:
    """(code, question) when a limit read from the text disagrees with the words it was read from; None when it agrees or
    the words give no evidence."""
    span = con.get("source_span") or ""
    if con.get("origin", "text") != "text" or not span or span not in text or con.get("metric") not in METRICS:
        return None
    from .question import find_metrics
    lower = METRICS[con["metric"]].direction == "lower"
    verdicts = []
    for i in (m.start() for m in re.finditer(re.escape(span), text)):
        for f in find_numbers(text):
            if not (i <= f.start and f.end <= i + len(span)) or f.value != float(con["value"]):
                continue
            if not unit_fits(text, f.end, con["metric"]):
                verdicts.append(("LIMIT_UNIT_MISMATCH", f'"{span}" was read as a limit on {METRICS[con["metric"]].label}, which is not '
                                 "in the unit you wrote, so it was not applied. Please set the limit in the structured builder."))
                continue
            # "keep ammonia below 5": 5 days of violation and 5 mg/L select different scenarios
            if con["metric"].startswith("viol_") and not re.search(r"violat|exceed|\bviol|\bdays?\b|\bevents?\b|\d\s*d\b|%|percent|hours?\b",
                                                                   text[max(0, f.start - 80):f.end + 40], re.I):
                verdicts.append(("LIMIT_UNIT_MISSING", f'"{span}" gives no unit: it could be days of violation or a concentration in '
                                 "mg/L, so it was not applied. Please set the limit in the structured builder."))
                continue
            # "lowest aeration energy with at most 35 ammonia violations": the number counts what is written after it
            of = re.match(r"\s*(?:days?\s+(?:of|with|for)\s+)?(?:the\s+)?", text[f.end:]).end() + f.end
            named = next((q for q in find_metrics(text) if q.start == of), None)
            if named and not con["metric"].endswith(named.comp or named.metric or ""):
                verdicts.append(("LIMIT_QUANTITY_MISMATCH", f'"{text[f.start:named.end]}": the number stands beside {named.phrase}, but it was '
                                 f"read as a limit on {METRICS[con['metric']].label}, so it was not applied. Please set the limit in the "
                                 "structured builder."))
                continue
            op = stated(text, f, lower)
            a = max([m.end() for m in _SENTENCE.finditer(text, 0, f.start)], default=0)
            if METRICS[con["metric"]].kind == "concentration" and _EVERY_MOMENT.search(text, a, f.start):
                verdicts.append(("LIMIT_EVERY_MOMENT", f'"{span}" reads as a limit at every moment. The data holds means and 95th '
                                 "percentiles over the whole period, so it was not applied. Please choose one in the structured "
                                 "builder."))
            # "above 30 days" on a quantity that is better low says what to keep out far more often than what to look for ("if
            # violations go above 30 days we are fined"). It is run only when the sentence asks which scenarios are above it
            elif op == UNCLEAR or (con["operator"] == ">" and lower and (goal or not _ASKS_WHICH.search(text, a, f.start))) or (op and op[0] != con["operator"][0]):
                verdicts.append(("LIMIT_DIRECTION", f'"{span}" can be read as a minimum or a maximum because of the wording around '
                                 "it, so it was not applied. Please set the limit in the structured builder."))
            else:
                verdicts.append(None)
    return verdicts[0] if verdicts and all(verdicts) else None
