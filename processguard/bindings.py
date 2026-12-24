"""Which quantity, count and period each violation limit belongs to, held to the question's own words (Dec 24, 2026).

concentration.py does this for limits written with a concentration unit. This module does it for limits on a count of
violations (days, events), and for words about *when* a condition holds, on every interpretation path. It runs before a
quantity can be read as a mere lookup (question.augment), so a pollutant that shares a limit is never only "shown":

- "ammonia and TSS violations under 30 days" limits both. A combined total, "or", or a goal word in the list is asked about;
- "fewer than 100 ammonia violation events" is a limit on events, never on days. A frequency names no single stored count;
- "at night", "during peak flow", "in January", "30 consecutive days", "per year": the data holds totals over the whole simulated
  period, so the words are quoted and can only be left out. The answer is then partial (clauses.py).

Nothing here guesses: what the words do not settle becomes an open part of the question.
"""
from __future__ import annotations

import re

from . import clauses, concentration, dataset_context, direction
from .metrics import METRICS
from .numbers import find_numbers
from .remember import remember
from .statistics import _STAT, COMPONENTS, find_mentions

#: "Lowest OCI with ammonia and TSS ...": these words end the goal, so what follows is a condition
OBJECTIVE_IN_LIST = r"\b(?:with|where|keep\w*|holding|having|has|whose|when|if|for|at|given|subject to|while|limit\w*|cap\w*)\b"
_VIOLATION = r"(?:violations?|exceedances?|viol\.?)"
_EVENT = r"(?:events?|episodes?|occurrences?|occasions?|incidents?|instances?|excursions?|times\b(?!\s+(?:as|more|less|the|higher|lower)\b)|spells?)"
#: words that may stand between two pollutants of one list, or between the last one and its limit, beside the usual filler
_COUNTED = re.compile(rf"\b(?:{_VIOLATION}|limit|days?|duration|time|{_EVENT}|for|in|on|number|count)\b", re.I)
_COMBINED = re.compile(r"\b(?:combined|altogether|in total|summed|the sum of|sum of|added (?:up|together)|(?:put|taken|counted) together|cumulative(?:ly)?|"
                       r"in aggregate|aggregated?|jointly|collectively|overall|simultaneous(?:ly)?|concurrent(?:ly)?|at the same time|(?:add|sum|com)(?:s|ing|ming)?\s+(?:up\s+)?to|between them|total of|"
                       r"total(?![\s-]+(?:nitrogen|N\b|suspended|TSS|days?|number|count|duration|time|violations?|cost|energy)))\b", re.I)
#: "ammonia and all other violations": pollutants that are meant and not named
_THE_REST = re.compile(rf"(?:\b(?:and|plus|or|as well as)\b|[,&+])\s*(?:(?:the|its|their|of)\s+)*(?:(?:any|all|every|each|others?|remaining|rest|everything|else)\s+)+(?:(?:of|the|other|remaining|effluent|pollutants?|components?|parameters?)\s+)*"
                       rf"(?:{_VIOLATION}|pollutants?|components?|parameters?|(?=under|below|at most|less|fewer|no more))|(?:\b(?:and|plus|or)\b|[,&+/])\s*solids\b", re.I)
_EITHER = re.compile(r"\b(?:or|either|nor|neither|versus|vs)\b", re.I)
_RATE = re.compile(r"\b(?:frequency|frequencies|how often|rate)\b", re.I)
_NUMBER_OF = re.compile(rf"\b(?:number|count)s?\s+of\s+(?!days\b)(?:(?:the|modeled|effluent)\s+)*(?:[\w-]+\s+){{0,3}}$", re.I)

