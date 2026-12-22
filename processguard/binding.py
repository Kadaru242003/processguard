"""Which scenario and which quantity a sentence gives each value to (Dec 21, 2026, red-team audit).

An explanation never writes a number: it writes a placeholder, and code fills in the stored value. That makes every
number real, but not yet right: "S075 has an EQI of {{C11}}" shows a real number that belongs to S100. This module reads
what each placeholder is written beside and compares it with the claim it comes from. Position decides:

- a value followed by "for S075" belongs to S075, and that mention is then used up;
- a list of values goes with a list of as many scenarios (or quantities) before it, in order;
- any other value goes with the nearest scenario and quantity before it, else with the ones the sentence before it was
  about.

A value written beside another scenario, another quantity or another unit is refused. So is a scenario's value with no
scenario named anywhere before it.
"""
from __future__ import annotations

import re

from .metrics import METRICS

PH = re.compile(r"\{\{\s*(C\d+)(?:\.([A-Za-z_]+))?\s*\}\}")
_FILL = "\ufffc"            # stands for a placeholder, so positions stay the same
_AND = r"[\s,;/&]*(?:(?:and|or|vs\.?|versus|to|against|compared (?:to|with)|then)\s*)?"
_LIST = re.compile(_AND + r"\s*", re.I)
_NAME_LIST = re.compile(r"\s*(?:,|/|&|,?\s*\b(?:and|or|vs\.?|versus)\b)\s*(?:scenario\s+)?", re.I)
_SAME_THING = re.compile(r"[\s()]*(?:the|modeled)?[\s()]*", re.I)
_UNIT = r"(?:days?|d|kwh(?:/d| per day)?|percent|%|events?|g/m3|mg/l|kg\s*(?:pu|ch4|tss|cod)(?:/d(?:ay)?| per day))"
#: "{{C1}} for S075", "{{C1}} (S075)", "{{C1}} days of ammonia violation in S100"
_FOR_NAME = re.compile(rf"\s*(?:{_UNIT}\s*)?(?:\(\s*|(?:of\s+[\w\s()-]{{2,50}}?\s+)?\b(?:for|in|at|under|from|by|of|on)\s+)"
                       r"(?:(?:the|both|scenario|scenarios)\s+)*", re.I)
#: "{{C1}} of aeration energy", "{{C1}} on EQI"
_FOR_THING = re.compile(rf"\s*(?:{_UNIT}\s*)?(?:of|on|for|in)\s+(?:(?:the|modeled|total)\s+)*", re.I)
#: what comes after is what something is compared with, not what the sentence is about
_OBJECT = re.compile(r"\b(?:than|compared (?:to|with)|versus|vs\.?|against|over|ahead of|behind|from)\s+(?:the\s+)?(?:scenario\s+)?$", re.I)
_PRONOUN = re.compile(r"\W*(?:its?|this|that|their|they|these|both)\b", re.I)
_STOP = re.compile(r";|\b(?:while|whereas|but|although|though|because)\b", re.I)
#: how each registered unit may be written; a unit that is not listed must be written exactly as registered. Every unit in
#: METRICS is checked by tests/test_final_review.py.
_UNITS = {"d": r"d|days?", "kWh/d": r"kwh(?:/d| per day)?", "%": r"%|percent|per cent", "g/m3": r"g/m3|mg/l",
          **{f"kg {x}/d": rf"kg\s*{x}(?:/d(?:ay)?| per day)" for x in ("CH4", "TSS", "COD")}}
_UNIT_WORD = re.compile(r"\s*(d|days?|hours?|h|kwh(?:/d| per day)?|%|percent|per cent|g/m3|mg/l|"
                        r"kg(?:\s*(?:pu|ch4|tss|cod|bod5?|tkn|n|o2))?(?:/d(?:ay)?| per day)?|events?|times|"
                        r"(?:[kmgt]?wh|[mµ]?g|t|tons?|tonnes?|lbs?|m3|nm3|l|kg)(?:\s*(?:pu|ch4|tss|cod))?/(?:d(?:ay)?|h(?:our)?|l|m3|yr|year)|"
                        r"[mgt]?wh|tons?|tonnes?|lbs?|m3|nm3)(?![\w/])", re.I)
_OF_ONE = ("metric_value", "constraint_result", "unconstrained_concern", "sensitivity")
#: the words that say a value is a limit and not something a scenario did
_LIMIT_WORD = re.compile(r"\b(?:limits?|thresholds?|caps?|ceilings?|max(?:imum)?|min(?:imum)?|at (?:most|least)|allow(?:ed|s|ance)|"
                         r"permitted|constraints?|requirements?|targets?|criteri(?:on|a)|below|under|within|above|over|exceed\w*|"
                         r"no more than|up to|beyond)(?!\w)|[<>≤≥]", re.I)
