"""Statements about several configurations, about sameness, change and ranges (Dec 22, 2026, live smoke test).

A live explanation said "The ammonia violation duration results are stable across the tested configurations for all three
scenarios". What was stable is the pass or fail result against the limit. The duration of S100 runs from 31.0 to 43.5 days.
The verifier compared the word "stable" with the pass and fail results and never asked what the sentence was about.

Here a sentence that speaks of sameness, change, sensitivity, a range, or of several configurations at once must be a
statement this module can read, with its subject, its scenarios and its configurations, and the stored values must confirm it:

- a quantity is the same only when its value, as displayed, is equal in every configuration the sentence covers;
- a pass or fail result is the same only when it is the same for every scenario and limit the sentence covers;
- a range must have the computed smallest and largest value at its ends;
- a ranking or comparison said of every configuration is recomputed in every configuration;
- a value shows one configuration. Written of several, it must be what each of them has, or the sentence must show the value of
  each, and beside the name of a configuration it must be the value of that one (`_bound`).

Anything else of this kind is refused, whatever its wording: words the closed vocabulary of scope.py does not know are refused
there, and the words it does know are checked here. A refused sentence costs a rewrite or fixed text, never a wrong answer.
"""
from __future__ import annotations

import re

from .claims import render
from .metrics import METRICS

CONFIGS = {"A": ("ref_1min", "1", "matlab"), "B": ("ref_15min", "15", "matlab"),
           "C": ("pkg_1min", "1", "package"), "D": ("pkg_15min", "15", "package")}
_PH = re.compile(r"\{\{\s*(C\d+)(?:\.([A-Za-z_]+))?\s*\}\}")
_NOT = re.compile(r"\b(?:no|not|never|none|nothing|neither|nor|without|cannot|hardly|barely|little|scarcely)\b|n['’]t\b", re.I)
_SAME = re.compile(r"\b(?:(?:un|in)stab(?:le|ly|ility)|stab(?:le|ly|ility)|same|unchanged|unchanging|constant\w*|consisten\w+|uniform\w*|identical\w*|comparable|"
                   r"similar\w*|equal\w*|invarian\w+|steady|steadily|robust(?:ly)?|insensitive|holds?(?=\s+(?:true\s+)?(?:across|in|for|at|under|everywhere)\b)|unaffected|independent\w*|regardless|irrespective)\b", re.I)
_CHANGE = re.compile(r"\b(?:chang(?:e|es|ed|ing)|differ(?:s|ed|ing|ent|ence|ences|ently)?|var(?:y|ies|ied|ying|iation|iations|iable)|depend(?:s|ed|ing|ent|ence)?|"
                     r"affect(?:s|ed|ing)?|sensitiv(?:e|ity|ities)|influenc\w+|shift(?:s|ed)?|move(?:s|d)?)\b", re.I)
_RANGE = re.compile(r"\brang(?:e|es|ed|ing)\b|\bspan(?:s|ned|ning)?\b", re.I)
_CONSISTENT_WITH = re.compile(r"\bconsistent(?:ly)?\s+with\b", re.I)
#: "..., and so is the duration", "..., as does the cost", "..., the duration likewise": the word is said of a second subject
_ELLIPSIS = re.compile(r"\b(?:so|as|nor|neither)\s+(?:is|are|was|were|do|does|has|have)\b|\b(?:likewise|too|also)\b(?=\W*(?:$|[,;.]))", re.I)
#: quantity words that may stand for a quantity the module cannot name ("and cost", "and the violation durations")
_LOOSE = re.compile(r"\b(?:durations?|days|time|costs?|energy|energies|quality|index|indices|concentrations?|percentiles?|averages?|means?|metrics?|quantit(?:y|ies)|events?)\b", re.I)
_OWN_VERB = re.compile(r"\b(?:is|are|was|were|has|have|does|do|stays?|remains?)\b|\{\{", re.I)
_NOUN = r"(?:configurations?|configs?|timesteps?|time steps?|routings?|set-?ups?)"
#: more than one configuration at once
_EVERY = re.compile(rf"\b(?:every|each|all|both|either|any|across|throughout|whichever|whatever|regardless of|irrespective of|between|among|over)\b"
                    rf"(?:\W+(?!(?:but|while|whereas|under|in|at|with|by|for|on|scenarios?|constraints?|limits?|requirements?)\b)[\w-]+){{0,5}}?\W+{_NOUN}\b", re.I)
_ANY_CONFIG = re.compile(rf"\b{_NOUN}\b|(?<![\d.])1?[15]-minute", re.I)
_VERDICT = re.compile(r"\bpass(?:es|ed|ing)?\b|\bfail(?:s|ed|ing)?\b|\bverdicts?\b|\bin?feasib\w+|\bfeasib\w+|\bconstraints?\b|\blimits?\b|\bdecisions?\b|\boutcomes?\b|"
                      r"\bsatisf\w+|\bme(?:e)?ts?\b|\bmeeting\b|\bexceed(?:s|ed|ing)?\b|\bviolat(?:e|es|ed|ing)\b", re.I)
_FEASIBLE = re.compile(r"\bin?feasib\w+|\bfeasib\w+|\boutcomes?\b", re.I)
_RESULT = re.compile(r"\b(?:results?|findings?|answers?|conclusions?|patterns?)\b", re.I)
_AMOUNT = re.compile(r"\b(?:durations?|values?|figures?|levels?|amounts?|numbers?|time|days|concentrations?|averages?|means?|index|energy|subtotal|percentiles?)\b", re.I)
_END = re.compile(r"\b(?:lowest|least|shortest|fewest|smallest|highest|longest|largest|most|lower|less|shorter|fewer|smaller|higher|longer|greater|larger)\b", re.I)
_RANKING = re.compile(r"\b(?:rank\w*|order(?:ing)?|winners?|best|first|leads?|leading)\b", re.I)
_CLAUSE = re.compile(r"[;:]|,?\s+\b(?:but|while|whereas|although|though|however|because|since|so)\b|,\s*(?:and|with|yet)\b|\band\s+(?=(?:(?:it|they|this|these)\s+)?(?:is|are|has|have|"
                     r"stays?|passes|fails|remains?)\b)", re.I)