_MONTH = r"(?:January|February|March|April|June|July|August|September|October|November|December|(?-i:May)|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\b\.?)"
_RATED = r"(?:OCI|EQI|AE|operating|aeration|pumping|mixing|energy|electricity|power|cost|blower|effluent quality)\b"
_SEASON = r"(?:winter|summer|spring|autumn|fall|monsoon)(?:s|time)?"
_WEATHER = r"(?:(?:heavy|light|cold|hot|warm|wet|dry|rainy|stormy|freezing|high|low|bad|good|extreme|severe)[- ])*(?:weather|temperatures?|storms?|rain(?:s|y|fall|storms?)?|snow\w*|season)(?:\s+(?:days?|hours?|periods?|events?|weeks?|months?))?"
_NAMED = r"(?:nights?|night-?times?|weekends?|weekdays?|mornings?|afternoons?|evenings?|holidays?|Christmas|Easter|New Year\w*|dark)"
#: what the period may be written in front of ("January ammonia violations")
_HOLDS = r"(?:(?:the|modeled|effluent|mean|average|p95|total|suspended)\s+)*(?:ammoni\w+|nitrogen|NH4|SNH|TN|Ntot|TSS|solids|COD|BOD5?|violations?|exceedances?)\b"
_DAYS = r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days?"
_FLOW = r"(?:peak|high|low|average|maximum|minimum|storm|heavy|normal|dry|wet)"
#: Words about when a condition holds. Each names a part of the simulated period, or a way of counting inside it
_WHEN = re.compile(
    r"\b(?:at|by|during|in|over|through(?:out)?|every|each|only at|only during)\s+(?:the\s+|each\s+|every\s+)?(?:nights?|night[- ]?times?|day[- ]?time|mornings?|afternoons?|evenings?|"
    r"midnight|noon|dawn|dusk|weekends?|weekdays?|working hours|business hours|office hours|rush hours?|overnight hours)\b"
    r"|\b(?:overnight|nightly|night-?time|daytime|nocturnal|on (?:the )?(?:weekends?|weekdays?|holidays?))\b"
    rf"|\b(?:during|in|at|under|over|through(?:out)?)\s+(?:the\s+|periods?\s+of\s+|times?\s+of\s+|any\s+)*{_FLOW}[- ](?:flows?|loads?|loading|hours?|periods?|demand|inflows?|conditions?|season|times?)(?:\s+(?:hours?|periods?|conditions?|events?))?\b"
    r"|\bpeak hours?\b|\boff-?peak\b"
    rf"|\b(?:in|during|over|for|throughout|from|since|until|before|after|of|every|each|by)\s+(?:the\s+(?:month|months)\s+of\s+|early\s+|late\s+|mid-?\s?)*{_MONTH}(?:\s*(?:to|through|until|and|-)\s*{_MONTH})?(?![\w-])"
    rf"|\b(?:on\s+)?{_DAYS}\b"
    r"|\b(?:between|from|before|after|until)\s+\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\b\.?)?(?:\s*(?:and|to|-)\s*\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\b\.?))|\b(?:before|after|until|by|at)\s+\d{1,2}(?::\d{2})?\s*[ap]\.?m\b\.?"
    r"|\b(?:during|in|for|over|after|before)\s+(?:the\s+)?(?:first|last|second|third|fourth|final|initial|start-?up)\s*(?:half|quarter|\d*\s*(?:days?|weeks?|months?|hours?)|year|period|phase)?\b(?=\s*(?:[,.;?!]|$|of\b|and\b|with\b|but\b))"
    r"|\b(?:in|during|over|within|for)\s+(?!(?:an?|one|all)\s+(?:(?:whole|full|entire|simulated)\s+)?year\b)(?:any|every|each|a|an|one|all)\s+(?:(?:single|given|rolling|moving|\d+|[a-z]+)[- ]){0,2}(?:hour|day|week|month|quarter|year|season)s?(?:\s+(?:period|window|interval|stretch|span)s?)?\b"
    r"|\b(?:(?:in|at|over|during|for|on)\s+)?(?:an?\s+|every\s+|each\s+)?(?!daily\s+(?:average|mean)?\s*(?:aeration|pumping|mixing|energy|electricity|power|total|modeled))(?:hourly|daily|weekly|quarterly|yearly|annual)\s+(?:intervals?|periods?|windows?|basis|steps?|resolution|averages?|blocks?)\b"
    r"|\b(?:every|each)\s+(?:hour|day|week|month|quarter|year)\b|\b(?:hour by hour|day by day|week by week)\b"
    # the period in front of the quantity; a named season, weather or day after a preposition; "nights only"
    rf"|\b(?:{_MONTH}|{_SEASON}|{_NAMED}|{_WEATHER}|Q[1-4]|hourly|daily|weekly|monthly|quarterly|(?:{_FLOW}|wet|dry)[- ](?:flows?|loads?|loading|hours?|weather|season)|(?:rush|peak)[- ]hour|storm[- ]?water|storm)\s+(?={_HOLDS})"
    rf"|\b(?:{_MONTH}|{_SEASON}|{_NAMED}|{_WEATHER}|Q[1-4]|storm|peak)\s+(?={_RATED})"
    r"|\b(?:in|during|over|at|outside|except)\s+(?:the\s+)?(?:(?!interest|longest)[a-z]+est|busy|quiet|cold|warm|hot|wet|dry|rainy)\s+(?:hours?|days?|weeks?|months?|quarters?|seasons?|periods?|times?)\b"
    r"|\b(?:today|tonight|yesterday|tomorrow|(?:this|last|next)\s+(?:hour|day|week|month|quarter|year|season))\b|\b(?:which|what)\s+(?:hour|day|week|month|quarter|season)s?\b"
    rf"|\b(?:in|during|over|at|on|after|before|throughout|through|for|every|each|this|last|by|outside(?:\s+of)?|excluding|ignoring|without|except(?:\s+(?:in|for|during|on|at))?|not counting)\s+(?:the\s+|any\s+|early\s+|late\s+)*(?:{_SEASON}|{_WEATHER}|{_NAMED}|Q[1-4])\b"
    rf"|\b(?:{_NAMED}|{_SEASON}|{_DAYS})\s+only\b|\bonly\s+(?:{_NAMED}|{_SEASON})\b"
    r"|\bat (?:all times|any (?:time|moment|point)|every moment)\b|\bcontinuously\b", re.I)
#: Any other "when ..." or "during ...": whatever it names, the stored totals cannot be split by it. A "when" that states a limit is not one
_WHILE = re.compile(r"\b(?:when(?:ever)?\s+(?!\w+ing\b|possible|needed|necessary|required|relevant|ranked|in doubt|only\b|simulated|run\b|modeled|tested|you\b|we\b|I\b|asked|compared|it comes|all\b|both\b)|"
                    r"during\s+(?!(?:(?:the|this|these|those|all|our|normal)\s+)*(?:(?:whole|entire|full|simulated|simulation|evaluation|one|same)\s+)*(?:year|simulations?|period|runs?|evaluation|window|tests?|testing|operations?|study|trials?|experiments?)\b))"
                    r"(?:(?!\b(?:and|but|with|while|keep\w*)\b)[^.;?!,\n\d]){2,60}", re.I)
#: A way of counting that is not the stored total: the whole limit is then another quantity
_RUN_LENGTH = re.compile(r"\b(?:consecutive(?:ly)?|successive(?:ly)?|contiguous|uninterrupted|back[- ]to[- ]back|unbroken|straight(?=\s+days?\b)|(?<=\bdays\s)straight|in a row|in succession|at a (?:time|stretch)|"
                         r"on end|(?:in|of) one stretch|streaks?|(?<=\bdays\s)running)\b", re.I)
#: the same, where they stand in a limit. "Which scenario has no ammonia violation?" and "compare the length of the violations" ask for the total
_ONE_BY_ONE = re.compile(r"\b(?:stretch(?:es)?|spells?|longest|length of|lasting|last(?=\s+(?:no|at|less|fewer|under|more|longer|up))|(?<=\bdays\s)each|"
                         rf"(?:no|any|each|every|single|individual|one)\s+(?:[\w-]+\s+){{0,2}}violation(?!\s+(?:days?|events?|limits?|duration|time|periods?|counts?|percent\w*|rate|frequency))|per (?:event|episode|violation)|each time)\b", re.I)
_PER = re.compile(r"\s*(?:/|(?:per|a|each|every)\s+)(?:\w+\s+)?(?:hour|day|week|fortnight|month|quarter|year|season)s?\b|\s*(?:weekly|monthly|yearly|annually|quarterly)\b", re.I)
#: "daily aeration energy", "a report every week": the period of something else
_OTHERS_PERIOD = re.compile(r"\b(?:reports?|meetings?|shifts?|review\w*|monitor\w*|operators?|need (?:this|it|an answer)|decid\w*|decision|work(?:ing|ed)?|ask(?:ed|ing)?|present\w*|due|"
                            r"deadline|budget|summary|upgrade|start(?:ed|ing)?|build|board|manager|boss|email|send|call)\b", re.I)


#: "less than 40 days ammonia, TSS under 10 days": ammonia already has the number before it
_OWN_NUMBER = re.compile(rf"\d[\d.,]*\s*(?:{_VIOLATION}\s+)?(?:days?|d|{_EVENT})\s+(?:in\s+violation\s+|violating\s+)?(?:(?:of|for|in|on)\s+)?(?:(?:the|modeled|effluent|both|either)\s+)*(?:{_VIOLATION}\s+(?:of|for|in)\s+)?(?:(?:the|modeled|effluent|both)\s+)*$", re.I)