#: "{{C1}} against {{C1.threshold}}": the observed value stands right before it
_AGAINST = re.compile(r"\s*(?:against|versus|vs\.?|compared (?:to|with))\s*(?:the\s*)?", re.I)
_PER_LIMIT = ("threshold", "label")         # the same for every scenario


def _family(metric: str) -> tuple[str, str]:
    m = re.fullmatch(r"(viol_days|viol_events|viol_pct|fw_mean|p95)_(\w+)", metric or "")
    return (m.group(1), m.group(2)) if m else (metric or "", "")


def _same_quantity(found, metric: str) -> bool:
    kind, comp = _family(metric)
    if found.metric is None:                    # only the component is named ("ammonia")
        return comp == found.comp
    k, c = _family(found.metric)
    # "ammonia violations" may be days, events or percent; a mean or a percentile is a different thing
    return c == comp and (k == kind or {k, kind} <= {"viol_days", "viol_events", "viol_pct"})


def _runs(items, text, sep):
    """Neighbours that `sep` joins."""
    out = []
    for it in items:
        if out and sep.fullmatch(text[out[-1][-1][1]:it[0]]):
            out[-1].append(it)
        else:
            out.append([it])
    return out


def _distinct(xs):
    return list(dict.fromkeys(xs))


def misplaced(sentence: str, claims: dict, ids_rx, before: dict, scenarios=()) -> tuple[str | None, dict]:
    """(what is wrong or None, what this sentence is about). `before`: the same for what came before it."""
    from .question import find_metrics
    values = [(m.start(), m.end(), claims.get(m.group(1)), m.group(2)) for m in PH.finditer(sentence)]
    text = PH.sub(lambda m: _FILL * len(m.group(0)), sentence).replace("energies", "energy  ")
    names = [(m.start(), m.end(), m.group(0)) for m in ids_rx.finditer(text)]
    # a ranking's placeholder shows a scenario, so it names one
    names = sorted(names + [(a, b, c.value) for a, b, c, fld in values if c is not None and c.type == "ranking" and not fld])
    things = [(f.start, f.end, f) for f in find_metrics(text)]
    said = _distinct(n[2] for n in names)
    # "S100 and S125 pass; S075 does not. Their ...": "their" is the first part's scenarios
    stop = _STOP.search(text)
    first = _distinct(n[2] for n in names if stop and n[0] < stop.start())
    group = first if len(first) > 1 else said
    about = {"names": said or before.get("names", []), "group": group if len(group) > 1 else before.get("group", []), "things": [t[2] for t in things] or before.get("things", [])}
    held = [v for v in values if v[2] is not None and (v[2].type == "difference" or v[2].type in _OF_ONE)
            and v[3] != "label" and not (v[2].type == "sensitivity" and not v[3])]
    used: set[int] = set()
    objects = {m[0] for m in names if _OBJECT.search(text[:m[0]])}

    def after(group, marks, rx, sep):
        """The names or quantities a list of values is followed by ("... for S075 and S100")."""
        later = [m for m in marks if m[0] >= group[-1][1]]
        if not later or not rx.fullmatch(text[group[-1][1]:later[0][0]]):
            return []
        run = _runs(later, text, sep)[0]
        # "{{C1}} for S075 and S100 at {{C11}}": the second name starts the next value's own words
        return run if len(run) == len(group) else run[:1]

    runs = _runs(held, text, _LIST)
    follows = [after(g, names, _FOR_NAME, _NAME_LIST) for g in runs]
    for f in follows:
        used |= {m[0] for m in f}

    def owners(g, follow):
        """The scenarios each value of the list is given to."""
        n, one_quantity = len(g), len({v[2].metric_id for v in g}) == 1
        if follow and len(follow) == n:
            return [[m[2]] for m in follow]
        if follow and n > 1:            # only the last value has its own name: "{{C2}}, compared to {{C12}} for S100"
            rest = [m for m in names if m[0] < g[0][0]] or before.get("names") or not one_quantity
            return (owners(g[:-1], []) if one_quantity and rest else [[follow[0][2]]] * (n - 1)) + [[follow[0][2]]]
        cut = max([m.end() for m in _STOP.finditer(text[:g[0][0]])] or [0])
        last_value = max([v[1] for v in values if v[1] <= g[0][0]] or [0])
        prior = [m for m in names if m[0] < g[0][0] and m[0] not in used]
        back = [m for m in prior if m[0] not in objects] or prior
        near = [m for m in prior if m[0] >= max(cut, last_value)] or [m for m in back if m[0] >= cut] or back
        if n > 1 and one_quantity and len({v[2].scenario_id for v in g}) > 1:
            order = _distinct(m[2] for m in reversed(near))[::-1]
            if len(order) >= n:
                return [[x] for x in order[-n:]]
            if len(order) == 1 and n == 2:      # "S100 needs less energy ({{C13}} versus {{C23}})"
                others = [x for x in (said if len(said) == 2 else scenarios) if x != order[0]]
                return [order, others if len(others) == 1 else []]
        if near:
            run = _distinct(m[2] for m in _runs(near, text, _NAME_LIST)[-1])
            return [run] * n
        earlier = before.get("names", []) if all(m[0] in used for m in names) else []
        if n > 1 and one_quantity and earlier:      # "Their pumping energies, {{C14}} and {{C24}}, are tied"
            earlier = before.get("group") or earlier
            return [[x] for x in earlier] if len(earlier) == n else \
                [None if v[2].scenario_id in earlier else earlier for v in g]
        if names and not earlier:       # the only names come later: "At {{C1}}, S075 ..."
            return [[next(m[2] for m in names if m[0] > g[-1][1] or m[0] in used)]] * n
        return [earlier] * n

    def subjects(g):
        """The quantities each value of the list is given to, or None when the words name none."""
        n = len(g)
        follow = after(g, things, _FOR_THING, _LIST)
        if follow:
            return [[m[2]] for m in follow] if len(follow) == n else [[follow[0][2]]] * n
        prior = [m for m in things if m[1] <= g[0][0]]
        last_value = max([v[1] for v in values if v[1] <= g[0][0]] or [0])
        near = [m for m in prior if m[0] >= last_value] or prior
        if not near:
            return [before.get("things") or None if not things else None] * n
        runs_ = _runs(near, text, _SAME_THING)
        if n > 1 and len({v[2].scenario_id for v in g}) == 1 and len({v[2].metric_id for v in g}) == n and len(runs_) >= n:
            return [[m[2] for m in r] for r in runs_[-n:]]
        return [[m[2] for m in runs_[-1]]] * n

    for a, b, c, fld in values:
        if fld == "threshold":
            lo = max([v[1] for v in values if v[1] <= a] or [0])
            hi = min([v[0] for v in values if v[0] >= b] or [len(text)])
            beside = any(v[1] == lo and v[2] is c and not v[3] for v in values) and _AGAINST.fullmatch(text[lo:a])
            if not beside and not _LIMIT_WORD.search(text[lo:hi]):
                return "the limit is written as an observed value", about

    for g, follow in zip(runs, follows):
        for (a, b, c, fld), who, what in zip(g, owners(g, follow), subjects(g)):
            if c.type == "difference":
                pair = {c.scenario_id, c.detail["minus"]}
                spoken = set(said) | (set(before.get("names", [])) if _PRONOUN.match(sentence) else set())
                if not pair <= spoken:
                    return f"the difference between {' and '.join(sorted(pair))} is given to {', '.join(sorted(spoken)) or 'no scenario'}", about
            elif fld not in _PER_LIMIT and who is not None:
                if not who:
                    return f"a value of {c.scenario_id} with no scenario named", about
                if c.scenario_id not in who or (len(who) > 1 and not _shared(c, fld, who, claims)):
                    return f"the value of {c.scenario_id} is given to {', '.join(who)}", about
            if what and c.metric_id in METRICS and not any(_same_quantity(x, c.metric_id) for x in what):
                return f"a value of {METRICS[c.metric_id].label} is given to {what[-1].phrase!r}", about
            unit = _UNIT_WORD.match(sentence[b:])
            if unit and not re.fullmatch(_UNITS.get(c.unit or "", re.escape(c.unit or "-")), unit.group(1), re.I):
                return f"a value in {c.unit} is given in {unit.group(1)!r}", about
    return None, about


def without_own_unit(sentence: str, claims: dict) -> str:
    """The sentence without a mass or energy unit that repeats the unit of the value right before it ("{{C1}} kg CH4/d").
    Such a unit says nothing new, but its letters and digits ("COD", the 4 of CH4) look like a quantity and a number."""
    out, last = [], 0
    for m in PH.finditer(sentence):
        c, u = claims.get(m.group(1)), _UNIT_WORD.match(sentence[m.end():])
        if c is not None and u and (c.unit or "").startswith(("kg", "kWh")) and \
                re.fullmatch(_UNITS.get(c.unit, re.escape(c.unit)), u.group(1), re.I):
            out.append(sentence[last:m.end()])
            last = m.end() + u.end()
    return "".join(out) + sentence[last:]


def _shared(claim, fld, who, claims) -> bool:
    """"S075 and S125 are at {{C1}}": true only when every scenario named has this value."""
    if fld:
        return False
    same = {c.scenario_id for c in claims.values() if c.type == claim.type and c.metric_id == claim.metric_id
            and c.rendered == claim.rendered and (c.constraint or {}).get("index") == (claim.constraint or {}).get("index")}
    return set(who) <= same
