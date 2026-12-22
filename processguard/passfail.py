"""What a sentence says about which scenarios pass and which fail, compared with the computed table (Dec 21, 2026,
red-team audit).

"S075 meets the limit" was checked, because it names a scenario. "No scenario meets the limit", "every scenario meets it"
and "only S125 meets it" say just as much, and were not. Here every pass or fail statement is read as three things:

- who: named scenarios, or a quantity of them (no, every, only, all but, two, the other ...);
- which limits: the ones it names, else all of the request's, with "both", "any", "neither", "one of";
- pass or fail, after its own negation.

The set of scenarios for which the predicate really holds is computed, and the statement is accepted only when it
describes that set. A statement whose subject cannot be read is refused.
"""
from __future__ import annotations

import re

from .binding import _same_quantity

PH = re.compile(r"\{\{[^{}]*\}\}")
_NOUN = r"(?:scenarios?|runs?|cases?|options?|ones?)"
_LIMIT = r"(?:constraints?|limits?|requirements?|conditions?|criteria|criterion|thresholds?)"
_VERB = re.compile(r"\b(?:(?P<p>meets?|met|meeting|satisf(?:y|ies|ied|ying)|pass(?:es|ed|ing)?|compl(?:y|ies)|feasible|"
                   r"(?:within|inside)(?=[^.;,]*\blimit))|"
                   r"(?P<f>fail(?:s|ed|ing)?|exceed(?:s|ed|ing)?|violat(?:e|es|ed|ing)|infeasible|(?:beyond|outside)(?=[^.;,]*\blimit)))\b", re.I)
_BLANK = re.compile(r"\bpass(?:es|ing)?\s*(?:/|or|and)\s*fail(?:s|ing|ures?)?\b(?:\s+(?:results?|assessments?|statements?|outcomes?))?|"
                    r"\bfeasible set\b|\b(?:passing|failing)\s+(?:limits?|results?)\b|"
                    r"\bwithin (?:the )?(?:materiality|evaluation window|tested|catalog|scope)\w*", re.I)
#: "the scenarios that satisfy your constraints are tied": says which scenarios are meant, not that they all do
_RESTRICT = re.compile(rf"\b{_NOUN}\s+(?:that|which|who)\s+(?:\w+\s+){{0,2}}$|\b(?:those|ones?)\s+(?:that|which)\s+$|\b(?:those|the|among|of)\s+$", re.I)
_VERB_WORD = r"(?:meets?|met|satisf\w+|pass\w*|fail\w*|exceed\w*|violat\w*|scenarios?|runs?|is|are|was|were)"
_LIM_Q = re.compile(rf"\b(?P<q>only|all|every|each|both|any|either|neither|no|none|one|two|three|a single|at least one|not all)\b"
                    rf"(?:\s+(?!{_VERB_WORD}\b)[\w()-]+){{0,9}}?\s+{_LIMIT}\b", re.I)