def _ask(text: str, a: int, b: int, words: str, num=None, op: str = "", options=()) -> dict:
    """An open part. With no options it can only be left out; the ledger then marks the answer as partial."""
    return {"field": "form", "options": [], "source_span": text[a:b], "at": [a, b], "question": f'"{text[a:b]}" {words}',
            "pending": {"kind": "count", "limit": {"options": list(options), "operator": op, "value": num.value if num else 0.0,
                                                    "unit": "count" if options else ""}}}


def _skips(text: str) -> list[tuple[int, int]]:
    from .interpret import instruction_spans, quoted_spans
    named = [(a, b) for a, b in quoted_spans(text) if re.fullmatch(rf"\W*(?:{'|'.join(rx for rx, _ in COMPONENTS)})\W*", text[a:b], re.I)]
    # quotation marks around a pollutant's name alone set it off; they do not quote what somebody said
    return list(instruction_spans(text)) + [s for s in quoted_spans(text) if s not in named]


def _places(text: str, cons: list) -> list:
    """For each limit, (number, start, end) of the place in the text it was read from, or None when the words do not settle one place. The
    same limit written twice ("TSS ... at most 40 days; total nitrogen ... at most 40 days") is two places, in order."""
    keys = [(c.get("source_span") or "", c.get("value"), c.get("metric"), c.get("operator")) if c.get("origin", "text") == "text" else None for c in cons]
    out = []
    for n, key in enumerate(keys):
        span, value = key[:2] if key else ("", None)
        at = [m.start() for m in re.finditer(re.escape(span), text)] if span else []
        nums = [(f, i, i + len(span)) for i in at for f in find_numbers(text) if i <= f.start and f.end <= i + len(span) and f.value == value]
        whole = nums and len({x[0].start for x in nums}) == len(at)
        out.append(nums[0] if whole and (len(nums) == 1 or keys.count(key) == 1) else nums[keys[:n].count(key)] if whole and keys.count(key) == len(nums) else None)
    return out


def _bare(words: str) -> str:
    return _COUNTED.sub(" ", words)


def _joined(between: str) -> bool:
    return not _EITHER.search(between) and not find_numbers(between) and concentration._joins(_bare(between))


def _is_statistic(text: str, s: int, e: int) -> bool:
    return any(m.start < e and s < m.end for m in find_mentions(text))


def _limit_after(text: str, p) -> bool:
    """Does this pollutant have a number of its own right after it? Another quantity or an "and" in between ends its words."""
    n = next((f.start for f in find_numbers(text) if f.start >= p[1]), None)
    return n is not None and n - p[1] <= 60 and not re.search(r"[.;?!,&]|\b(?:and|plus|with|where|while|whose|having|but|or)\b", text[p[1]:n], re.I) and \
        not concentration._pollutants(text, p[1], n)


def _limit_before(text: str, p) -> bool:
    """Is this pollutant the one written right after a number ("10 days of COD", "40 COD violation events")?"""
    return bool(_OWN_NUMBER.search(text[:p[0]]) or re.search(r"(?<![\w.,])\d[\d.,]*\s+(?:(?:the|modeled|effluent|both)\s+)*$", text[:p[0]], re.I) and re.match(rf"\s+{_VIOLATION}", text[p[1]:], re.I))


def _divided(text: str, chain: list) -> tuple[list, list, bool]:
    """A list that stands between two limits: "10 days of COD and ammonia violations and TSS violations under 40 days". The first limit has
    its words up to the first "violations", the last limit has them from the last one on. What is between belongs to neither for sure."""
    part, parts = 0, [0]
    for p, q in zip(chain, chain[1:]):
        part += bool(re.search(_VIOLATION, text[p[1]:q[0]], re.I))
        parts.append(part)
    middle = list(zip(chain, parts))[1:-1]
    first = [p for p, n in middle if n == 0 and part]
    last = [p for p, n in middle if n == part and part]
    return first, last, len(first) + len(last) < len(middle)


def _is_goal(text: str, at: int) -> bool:
    """Is the quantity at this place what is ranked ("lowest ammonia and ..."), not one of the conditions?"""
    from .interpret import OBJECTIVE_CUE
    lead = text[concentration._part(text, at, at + 1)[0]:at]
    cue = [m.end() for m in re.finditer(OBJECTIVE_CUE, lead, re.I)]
    return bool(cue) and not re.search(OBJECTIVE_IN_LIST, lead[cue[-1]:], re.I)


def _stranger(text: str, a: int, b: int) -> bool:
    """Do words nothing here knows stand in this piece of a list ("total P", "foo bar")? They may name a pollutant, so the list is asked about:
    read past them, the pollutant on their other side would lose its limit without a word."""
    from .question import find_metrics
    from .interpret import OBJECTIVE_CUE, _scenario_patterns
    words = text[a:b]
    left = [w for w in re.findall(r"[A-Za-z][\w-]*", concentration._FILLER.sub(" ", _bare(words))) if w.lower() not in ("and", "plus", "as", "well", "along", "with", "a", "an", "or", "any", "all")]
    return 0 < len(left) <= 4 and not re.search(r"[.;?!]", words) and not find_numbers(words) and not concentration._VERB.search(words) and not find_metrics(words) and \
        not re.search(rf"{OBJECTIVE_CUE}|{OBJECTIVE_IN_LIST}|\b(?:under|below|over|above|within|than|most|least|up to|exceed\w*|is|are|be|but|while|so|then|still|also|which|that|scenarios?|runs?)\b", words, re.I) and not _scenario_patterns().TOKEN.search(words)


_NAMES = "|".join(rx for rx, _ in COMPONENTS)
#: right after a semicolon: the next name of a list, and one that is all there is up to the next mark ("...; TSS violations?")
_NEXT_NAME = re.compile(rf"\s*(?:(?:and|or|plus|the|effluent|mean|average|p95|95th percentile|of)\s+)*[\"'“‘]?(?:{_NAMES})", re.I)
_NAME_ALONE = re.compile(rf"\s*(?:(?:and|also|then|with|both|modeled|as well as)\s+|&\s*)*{_NEXT_NAME.pattern}[\"'”’]?(?:\s+(?:{_VIOLATION}|{_EVENT}|days?))*\s*(?=[;,.?!]|$)", re.I)


#: words that take a pollutant out of the conditions, and words that only ask to see or rank it
_LEFT_OUT = re.compile(r"\b(?:ignor\w*|disregard\w*|exclud\w*|except\w*|leav\w*|omit\w*|skip\w*|drop\w*|forget\w*|without|regardless|irrespective|not|no|never|nor|neither|\w+n['’]t|"
                       r"cannot|apart|aside|other than|unlimited|unrestricted|unconstrained|unbounded|uncapped)\b", re.I)
