"""Shared question reading for lookups, rankings and exact scenario ids (focused sprint, Dec 21, 2026).

Applied by the validator to every interpretation, whichever reader produced it (the rules-only grammar or a model),
so both readers get the same verdict on these three points:

1. Exact scenario ids. A token written like one of the file's ids but not exactly one ("k100", "L1", "K0075",
   "LO3", "Q-135") is never mapped to an id. The question is asked back, and nothing is computed.
2. Lookups. Every metric the question names, in words the registry defines ("flow-weighted mean TKN", "methane
   production", "TSS violation events", "95th percentile ammonia"), is retrieved and shown with its value for each
   scenario. A named metric the file does not hold declines the whole request; no other metric is shown in its place.
3. Rankings. "Rank by", "which has the lowest", "fewest", "which wins on", "better on", "highest first" and the like
   rank the scenarios on the one metric the question names, lower is better, and the report states the direction and
   the order. When no metric, or more than one, can be read, a specific question is asked; nothing is guessed.

This module only reads the question. It never produces a value; every number still comes from the stored runs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import dataset_context
from .metrics import METRICS
from .remember import remember
from .scenario_ids import current as current_ids
from .statistics import COMPONENTS, P95_COMPONENTS, find_mentions

# ------------------------------------------------------------------------------------------------ metric phrases
_COMP = {cid: rx for rx, cid in COMPONENTS}
_COMP_ANY = "|".join(f"(?:{rx})" for rx, _ in COMPONENTS)
#: "SNH violation events", "Ntot violation days", "TSS exceedance percentage"
_VIOL_AFTER = re.compile(rf"(?P<comp>{_COMP_ANY})\s+(?:effluent\s+)?(?:limit\s+)?(?:violations?|exceedances?|viol\.?)"
                         r"(?:\s+(?P<kind>days?|time|duration|events?|periods?|episodes?|counts?|percentages?|percent|"
                         r"share|%))?", re.I)
#: "number of violation events for TSS", "violation days of ammonia"
_VIOL_BEFORE = re.compile(rf"(?:violations?|exceedances?)\s+(?P<kind>days?|time|duration|events?|periods?|episodes?|"
                          rf"percentages?|share)\s+(?:for|of|on|in)\s+(?:the\s+)?(?:effluent\s+)?(?P<comp>{_COMP_ANY})",
                          re.I)
#: "how many days was Q115 over the total nitrogen limit", "percentage of time above the ammonia limit"
_OVER_LIMIT = re.compile(rf"\b(?P<kind>days?|time|percentage of (?:the )?time|share of (?:the )?time)\b[^.;?!]{{0,40}}?"
                         rf"\b(?:over|above|exceed\w*|beyond)\s+(?:the\s+|its\s+)?(?:effluent\s+)?(?P<comp>{_COMP_ANY})"
                         r"\s+(?:limit|threshold)", re.I)
_KIND = [(r"day|time|duration", "viol_days_"), (r"event|period|episode|count", "viol_events_"),
         (r"percent|share|%", "viol_pct_")]

#: named metrics in words (case-insensitive), longest first
_NAMED = [
    (r"(?:combined |total )?(?:modeled )?aeration,? pumping,? and mixing (?:energy|electricity)|energy subtotal"
     r"|aeration\s*\+\s*pumping\s*\+\s*mixing(?: energy)?", "energy_subtotal_AE_PE_ME"),
    (r"effluent quality index|effluent quality|\bEQI\b", "EQI"),
    (r"operating cost index|operational cost index|\bOCI\b", "OCI"),
    (r"aeration (?:energy|electricity|power)", "AE"),
    (r"pumping (?:energy|electricity|power)", "PE"),
    (r"mixing (?:energy|electricity|power)", "ME"),
    (r"heating (?:energy|demand)", "HE"),
    (r"sludge production|sludge produced|sludge (?:mass|output)", "SP"),
    (r"methane production|methane produced|methane (?:output|yield)", "MP"),
    (r"external carbon(?: (?:addition|dosing|dose|use|usage|added|source))?|carbon (?:dosing|addition)", "EC"),
]
#: bare metric ids, written in capitals only ("me", "he" and "pe" are words)
_BARE = re.compile(r"(?<![A-Za-z0-9_])(?:AE|PE|ME|HE|SP|MP|EC)(?![A-Za-z0-9_])")


@dataclass(frozen=True)
class Found:
    start: int
    end: int
    metric: str | None   # None: a pollutant named with no statistic or count ("less ammonia")
    comp: str | None
    phrase: str


def _comp_id(word: str) -> str:
    for rx, cid in COMPONENTS:
        if re.search(rx, word, re.I):
            return cid
    return word


def _blank(text: str, ranges) -> str:
    for a, b in ranges:
        text = text[:a] + " " * (b - a) + text[b:]
    return text


def find_metrics(text: str, skip=()) -> list[Found]:
    """Metric phrases in the question, left to right, without overlaps. `skip` ranges are not read."""
    return _find_metrics(text or "", tuple(map(tuple, skip)))


@remember
def _find_metrics(text: str, skip: tuple) -> list[Found]:
    t = _blank(text or "", skip)
    out: list[Found] = []

    def free(a, b):
        return not any(f.start < b and a < f.end for f in out)

    def add(a, b, metric, comp):
        if free(a, b):
            out.append(Found(a, b, metric, comp, (text or "")[a:b]))

    for m in find_mentions(t):          # "flow-weighted mean TKN", "95th percentile of ammonia"
        if m.of_violations:
            continue
        mid = m.metric()
        if m.stat == "p95" and m.comp not in P95_COMPONENTS:
            mid = None
        # a statistic that is never stored (median, peak, ...) is declined elsewhere; its words are taken here so the
        # pollutant inside it is not read again as a bare mention
        add(m.start, m.end, mid if mid else "__declined__", m.comp)
    for rx in (_VIOL_AFTER, _VIOL_BEFORE, _OVER_LIMIT):
        for m in rx.finditer(t):
            kind = (m.group("kind") or "").lower()
            # no count word ("ammonia violations"): violation time in days, the product's documented reading
            pre = next((p for k, p in _KIND if kind and re.search(k, kind)), None) if kind else "viol_days_"
            comp = _comp_id(m.group("comp"))
            add(m.start(), m.end(), (pre + comp) if pre else None, comp)
    for rx, mid in _NAMED:
        for m in re.finditer(rx, t, re.I):
            add(m.start(), m.end(), mid, None)
    for m in _BARE.finditer(t):
        if re.search(r"\d\s*$", t[max(0, m.start() - 6):m.start()]) and m.group(0) == "PE":
            continue  # "50,000 PE" is a population equivalent
        add(m.start(), m.end(), m.group(0), None)
    for rx, cid in COMPONENTS:
        for m in re.finditer(rx, t, re.I):
            add(m.start(), m.end(), None, cid)
    out = [f for f in out if f.metric != "__declined__"]
    return sorted(out, key=lambda f: f.start)


def component_options(comp: str) -> list[str]:
    """The metrics of one pollutant that the active data holds, for a specific question."""
    cand = [f"viol_days_{comp}", f"viol_events_{comp}", f"viol_pct_{comp}", f"fw_mean_{comp}", f"p95_{comp}"]
    return [m for m in cand if m in METRICS and dataset_context.has_metric(m)]


# ------------------------------------------------------------------------------------------------ exact ids
_ID_LIKE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,4})[-_]?([0-9Oo]*[0-9][0-9Oo]*)(?![A-Za-z0-9])")
_NOT_IDS = {"P95", "P5", "P10", "P25", "P50", "P75", "P90", "P98", "P99", "NH4", "NH3", "NO3", "N2O", "BOD5", "CO2",
            "H2S", "CH4", "BSM1", "BSM2"}


@dataclass(frozen=True)
class IdIssue:
    token: str          # as written
    suggestion: str | None


def id_issues(text: str, skip=()) -> list[IdIssue]:
    """Tokens written like a scenario id of the active data but not exactly one: a different case, padding, a letter
    O for a zero, or a hyphen. Each is returned with the id it may mean (or None). Exact ids are not returned, and an
    upper-case id the data does not hold ("L02" asked of the K file) is left to the existing decline rule."""
    ids = current_ids()
    prefixes = {re.match(r"[A-Za-z]+", x).group(0).upper() for x in ids.ids}
    canon = {}
    for x in ids.ids:
        p, d = re.match(r"([A-Za-z]+)(\d+)", x).groups()
        canon[(p.upper(), int(d))] = x
    t = _blank(text or "", skip)
    out, seen = [], set()
    for m in _ID_LIKE.finditer(t):
        tok = (text or "")[m.start():m.end()]
        letters, digits = m.group(1), m.group(2)
        if tok in ids.ids or tok.upper() in _NOT_IDS:
            continue
        pre = None
        for k in range(len(letters), 0, -1):    # "LO3": prefix L, then a letter O written for a zero
            head, rest = letters[:k], letters[k:]
            if head.upper() in prefixes and all(ch in "Oo" for ch in rest):
                pre, digits = head, "0" * len(rest) + digits
                break
        if pre is None:
            continue
        num = digits.replace("O", "0").replace("o", "0")
        exact_shape = re.fullmatch(r"[A-Z]\d{2,3}", tok) is not None
        sug = canon.get((pre.upper(), int(num)))
        if exact_shape and sug is None:
            continue  # "L02" asked of the K file: an id the data does not hold, declined by the existing rule
        if tok in seen:
            continue
        seen.add(tok)
        out.append(IdIssue(tok, sug))
    return out


def id_clarification(issues: list[IdIssue]) -> dict:
    """One question for every inexact id: "Q0115 is not an ID in this dataset. Did you mean Q115?" The id it may mean
    is only offered; nothing runs until the user confirms an id in the structured builder."""
    ids = current_ids()
    parts = []
    for i in issues:
        if i.suggestion:
            parts.append(f"{i.token} is not an ID in this dataset. Did you mean {i.suggestion}?")
        else:
            parts.append(f"{i.token} is not an ID in this dataset, and no ID in it is a safe match.")
    return {"field": "form", "options": [], "source_span": issues[0].token,
            "question": " ".join(parts) + " Nothing was computed and no ID was substituted. The IDs in this data are "
                        f"{ids.listed_and}. Please confirm the ID you meant, or give the correct one, in the "
                        "structured builder.",
            "pending": {"kind": "scenario_id", "tokens": [i.token for i in issues],
                        "suggestions": [i.suggestion for i in issues]}}


# ------------------------------------------------------------------------------------------------ intent
_THAN = r"(?!\s+(?:than|or equal|\d))"
RANK_CUE = re.compile(
    r"\b(?:rank\w*|order(?:ed|ing)?|sort(?:ed)?|lowest|least|fewest|smallest|minimal|best|wins?|winning|winner|"
    r"top|leader)\b"
    rf"|\b(?:lower|less|fewer|smaller|better)\b{_THAN}"
    r"|(?<!\bat )(?<!\bmatters )(?<!\bmatter )\b(?:highest|most|largest|greatest|worst|maximal)\b(?!\s+(?:important|of all))"
    rf"|\b(?:higher|more|larger|greater|worse)\b{_THAN}", re.I)
HIGH = re.compile(r"(?<!\bat )(?<!\bmatters )(?<!\bmatter )\b(?:highest|most|largest|greatest|worst|maximal)\b(?!\s+(?:important|of all))|\b(?:higher|more|larger|greater|worse)"
                  rf"\b{_THAN}", re.I)
LOW = re.compile(rf"\b(?:lowest|least|fewest|smallest|minimal|best|wins?|winning|winner)\b|\b(?:lower|less|fewer|smaller|"
                 rf"better)\b{_THAN}", re.I)
HIGH_FIRST = re.compile(r"\b(?:highest|largest|most|worst|biggest)[- ](?:first|to (?:the )?(?:lowest|least|best|"
                        r"smallest))\b|\bdescending\b", re.I)
LOW_FIRST = re.compile(r"\b(?:lowest|smallest|least|fewest|best)[- ](?:first|to (?:the )?(?:highest|most|largest|worst))"
                       r"\b|\bascending\b", re.I)
LOOKUP_CUE = re.compile(
    r"\b(?:what(?:'s| is| are| was| were)?|how (?:many|much)|give|list|show|pull|need|report|tell|get|provide|"
    r"look ?up|values?|numbers?|figures?|each|every|per)\b", re.I)
GENERIC_OBJECTIVE_QUESTIONS = ("Which quantity should be ranked (lowest is best)?",
                               "Rankings are lowest-is-best. Which quantity should be ranked (lowest is best)?")


def _clause(text: str, pos: int) -> tuple[int, int]:
    a = max([0] + [i + 1 for i, ch in enumerate(text[:pos]) if ch in ".;?!\n"])
    b = min([len(text)] + [pos + i for i, ch in enumerate(text[pos:]) if ch in ".;?!\n"])
    return a, b


def display_order(text: str) -> str:
    t = text or ""
    if HIGH_FIRST.search(t):
        return "highest_first"
    lo, hi = bool(LOW.search(t)), bool(HIGH.search(t))
    if lo and hi and not LOW_FIRST.search(t):
        return "both"
    if hi and not lo:
        return "highest"
    return "lowest_first"


# ------------------------------------------------------------------------------------------------ the shared step
def augment(interp: dict, text: str) -> tuple[dict, list[dict]]:
    """Apply the three shared rules to one interpretation. Returns the updated interpretation and a list of findings
    (for the validator's report). Never removes a constraint, an unsupported item or a specific question; it can add
    a question, an unsupported item, an objective that the question names, looked-up metrics and the display order,
    and it can withdraw only the generic "which quantity should be ranked" question once the question names one."""
    from .completeness import _PLAIN
    from .interpret import instruction_spans, quoted_spans
    if not isinstance(interp, dict):
        return interp, []
    text = text or ""
    interp = dict(interp)
    clar = list(interp.get("clarifications") or [])
    unsupported = list(interp.get("unsupported") or [])
    notes: list[dict] = []
    skip = list(instruction_spans(text)) + list(quoted_spans(text))
    unsup_ranges = []
    for u in unsupported:
        sp = u.get("source_span") or ""
        if sp and sp in text and sp.strip() != text.strip()[:200]:
            i = text.index(sp)
            unsup_ranges.append((i, i + len(sp)))

    # 1. exact scenario ids, before anything is computed
    # (an id the user then chose in the structured builder is their confirmation, so it is not asked again)
    sel = interp.get("selection_origin")
    issues = id_issues(text, skip) if not (isinstance(sel, dict) and sel.get("scenario_ids") == "form") else []
    if issues:
        clar.append(id_clarification(issues))
        notes.append({"code": "ID_NOT_EXACT", "message": ", ".join(i.token for i in issues)})

    # Dec 22: "excluding S075" is a scope, on every interpretation path: the run covers the others
    from .interpret import excluded_scenarios
    ids = current_ids().ids
    if not interp.get("scenario_ids") and not (isinstance(sel, dict) and sel.get("scenario_ids") == "form"):
        rest = [i for i in ids if i not in excluded_scenarios(text)]
        if rest and len(rest) < len(ids):
            interp["scenario_ids"] = rest
            notes.append({"code": "SCENARIOS_LEFT_OUT", "message": ", ".join(i for i in ids if i not in rest)})

    # Dec 22: "the 1.25x aeration case" is a stored scenario by its label; calling it "not simulated" is wrong. The user confirms the id
    labels = {"0.75": "S075", "1": "S100", "1.0": "S100", "1.00": "S100", "1.25": "S125"}
    for u in list(unsupported):
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:x|×)\s*aeration", (u.get("source_span") or "").strip(), re.I)
        if m and u.get("code") == "UNSIMULATED_SETTING" and labels.get(m.group(1)) in ids:
            unsupported.remove(u)
            if not (isinstance(sel, dict) and sel.get("scenario_ids") == "form"):
                clar.append({"field": "form", "options": [], "source_span": u["source_span"], "pending": {"kind": "scenarios",
                             "named": [labels[m.group(1)]], "would_run": list(ids)},
                             "question": f'"{u["source_span"]}" is scenario {labels[m.group(1)]}. Please select it in the structured builder.'})
                notes.append({"code": "SCENARIO_BY_LABEL", "message": labels[m.group(1)]})

    # metrics the question names, outside instructions, quotes and parts already declined
    found = [f for f in find_metrics(text, skip) if not any(a <= f.start < b for a, b in unsup_ranges)]
    cons = interp.get("constraints") or []
    cons_ranges = []
    for c in cons:
        sp = c.get("source_span") or ""
        if sp and sp in text:
            i = text.index(sp)
            cons_ranges.append((i, i + len(sp)))
    free = [f for f in found if not any(a <= f.start < b or a < f.end <= b for a, b in cons_ranges)]
    obj = interp.get("objective")
    if isinstance(obj, dict) and obj.get("direction") == "maximize" and obj.get("metric") in METRICS \
            and METRICS[obj["metric"]].direction == "lower":
        # every ranked metric is lower-is-better: a reader's "maximize" ("which has the most ...") is ranked lowest
        # first and the report names the highest, with the direction stated (never a winner for the wrong direction)
        obj = interp["objective"] = {**obj, "direction": "minimize"}
        interp["_wants_highest"] = True

    # a named metric the data does not hold declines the whole request (never another metric in its place)
    missing = [f for f in found if f.metric and not dataset_context.has_metric(f.metric)]
    for f in missing:
        if not any((u.get("source_span") or "") == f.phrase for u in unsupported):
            unsupported.append({"code": "OUT_OF_DOMAIN", "source_span": f.phrase, "_src": "text_metric",
                                "explanation": dataset_context.missing_metric_explanation(f.metric)})
            notes.append({"code": "NAMED_METRIC_NOT_IN_DATA", "message": f.metric})
    held = [f for f in free if f.metric and dataset_context.has_metric(f.metric)]
    vague = [f for f in free if f.metric is None]

    # an energy word that is part of a metric the question names in full ("heating energy") is not ambiguous
    clar = [c for c in clar if not (c.get("field") == "energy_metric" and c.get("source_span")
                                    and any(c["source_span"] in f.phrase and c["source_span"] != f.phrase
                                            for f in held))]
    # a reader's goal read from a pollutant alone ("the least ammonia") is a guess when the data holds more than one
    # quantity for it: asked about instead
    if obj and obj.get("origin", "text") == "text" and obj.get("source_span"):
        fs = find_metrics(obj["source_span"])
        # the reader may quote only the start of the phrase ("fewer total nitrogen" of "... violation days"): the whole
        # phrase in the question decides
        i = text.find(obj["source_span"])
        whole = [f for f in found if f.start < i + len(obj["source_span"]) and i < f.end] if i >= 0 else []
        if whole and all(f.metric == obj.get("metric") for f in whole):
            fs = whole
            obj = interp["objective"] = {**obj, "source_span": text[i:max(f.end for f in whole)]}
        # Dec 22: "the lowest mean total nitrogen" names one stored quantity; a reader's other choice (violation days) is not it
        said = {f.metric for f in fs}
        if len(said) == 1 and None not in said and obj.get("metric") not in said and dataset_context.has_metric(next(iter(said))) \
                and METRICS[next(iter(said))].direction is not None:
            notes.append({"code": "GOAL_CORRECTED", "message": f"{obj.get('metric')} -> {next(iter(said))}"})
            obj = interp["objective"] = {**obj, "metric": next(iter(said))}
        if fs and all(f.metric is None for f in fs) and fs[0].comp and len(component_options(fs[0].comp)) > 1:
            opts = component_options(fs[0].comp)
            clar = [c for c in clar if c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS]
            clar.append({"field": "objective", "options": opts, "source_span": obj["source_span"],
                         "question": f'"{obj["source_span"]}" can mean more than one stored quantity. '
                                     "Which one should the scenarios be ranked on (lower is better)?",
                         "pending": {"kind": "objective"}})
            notes.append({"code": "RANK_COMPONENT_AMBIGUOUS", "message": fs[0].comp})
            interp["objective"] = obj = None

    # 2. rankings: each ranking word goes with the metric named next to it in its clause (after it, else just before
    # it). One metric: rank on it. Two or more: ask which comes first. A pollutant alone: ask which of its quantities.
    from .interpret import PRIORITY, VIOL
    limited = {c.get("metric") for c in cons}
    ordered = [p.span() for comp, rx in VIOL.items() if f"viol_days_{comp}" in limited
               and (interp.get("priority_order") or [None])[0] == f"viol_days_{comp}"
               for p in re.finditer(PRIORITY.format(m=rx), text, re.I)]
    rank_metric, rank_span, cue = None, None, None
    pairs = []
    blank = _blank(text, skip)
    energy_goals = [(i.start(), i.end()) for c in clar if c.get("field") == "energy_metric" and c.get("source_span")
                    and (c.get("pending") or {}).get("kind") == "objective"
                    for i in re.finditer(re.escape(c["source_span"]), text)]
    for m in RANK_CUE.finditer(blank):
        if any(a <= m.start() < b for a, b in cons_ranges):
            continue
        if any(a <= m.start() < b for a, b in ordered):
            continue        # "ammonia is my top priority" orders the limits; it is not a second goal
        a, b = _clause(text, m.start())
        after = [f for f in held + vague if a <= f.start < b and f.start >= m.end() and f.start - m.end() <= 60]
        before = [f for f in held + vague if a <= f.start and f.end <= m.start() and m.start() - f.end <= 40]
        near_before = [x for x in before if m.start() - x.end <= 25]
        if re.fullmatch(r"lower|less|fewer|smaller|better|higher|more|larger|greater|worse", m.group(0), re.I) \
                and near_before:   # "keep TN violations lower": the comparative goes with what precedes it
            f = max(near_before, key=lambda x: x.end)
        else:
            # "rank by microplastics removal" names its own quantity: when that is nothing in the data, the metric of the
            # words before it ("pumping energy no more than twelve or ...") is not the goal, and the part is asked about
            own = re.match(r"(?:rank|order|sort)", m.group(0), re.I) and re.match(r"(?:\s+\w+){0,3}?\s+by\b", blank[m.end():], re.I)
            if own and after:
                gap = blank[m.end():min(x.start for x in after)]
                after = after if all(w.lower() in _PLAIN for w in re.findall(r"[A-Za-z][A-Za-z'-]+", gap)) else []
            f = min(after, key=lambda x: x.start) if after else (max(before, key=lambda x: x.end) if before and not own else None)
        # "ammonia under the 2 mg/L permit limit at the lowest energy": the ranking word goes with the energy words, which
        # are already asked about. The pollutant before it belongs to its own condition and is not a second goal
        if f is not None and f.metric is None and f.end <= m.start() and any(
                a <= m.start() and m.end() <= b for a, b in energy_goals):
            f = None
        pairs.append((m, f))
        if re.match(r"rank|order|sort", m.group(0), re.I):
            # "rank them by EQI and by OCI": every quantity after a ranking verb, up to any lookup wording, is a goal
            stop = LOOKUP_CUE.search(blank, m.end(), b)
            for g in held:
                if g is not f and m.end() <= g.start < (stop.start() if stop else b):
                    pairs.append((m, g))
    # "I only care about operating cost. Which scenario is lowest?": the only quantity in the question is the one meant
    from .interpret import metric_phrase_spans
    # (both phrase finders are asked: "operating cost and EQI matter" names two, and then the user picks)
    only = held + [Found(a, b, mid, None, text[a:b]) for a, b, mid, fam in metric_phrase_spans(text)
                   if fam == "direct" and mid in METRICS and dataset_context.has_metric(mid)
                   and not any(f.start < b and a < f.end for f in held)]
    named_once = len({f.metric for f in only}) == 1 and not any(fam != "direct" for *_, fam in metric_phrase_spans(text))
    if pairs and all(f is None for _, f in pairs) and only and not vague and not cons \
            and all((u.get("source_span") or "").strip() == text.strip()[:200] for u in unsupported) \
            and all(METRICS[f.metric].direction is not None for f in only) and max(f.end for f in only) <= pairs[0][0].start() \
            and all(re.fullmatch(r"lowest|least|smallest|best|highest|most|largest|worst", m.group(0), re.I) for m, _ in pairs) \
            and not re.search(r"\b(?:not?|never|ignore|without|except|regardless|other than|besides)\b|n't\b", text[:max(f.end for f in only)], re.I):
        pairs = [(m, f) for m, _ in pairs for f in (only[:1] if named_once else only)]
        unsupported = []        # only "nothing could be read" was there, and now something is
    named = [(m, f) for m, f in pairs if f is not None and f.metric and METRICS[f.metric].direction is not None]
    distinct = list(dict.fromkeys(f.metric for _, f in named))
    vague_pairs = [(m, f) for m, f in pairs if f is not None and f.metric is None]
    has_specific = any(c.get("field") == "objective" and c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS
                       for c in clar)
    if pairs and not obj and not missing:
        if len(distinct) == 1 and not vague_pairs:
            cue, f = next((m, f) for m, f in named if f.metric == distinct[0])
            # the span covers every ranking word that goes with the metric ("the most SNH violation days, and which
            # has the fewest"), so no part of the question is left unread
            mine = [(m, g) for m, g in pairs if g is not None and g.metric == distinct[0]]
            lo = min(min(m.start(), g.start) for m, g in mine)
            hi = max(max(m.end(), g.end) for m, g in mine)
            rank_metric, rank_span = distinct[0], text[lo:hi]
        elif len(distinct) > 1 and not has_specific:
            clar = [c for c in clar if c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS]
            clar.append({"field": "objective", "options": distinct, "source_span": named[0][0].group(0),
                         "question": "The question names more than one quantity to rank on. Which one should come "
                                     "first (lower is better)?", "pending": {"kind": "objective"}})
            notes.append({"code": "RANK_METRIC_AMBIGUOUS", "message": ", ".join(distinct)})
        elif vague_pairs and not has_specific:
            f = vague_pairs[0][1]
            opts = component_options(f.comp)
            if len(opts) > 1 and not any(c.get("field", "").startswith("threshold:") for c in clar):
                clar = [c for c in clar if c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS]
                clar.append({"field": "objective", "options": opts, "source_span": f.phrase,
                             "question": f'"{f.phrase}" can mean more than one stored quantity. '
                                         "Which one should the scenarios be ranked on (lower is better)?",
                             "pending": {"kind": "objective"}})
                notes.append({"code": "RANK_COMPONENT_AMBIGUOUS", "message": f.comp})
    if rank_metric:
        clar = [c for c in clar if c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS]
        interp["objective"] = {"metric": rank_metric, "direction": "minimize", "source_span": rank_span,
                               "origin": "text"}
        interp["comparison_requested"] = True
        interp["display_order"] = display_order(text[_clause(text, cue.start())[0]:_clause(text, cue.start())[1]])
        notes.append({"code": "RANK_FROM_QUESTION", "message": f"{rank_metric} ({interp['display_order']})"})
    elif obj:
        a, b = _clause(text, text.find(obj.get("source_span") or "") if obj.get("source_span") in text else 0)
        interp["display_order"] = display_order(text[a:b])
        if interp.pop("_wants_highest", False) and interp["display_order"] == "lowest_first":
            interp["display_order"] = "highest"
    interp.pop("_wants_highest", None)

    # a choosing word with no quantity anywhere ("compare them and tell me which is best"): asked, never a bare table
    if not interp.get("objective") and not cons and not held and not vague and not missing and not has_specific \
            and not unsupported and re.search(r"\b(?:best|worst|winner|wins?|top)\b", blank, re.I) \
            and re.search(r"\b(?:scenarios?|runs?|options?|cases?|levels?|these|them|ones?)\b", blank, re.I) \
            and not any(c.get("field") in ("objective", "energy_metric") for c in clar):
        clar.append({"field": "objective", "options": [], "source_span": "",
                     "question": "Which quantity should decide which scenario is best (lower is better)? For example "
                                 "EQI, operating cost index, aeration energy or violation days.",
                     "pending": {"kind": "objective"}})
        notes.append({"code": "RANK_METRIC_MISSING", "message": "no quantity named"})

    # 3. lookups: every other metric the question names, with its value for each scenario
    objective = interp.get("objective") or {}
    # Dec 22: "compare S075 and S125 on methane production": a quantity outside the standard table is shown, not passed over
    from .planner import STANDARD_METRICS
    unusual = any(f.metric not in STANDARD_METRICS for f in held) and re.search(r"\bcompar\w*", blank, re.I)
    # "Methane production for S100 in kg CH4/d?": naming quantities and nothing to choose, limit or compare is a lookup
    # (only when nothing else is written: "S100 beats S125 on OCI, right?" is not one)
    rest = blank
    for f in held:
        rest = rest[:f.start] + " " * (f.end - f.start) + rest[f.end:]
    bare = not obj and not cons and not pairs and not vague and all(
        w.lower() in ("and", "for", "of", "in", "the", "term", "scenario", "scenarios", "kg", "ch", "d", "kwh", "day", "per", "g", "m", "mg", "l")
        for w in re.findall(r"[A-Za-z]+", re.sub(r"\b(?:" + "|".join(map(re.escape, ids)) + r")\b", " ", rest)))
    lookup = bool(held or vague) and (bool(LOOKUP_CUE.search(blank)) or bool(rank_metric) or bool(unusual) or (bare and bool(held)))
    # Dec 24 (audit): a pollutant listed with one that has a limit ("What scenario has the lowest OCI with ammonia or TSS violations
    # under 30 days?") belongs to that condition. It is limited or asked about, never only shown
    from .bindings import undecided_list
    listed = undecided_list(text, cons)
    alone = lambda f: not any(a < f.end and f.start < b for a, b in listed)  # noqa: E731
    extra = [f.metric for f in held if f.metric != objective.get("metric") and alone(f)]
    for f in filter(alone, vague):
        # a pollutant named with no statistic or count is shown with every quantity the data holds for it
        # (violation time, events, share, flow-weighted mean, 95th percentile): nothing is picked for the user
        extra += [m for m in component_options(f.comp) if m != objective.get("metric")]
    extra = list(dict.fromkeys(extra))
    if lookup and extra and not missing:
        interp["extra_metrics"] = list(dict.fromkeys(list(interp.get("extra_metrics") or []) + extra))
        interp["comparison_requested"] = True
        notes.append({"code": "LOOKUP_FROM_QUESTION", "message": ", ".join(interp["extra_metrics"])})
        # a pure lookup (no ranking or goal wording at all): a generic "which quantity should be ranked" question from a
        # reader that took the looked-up metric for a goal is withdrawn; the values are what was asked for
        if not pairs and not re.search(r"\bminimi[sz]\w*|\bobjective\b|\bgoal\b|\bcheapest\b|\bshortest\b", blank,
                                       re.I):
            clar = [c for c in clar if c.get("question") not in GENERIC_OBJECTIVE_QUESTIONS]
        # a reading that found nothing had declined the whole question as unreadable: it is readable now
        unsupported = [u for u in unsupported if (u.get("source_span") or "").strip() != text.strip()[:200]]
        from .interpret import continued_exclusions, operative_scenarios, selected_scenarios
        if not interp.get("scenario_ids") and not cons and not selected_scenarios(text):
            # the ids the user wrote, exactly, when no selection wording names a set (that set is enforced by R10,
            # so a reader that drops it is still asked about, never repaired here)
            named = [s for s in operative_scenarios(text) if s in text and s not in continued_exclusions(text)]   # exact ids only
            if named:
                interp["scenario_ids"] = named
    if rank_metric and (interp.get("objective") or {}).get("metric") == rank_metric:
        unsupported = [u for u in unsupported if (u.get("source_span") or "").strip() != text.strip()[:200]]
    interp["clarifications"] = clar
    interp["unsupported"] = unsupported
    return interp, notes