#: the statistic a sentence names, when it is not the violation time
_STATISTIC = (("p95_", r"percentile|\bp95\b"), ("fw_mean_", r"\b(?:mean|average|flow-weighted)\b"), ("viol_events_", r"\bevents?\b"),
              ("viol_pct_", r"%|\bpercent(?:age)?\b"))
#: a quantity listed together with the pass or fail results
_LISTED = re.compile(r"\b(?:durations?|values?|figures?|levels?|energy|costs?|index|concentrations?|days)(?:\s*\([^()]*\))?\s*(?:,|and\b|or\b)|"
                     r"\b(?:results?|verdicts?)\s*(?:,|and\b|or\b)\s*(?:the\s+)?(?:[\w()]+\s+){0,3}(?:durations?|values?|figures?|levels?|energy|costs?|index)\b", re.I)
_POINTS_BACK = re.compile(r"\b(?:it|its|this|that|they|their|them|these|those)\b", re.I)
_OPENS_WITH_VERB = re.compile(r"\W*(?:(?:does|do|is|are|has|have)\b|(?:pass|fail|meet|exceed|satisf|violat|stay|remain|chang|var|differ)\w*)", re.I)
#: a placeholder field that shows an amount of the requested configuration; .threshold is the user's limit, the same everywhere
_OWN_FIELDS = (None, "margin", "exceedance")
_AMOUNTS = ("metric_value", "constraint_result", "unconstrained_concern")
_L = r"(?-i:[A-D])(?![\w'’.-]*\w)"
_LETTERS = re.compile(rf"\b(?:(?:configurations?|configs?|set-?ups?)\s+|(?:in|under|for|at|across|between|from|to)\s+(?:both\s+|all\s+)?)({_L}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|to)\s+|\s*/\s*){_L})*)", re.I)
#: the name of a configuration right after a value ("{{C35.B}} in B", "{{C35.B}} (B)") or right before it ("B: {{C35.B}}")
_AFTER = re.compile(rf"\s*(?:d|days?)?\s*(?:\(\s*(?:(?:in|under|for|at)\s+)?|,?\s*(?:in|under|for|at|with)\s+)(?:configuration\s+)?({_L})(?!\s*(?:,|and|or|/)\s*(?:and\s+)?{_L})", re.I)
_BEFORE = re.compile(rf"(?<![A-D],\s)(?<![A-D]\sand\s)(?<![A-D]\sor\s)\b({_L})\)?\s*(?:[:=]|,|\b(?:is|gives|shows|has|it\s+is))?\s*$")
_STARTS_PHRASE = re.compile(r"[,;:(){}]|\b(?:in|under|at|for|across|with|by|of|to|is|are|was|were|has|have|than|from|between|over|gives?|shows?|among|on|against)\b", re.I)
_TURN = re.compile(r"[;]|,?\s+\b(?:but|while|whereas|although|though|however|because|since|so)\b|,\s*(?:and|yet)\b|\band\s+(?=(?:(?:it|they|this|these)\s+)?(?:is|are|has|have|"
                   r"stays?|passes|fails|remains?)\b)", re.I)
_OTHERS = re.compile(r"\b(?:other|others|remaining|rest)\b", re.I)
_MORE = re.compile(r"\b(lower|less|shorter|fewer|smaller|below|under|higher|more|longer|greater|larger|above|over)\b", re.I)
_LOW = ("lower", "less", "shorter", "fewer", "smaller", "below", "under", "lowest", "least", "shortest", "fewest", "smallest")
_MOST = re.compile(r"\b(lowest|least|shortest|fewest|smallest|highest|longest|largest|most)\b", re.I)
_ABOUT_DATA = re.compile(r"\b(?:cover(?:s|ed|ing)?|check(?:s|ed)?|test(?:s|ed)?|evaluat\w+|includ\w+|compar\w+|us(?:e|es|ed|ing)|list(?:s|ed)?|simulat\w+|assess\w*)\b", re.I)