_SHOWN = re.compile(r"\b(?:show\w*|report\w*|list\w*|display\w*|tell|see|print|give|compar\w*|sort\w*|rank\w*|order\w*|best|worst|values?|what (?:is|are)(?![^;]*\b(?:lowest|least|best|smallest))|how (?:many|much))\b", re.I)
_CONDITION = re.compile(r"\b(?:with|where|keep\w*|holding|having|whose|when|if|given|subject to|while)\b", re.I)
#: between a number and the list it limits: "30 | days of violations for both | ammonia and TSS"
_COUNTS_FOR = re.compile(rf"(?:\s|{_VIOLATION}|{_EVENT}|\b(?:days?|d|of|for|in|violation|violating|the|both|modeled|effluent)\b)*", re.I)


#: what may stand before a list that is a condition without a word such as "with"
_PLAIN_LEAD = re.compile(rf"(?:\s|[:,\"'“‘]|\b(?:I|we|you)\s+(?:only\s+|also\s+)?(?:need|want|require|must have)\b|\b(?:the|both|modeled|effluent|low|also|and|of|need|require|{_VIOLATION}|days?)\b|{_STAT}|"
                         r"\b(?:mean|average|p95)\b)*", re.I)
#: a list that is opened by a mark: "under these constraints: | ammonia", "the lowest OCI (| ammonia"
_OPENED = re.compile(r"(?::|\(|\[|\s[-–—])\s*(?:(?:the|both|effluent)\s+)*$")
_SETTLED = re.compile(rf"\s*(?:{_VIOLATION}\s+)?(?:is|are|was|were|can be|may be)\s+(?:\w+\s+)?(?:irrelevant|unimportant|optional|fine|ok(?:ay)?|anything|handled|settled|done|covered|solved)\b", re.I)
#: where a clause ends; a colon only before the question itself ("...; ammonia: which scenario ...")
_CLAUSE_END = re.compile(r"[;?!\n]|\.(?!\d)|:(?=\s*(?:what|which|find|show|give|tell|lowest|minimi[sz]e|rank)\b)|$", re.I)


def _lists_before(text: str, at: int) -> list[tuple[int, int, str]]:
    """The lists of pollutants in the clause that ends at the semicolon at `at`: (start, end, what the words before and after make of it). "open"
    is a condition without a number, "limited" has one, "other" is left out, only shown, or ranked, and "unsure" is all the rest."""
    from .interpret import OBJECTIVE_CUE, _scenario_patterns
    from .question import find_metrics
    start = max([x.end() for x in re.finditer(r"[;?!\n]|\.(?!\d)", text[:at])], default=0)
    clause = re.sub(r"\(\d\)", "   ", text[:at])
    lists = []
    for p in concentration._pollutants(clause, start, at):
        if lists and _joined(clause[lists[-1][1]:p[0]]):
            lists[-1][1] = p[1]
        else:
            lists.append([p[0], p[1]])
    out = []
    for n, (a, b) in enumerate(lists):
        lo = lists[n - 1][1] if n else start
        numbers = [x for x in find_numbers(clause) if lo <= x.start and x.end <= a]
        if numbers and _COUNTS_FOR.fullmatch(clause[numbers[-1].end:a]) or any(b <= x.start < (lists[n + 1][0] if n + 1 < len(lists) else at) for x in find_numbers(clause)):
            out.append((a, b, "limited"))
            continue
        cues = [x for x in _CONDITION.finditer(clause, start, a)]
        near = max(lo, numbers[-1].end if numbers else lo)          # the words since the last list or number
        inside = max(near, cues[-1].end()) if cues else near
        lead, tail = clause[inside:a], clause[b:lists[n + 1][0] if n + 1 < len(lists) else at]
        if n + 1 < len(lists):       # "ammonia but not | COD": said of the next one
            tail = re.sub(r"\b(?:not|no|nor|never|without|except(?:\s+for)?|excluding|ignoring|disregarding|regardless of|other than|apart from)\s+(?:the\s+)?$", "", tail, flags=re.I)
        earlier = _LEFT_OUT.search(clause, near, cues[-1].start()) if cues and near < cues[-1].start() else None
        # "ignore runs with ammonia", but not "excluding S075 with ammonia" or "I do not know which has the lowest OCI with ammonia"
        apart = earlier and not (re.search(OBJECTIVE_CUE, clause[earlier.end():cues[-1].start()], re.I) or _scenario_patterns().TOKEN.search(clause[earlier.end():cues[-1].start()]))
        goal = [x.end() for x in re.finditer(OBJECTIVE_CUE, clause[start:a], re.I)]
        said = lead if cues or not goal else clause[max(near, start + goal[-1]):a]         # "give me the lowest OCI: | ammonia"
        beside = re.search(r"(?:,|&|\b(?:and|plus|as well as))\s*(?:(?:the|both|effluent)\s+)*$", said, re.I)
        if _LEFT_OUT.search(said) or _LEFT_OUT.search(tail) or _SETTLED.match(tail) or apart or _is_goal(clause, a) and not beside and not _OPENED.search(said):
            kind = "other"
        elif re.search(r"\bvalues?\b", said + tail, re.I) and cues:
            kind = "unsure"
        elif _SHOWN.search(said):
            kind = "other"
        elif cues or near == start and _PLAIN_LEAD.fullmatch(lead) or numbers and beside or _OPENED.search(said) or \
                goal and find_metrics(clause[start + goal[-1]:a]) and (beside or re.search(r"\b(?:for|at|need|want|require)\s*$", said, re.I)):
            kind = "open"
        else:       # nothing says why it is named: it is asked about, never passed over
            kind = "unsure"
        out.append((a, b, kind))
    return out


def _listed(text: str, loose: bool = False) -> str:
    """The text with a semicolon that only separates the names of one list read as a comma: "with ammonia; TSS violations under 30 days". The
    length stays the same. A list that has its number already ends there when the next clause has one too. `loose` also takes in a name that
    stands alone after a limit, for the check that nothing was passed over."""
    from .interpret import OBJECTIVE_CUE
    for m in re.finditer(r";[;\s]*", text) if ";" in text else ():
        name, join = _NEXT_NAME.match(text, m.end()), False
        lists = _lists_before(text, m.start()) if name else []
        if lists and _joined(re.sub(r"[\"'”’]", " ", text[lists[-1][1]:m.start()]) + ","):
            rest = re.match(r"(?:[^;?!\n.]|\.(?=\d))*", text[m.end():]).group(0)
            join = lists[-1][2] == "open" or lists[-1][2] == "limited" and not find_numbers(rest) and not _LEFT_OUT.search(rest) and \
                not _SHOWN.search(rest) and not re.search(r"\b(?:reference|information|info|context|is|are|can|may|could|does|do|matters?|irrelevant|optional)\b", rest, re.I)       # "...; ammonia can be anything"
        elif name and not lists:        # "with total P; ammonia violations under 10 days"
            start = max([x.end() for x in re.finditer(r"[;?!\n]|\.(?!\d)", text[:m.start()])], default=0)
            cue = [x.end() for x in _CONDITION.finditer(text, start, m.start())]
            item = text[cue[-1]:m.start()] if cue else ""
            join = 0 < len(item.split()) <= 6 and not (find_numbers(item) or re.search(OBJECTIVE_CUE, item, re.I) or concentration._VERB.search(item) or _LEFT_OUT.search(item))
        if join or loose and _NAME_ALONE.match(text, m.end()):
            text = text[:m.start()] + ",".ljust(m.end() - m.start()) + text[m.end():]
    return text