DENIES_LIMITS = re.compile(rf"\b(?:no|neither|none)\b(?:\s+(?!{_VERB_WORD}\b)[\w()-]+){{0,6}}?\s+{_LIMIT}\b", re.I)
_NEG = re.compile(r"\b(?:not|never|cannot|without)\b|n't\b", re.I)
_STRONG = re.compile(r";|:|\b(?:(?<!all )(?<!none )(?<!nothing )(?<!every one )but|while|whereas|although|though|because|however|yet|so)\b", re.I)
_WEAK = re.compile(r",|\band\b|\bor\b", re.I)
_N = {"one": 1, "a single": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
#: "S075 fails the limit, and so do the others", "S100 meets it while S075 does not": the verb is only implied
_IMPLIED = re.compile(r"(?:;|,|\b(?:and|but|while|whereas|although|though)\b)\s*(?P<body>(?:(?!;|,|\band\b\s+(?!\x01)|\bbut\b|\bwhile\b|\bwhereas\b).)*?"
                      r"(?:\b(?:so|as|neither|nor)\s+(?:do|does|did)\b[^;,]*|\b(?:do|does|did)(?P<not>\s+not|n't)?(?=\s*(?:[,;.]|$))))", re.I)
_KEYS = (("BD", r"(?<!\d)15-minute"), ("AC", r"(?<!\d)1-minute"), ("CD", r"\bpackage\b"), ("AB", r"\bMATLAB\b"))
_AFTER = re.compile(rf";|\b(?:but|while|whereas|although|though|because|however|despite|yet|so)\b|,?\s*\band\s+(?:no|none|nothing|its?|they|the\s+(?!others?|rest)"
                    r"[\w ]{2,30}?\s(?:is|are|was|were|ranks?))\b", re.I)
_QUANT = r"(?:only|sole|single|no|none|one|two|three|four|five|all|every|each)"
_CONFIG = re.compile(r"\bconfigurations\b|\btimesteps\b|\bonly (?:in|under|at|with)\b|"
                     r"\x03", re.I)
_FIELD = re.compile(r"\{\{\s*C\d+\.[A-D]\s*\}\}")
#: "none of the three scenarios", "all two": the number only says how many there are
_OF_N = re.compile(r"\b(none|neither|all|each|any|every one)(\s+of)?(\s+the)?(\s+(?:other\s+)?)(?:two|three|four|five|six|seven|eight)\b", re.I)
_ALL_CONFIGS = re.compile(r"\b(?:every|all|each|any)\b[^.;,]*\bconfigurations?\b", re.I)


class _Table:
    """passes[scenario][limit index], under the request's configuration or under all of them."""

    def __init__(self, claims, scenarios):
        self.rows = {s: {} for s in scenarios}
        self.every = {s: {} for s in scenarios}
        for c in claims:
            if c.type == "constraint_result" and c.scenario_id in self.rows:
                i = c.constraint["index"]
                self.rows[c.scenario_id][i] = c.constraint["pass"]
                self.every[c.scenario_id][i] = (c.sensitivity or {}).get("per_config_pass") or {}

    def holds(self, s, limits, positive, how, negated, keys) -> bool:
        """`keys`: the configurations the words name ("with package routing": C and D), or None for the request's own."""
        def base(i):
            per = [self.every[s][i][k] for k in keys or () if k in self.every[s][i]]
            if per:
                return all(v == positive for v in per)
            return self.rows[s][i] == positive
        got = [base(i) for i in limits]
        if isinstance(how, int):
            r = sum(got) == how
        elif how == "no":
            r = not any(got)
        elif how == "each" or (how is None and positive):
            r = all(got)
        else:                       # "any", or a failure with no quantity named: one failed limit is enough
            r = any(got)
        return r != negated


def _segments(text):
    """One piece of text for each pass or fail word: (text, verb match start and end in it, positive)."""
    verbs = list(_VERB.finditer(text))
    cuts = [0]
    for a, b in zip(verbs, verbs[1:]):
        gap = text[a.end():b.start()]
        strong = _STRONG.search(gap)
        weak = list(_WEAK.finditer(gap))
        own = [m for m in weak if re.match(r"\s*(?:\x01|no\b|none\b|every\b|each\b|all\b|only\b|both\b|the other|the rest|neither\b)", gap[m.end():])
               and not re.search(r"\x01\d+\x02\s*,?\s*$", gap[:m.start()])]
        cut = strong or (own[0] if own else weak[-1] if weak else None)
        cuts.append(a.end() + (cut.start() if cut else len(gap)))
    cuts.append(len(text))
    return [(text[i:j], v.start() - i, v.end() - i, bool(v.group("p"))) for i, j, v in zip(cuts, cuts[1:], verbs)]


def _who(seg, verb_at, ids, universe, before):
    """(list of tests on the set P of scenarios for which the predicate holds, scenarios named) or (None, names)."""
    names = lambda s: list(dict.fromkeys(ids[int(k)] for k in re.findall(r"\x01(\d+)\x02", s)))  # noqa: E731
    run = r"(?:\x01\d+\x02(?:\s*(?:,|and|or|&|,\s*and)\s*(?:scenario\s+)?)?)+"
    tests, U = [], set(universe)
    m = re.match(rf"\W*(?:of|among|between|out of)\s+(?:scenarios?\s+)?({run})", seg, re.I)
    if m:
        U = set(names(m.group(1)))
        seg = " " * m.end() + seg[m.end():]
    m = re.search(rf"\b(?:unlike|in contrast (?:to|with))\s+(?:scenario\s+)?({run})", seg, re.I)
    if m:
        out = set(names(m.group(1)))
        tests.append(lambda P: not out & P)
        seg = seg[:m.start()] + " " * (m.end() - m.start()) + seg[m.end():]
    seg = re.sub(rf"\b(?:than|compared (?:to|with)|versus|vs\.?)\s+(?:scenario\s+)?{run}", lambda m: " " * len(m.group(0)), seg, flags=re.I)
    named = names(seg)

    m = re.search(rf"\b(?P<q>all|every|each|no|none|nothing|any)\b[\w\s]*?\b(?:but|except(?: for)?|other than|apart from|besides)\s+(?:scenario\s+)?(?P<n>{run})", seg, re.I) \
        or re.search(rf"\b(?:except(?: for)?|apart from|other than)\s+(?:scenario\s+)?(?P<n>{run})", seg, re.I)
    if m:
        out, q = set(names(m.group("n"))), (m.groupdict().get("q") or "").lower()
        if not q:
            q = "no" if re.search(r"\b(?:no|none|nothing)\b", seg, re.I) else "all"
        return tests + [(lambda P: P & U == out) if q in ("no", "none", "nothing") else (lambda P: P & U == U - out)], named
    only = re.search(r"\b(?:only|just|solely|sole|single|alone|exclusively)\b", seg, re.I)
    q = lambda w: re.search(rf"\b(?:{w})\b", seg, re.I)  # noqa: E731
    count = re.search(rf"\b(?:(?P<b>at least|at most|more than|fewer than|exactly|only|just)\s+)?(?P<n>one|a single|two|three|four|five|six|seven|eight)\b"
                      rf"(?=\s+(?:of\b|(?:\w+\s+){{0,2}}{_NOUN}\b)|\s*$|\s+(?:{_VERB_WORD}|do|does|other)\b)", seg, re.I)
    others = re.search(r"\b(?:the\s+)?(?:others?|rest|remaining|remainder)\b", seg, re.I)
    if others:
        seen = set(named) or set(before)
        if not seen or not U - seen:
            return None, named
        neg = re.search(r"\b(?:neither|none|no)\b", seg, re.I)
        tests.append((lambda P: not (U - seen) & P) if neg else (lambda P: U - seen <= P))
        if count and _N[count.group("n").lower()] != len(U - seen):
            return None, named
        return tests, named
    if only and named:
        after = re.match(rf"\s*(?:scenario\s+)?({run})", seg[only.end():], re.I)
        mine = set(names(after.group(1))) if after else set(named)
        return tests + [lambda P: P & U == mine], named
    if only and re.search(rf"\bonly\s+{_NOUN}\b", seg, re.I) and before:
        return tests + [lambda P: P & U == set(before)], named
    if q(r"not (?:a single|one)"):
        return tests + [lambda P: not U & P], named
    if q(r"not (?:all|every|each)"):
        return tests + [lambda P: not U <= P], named
    if count:
        n, b = _N[count.group("n").lower()], (count.group("b") or "").lower()
        tests.append({"at least": lambda P: len(P & U) >= n, "at most": lambda P: len(P & U) <= n, "more than": lambda P: len(P & U) > n,
                      "fewer than": lambda P: len(P & U) < n}.get(b, lambda P: len(P & U) == n))
        if named:
            tests.append(lambda P: set(named) <= P)
        return tests, named
    if q("neither") and named:
        return tests + [lambda P: not set(named) & P], named
    if q("no|none|neither|nothing|nobody"):
        return tests + [lambda P: not U & P], named
    if q("most|(?:a|the) majority"):
        return tests + [lambda P: len(P & U) * 2 > len(U)], named
    if named:
        return tests + [lambda P: set(named) <= P], named
    if q("some|several|few|many|half|certain|various"):
        return None, named
    if q("both"):
        two = U if len(U) == 2 else set(before)
        return (tests + [lambda P: two <= P] if len(two) == 2 else None), named
    if q("all|every|each|always|everything|everyone|any|throughout"):
        return tests + [lambda P: U <= P], named
    return [], named


def problem(sentence, claims, constraints, scenarios, ids_rx, before=()) -> str | None:
    """What the sentence says wrongly about passing and failing, or None. `before`: the scenarios named last."""
    from .question import find_metrics
    ids = list(scenarios)
    others = [x for x in dict.fromkeys(ids_rx.findall(sentence)) if x not in ids]
    known = ids + others
    sentence = _FIELD.sub(lambda m: "\x03".ljust(len(m.group(0))), sentence)
    t = _BLANK.sub(lambda m: " " * len(m.group(0)), PH.sub(lambda m: " " * len(m.group(0)), sentence))
    t = ids_rx.sub(lambda m: f"\x01{known.index(m.group(0))}\x02", t)
    t = re.sub(r"\(([^()]*)\)", lambda m: f" {m.group(1)} " if "\x01" in m.group(1) else " ", t)
    t = _OF_N.sub(lambda m: "".join(x or "" for x in m.groups()) + " ", t)
    # "none of the scenarios - S075, S100 or S125 - meets it": the names only spell out who is meant
    t = re.sub(rf"(\b{_NOUN})\s*(?:\u2014|\u2013|\s-+\s|,)\s*(?:\x01\d+\x02[\s,]*(?:and|or)?\s*)+(?:\u2014|\u2013|\s-+\s|,(?=\s*(?:{_VERB_WORD})))", r"\1 ", t)
    implied = _IMPLIED.search(t)
    if implied and _VERB.search(t[:implied.start()]) and not _VERB.search(implied.group("body")):
        t = t[:implied.start()] + " ; " + t[implied.end():]
    else:
        implied = None
    table = _Table(claims, ids)
    last = None                     # (tests, limits, positive, how, negated, names) of the piece before
    for seg, a, b, positive in _segments(t):
        end = _AFTER.search(seg[b:])
        seg = seg[:b + end.start()] if end else seg     # what follows is another statement
        for m in reversed(list(_STRONG.finditer(seg[:a]))):     # and so is what comes before "so" or "because"
            if re.search(rf"\x01|\b{_NOUN}\b|\b{_QUANT}\b|\b(?:it|they)\b", seg[m.end():a], re.I):
                gone = [known[int(k)] for k in re.findall(r"\x01(\d+)\x02", seg[:m.start()])]
                before = gone[:1] if gone and re.match(r"\s*it\b", seg[m.end():], re.I) else gone or before
                seg = " " * m.end() + seg[m.end():]
                break
        if re.match(rf"\s+{_NOUN}\b", seg[b:]) and not re.search(r"\b(?:only|sole|single|no|one|two|three|four|five)\s+(?:\w+\s+)?$", seg[:a], re.I):
            continue                # "all feasible scenarios remain candidates": which ones are meant
        config, every = _CONFIG.search(seg), bool(_ALL_CONFIGS.search(seg))
        spoken = [set(k) for k, rx in _KEYS if re.search(rx, seg, re.I)]
        keys = "ABCD" if every else sorted(set.intersection(*spoken)) if spoken else None
        if keys == []:
            config = True           # one configuration set against another
        if _RESTRICT.search(seg[:a]) and not re.search(rf"\b{_QUANT}\s+(?:\w+\s+){{0,2}}?{_NOUN}\s+(?:that|which|who)\s+(?:\w+\s+){{0,2}}$|\b{_QUANT}\s+(?:that|which)\s+$", seg[:a], re.I) \
                or re.search(rf"\b(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?(?:\w+\s+)?{_NOUN}\s+(?:that|which)\s+$", seg[:a], re.I):
            continue
        if re.match(r"\s*\x01", seg[b:]) and not positive:
            continue                # "exceeds S100": a comparison, read by the ranking check
        if not constraints:
            if re.search(r"\bno\b[^;,]*\b(?:described|reported|called|said)\b", seg[:a], re.I):
                continue            # "no scenario is described as satisfying or failing any limit"
            if re.search(rf"\b(?:no|every|all|each|both|only)\b[\w\s]*{_NOUN}|\b(?:none|nothing)\b", seg[:a], re.I):
                return "a pass or fail statement, but the request set no limit"
            continue
        lim_q, how, only_limit = None, None, False
        for m in _LIM_Q.finditer(seg):
            lim_q = m.group("q").lower()
            how = {"any": "any", "either": "any", "at least one": "any", "neither": "no", "no": "no", "none": "no", "only": None}.get(lim_q, _N.get(lim_q, "each"))
            only_limit = lim_q == "only"
        # the word that counts limits does not count scenarios
        bare = _LIM_Q.sub(lambda m: " " * len(m.group("q")) + m.group(0)[len(m.group("q")):], seg)
        if lim_q == "two" and len(constraints) == 2:
            how = "each"
        some = re.search(rf"\b(?:an?|some)\s+(?:(?:selected|requested|chosen|checked)\s+)?(?:constraint|limit|requirement|condition)\b", seg[b:], re.I)
        if some:                    # "it still violates a selected constraint": whichever one
            how = "any"
        found = [f for f in find_metrics(re.sub(r"[\x01\x02]", " ", seg[b:] if some else seg)) if f.metric or f.comp]
        limits = [i for i, c in enumerate(constraints) if any(_same_quantity(f, c.metric) for f in found)]
        if not limits:
            if found and re.search(rf"\b{_LIMIT}\b", seg, re.I) and not lim_q and \
                    not re.search(rf"\b(?:your|the|these|those|selected|requested)\s+{_LIMIT}", seg, re.I):
                return "speaks of a limit the request did not check"
            limits = last[1] if last and re.search(r"\b(?:it|this|that|them)\b", seg, re.I) and not lim_q else list(range(len(constraints)))
        negated = bool(_NEG.search(re.sub(r"\bnot (?:all|every|each|only|a single|one)\b", " ", " ".join(bare[:a].split()[-5:]), flags=re.I)))
        not_all = re.search(r"\bnot (?:all|every|each)\b", seg[b:], re.I) and lim_q
        if not_all:
            negated = not negated
        if negated and re.search(rf"\bany\b(?:\s+of)?(?:\s+the)?(?:\s+\w+)?\s+{_NOUN}\b", bare, re.I):
            bare = re.sub(r"\bany\b", "no", bare, flags=re.I)        # "not met by any scenario"
            negated = False
        elif re.search(r"\bnever\b", bare[:a], re.I) and not re.search(r"\x01", bare):
            bare, negated = "no scenario " + bare, False
        tests, named = _who(bare, a, known, ids, before)
        if tests is None:
            return "a pass or fail statement whose subject cannot be read"
        if any(x not in ids for x in named):
            return "a pass or fail statement about a scenario that was not part of the question"
        if not tests:
            if last:
                tests = last[0] if not last[5] else [lambda P, mine=set(last[5]): mine <= P]
            elif before:
                mine = {x for x in before if x in ids}
                tests = [lambda P, mine=mine: mine <= P]
            else:
                tests = [lambda P: set(ids) <= P]       # "the ammonia limit is met": by all of them
        if config and not every:
            if named:
                last = (tests, limits, positive, how, negated, named)
                before = named
                continue            # one configuration against another: read by the per-configuration checks
            return "a pass or fail statement about configurations that names no scenario"
        P = {s for s in ids if limits and set(limits) <= set(table.rows[s]) and table.holds(s, limits, positive, how, negated, keys)}
        if not all(x(P) for x in tests):
            return "does not agree with the computed pass and fail results"
        if only_limit:
            rest = [i for i in range(len(constraints)) if i not in limits]
            if rest and any(table.rows[s][i] == positive for s in named for i in rest):
                return "does not agree with the computed pass and fail results"
        last, before = (tests, limits, positive, how, negated, named or last and last[5]), named or before
    if implied and last:
        tests, named = _who(implied.group("body"), 0, known, ids, before)
        _, limits, positive, how, negated, _ = last
        P = {s for s in ids if set(limits) <= set(table.rows[s])
             and table.holds(s, limits, positive, how, negated != bool(implied.group("not")), None)}
        if not tests or not all(x(P) for x in tests):
            return "does not agree with the computed pass and fail results"
    return None