class Reader:
    """`metric_words`: [(metric id, regex)]; `value(scenario, config id, metric)`: the stored number, or None."""

    def __init__(self, claims, constraints, scenarios, ids_rx, metric_words, value, goal=None, configs="ABCD"):
        self.claims = {c.claim_id: c for c in claims}
        self.constraints, self.scenarios = list(constraints), list(scenarios)
        self.ids, self.words, self.value, self.goal = ids_rx, metric_words, value, goal
        self.spoke_of: list[str] = []
        self.keys = "".join(configs)        # an uploaded dataset may hold fewer than four

    # ------------------------------------------------------------------------------------------------- what is meant
    def _metrics(self, text) -> list[str]:
        hits = [m for m, rx in self.words if re.search(rx, text, re.I)]
        if "energy_subtotal_AE_PE_ME" in hits:
            hits = [h for h in hits if h not in ("AE", "PE", "ME")]
        # "ammonia" is the violation time unless the request speaks of another statistic of ammonia
        known = {c.metric_id for c in self.claims.values() if c.metric_id}
        out = []
        for h in hits:
            same = [k for k in known if k.rsplit("_", 1)[-1] == h.rsplit("_", 1)[-1] and "_" in h and "_" in k]
            told = [k for k in same if next((k.startswith(p) for p, rx in _STATISTIC if re.search(rx, text, re.I)), False)]
            out += told or ([h] if h in known or not same else same)
        return list(dict.fromkeys(m for m in out if m in METRICS))

    def _configs(self, text) -> str:
        steps = set(re.findall(r"(?<![\d.])(1|15)-minute", text))
        routes = {w.lower() for w in re.findall(r"\b(package|MATLAB)\b", text, re.I)}
        return "".join(k for k, (_, s, r) in CONFIGS.items() if k in self.keys and (not steps or s in steps) and (not routes or r in routes))

    def _shown(self, sid, key, metric):
        v = self.value(sid, CONFIGS[key][0], metric)
        return None if v is None else render(metric, v)

    def _rows(self, scen, metrics):
        """The pass and fail rows of these scenarios, for the limits on these metrics (all limits when none is named)."""
        return [c for c in self.claims.values() if c.type == "constraint_result" and c.scenario_id in scen and
                (not metrics or c.metric_id in metrics)]

    def _subject(self, clause, at, end) -> str | None:
        """What a word of sameness or change speaks of: 'verdict', 'amount', 'ranking', or None when it does not say."""
        found = [(m.start(), m.end(), k) for rx, k in ((_VERDICT, "verdict"), (_AMOUNT, "amount"), (_RANKING, "ranking"), (_RESULT, "result"))
                 for m in rx.finditer(clause) if not (m.start() < end and m.end() > at)]
        found += [(m.start(), m.end(), "amount") for _, rx in self.words for m in re.finditer(rx, clause, re.I)]
        found = sorted(x for x in found if x[1] <= at or x[0] >= end)
        before, after = [x for x in found if x[1] <= at], [x for x in found if x[0] >= end]
        # "the same duration", "no change in the duration": the noun follows, unless another part of the sentence starts
        near = re.match(r"\W*(?:(?:in|of|to)\W+)?(?:(?:the|its|their|this|any)\W+)?", clause[end:])
        first = after[0] if after and re.fullmatch(r"(?:[\w()/-]+\W+){0,3}", clause[end + near.end():after[0][0]]) and \
            not re.search(rf"\b(?:is|are|with|across|between|when|for)\b|{_NOUN}", clause[end:after[0][0]], re.I) else None
        pool = [x for x in after if x[0] <= first[0] + 60] if first else list(reversed(before))
        if not pool:
            return None
        if not first and re.search(r"\b(?:constraints?|pass(?: or |/)fail|feasibility|limits?)\s+(?:results?|status|verdicts?|outcomes?|checks?)\s+(?:for|on|of|against|in)\b",
                                   clause[:at], re.I):
            return "verdict"        # "the constraint results for ammonia violation duration are stable"
        kind = pool[0][2]
        if first:       # "the same ammonia violation duration", "the same constraint result"
            head = [x for x in pool if not re.search(r"\b(?:in|across|for|between|at|when|with)\b", clause[first[0]:x[0]])]
            kinds = [x[2] for x in head]
            return "verdict" if "verdict" in kinds else "ranking" if kinds[0] == "ranking" else "amount" if "amount" in kinds else "verdict"
        if kind == "result":
            # "violation duration results" are durations; "constraint results" and a bare "result" are pass or fail
            held = [x for x in pool[1:] if pool[0][0] - x[1] <= 3 or not re.search(r"[^\s()\w-]", clause[x[1]:pool[0][0]])]
            return held[0][2] if held and held[0][2] != "result" and pool[0][0] - held[0][1] <= 3 else "verdict"
        return kind

    # ---------------------------------------------------------------------------------------------------- the checks
    def _same(self, kind, scen, metrics, keys, across_scenarios) -> bool:
        if not keys:
            return False            # a configuration this dataset does not have
        if kind == "verdict":
            rows = self._rows(scen, metrics)
            per = [{(c.sensitivity.get("per_config_pass") or {}).get(k) for k in keys} for c in rows]
            return bool(rows) and all(len(p) == 1 and None not in p for p in per)
        if kind == "ranking":
            return len({self._best(k) for k in keys}) == 1 and None not in {self._best(k) for k in keys}
        if not metrics:
            return False
        if across_scenarios:
            return all(len({self._shown(s, keys[0], m) for s in scen}) == 1 and self._shown(scen[0], keys[0], m) for m in metrics)
        return all(len({self._shown(s, k, m) for k in keys}) == 1 and self._shown(s, keys[0], m) for s in scen for m in metrics)

    def _best(self, key, metric=None, feasible=True):
        metric = metric or self.goal
        if metric is None:
            return None
        ok = [s for s in self.scenarios if not feasible or all((c.sensitivity.get("per_config_pass") or {}).get(key) for c in self._rows([s], []))]
        vals = {s: self.value(s, CONFIGS[key][0], metric) for s in ok}
        return min(vals, key=vals.get) if vals and None not in vals.values() else None

    def _sensitive(self, kind, scen, named, metrics, clause, cited) -> bool:
        """Does the pass or fail result (or, said of an amount, the displayed value) change, for every scenario named?"""
        if kind == "amount" and not cited:
            return bool(metrics) and all(any(not self._same("amount", [s], [m], self.keys, False) for m in metrics) for s in scen)
        rows = self._rows(scen, metrics) or [c for c in cited if c.type == "feasibility"]
        if _FEASIBLE.search(clause) and not named:
            rows = [c for c in self.claims.values() if c.type == "feasibility"] or rows
        changed = [c for c in rows if c.sensitivity.get("result_stability") not in ("STABLE_ACROSS_TESTED_CONFIGS", "NOT_APPLICABLE", None)]
        if named and not all(any(c.scenario_id == s for c in changed) for s in named):
            return False
        words = {k for k, rx in (("TIMESTEP", r"\btime ?steps?\b"), ("ROUTING", r"\brouting\b")) if re.search(rx, clause, re.I)}
        return bool(changed) and all(any(w in str(c.sensitivity["result_stability"]) for c in changed) for w in words)

    def problem(self, sentence: str, cited, before=()) -> tuple[str, str] | None:
        """(code, what is wrong) or None. `before`: scenarios of the sentence before it, for "It is stable"."""
        fields = [(m, self.claims[m.group(1)], m.group(2)) for m in _PH.finditer(sentence) if m.group(1) in self.claims]
        # {position of a placeholder in the sentence: the configurations this occurrence was confirmed for}. By position and not
        # by its text: "ranges from {{C35.A}} to ..." says nothing for a second {{C35.A}} further on.
        self.covered: dict[int, set] = {}
        self.ranged: set[int] = set()       # those that were confirmed as the end of a range, or as a bound
        found = self._ranges(sentence, fields) or self._labels(sentence) or self._bound(sentence)
        if found:
            return found
        shown = _PH.sub(lambda m: self._words(m), sentence)
        # where each placeholder that is still one in `shown` stands in the sentence
        at = dict(zip((m.start() for m in _PH.finditer(shown)), (m.start() for m in _PH.finditer(sentence) if self._words(m).startswith("{{"))))
        about, spoken = list(before), False
        self.spoke_of = []          # what each word of sameness in this sentence was said of
        if _CONSISTENT_WITH.search(shown):
            return "UNSUPPORTED_CLAIM_TYPE", "'consistent with' does not say what is the same, so it cannot be checked"
        starts = [0] + [m.end() for m in _CLAUSE.finditer(shown)]
        ends = [m.start() for m in _CLAUSE.finditer(shown)] + [len(shown)]
        whole_metrics = self._metrics(shown)
        in_sentence = list(dict.fromkeys(self.ids.findall(shown) + [c.scenario_id for _, c, _ in fields if c.scenario_id]))
        if _ELLIPSIS.search(shown) and (_SAME.search(shown) or _CHANGE.search(shown)):
            return "UNSUPPORTED_CLAIM_TYPE", "one word of sameness or change is said of two subjects, so it cannot be checked"
        joined = ""                 # quantities listed before the clause that holds the verb: "the duration, the cost, and the energy are stable"
        for a, b in zip(starts, ends):
            clause = shown[a:b]
            here = [at[a + m.start()] for m in _PH.finditer(clause) if a + m.start() in at]
            before_clause = [s for s in self.ids.findall(shown[:a]) if s in self.scenarios]
            listed_before, joined = joined, "" if _OWN_VERB.search(clause) else joined + " , " + clause
            named = list(dict.fromkeys(self.ids.findall(clause)))
            every, keys = _EVERY.search(clause), self._configs(clause)
            group = bool(re.search(r"\b(?:all|every|each|three|both)\b[^,;]{0,20}\bscenarios?\b", clause, re.I))
            # "it", "this result": the scenario of the sentence before. "The constraint results": all of them
            # and "S100 passes in ... but fails in ...": a clause that opens with its verb goes on about the same one
            back = [] if group or not (_POINTS_BACK.search(clause) or a and _OPENS_WITH_VERB.match(clause)) else [s for s in about if s in self.scenarios]
            scen = named or back or self.scenarios
            metrics = self._metrics(clause) or whole_metrics
            said = False
            for m in sorted([*_SAME.finditer(clause), *_CHANGE.finditer(clause)], key=lambda m: m.start()):
                word = m.group(0).lower()
                near = clause[max(0, m.start() - 45):m.start()]
                denied = bool(_NOT.search(re.split(r"[,;]", near)[-1])) or \
                    bool(re.match(r"\s+(?:nothing|none|neither|no|little|hardly|scarcely|barely)\b", clause[m.end():], re.I))  # "changes nothing"
                if word == "same" and re.match(rf"\W+(?:(?!(?:for|in|across|at|between|on|over|with|among|under|whether|when|as|to|by|is|are|and)\b)[\w-]+\W+){{0,2}}?(?:{_NOUN}|limits?|thresholds?|constraints?|period|window|goal|objective|request|question|data|metrics?|quantit\w+|scenarios?|set)\b", clause[m.end():], re.I) \
                        and not every:
                    continue        # "in the same configuration", "the same limit": which one is meant, not that a value is equal
                if word.startswith("robust") and re.match(r"\W+check", clause[m.end():]):
                    continue
                if word.startswith("robust") and (_RANKING.search(shown) or self._subject(clause, m.start(), m.end()) != "amount"):
                    # a computed class of its own: does the best scenario on this quantity stay the best?
                    said, rank = True, metrics or ([self.goal] if self.goal else [])
                    held = [{c.sensitivity.get("robustness") for c in self.claims.values() if c.metric_id == x} for x in rank]
                    if not denied and not (rank and all(h == {"Best robust"} for h in held)):
                        return "CONTRADICTS_COMPUTED_RESULT", f"'{m.group(0)}' does not agree with the robustness check"
                    continue
                if word in ("difference", "differences", "different", "differs", "differ") and not _ANY_CONFIG.search(clause):
                    continue        # one scenario against another: rules V3 and V6
                same = (m.re is _SAME and not word.startswith(("unsta", "insta"))) != denied
                kind = self._subject(clause, m.start(), m.end())
                if kind is None or (kind == "result"):
                    kind = "amount" if metrics and not self.constraints else "verdict"
                listed = same and kind == "verdict" and _LISTED.search(clause[:m.start()])
                bare = not _VERDICT.search(clause) and not named and not _POINTS_BACK.search(clause) and \
                    not re.search(r"\bthe (?:result|answer)\b", clause, re.I) and not word.endswith(("ability", "ivity", "ivities"))
                if same and kind == "verdict" and (listed or bare):
                    # "the duration and the pass or fail result are stable", "all results are stable": values are meant too
                    return "UNSUPPORTED_CLAIM_TYPE", f"'{m.group(0)}' is said of results without saying that only pass or fail is meant"
                on_configs = bool(_ANY_CONFIG.search(clause)) or word.startswith(("stab", "insta", "unsta", "sensitiv", "insens"))
                if word.startswith("sensitiv") and (re.match(r"\W+(?:check|analysis|testing|tests?|study)", clause[m.end():]) or not named and
                                                    re.match(r"\W+(?:flag|row|claim|section)", clause[m.end():])):
                    continue
                said = True
                if same:
                    self.spoke_of.append(kind)
                    if kind == "amount":
                        both = listed_before + " , " + clause
                        metrics = list(dict.fromkeys(self._metrics(both) or metrics))
                        if metrics and self._unnamed(both):
                            return "UNSUPPORTED_CLAIM_TYPE", f"'{m.group(0)}' is also said of a quantity that is not named exactly"
                    following = [x.start() for x in (*_SAME.finditer(clause), *_CHANGE.finditer(clause)) if x.start() > m.start()]
                    reach = clause[m.end():min(following, default=len(clause))]
                    between = self._between_scenarios(word, reach)
                    if kind == "amount" and len(scen) == 1 and not _ANY_CONFIG.search(clause) and not word.startswith(("stab", "steady", "robust", "insens", "unchang")):
                        others = [s for s in dict.fromkeys(before_clause + about) if s not in scen]     # "..., and S125 has the same energy"
                        scen, between = [*scen, *others], between or bool(others)
                    ok = self._same(kind, scen, metrics, keys, across_scenarios=between or not on_configs and len(scen) > 1)
                    if ok and word.endswith("ly") and not denied and (_VERDICT.search(clause) or _RANKING.search(clause) or _END.search(clause)):
                        wrong = self._everywhere(clause, scen, named, metrics, keys, here)      # "S100 consistently passes"
                        if wrong:
                            return wrong
                    if ok and kind == "verdict" and _FEASIBLE.search(clause) and not named:
                        ok = all(c.sensitivity["result_stability"] == "STABLE_ACROSS_TESTED_CONFIGS" for c in self.claims.values() if c.type == "feasibility")
                else:
                    # "this result is sensitive to the timestep: S125 fails ...": the rest of the sentence says whose result
                    own = named or [s for s in in_sentence if s in self.scenarios]
                    ok = self._sensitive(kind, own or scen, own, metrics, clause, cited if word.startswith("sensitiv") else ())
                if not ok:
                    what = {"amount": "the values", "verdict": "the pass and fail results", "ranking": "the ranking"}[kind]
                    return ("CONTRADICTS_COMPUTED_RESULT", f"'{m.group(0)}' does not agree with {what} in the tested configurations")
            if every and not said:
                wrong = self._everywhere(clause, scen, named, metrics, keys, here)
                if wrong:
                    return wrong
            spoken = spoken or said
            about = named or about
        return None

    def _between_scenarios(self, word, reach) -> bool:
        """"The same for S075 and S100", "stable across the tested scenarios": one scenario against another, although the
        rest of the clause may speak of configurations."""
        if _ANY_CONFIG.search(reach):
            return False
        two = len(set(self.ids.findall(reach))) > 1
        if word.startswith(("stab", "steady", "robust", "insens")):     # "stable for S075 and S100" says it of each of them
            return bool(re.match(r"\W*(?:across|between|among|over|from)\b", reach, re.I)) and (two or bool(re.search(r"\bscenarios\b", reach, re.I)))
        return two or bool(re.match(r"\W*(?:across|between|among|over|for|in)\b[^,;]*\bscenarios\b", reach, re.I))

    def _unnamed(self, text) -> bool:
        """Is a quantity word left once the quantities this module can name are taken out?"""
        text = re.sub(r"\([^()]*\)", " ", text)
        parts = [p for p in re.split(r",|\band\b|\bor\b|\bas well as\b", text, flags=re.I) if _LOOSE.search(p)]
        return any(not self._metrics(p) for p in parts)

    def _words(self, m) -> str:
        c = self.claims.get(m.group(1))
        if c is not None and c.type == "sensitivity" and not m.group(2):
            return c.rendered
        return "{{" + m.group(1) + ("." + m.group(2) if m.group(2) else "") + "}}"

    def _everywhere(self, clause, scen, named, metrics, keys, here) -> tuple[str, str] | None:
        """A pass, fail, ranking or comparison said of several configurations at once must hold in each of them. `here`: the
        positions of the placeholders in this clause."""
        if not keys:
            return "UNSUPPORTED_CLAIM_TYPE", "speaks of a configuration this dataset does not have"
        no = ("CONTRADICTS_COMPUTED_RESULT", "is said of several configurations and does not hold in each of them")
        cmp_ = re.search(r"\b(lower|less|shorter|fewer|smaller|higher|more|longer|greater|larger)\b[^.;]*?\bthan\b", clause, re.I)
        end = re.search(r"\b(lowest|least|shortest|fewest|smallest|highest|longest|largest|most)\b", clause, re.I)
        if cmp_:
            x, y = self.ids.findall(clause[:cmp_.start()]), self.ids.findall(clause[cmp_.end():])
            if not x or not y or len(metrics) != 1:
                return ("UNSUPPORTED_CLAIM_TYPE", "compares across several configurations in a way that cannot be checked")
            low = cmp_.group(1).lower() in ("lower", "less", "shorter", "fewer", "smaller")
            v = [(self.value(p, CONFIGS[k][0], metrics[0]), self.value(q, CONFIGS[k][0], metrics[0])) for k in keys for p in x for q in y]
            return None if all(None not in t and ((t[0] < t[1]) if low else (t[0] > t[1])) for t in v) else no
        if end or _RANKING.search(clause):
            low = not end or end.group(1).lower() in ("lowest", "least", "shortest", "fewest", "smallest")
            metric = metrics[0] if len(metrics) == 1 else self.goal if not metrics else None
            if len(named) != 1 or metric is None or not low:
                return ("UNSUPPORTED_CLAIM_TYPE", "ranks across several configurations in a way that cannot be checked")
            free = {self._best(k, metric, False) for k in keys}
            held = {self._best(k, metric, True) for k in keys}
            if not end and not metrics:         # "the best scenario in every configuration": the answer, limits included
                return None if held == {named[0]} else no
            return None if free == {named[0]} and (end or held == free) else no
        verbs = [(m, bool(re.match(r"fail|exceed|violat|infeas", m.group(0), re.I))) for m in _VERDICT.finditer(clause)
                 if not re.match(r"constraint|limit|decision|outcome|verdict", m.group(0), re.I)]
        if verbs:
            rows = self._rows(scen, [m for m in metrics if any(c.metric_id == m for c in self._rows(scen, []))])
            for m, bad in verbs:
                want = bad == bool(_NOT.search(clause[max(0, m.start() - 25):m.start()]))
                if not rows or not all((c.sensitivity.get("per_config_pass") or {}).get(k) == want for c in rows for k in keys):
                    return no
            return None
        if here and all(set(keys) <= self.covered.get(i, set()) for i in here):
            return None         # `_bound` or `_ranges` compared each of these occurrences with every configuration named
        if not named and not metrics and _ABOUT_DATA.search(clause):
            return None         # "the check covers all tested configurations"
        return ("UNSUPPORTED_CLAIM_TYPE", "speaks of several configurations at once in a way that cannot be checked")

    # ------------------------------------------------------------------------------------- which configuration a value shows
    def _shows(self, c, fld) -> tuple | None:
        """(configurations the placeholder shows, display of a configuration) for an amount; None for anything else. The display
        of a sensitivity row is refused unless the row is complete and agrees with the stored values."""
        own = next((k for k, v in CONFIGS.items() if v[0] == c.config_id), None)
        places = c.display_decimals

        def at(k, sid=c.scenario_id):
            return self.value(sid, CONFIGS[k][0], c.metric_id)
        if c.type == "sensitivity" and fld in CONFIGS:
            per = c.detail.get("per_config") or {}
            whole = all(k in per and self.value(c.scenario_id, CONFIGS[k][0], c.metric_id) == per[k]["value"] for k in self.keys)
            return fld, lambda k: self._shown(c.scenario_id, k, c.metric_id) if whole else None
        if c.type in _AMOUNTS and fld in _OWN_FIELDS:
            def display(k):
                return None if at(k) is None else render(c.metric_id, at(k), places)
            return own, display
        if c.type == "difference" and fld is None:
            def display(k):
                a, b = at(k), at(k, c.detail["minus"])
                return None if a is None or b is None else render(c.metric_id, a - b, places)
            return own, display
        if c.type == "ranking" and fld is None:
            return own, lambda k: self._best(k, c.metric_id, False)
        if c.type == "feasibility" and fld is None:
            return own, lambda k: str((c.detail.get("feasible_set_by_config") or {}).get(k))
        return (own, lambda k: None) if c.type == "pareto" else None

    def _mentions(self, text, own) -> list[tuple[int, int, str, bool]]:
        """Where the text names configurations: (start, end, their keys, are they listed by letter). A name that leaves out the
        timestep or the routing means the requested one; a plural, or "every", means all that fit."""
        out = [(m.start(), m.end(), "".join(re.findall(r"[A-D]", m.group(1))), True) for m in _LETTERS.finditer(text)]
        used = [(a, b) for a, b, *_ in out]
        for m in [*re.finditer(rf"\b{_NOUN}\b", text, re.I), *re.finditer(rf"(?<![\d.])1?[15]-minute\b(?!(?:\W+[\w-]+){{0,5}}?\W+{_NOUN}\b)", text, re.I)]:
            if any(a < m.end() and b > m.start() for a, b in used):
                continue
            head = text[max(0, m.start() - 70):m.start()]
            cut = [x.end() for x in _STARTS_PHRASE.finditer(head)]
            phrase = head[cut[-1] if cut else 0:] + m.group(0)
            word = m.group(0).lower()
            quantified = _EVERY.search(text[max(0, m.start() - 60):m.end()]) and _EVERY.search(text[max(0, m.start() - 60):m.end()]).end() >= m.end() - max(0, m.start() - 60)
            # "changes with the timestep", "varies by configuration": said of all of them, although the word is singular
            varies = any(not re.search(r"[,;:]|\{\{", head[c.end():]) for c in _CHANGE.finditer(head))
            several = word.endswith("s") or bool(quantified) or varies
            steps = set(re.findall(r"(?<![\d.])(1|15)-minute", phrase))
            routes = {w.lower() for w in re.findall(r"\b(package|MATLAB)\b", phrase, re.I)}
            if not several and not steps and not routes:
                continue                    # "the configuration", "sensitive to the timestep"
            if not several or "step" in word:
                routes = routes or {CONFIGS[own][2]}
            if not several or "routing" in word:
                steps = steps or {CONFIGS[own][1]}
            keys = "".join(k for k, (_, s, r) in CONFIGS.items() if k in self.keys and (not steps or s in steps) and (not routes or r in routes))
            if _OTHERS.search(phrase):
                keys = keys.replace(own, "")
            out.append((m.start() - len(phrase) + len(m.group(0)), m.end(), keys, False))
        return sorted(out)

    def _pieces(self, sentence) -> list[tuple[int, int]]:
        """Parts of the sentence that are one statement. A part without a verb ("Across all configurations:", "with a value of
        ...") belongs to the one beside it."""
        cuts = [0] + [m.start() for m in _TURN.finditer(sentence)] + [len(sentence)]
        out = []
        for a, b in zip(cuts, cuts[1:]):
            text = sentence[a:b]
            if out and (not _OWN_VERB.search(text) and not _VERDICT.search(text) or not _OWN_VERB.search(sentence[out[-1][0]:out[-1][1]]) and not _VERDICT.search(sentence[out[-1][0]:out[-1][1]])):
                out[-1] = (out[-1][0], b)
            else:
                out.append((a, b))
        return out

    def _bound(self, sentence) -> tuple[str, str] | None:
        """Every placeholder that shows an amount, against the configurations the words around it name."""
        wrong = ("CONTRADICTS_COMPUTED_RESULT", "a value of one configuration is given to others that do not have it")
        listed = {}
        for m in _PH.finditer(sentence):
            c = self.claims.get(m.group(1))
            shows = self._shows(c, m.group(2)) if c is not None else None
            if shows and shows[0]:
                listed.setdefault((c.scenario_id, c.metric_id, c.type == "difference" and c.detail["minus"], c.type in ("ranking", "feasibility", "pareto") and c.type), []).append((m, *shows))
        if not listed:
            return None
        own = next(k for k, v in CONFIGS.items() if v[0] == next(iter(self.claims.values())).config_id)
        whole = {k for _, _, keys, _ in self._mentions(sentence, own) for k in keys}
        for a, b in self._pieces(sentence):
            text = sentence[a:b]
            places = self._mentions(text, own)
            if not places:              # "varies: ...": over the configurations, also when it does not say so. Scenarios "differ"
                places = [(m.start(), m.end(), self.keys, False) for m in _CHANGE.finditer(text)
                          if not m.group(0).lower().startswith("differ") and "{{" in text[m.end():]][:1]
            if not places:
                continue
            for group in listed.values():
                loose, labelled = [], {}
                for m, key, display in group:
                    if not a <= m.start() < b:
                        continue
                    name = _AFTER.match(sentence[m.end():]) or _BEFORE.search(sentence[a:m.start()])
                    if name:                # "{{C35.B}} in B"
                        k = name.group(1)
                        if k not in self.keys or display(k) is None or display(k) != display(key):
                            return wrong
                        labelled[k] = (m, key, display)
                        self.covered.setdefault(m.start(), {k})
                    elif m.start() in self.ranged:      # the ends were checked; is it the range of the configurations named here?
                        named = {k for p in places if len(p[2]) > 1 for k in p[2]} or set(places[0][2])
                        if named != self.covered[m.start()]:
                            return wrong
                    else:
                        loose.append((m, key, display))
                if not loose:           # "across all configurations: ... in A, ... in B": is there one for each of them?
                    asked = {k for p in places if len(p[2]) > 1 and labelled and not self._later_predicate(text, p, max(m.start() for m, *_ in labelled.values()) - a) for k in p[2]}
                    if labelled and all(m.start() in self.ranged and self.covered[m.start()] == asked for m, *_ in labelled.values()):
                        continue        # "from ... in A to ... in D across all": two ends of a range, not a list with gaps
                    if asked - set(labelled) and any(d(k) is None or d(k) != d(mine) for _, mine, d in labelled.values() for k in asked):
                        return wrong
                    if asked:
                        self.covered.update({m.start(): set(asked) for m, *_ in labelled.values() if m.start() not in self.ranged})
                    continue
                first, last = loose[0][0].start() - a, loose[-1][0].end() - a
                # Also where the configurations belong to "changes across ..." or "is stable across ...": that this is true
                # says nothing about which of them the value shows. The two are checked apart, and both must hold.
                every = [p for p in places if len(p[2]) > 1]
                before, after = [p for p in places if p[1] <= first], [p for p in places if p[0] >= last]
                chosen = every or before[-1:] or after[:1] or places
                keys = "".join(k for k in CONFIGS if any(k in p[2] for p in chosen))
                if not keys:
                    return "UNSUPPORTED_CLAIM_TYPE", "speaks of a configuration this dataset does not have"
                order = next((p[2] for p in chosen if p[3] and len(p[2]) == len(loose)), None)
                shown = "".join(k for _, k, _ in loose)
                if order and len(loose) > 1:        # "in A, B, C and D: ..., ..., ... and ..."
                    good = all(k in self.keys and d(k) is not None and d(k) == d(mine) for (_, mine, d), k in zip(loose, order))
                elif all(d(k) is not None and d(k) == d(mine) for _, mine, d in loose for k in keys):
                    good = True                     # the same value in each of them
                else:                               # one value for each, in the usual order; or the whole list after both halves of the sentence
                    good = len(loose) > 1 and (shown == keys or shown == "".join(k for k in CONFIGS if k in whole)) and all(d(k) is not None for _, k, d in loose)
                if not good:            # "across the configurations, ... and ... in the 1-minute ones but ... and ... in the 15-minute ones"
                    fields = {k for m, k, _ in group if m.group(2) in CONFIGS}
                    good = len(every) > 1 and any(shown == p[2] for p in every) and set(keys) <= fields and all(d(k) is not None for _, k, d in loose)
                if not good:
                    return wrong
                self.covered.update({m.start(): set(keys) for m, *_ in loose})
        return self._between_configs(sentence, listed)

    @staticmethod
    def _later_predicate(text, place, at) -> bool:
        """"... is {{C35.A}} in A and changes across the configurations": every value has its own name, and the configurations
        after them belong to a word of change or sameness. They are not a list these values would have to complete."""
        head = text[max(0, place[0] - 45):place[0]]
        return at < place[0] and any(not re.search(r"[,;:]|\{\{", head[m.end():]) for rx in (_CHANGE, _SAME) for m in rx.finditer(head))

    def _between_configs(self, sentence, listed) -> tuple[str, str] | None:
        """"{{C35.A}} in A is longer than {{C35.B}} in B", "longest in D": two values of one scenario and quantity compared."""
        no = ("CONTRADICTS_COMPUTED_RESULT", "a comparison between configurations that the stored values contradict")
        for (sid, metric, minus, other), group in listed.items():
            if minus or other or not any(m.group(2) in CONFIGS for m, *_ in group):
                continue
            num = lambda k: self.value(sid, CONFIGS[k][0], metric)  # noqa: E731
            for (m, k, _), (n, j, _) in zip(group, group[1:]):
                gap = sentence[m.end():n.start()]
                words = _MORE.findall(re.sub(r"\bunder\s+(?:the\s+)?(?:configuration|[A-D]\b|1)", " ", gap))
                if words and re.search(r"\bthan\b|\babove\b|\bbelow\b", gap, re.I):
                    if len(words) > 1 or _NOT.search(gap) or None in (num(k), num(j)) or not (num(k) < num(j) if words[0].lower() in _LOW else num(k) > num(j)):
                        return no
            for a, b in self._pieces(sentence):
                for part in re.finditer(r"[^,;]+", sentence[a:b]):
                    here = [k for m, k, _ in group if a + part.start() <= m.start() < a + part.end() and m.group(2) in CONFIGS]
                    end = _MOST.search(re.sub(r"\b(?:at|the)\s+(?:most|least)\b", " ", part.group(0), flags=re.I))
                    if end and here:
                        pool = [num(k) for k in self.keys]
                        want = None if None in pool else (min if end.group(1).lower() in _LOW else max)(pool)
                        if len(here) > 1 or want is None or num(here[0]) != want:
                            return no
        return None

    # ------------------------------------------------------------------------------------- ranges and placeholder labels
    def _number(self, claim, fld):
        """(scenario, metric, value) a placeholder shows, or None when it does not show an amount of one scenario."""
        if claim.type == "sensitivity" and fld in CONFIGS:
            return claim.scenario_id, claim.metric_id, claim.detail["per_config"][fld]["value"]
        return (claim.scenario_id, claim.metric_id, claim.value) if fld is None and claim.type in ("metric_value", "constraint_result", "unconstrained_concern") else None

    def _ranges(self, sentence, fields) -> tuple[str, str] | None:
        no = lambda why: ("CONTRADICTS_COMPUTED_RESULT", why)  # noqa: E731
        said = bool(_RANGE.search(re.sub(r"\brange of\b(?=\s+(?:scenarios|metrics))", " ", sentence, flags=re.I)))
        pair = re.compile(r"\b(?:from|between)\s+(\{\{[^{}]*\}\})(?:\s*(?:d|days))?(?:\s*\([^(){}]*\)|\s+(?:in|at|for|with)\s+[^{};,]*?)?\s+(?:to|and|up to|through)\s+(\{\{[^{}]*\}\})", re.I)
        read = False
        for m in pair.finditer(sentence):
            ends = []
            for g in m.groups():
                p = _PH.fullmatch(g)
                c = self.claims.get(p.group(1)) if p else None
                ends.append(self._number(c, p.group(2)) if c is not None else None)
            if None in ends:
                continue
            read = True
            (s1, m1, v1), (s2, m2, v2) = ends
            if m1 != m2:
                return no("a range between two different quantities")
            keys = self._configs(sentence) if _EVERY.search(sentence) or s1 == s2 else ""
            if s1 == s2:
                pool = [self.value(s1, CONFIGS[k][0], m1) for k in keys or self.keys]
            else:
                pool = [c.value for c in self.claims.values() if c.metric_id == m1 and c.type in ("metric_value", "constraint_result", "unconstrained_concern")]
                if _EVERY.search(sentence):
                    pool = [self.value(s, CONFIGS[k][0], m1) for s in self.scenarios for k in keys]
            show = lambda v: render(m1, v)  # noqa: E731
            if None in pool or not pool or {show(v1), show(v2)} != {show(min(pool)), show(max(pool))}:
                return no("the ends of this range are not the smallest and largest computed values")
            if s1 == s2 or keys:
                self.ranged |= {m.start(1), m.start(2)}
                self.covered.update({m.start(1): set(keys or self.keys), m.start(2): set(keys or self.keys)})
        for m in re.finditer(r"\b(at most|up to|as high as|no more than|a maximum of|at least|as low as|down to|no less than|a minimum of)\s+(\{\{[^{}]*\}\})", sentence, re.I):
            p = _PH.fullmatch(m.group(2))
            c = self.claims.get(p.group(1)) if p else None
            num = self._number(c, p.group(2)) if c is not None else None
            if num is None or not _EVERY.search(sentence):
                continue
            pool = [self.value(num[0], CONFIGS[k][0], num[1]) for k in self._configs(sentence)]
            want = max if re.match(r"at most|up to|as high|no more|a max", m.group(1), re.I) else min
            if None in pool or render(num[1], num[2]) != render(num[1], want(pool)):
                return no("this bound is not the largest or smallest computed value")
            self.ranged.add(m.start(2))
            self.covered[m.start(2)] = set(self._configs(sentence))
            read = True
        return ("UNSUPPORTED_CLAIM_TYPE", "a range without its two computed ends") if said and not read else None

    def _labels(self, sentence) -> tuple[str, str] | None:
        """"{{C35.B}} in the 1-minute configurations": a value of one configuration beside the name of another. And "S075
        ranks first with {{C38}}", where C38 is the ranking: it shows a scenario, so the reader gets "S075 with S075"."""
        for m in re.finditer(r"\b(?:with|at|of|has)\s+(?:an?\s+)?(\{\{[^{}]*\}\})", sentence):
            p = _PH.fullmatch(m.group(1))
            c = self.claims.get(p.group(1)) if p else None
            if c is not None and c.type == "ranking" and not p.group(2) and c.rendered in self.ids.findall(sentence[:m.start()]):
                return "VALUE_MISPLACED", f"{c.claim_id} shows the best scenario, not a value of it"
        for part in re.split(r"[;]|\b(?:but|while|whereas|and(?=[^{}]*(?:\{\{[^{}]*\}\}[^{}]*)+(?:1|15)-minute))\b", sentence):
            keys = {m.group(2) for m in _PH.finditer(part) if m.group(2) in CONFIGS and self.claims.get(m.group(1)) is not None
                    and self.claims[m.group(1)].type == "sensitivity"}
            steps = set(re.findall(r"(?<![\d.])(1|15)-minute", part))
            routes = {w.lower() for w in re.findall(r"\b(package|MATLAB)\b", part, re.I)}
            for k in keys:
                if (len(steps) == 1 and CONFIGS[k][1] not in steps) or (len(routes) == 1 and CONFIGS[k][2] not in routes):
                    return "CONFIG_MIXING", f"the value of configuration {k} is written beside the name of another configuration"
        return None