def _left_open(interp: dict, cons: list, text: str, skip, asked) -> list:
    """A question for each condition that a semicolon ends before it has a limit, whatever follows: "with ammonia; fewer than 30 days of TSS
    violations". Read past it, the pollutant would only be a value to show."""
    if not cons and not asked:
        return []
    used = {str(c.get("metric")) for c in cons} | {str((interp.get("objective") or {}).get("metric"))}
    # a limit on the mean or the 95th percentile is not one on the violations that a bare name stands for
    comps = {_comp(x) for x in used} | {concentration._component((interp.get("objective") or {}).get("metric"))}
    busy = list(skip) + [tuple(q["at"]) for q in [*(interp.get("clarifications") or []), *asked] if isinstance(q, dict) and q.get("at")]
    said = " ".join(q.get("source_span") or "" for q in interp.get("clarifications") or [] if isinstance(q, dict))
    out = []
    # each clause that a semicolon ends or begins
    for m in _CLAUSE_END.finditer(text):
        if m.group(0) != ";" and ";" not in (re.findall(r"[;?!\n]|\.(?!\d)", text[:m.start()]) or [""])[-1]:
            continue
        for a, b, kind in _lists_before(text, m.start()):
            stats = {x.comp: (x.start, f"{'fw_mean' if x.stat == 'mean' else x.stat}_{x.comp}") for x in find_mentions(text) if x.start < b and a < x.end and not x.of_violations}
            if kind in ("open", "unsure") and any((stats[c][1] not in used if c in stats else c not in comps) and not any(s < y and x < e for s, e in busy) and text[x:y] not in said
                                      for x, y, c in concentration._pollutants(text, a, b)):
                out.append(_ask(text, min([a] + [x for x, _ in stats.values()]), b, "is named beside a limit, but no limit in the question plainly belongs to it. Nothing was "
                                "assumed. Leave this part out, or ask a new question that gives each pollutant its limit."))
    return out


#: words right before a pollutant that set it aside. "do not exceed", "no more than" and "without exceeding" limit it, and are not here
_SET_ASIDE = re.compile(
    r"(?:\b(?:ignor(?:e|es|ing)|disregard(?:s|ing)?|exclud(?:e|es|ing)|omit(?:s|ting)?|skip(?:s|ping)?|drop(?:ping)?|forget(?:ting)?|except|excepting|regardless|irrespective|leav(?:e|ing) (?:out|aside)|"
    r"(?:set|put)(?:ting)? aside|apart from|aside from|other than|rather than|never mind|without|not|unlimited|unrestricted|unconstrained|uncapped|unbounded|"
    r"(?:no|without(?: a| any)?) (?:limits?|constraints?|restrictions?|caps?|conditions?|requirements?)|"
    r"(?:\w+n['’]t|not|never|no need to|without) (?:care|worry|bother|mind|need|limit|constrain|restrict|cap|include|consider|count|check|looking|limiting|constraining|restricting|including|considering|counting|checking|"
    r"caring|worrying|worried|interested|concerned|bothered)|no (?:regard|concern|need))\b)"
    rf"(?:\s+(?:about|for|of|on|to|in|at|with|any|all|the|both|its|modeled|effluent|{_VIOLATION}|limits?|constraints?))*\s+[\"'“‘]?$", re.I)
_NOT_ASIDE = re.compile(r"(?:\b(?:not|never|cannot|without)|n['’]t)\s+(?:\w+ly\s+)?$", re.I)      # "do not ignore ammonia"
#: the same, right after it: "ammonia does not matter"
_NO_MATTER = re.compile(rf"[\"'”’]?(?:\s+(?:{_VIOLATION}|days?|{_EVENT}|limits?))*\s*(?:(?:is|are|can be|may be|being)\s+)?(?:\w+ly\s+)?(?:ignored|disregarded|excluded|omitted|left out|set aside|aside|unlimited|unrestricted|"
                        r"irrelevant|unimportant|optional|anything|(?:not|n['’]t) (?:matter|important|relevant|limited|constrained|restricted|considered|included|counted|a concern)|"
                        r"(?:do|does|did)(?:n['’]t| not) (?:matter|count|apply)|(?:is|are)n['’]t (?:important|relevant|limited|a concern))\b", re.I)


@remember
def _set_aside(text: str) -> tuple[set, set]:
    """(where the pollutants stand that the user sets aside, where the ones stand for which that is open). "Ignoring ammonia, TSS
    violations under 30 days" sets ammonia aside: the comma ends it. "Ignoring ammonia and TSS violations under 30 days" may mean both, and
    in "ignoring ammonia, COD, TSS violations ..." nothing says where it ends."""
    names, aside, undecided = concentration._pollutants(text), set(), set()
    comma = lambda gap: bool(re.search(r"[,;]", gap))  # noqa: E731
    follows = lambda i: i + 1 < len(names) and (_joined(text[names[i][1]:names[i + 1][0]]) or  # noqa: E731
                                                bool(re.fullmatch(rf"(?:\s+{_VIOLATION})?,?\s+(?:or|nor)\s+", text[names[i][1]:names[i + 1][0]], re.I)))
    for i, p in enumerate(names):
        lead = _SET_ASIDE.search(text[max(0, p[0] - 90):p[0]])
        if lead and not _NOT_ASIDE.search(text[:max(0, p[0] - 90) + lead.start()]):
            last = i
            while follows(last) and not comma(text[names[last][1]:names[last + 1][0]]):
                last += 1
            limited = _limit_after(text, names[last])
            if last > i and limited:            # "ignoring ammonia and TSS violations under 30 days"
                undecided.update(n[0] for n in names[i:last + 1])
                continue
            if limited:                         # "without ammonia violations over 30 days": the number is its own
                continue
            aside.update(n[0] for n in names[i:last + 1])
            rest = last + 1
            while follows(last) and follows(rest):
                if comma(text[names[rest][1]:names[rest + 1][0]]):
                    undecided.update(n[0] for n in names[last + 1:rest + 2])
                rest += 1
        if _NO_MATTER.match(text, p[1]):
            first = i
            while first and follows(first - 1) and not comma(text[names[first - 1][1]:names[first][0]]):
                first -= 1
            aside.update(n[0] for n in names[first:i + 1])
    return aside, undecided


def _group(text: str, num, comp: str) -> tuple[list, bool]:
    """(the other pollutants that share this number's limit, does anything in the list make that unclear). A pollutant with a
    number of its own is not part of the list; one with a named statistic is another quantity, and is asked about."""
    from .interpret import OBJECTIVE_CUE
    text = _listed(text)
    every = concentration._pollutants(text)
    own = [p for p in every if p[2] == comp]
    before = [p for p in own if p[1] <= num.start and not find_numbers(text[p[1]:num.start])]
    after = [p for p in own if p[0] >= num.end]
    if before and after and _limit_before(text, after[0]) and not find_numbers(text[num.end:after[0][0]]) and not _limit_after(text, before[-1]):
        before = []         # "lowest TSS with under 10 days of TSS and ammonia violations"
    out, unclear = [], False
    aside, undecided = _set_aside(text)

    def joined(gap: str) -> bool | None:        # None: joined by "or"
        if _EITHER.search(gap) and concentration._joins(_bare(_EITHER.sub("and", gap))) and not find_numbers(gap):
            return None
        return _joined(gap)
    if before:
        at = before[-1][0]
        for p in reversed([p for p in every if p[1] <= at]):
            if p[0] in aside:       # "ignoring ammonia, TSS violations under 30 days"
                break
            gap = text[p[1]:at]
            how = joined(gap)
            if how is False or re.search(OBJECTIVE_CUE, gap, re.I):
                if how is False and concentration._SEPARATOR.search(gap) and _stranger(text, p[1], at):
                    out.append(p)
                    unclear = True
                break
            unclear = unclear or how is None
            if _is_statistic(text, p[0], p[1]):
                if not _is_goal(text, p[0]):
                    out.append(p)
                    unclear = True
                break
            if _limit_before(text, p):
                _, out, doubt = _divided(text, [p, *reversed(out), before[-1]])
                unclear = unclear or doubt
                break
            out.append(p)
            at = p[0]
        # "with total P and ammonia violations under 10 days": the list may begin before the first name known here
        part = max([m.end() for m in re.finditer(r"[;?!\n]|\.(?!\d)", text[:at])], default=0)
        cue = [m.end() for m in re.finditer(rf"{OBJECTIVE_IN_LIST}|\bof\b", text[part:at], re.I)]
        if cue and not any(p[0] in aside for p in every if part <= p[0] < at) and not (out and _limit_before(text, out[-1])) and re.search(r"(?:,|&|\+|\band|\bplus)\s*(?:the\s+)?$", text[part + cue[-1]:at], re.I) and _stranger(text, part + cue[-1], at):
            out.append((part + cue[-1] + len(text[part + cue[-1]:at]) - len(text[part + cue[-1]:at].lstrip()), at, "?"))
            unclear = True
        if out:
            first = min(p[0] for p in out)
            # "lowest ammonia and TSS violations under 30 days": the first one may be the goal
            if _is_goal(text, first) or _EITHER.search(text[max(concentration._part(text, first, first + 1)[0], first - 12):first]):
                unclear = True
    elif after:
        at = after[0][1]
        for p in [p for p in every if p[0] >= at]:
            if p[0] in aside:       # "fewer than 30 days of TSS violations, ammonia does not matter"
                break
            gap = text[at:p[0]]
            how = joined(gap)
            if how is False:
                if concentration._SEPARATOR.search(gap) and not _limit_after(text, p) and _stranger(text, at, p[0]):
                    out.append(p)
                    unclear = True
                break
            if _limit_after(text, p):
                out, _, doubt = _divided(text, [after[0], *out, p])
                unclear = unclear or doubt
                break
            unclear = unclear or how is None or _is_statistic(text, p[0], p[1])
            out.append(p)
            at = p[1]
    lo = min([p[0] for p in out] + [num.start] + ([before[-1][0]] if before else []))
    hi = max([p[1] for p in out] + [num.end] + ([after[0][1]] if after and not before else []))
    end = next((m.start() for m in re.finditer(r"[;?!\n,]|\.(?!\d)", text) if m.start() >= hi), len(text))
    start = max([m.end() for m in re.finditer(r"[;?!\n,]|\.(?!\d)", text) if m.end() <= lo], default=0)
    around = text[start:end]
    unclear = unclear or bool(_THE_REST.search(text[lo:end])) or any(p[0] in undecided for p in out)
    if out:
        unclear = unclear or bool(_COMBINED.search(around)) or bool(re.search(r"\brespectively\b", text, re.I))
        # "under 30 and 10 days": two numbers for the list
        unclear = unclear or bool(re.match(r"\s*(?:days?\s*)?(?:,|/|and|or)\s*\d[\d.,]*\s*(?:days?|d)\b(?!\s*(?:of|for)\b)", text[num.end:], re.I))
    return out, unclear


def _extent(text: str, num, a: int, b: int) -> tuple[int, int]:
    """The limit's own words: its quoted span and the words of its count right after it ("at most 100 | events")."""
    tail = re.match(rf"\s+(?:{_VIOLATION}\s+)?(?:{_EVENT}|days?)(?:\s+of\s+{_VIOLATION})?", text[max(b, num.end):], re.I)
    return a, max(b, num.end) + (tail.end() if tail else 0)


def _count(text: str, num, a: int, b: int) -> str:
    """Which stored count the words name: "viol_days_", "viol_events_", "rate" (several could be meant) or "both"."""
    a, b = _extent(text, num, a, b)
    words = text[a:b]
    days = bool(re.search(r"\b(?:days?|duration|time)\b(?!s)", words, re.I)) or bool(re.match(r"\s*d\b", text[num.end:], re.I))
    lead = text[max(0, a - 60):a]
    lead = lead[max([m.end() for m in re.finditer(r"[.;?!,\n]|\b(?:and|with|while|but)\b", lead, re.I)], default=0):]
    counted = bool(re.search(rf"\b{_EVENT}", words, re.I)) or not days and bool(_NUMBER_OF.search(lead) or re.search(
        rf"\b(?:number|count)\s+of\b(?!\s+days)|\b{_VIOLATION}\s+counts?\b", words, re.I))
    if re.search(r"\b(?:percent(?:age)?|share|fraction|proportion)s?\s+of\s+(?:the\s+|all\s+)?(?:time|days|hours|year)\b", lead, re.I):
        return "share"
    if re.search(r"\b(?:percent(?:age)?|share|fraction|proportion)s?\b", words, re.I):
        return "both" if counted or days else "share"
    if _RATE.search(words) or _RATE.search(lead) and not days:
        return "rate"
    return "both" if counted and days else "viol_events_" if counted else "viol_days_"


def _comp(metric) -> str | None:
    m = re.match(r"viol_(?:days|events|pct)_(\w+)$", str(metric or ""))
    return m.group(1) if m else None


def _violation_limits(cons: list, text: str, skip) -> tuple[list, list]:
    """The limits with every shared pollutant and the right count, and the questions for what the words leave open."""
    out, asks = [], []
    for c, at in zip(cons, _places(text, cons)):
        comp = _comp(c.get("metric"))
        at = at if comp else None
        if at is None or any(x <= at[0].start < y for x, y in skip):
            out.append(c)
            continue
        num, a, b = at
        others, unclear = _group(text, num, comp)
        lo = min([a] + [p[0] for p in others])
        hi = max([b] + [p[1] for p in others])
        kind = _count(text, num, lo, hi)
        x, y = _extent(text, num, lo, hi)
        op = c.get("operator") or ""
        if unclear:
            asks.append(_ask(text, x, y, "names more than one pollutant, and the words do not say plainly whether one limit applies to each of them. Nothing was "
                             "assumed. The data holds each pollutant on its own, never a combined total. Leave this part out, or ask a new question that "
                             "gives each pollutant its limit.", num, op))
            continue
        if kind == "share":
            if not 1 < c["value"] <= 100 or not all(dataset_context.has_metric(f"viol_pct_{k}") for k in [comp, *(p[2] for p in others)]):
                asks.append(_ask(text, x, y, "limits a share of the time in violation, in percent. That number, or that share, cannot be checked here. Leave this part "
                                 "out, or ask a new question with a number of days.", num, op))
                continue
            kind = "viol_pct_"
        if kind == "both":
            asks.append(_ask(text, x, y, "counts in more than one way (events, days or a share of the time). The data holds each on its own. Leave this part out, or ask a new question with one of them.", num, op))
            continue
        if kind == "rate":
            options = [m for m in (f"viol_events_{comp}", f"viol_pct_{comp}") if m in METRICS and dataset_context.has_metric(m)] if not others else []
            asks.append(_ask(text, x, y, "does not say which stored count is meant: the number of violation events, or the share of the time in violation. "
                             "Choose one, or leave this part out." if options else "names no single stored count. Leave this part out, or ask a new question "
                             "with a number of days or events.", num, op, options))
            continue
        c = {**c, "metric": c["metric"] if c["metric"].startswith("viol_pct_") else kind + comp}
        if kind == "viol_events_" and x <= a and b <= y:
            c.update(source_span=text[a:y], unit="events")
        out.append(c)
        for s, e, other in sorted(others):
            metric = kind + other
            if any(k.get("metric") == metric and k.get("value") == c["value"] and k.get("operator") == op for k in [*cons, *out]):
                continue
            out.append({**c, "metric": metric, "source_span": text[min(s, a if a <= num.start else num.start):max(e, y)] if s < num.start else text[a:max(e, y)]})
    return out, asks


def _passed_over(interp: dict, cons: list, text: str, skip, asked) -> list:
    """A last check: a pollutant that stands in the same condition as a limit, and that no limit, goal or question took. It would be shown as a
    value and nothing would say that its condition was dropped."""
    from .interpret import OBJECTIVE_CUE
    done = {_comp(c.get("metric")) or concentration._component(c.get("metric")) for c in cons} | {_comp((interp.get("objective") or {}).get("metric")) or
                                                                                                  concentration._component((interp.get("objective") or {}).get("metric"))}
    busy = list(skip) + [tuple(q["at"]) for q in [*(interp.get("clarifications") or []), *asked] if isinstance(q, dict) and q.get("at")]
    said = " ".join(q.get("source_span") or "" for q in interp.get("clarifications") or [] if isinstance(q, dict))
    out, listed = [], _listed(text, loose=True)
    aside = _set_aside(text)[0]
    for c, at in zip(cons, _places(text, cons)):
        if at is None or not (_comp(c.get("metric")) or concentration._component(c.get("metric"))):
            continue
        num, a, b = at
        start = max([m.end() for m in re.finditer(r"[;?!\n]|\.(?!\d)", listed[:num.start])], default=0)
        cue = [m.end() for m in re.finditer(rf"{OBJECTIVE_IN_LIST}|{OBJECTIVE_CUE}", text[start:num.start], re.I)]
        lo = start + cue[-1] if cue else a
        end = next((m.start() for m in re.finditer(r"[;?!\n]|\.(?!\d)", listed) if m.start() >= num.end), len(text))
        after = next((m.start() for m in re.finditer(rf"{OBJECTIVE_IN_LIST}|{OBJECTIVE_CUE}|\b(?:while|but|so|which|what|show|report|list|give|tell|compare)\b", text[num.end:end], re.I)), end - num.end) + num.end
        for x, y, comp in concentration._pollutants(text, min(lo, a), after):
            if comp not in done and x not in aside and not any(s < y and x < e for s, e in busy) and text[x:y] not in said and not _limit_after(text, (x, y, comp)) and \
                    not re.search(r"\b(?:show\w*|report\w*|list|display|tell|see|know|print|compare|regardless of|whatever)\b", text[max(start, x - 40):x], re.I):
                out.append(_ask(text, min(x, a), max(y, b), f'names "{text[x:y]}" beside a limit, and the words do not say plainly whether the limit applies to it. Nothing was '
                                "assumed. Leave this part out, or ask a new question that gives each pollutant its limit.", num, c.get("operator") or ""))
                busy.append((min(x, a), max(y, b)))
    return out


def _time_asks(interp: dict, cons: list, text: str, skip) -> tuple[list, list]:
    """(the limits that stay, a question for each time condition). The data holds results over the whole simulated period only."""
    from .interpret import deterministic_unsupported
    done = list(skip) + [tuple(q["at"]) for q in interp.get("clarifications") or [] if isinstance(q, dict) and q.get("at")] + \
        [u["_range"] for u in deterministic_unsupported(text)] + \
        [(m.start, m.end) for m in find_mentions(text) if m.stat == "window" or m.of_violations] + \
        [(c.a, c.b) for c in concentration.conditions(text) if c.problem]
    free = lambda a, b: not any(x < b and a < y for x, y in done)  # noqa: E731
    asks, gone = [], set()
    for n, (c, at) in enumerate(zip(cons, _places(text, cons))):            # another way of counting: the whole limit is another quantity
        if at is None or not _comp(c.get("metric")):
            continue
        num, a, b = at
        x, y = _extent(text, num, a, b)
        end = next((m.start() for m in re.finditer(r"[;?!\n,]|\.(?!\d)|\band\b|\bwith\b|\bwhile\b", text[y:], re.I)), len(text) - y) + y
        lead = concentration._part(text, a, b)[0]
        lead = max([m.end() for m in re.finditer(r"\b(?:with|and|while|but|where)\b", text[:a], re.I) if m.end() > lead], default=lead)
        run = _RUN_LENGTH.search(text, lead, end) or _ONE_BY_ONE.search(text, lead, end)
        if run and run.group(0).lower() in ("last", "lasting") and re.match(r"[^.;?!,]{0,20}\b(?:in total|altogether|overall|in all|total)\b", text[num.end:], re.I):
            run = None          # "violations that last under 5 days in total"
        if run and run.group(0).lower() == "each" and sum(k.get("value") == c["value"] and k.get("operator") == c.get("operator") for k in cons) > 1:
            run = None          # "ammonia and TSS violations under 30 days each": each pollutant
        unit = re.match(r"\s*(?:days?|d\b|events?|times)", text[num.end:], re.I)
        per = _PER.match(text, num.end + unit.end()) if unit else None
        if (run or per) and free(x, max(y, (run or per).end())):
            x = min(x, run.start()) if run else x
            y = max(y, (run or per).end())
            y += len(re.match(r"(?:\s+(?:days?|events?)\b)?", text[y:], re.I).group(0))
            if not any(q["at"] == [x, y] for q in asks):
                asks.append(_ask(text, x, y, ("limits how long one uninterrupted violation lasts" if run else "limits a rate for each shorter period") +
                                 ". The data holds totals over the whole simulated period only, so this cannot be checked, and the total was not put in "
                                 "its place. Leave this part out, or ask a new question with a limit on the total.", num, c.get("operator") or ""))
            gone.add(n)
    done += [tuple(q["at"]) for q in asks]
    from .question import find_metrics
    from .interpret import _scenario_patterns
    found = [(m.start(), m.start() + len(m.group(0).rstrip())) for rx in (_WHEN, _RUN_LENGTH) for m in rx.finditer(text)]
    found += [(m.start(), m.start() + len(m.group(0).rstrip())) for m in _WHILE.finditer(text)
              if not find_metrics(m.group(0)) and not concentration._pollutants(m.group(0)) and not _scenario_patterns().TOKEN.search(m.group(0)) and
              not re.search(rf"\b(?:{_VIOLATION}|time ?-?steps?|configurations?|routing|simulat\w*|scenarios?|limits?|energy|cost|cheap\w*)\b", m.group(0), re.I)]
    for a, b in sorted(found):
        x, y = concentration._part(text, a, b)
        if re.match(r"(?:today|tonight|yesterday|tomorrow|this|last|next)\b", text[a:], re.I) and \
                (not find_metrics(text[x:y]) or re.match(r"\s*,?\s*(?:I|we|you|let|please|my|our)\b", text[b:], re.I)):
            continue            # "The board meets tomorrow.", "Today I need ..."
        if not free(a, b) or _OTHERS_PERIOD.search(text[max(x, a - 40):a]) or _OTHERS_PERIOD.search(text[b:min(y, b + 25)]) or \
                re.search(r"\b(?:kWh|energy|electricity|cost|flow)\s*(?:/\s*)?$", text[max(0, a - 14):a], re.I) and re.match(r"(?:per|each|every|daily)\b", text[a:], re.I) or \
                re.match(r"\s*(?:scenario|run|configuration|step|time-?step)s?\b", text[b:], re.I):
            continue
        asks.append(_ask(text, a, b, "says when a condition holds. The stored results cover the whole simulated period and cannot be split by time, season or "
                         "flow, so this cannot be checked. Leave it out to use the whole period: the answer is then marked as partial."))
        done.append((a, b))
    return [c for n, c in enumerate(cons) if n not in gone], asks


def hold(interp: dict, text: str) -> dict:
    """The first reading of a question with its violation limits and time conditions held to the words. A reading the user has already
    answered questions about is left as they settled it."""
    if not concentration._shape_ok(interp) or not all(isinstance(c.get("metric"), str) for c in interp["constraints"]):
        return interp           # reported as malformed by the validator (rule R1)
    if clauses.ledger(interp) or interp.get("selection_origin") or any(c.get("origin", "text") != "text" for c in interp["constraints"]):
        return interp
    text = text or ""
    skip = _skips(text)
    cons, asks = _violation_limits(interp["constraints"], text, skip)
    missed = _passed_over(interp, cons, text, skip, asks)
    if missed:          # the limit beside it is part of the same open condition
        cons = [c for c, at in zip(cons, _places(text, cons)) if not (at and any(s <= at[0].start < e for s, e in [q["at"] for q in missed]))]
        asks += missed
    if ";" in text:
        asks += _left_open(interp, cons, text, skip, asks)
    from .question import find_metrics
    decides = bool(find_metrics(text) or cons or asks or interp.get("objective") or interp.get("clarifications") or interp.get("comparison_requested"))
    more = []
    # "Predict next week's ammonia" is declined for what it asks, not for its period
    declined = re.search(r"\b(?:predict|forecast|project(?:ed|ion))\w*", text, re.I) and not (cons or asks or interp.get("objective") or interp.get("comparison_requested"))
    if decides and not declined:
        cons, more = _time_asks({**interp, "clarifications": [*(interp.get("clarifications") or []), *asks]}, cons, text, skip)
    if cons == interp["constraints"] and not asks and not more:
        return interp
    asks += more
    # the general question about the same words gives way to the one that says what is wrong with them
    kept = [q for q in interp.get("clarifications") or [] if not (isinstance(q, dict) and q.get("field") == "form" and not q.get("at") and not q.get("failures") and
            (q.get("pending") or {}).get("kind") in (None, "unit", "number_words", "constraint_check", "or_limits") and q.get("source_span") and
            any(q["source_span"] in text[a["at"][0]:a["at"][1]] for a in asks))]
    return {**interp, "constraints": cons, "clarifications": kept + asks}


def undecided_list(text: str, cons: list) -> list[tuple[int, int]]:
    """Where a pollutant is listed with one that has a limit. It belongs to that condition, so it is never only a value to show."""
    out = []
    for c, at in zip(cons, _places(text, cons)):
        comp = _comp(c.get("metric"))
        if at and comp:
            out += [p[:2] for p in _group(text, at[0], comp)[0]]
    return out


def shares_limit(text: str, num, comp: str, metric: str) -> bool:
    """Is the pollutant of `metric` plainly listed with `comp`, the one beside this number?"""
    others, unclear = _group(text, num, comp)
    return not unclear and any(p[2] == _comp(metric) for p in others)
