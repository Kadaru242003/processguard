"""Which scenarios a request may run on, as a proposal the user confirms before anything is computed.

The readers (the fixed grammar or a model) and the validator still read the question. This module does not improve that
reading: it decides whether the set of scenarios needs the user's confirmation, and what to show. A question that names a
scenario, or narrows the scenarios in another way, is never run before the user has confirmed the exact set.

The proposal is made from a closed vocabulary. `read` understands a few plain sentence shapes and gives up on every other
word, so a wording it was not written for is never guessed at: no set is proposed and the user picks the scenarios. An
unknown word can therefore only cost a choice, never a wrong set. The text is walked once, token by token; no pattern here
can backtrack over a list of scenarios.
"""
from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

from .metrics import METRICS
from .scenario_ids import ScenarioIds

#: What a proposal rests on
CLEAR, CHOSEN, UNRESOLVED = "clear", "chosen", "unresolved"

_TOKEN = re.compile(r"[A-Za-z]+[0-9]*|[0-9]+(?:\.[0-9]+)?|\n|\S")
_NUMBER = re.compile(r"[0-9]")

_NOUN = frozenset("the scenario scenarios run runs".split())
_LIST_AND = frozenset(", and & +".split())
_LIST_ANY = _LIST_AND | frozenset("or / vs versus with to".split())
_ORDERS = frozenset("exclude omit skip drop remove leave".split())
_LEAVE_OUT = _ORDERS - {"leave"} | frozenset("excluding omitting skipping dropping removing without except".split())
_ASKS = frozenset("which what is are how has have does do".split())
_STATES = frozenset("is are has have do does".split())
_FILLER = frozenset("and but also please then now finally".split())
_SELECT = frozenset("compare comparing use using rank ranking between among".split())
_GOVERNS = _SELECT | frozenset("of for only show tell give list report keep".split())
_RANKS = frozenset("which lowest highest least most best worst fewest smallest largest better worse lower higher fewer less "
                   "more compare comparing rank ranking cheapest".split())
_COMPARED = frozenset("better worse lower higher fewer less more cheaper smaller larger".split())
_BOUND = frozenset("under below above over within than most least exceeding".split())
_EVERY = frozenset("all every each".split())
#: Words that say nothing about which scenarios to use. Every word outside this set, and outside the shapes read below,
#: leaves the choice to the user. Words that could turn, limit or undo a selection must never be added.
_NEUTRAL = _NOUN | _SELECT | _RANKS | _COMPARED | frozenset("""
a an and are at both by days day d do does effluent flow for g had has have having how in is it its kg keep keeping kwh
l limit limits m3 mean average me mg min minute minutes of on or p95 percentile pe pu please s show tell give list report
per the their them these this those we what when where while with who year
aeration ae ammonia ammonium blower bod5 bod cod compared comparison concentration concentrations consumption cost costs
demand eqi energy index mixing methane nh nitrogen ntot oci operating operational production pumping power quality score
scores sludge snh solids subtotal suspended total tn tss value values violation violations weighted metric metrics
only
""".split()) - frozenset("it its them their these this those who when where".split())
_PUNCT = frozenset(", / & + % < > =".split())

_WANTS = _ASKS | frozenset("? tell show give say explain describe list who why when where".split())

_RUN_NOUN = frozenset("scenario scenarios run runs option options case cases one ones setting settings level levels".split())
#: A result a question can set a limit on or rank by. Any other thing that is left out or kept is a scenario.
_RESULT = frozenset("""violation violations violate violates violating limit limits ammonia ammonium nh snh nitrogen tn ntot nitrate tss solids
 cod bod bod5 eqi oci energy electricity power cost costs score index concentration concentrations""".split())
_NUMBER_NAMES = frozenset("zero oh one two three four five six seven eight nine ten eleven twelve fifteen twenty thirty forty fifty sixty seventy eighty ninety hundred".split())
_COUNT = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}


def _sentences(text: str) -> list[list[str]]:
    """The tokens of each sentence; one that ends in a question mark keeps it. A full stop inside a number belongs to the
    number."""
    out, cur = [], []
    for m in _TOKEN.finditer(text):
        t = m.group()
        end = m.end() == len(text) or text[m.end()].isspace()
        if t in ";:\n" or (t in ".?!" and (end or t == "." and text[m.end()] in ".")):
            out.append(cur + ["?"] if t == "?" else cur)
            cur = []
        else:
            cur.append(t)
    return [s for s in [*out, cur] if s]


class _Unclear(Exception):
    pass


class _Wide:
    """Pairs with other scenarios between them: "R080 to R140" may be a range."""

    def __init__(self, ids):
        self.at = {s: i for i, s in enumerate(ids)}

    def __contains__(self, pair) -> bool:
        return abs(self.at[pair[0]] - self.at[pair[1]]) > 1


def _with_lists(tokens: list[str], sid) -> list:
    """The sentence in lower case with every list of ids as one (ids, separators) entry."""
    out: list = []
    i, n = 0, len(tokens)
    while i < n:
        one = sid(tokens[i])
        if one is None:
            out.append(tokens[i].lower())
            i += 1
            continue
        ids, seps = [one], set()
        i += 1
        while i < n:
            j, between = i, []
            while j < n and sid(tokens[j]) is None and len(between) < 4 and tokens[j].lower() in _LIST_ANY | _NOUN:
                between.append(tokens[j].lower())
                j += 1
            if j >= n or sid(tokens[j]) is None or not set(between) - _NOUN:
                break
            ids.append(sid(tokens[j]))
            if between[0] == "," and "and" in seps or "with" in between and seps:
                seps.add("?")       # "S075 and S100, S125 ..." and "S100 and S125 with S075": two lists, not one
            seps |= set(between) - _NOUN
            i = j + 1
        out.append((tuple(dict.fromkeys(ids)), frozenset(seps)))
    return out


def _is_list(x) -> bool:
    return isinstance(x, tuple)


def _neutral(words: list, earlier: bool) -> bool:
    """True when every word is known to say nothing about the selection. `earlier`: a list stands before these words."""
    i, n = 0, len(words)
    while i < n:
        w = words[i]
        if w == "at" and not (i + 2 < n and words[i + 1] in ("least", "most") and _NUMBER.match(words[i + 2])):
            return False            # "S075 and S100 at least", "at the cost of S075"
        if w in _BOUND and i + 1 < n and _NUMBER.match(words[i + 1]):
            i += 2          # "under 30", "less than 30", "at most 30"
            continue
        if w in ("<", ">", "="):
            if i + 1 < n and (words[i + 1] == "=" or _NUMBER.match(words[i + 1])):
                i += 1 if words[i + 1] == "=" else 2
                continue
            return False
        if w == "than":     # "S075 better than S100": the comparison needs both sides named
            if not (earlier and i and i == n - 1 and any(x in _COMPARED for x in words[:i])):
                return False
        elif w == "of" and i and words[i - 1] in ("limit", "limits") and i + 1 < n and _NUMBER.match(words[i + 1]):
            i += 2
            continue
        elif w == "'":
            if not (i + 1 < n and words[i + 1] == "s"):
                return False
            i += 1
        elif w == "-":
            if not (0 < i < n - 1 and words[i - 1] in _NEUTRAL and words[i + 1] in _NEUTRAL):
                return False
        elif w not in _NEUTRAL and w not in _PUNCT and w not in _EVERY:
            return False
        i += 1
    return True


def _cut_leave_out(words: list) -> list | None:
    """The words before "exclude [the scenarios]" when the words end like that, else None. The order "exclude" has to start
    a part of the sentence: in "which runs exclude" it is not an order."""
    k = len(words)
    while k and words[k - 1] in _NOUN:
        k -= 1
    if k >= 2 and words[k - 1] == "out" and words[k - 2] in ("leave", "leaving"):
        k -= 2
    elif k and words[k - 1] in _LEAVE_OUT:
        k -= 1
    else:
        return None
    order, end = words[k] in _ORDERS, k
    while k and words[k - 1] in _FILLER | {","}:
        k -= 1
    if order and k and k == end:
        raise _Unclear
    return words[:k]


def _narrowed(s: list):
    """The list of "narrow it [down] to S100 and S125", or None."""
    k = 0
    while k < len(s) and not _is_list(s[k]) and s[k] in _FILLER | {","}:
        k += 1
    rest = s[k:]
    if len(rest) >= 3 and rest[0] == "narrow" and _is_list(rest[-1]) and rest[-2] == "to" and not rest[-1][1] - _LIST_AND:
        mid = [w for w in rest[1:-2] if w != "down"]
        if mid in (["it"], ["them"], ["this"], ["the", "comparison"], ["the", "selection"], ["the", "scenarios"], []):
            return rest[-1][0]
    return None


def _replaced(s: list):
    """(old, new) of "replace S075 with S125", or None. The list reader joins the two ids over "with"."""
    k = 0
    while k < len(s) and not _is_list(s[k]) and s[k] in _FILLER | {","}:
        k += 1
    rest = [w for w in s[k:] if w not in _NOUN]
    if len(rest) == 2 and rest[0] == "replace" and _is_list(rest[1]) and len(rest[1][0]) == 2 and rest[1][1] == {"with"}:
        return rest[1][0]
    if len(rest) == 4 and rest[0] == "replace" and rest[2] == "by" and all(_is_list(x) and len(x[0]) == 1 for x in rest[1::2]):
        return rest[1][0][0], rest[3][0][0]
    return None


def read(text: str, ids: ScenarioIds) -> dict:
    """{"included": [...], "excluded": [...]} in catalogue order when the text says it in a shape read here, else None."""
    known = set(ids.ids)

    def sid(tok):
        s = ids.canon(tok) if tok[0].isalpha() and tok[-1].isdigit() else None
        return s if s in known else None

    try:
        sentences = [_with_lists(s, sid) for s in _sentences(text)]
        chosen, out = _read(sentences, text, _Wide(ids.ids))
        rest = [s for s in ([_with_lists(s, sid) for s in _sentences(_clean(text) or "")]) if _narrowed(s) is None and _replaced(s) is None]
        if not _read_in_full(rest, len(ids.ids)):
            return None
    except _Unclear:
        return None
    if chosen is None:
        if not out:
            return None
        chosen = known - out
    if not chosen or chosen & out:
        return None
    return {"included": [s for s in ids.ids if s in chosen], "excluded": [s for s in ids.ids if s not in chosen]}


def _read(sentences: list[list], text: str, wide=frozenset()) -> tuple[set | None, set]:
    if not text.isascii():
        raise _Unclear
    chosen: set | None = None       # what the text selects so far; None: nothing selected, so every scenario
    out: set = set()                # what it leaves out
    final = ranks = every = only = False
    lists, drops, elsewhere, counts = 0, 0, False, set()        # lists of scenarios selected; "the two", "all three"
    for s in sentences:
        asks = s[-1] == "?"
        counts |= {_COUNT[x] for x in s if not _is_list(x) and x in ("two", "three")}
        s = [x for x in s if _is_list(x) or x not in ("two", "three")]
        if asks:
            s = s[:-1]
            if any(_is_list(x) for x in s) and (not _ASKS & {x for x in s if not _is_list(x)}
                                                or _ORDERS & {x for x in s if not _is_list(x)}):
                raise _Unclear              # "exclude S075?" asks; it does not say
        to = _narrowed(s)
        if to is not None:
            if final or out & set(to) or (chosen is not None and not set(to) <= chosen):
                raise _Unclear
            chosen, final = set(to), True
            continue
        swap = _replaced(s)
        if swap is not None:
            old, new = swap
            if final or chosen is None or old not in chosen or new in chosen or new in out:
                raise _Unclear
            chosen, final = (chosen - {old}) | {new}, True
            continue
        plain = {x for x in s if not _is_list(x)}
        elsewhere = elsewhere or len(plain) == len(set(map(str, s))) and bool(plain & (_ASKS | _RUN_NOUN) - _STATES or asks)
        only = only or "only" in plain
        words: list = []
        here: set = set()           # selected in this sentence
        before = left_out_last = several = False
        for x in [*s, None]:
            if x is not None and not _is_list(x):
                words.append(x)
                continue
            if left_out_last and words:
                # what follows the scenarios left out: a new part, never more about them
                nxt = [w for w in words if w not in (",", "and")]
                if words[0] not in (",", "and", "from") or not nxt and x is not None or several and nxt:
                    raise _Unclear          # "without A, B and C compare ...": where does the list end?
            if words and words[0] == "from" and left_out_last:
                words = words[1:]
            lead = _cut_leave_out(words) if x is not None else None
            told = words if lead is None else lead
            if not _neutral(told, before):
                raise _Unclear
            if before and not left_out_last and told and (
                    told[0] == "and" and x is None and not {told[1] if len(told) > 1 else ""} & (_SELECT | _GOVERNS | _ASKS)
                    or told[0] in _RESULT):
                raise _Unclear              # "S075 and S100 and the best run", "the S075 and S100 limits"
            if before and not left_out_last and x is None and any(
                    a in ("and", "with", ",") and b in ("the", "what") and c in _TOP | _NOUN | _STATES for a, b, c in zip(told, told[1:], told[2:])):
                raise _Unclear              # "S075 and S100 on OCI, and the best run"
            ranks = ranks or bool(_RANKS & set(told))
            every = every or bool(_EVERY & set(told))
            if x is not None:
                names, seps = x
                if "?" in seps or {"or", "and"} <= seps or "to" in seps and (len(names) != 2 or "compare" not in told or names in wide):
                    raise _Unclear          # "S075 to S125" may be a range
                if lead is not None:
                    if seps - _LIST_AND or here & set(names) or final:
                        raise _Unclear
                    out |= set(names)
                    drops += 1
                    several = len(names) > 1 and "," in seps
                else:
                    said = [w for w in told if w not in _NOUN]
                    if not asks and (not _GOVERNS & set(told) or _STATES & plain) or here & set(names) or "while" in told \
                            or said and said[-1] in _COMPARED or here and not (said and said[-1] == "than") \
                            and not (told[:2] == ["'", "s"] and {"and", "with"} & set(told)):
                        raise _Unclear      # a remark about them, "less S075", or a second list that may mean anything
                    if told[-1:] == ["of"] and "with" in told:
                        raise _Unclear      # "with limits of S075 and S100"
                    if out and not _SELECT & set(told):
                        raise _Unclear      # an id after an exclusion may still belong to it
                    if final or out & set(names):
                        raise _Unclear
                    here |= set(names)
                    lists += 1
                left_out_last = lead is not None
                before = True
            words = []
        if here:
            if chosen is not None and chosen != here:
                raise _Unclear              # two selections: more scenarios, or instead of the first?
            chosen = here
    listed = lists > 0
    if drops > 1 or listed and elsewhere:
        raise _Unclear                      # two exclusions, or another question beside the one about the list
    if every and listed or only and lists > 1:
        raise _Unclear
    if chosen is not None:
        if listed and len(chosen) == 1 and ranks:
            raise _Unclear                  # nothing to rank one scenario against
        if not final:
            left = chosen - out
            if left != chosen and not left:
                raise _Unclear
            chosen = left
            if listed and len(chosen) == 1 and ranks:
                raise _Unclear
        if counts - {len(chosen)}:
            raise _Unclear                  # "two of S075, S100 and S125"
    elif counts:
        raise _Unclear
    return chosen, out


# ------------------------------------------------------------------------------------------------ when, and what
def named(text: str, ids: ScenarioIds) -> list[str]:
    """Every scenario the text names anywhere, quoted or not, in catalogue order."""
    seen = {ids.canon(m.group()) for m in re.finditer(ids.loose_words, text, re.I)}
    return [s for s in ids.ids if s in seen]


def mentioned(text: str, ids: ScenarioIds) -> list[str]:
    """named(), with the ids whose letters and digits stand apart."""
    seen = {*named(text, ids), *(x for s in _sentences(text) for x in _written_apart([t.lower() for t in s], ids))}
    return [s for s in ids.ids if s in seen]


def unknown(text: str, ids: ScenarioIds) -> list[str]:
    return list(dict.fromkeys(m.group().upper() for m in re.finditer(ids.unknown_id, text, re.I)))


def starts_with_choice(text: str, ids: ScenarioIds) -> bool:
    """True when the text opens with an order about named scenarios, "Use S100 ..." or "Leave out the run S075 ...", and asks
    for nothing beside it: what else it wants would have to be answered or declined."""
    known = set(ids.ids)
    if any(t.lower() in _WANTS for s in _sentences(text) for t in s):
        return False
    w = [t.lower() for t in (_sentences(text) or [[]])[0]]
    k = 0
    while k < len(w) and w[k] in _FILLER:
        k += 1
    if w[k:k + 2] == ["leave", "out"]:
        k += 1
    elif k >= len(w) or w[k] not in _SELECT | _LEAVE_OUT:
        return False
    k += 1
    while k < len(w) and w[k] in _NOUN | {"only"}:
        k += 1
    return k < len(w) and ids.canon(w[k]) in known


def _written_apart(w: list[str], ids: ScenarioIds) -> list[str]:
    """Ids whose letters and digits stand apart: "S 075", "S-75", "scenario 75", or a number written "075"."""
    out = []
    parts = {m.group(1).lower() for m in (re.match(r"([A-Za-z]+)", s) for s in ids.ids)}
    for i, t in enumerate(w):
        if not t.isdigit() or i + 1 < len(w) and w[i + 1] in _CONDITION_UNIT:
            continue
        back = [x for x in w[max(0, i - 2):i] if x not in ("-", "#")]
        if back and (back[-1] in parts or back[-1] in _RUN_NOUN) or t.startswith("0"):
            out += [s for s in ids.ids if int(re.search(r"\d+", s).group()) == int(t)]
    return out


_CONDITION_UNIT = frozenset("day days % mg g kwh kg minute minutes min".split())


# ---- which questions are read in full
# A question runs on every scenario without a confirmation, and a list of ids is shown as "clear", only when the whole text,
# word by word and in order, is a row of the clauses below. Ordinary words combine into endless ways to rule a run out ("all but
# the best", "it must go"), so none of them is searched for: what is not one of these clauses is asked about.
_ITEM = frozenset("scenario scenarios run runs option options case cases".split())
_ITEMS = frozenset("scenarios runs options cases".split())
_CORE = frozenset("""violation violations ammonia ammonium nh snh nh4 nitrogen tn ntot nitrate nitrite tss solids cod bod bod5 eqi oci energy electricity
 power cost costs score index quality sludge methane demand consumption ae pe me subtotal concentration efficiency""".split())
_THING = _CORE | frozenset("""aeration blower pumping mixing production use usage effluent operating operational overall total combined suspended mean average
 median flow weighted percentile p95 95 th combined days day time environmental of""".split())
_TOP = frozenset("lowest highest least most best worst fewest smallest largest cheapest minimum minimal lower higher better worse less fewer".split())
_AIM = frozenset("minimise minimize minimising minimizing minimises minimizes reduce reducing cut lowering maximise maximize".split())
_REL = frozenset("""under below above over within exceed exceeds exceeding than most least maximum max up equal equals exactly < > = more less fewer lower
 higher at or to of a the must should shall may can be been is are stay stays staying remain remains held hold holds go goes going not no never from
 limited capped between limit limits cap for in""".split())
_UNIT = frozenset("""day days d daily week weeks month months hour hours h year mg g kg l m3 kwh mwh kw percent % / per ppm annually pu th percentile
 of the time a each at 95 on average""".split())
_KEEP = frozenset("keep keeps keeping kept hold holds holding limit limits limiting meet meets meeting satisfy satisfies satisfying respect cap require".split())
_DROP = frozenset("exclude excluding omit omitting skip skipping drop dropping remove removing discard reject avoid avoiding ignore ignoring filter leave".split())
_GONE = frozenset("out excluded dropped removed omitted skipped rejected discarded ignored vetoed binned".split())
_SETUP = frozenset("""routing configuration configurations config timestep minute minutes matlab reference standard package 15 1
 and the a at""".split())
_SETUP_PHRASE = re.compile(r"(?i)\b(?:in|with|under|using|on|for|use)\s(?:the\s)?(?:15|1)[- ]minutes?\s(?:(?:package|reference)\s)?"
                           r"(?:routing|configuration|config|timestep|results)\b")
_MOST_TOKENS = 160          # a longer text is not read in full: the user confirms


# Small matchers: each takes the words and a place, and gives every place where it can end. No backtracking.
def _w(*words):
    have = frozenset(x for g in words for x in (g.split() if isinstance(g, str) else g))
    return lambda w, i: {i + 1} if i < len(w) and not _is_list(w[i]) and w[i] in have else set()


def _seq(*ps):
    def run(w, i):
        at = {i}
        for p in ps:
            at = {j for k in at for j in p(w, k)}
            if not at:
                break
        return at
    return run


def _alt(*ps):
    return lambda w, i: {j for p in ps for j in p(w, i)}


def _opt(*ps):
    p = _seq(*ps)
    return lambda w, i: {i} | p(w, i)


def _many(p):
    def run(w, i):
        seen, new = {i}, {i}
        while new:
            new = {j for k in new for j in p(w, k)} - seen
            seen |= new
        return seen
    return run


def _say(*phrases):
    return _alt(*(_seq(*(_w(x) for x in p.split())) for p in phrases))


def _measure(w, i):
    """Words for one result: "aeration energy", "days of ammonia violations". One of them has to be a result."""
    out, core = set(), False
    if i < len(w) and w[i] in ("the", "your", "our"):
        i += 1
    start = i
    while i < len(w) and not _is_list(w[i]) and w[i] in _THING and not (w[i] == "of" and i == start):
        core = core or w[i] in _CORE
        i += 1
        if core and w[i - 1] != "of":
            out.add(i)
    if i < len(w) and w[i] == "low" and i in out:
        out.add(i + 1)
    return out


def _number(w, i):
    if i < len(w) and not _is_list(w[i]) and (w[i][0].isdigit() or w[i] in _NUMBER_NAMES or w[i] == "a" and w[i + 1:i + 2] and w[i + 1] in ("day", "week", "month")):
        return {i + 1}
    return set()


def _the_list(w, i):
    return {i + 1} if i < len(w) and _is_list(w[i]) else set()


_LIST = _seq(_opt(_w("the")), _opt(_w(_ITEM)), _the_list)
_RUNS = _alt(_seq(_opt(_w("the all every each any")), _opt(_w("the")), _opt(_w("tested")), _w(_ITEM)), _LIST)
_WHERE = _opt(_w("of among across for in from between"), _RUNS)
_AND = _alt(_seq(_w(","), _opt(_w("and"))), _w("and"))
_MEASURES = _seq(_measure, _many(_seq(_AND, _measure)))
_SUM = _seq(_opt(_w("the")), _many(_seq(_w("aeration pumping mixing"), _opt(_AND))), _measure)      # "aeration, pumping and mixing energy"
_ON = _alt(_w("by on for using"), _say("in terms of", "with respect to", "with regard to", "according to"))
_BEST = _alt(_w(_TOP), _seq(_w("most"), _opt(_w("energy cost")), _w("efficient")))
_TOP_MEASURE = _seq(_opt(_w("the a")), _w(_TOP), _alt(_measure, _SUM))
_HAS = _alt(_w("has have is gives give uses use needs consumes with having using"), _say("that has", "that uses", "that gives", "which has"))
_POLITE = _many(_w("please hi hello thanks thank you pls also now first ,"))
_PLEASE = _seq(_POLITE, _alt(
    _seq(_opt(_say("can you", "could you", "i want to", "i need to", "i would like to", "we want to", "we need to")),
         _w("give show tell find pick choose list report get name suggest recommend select identify"), _opt(_w("me us")), _opt(_w("only"))),
    _say("what is", "what are", "i want", "i need", "i would like", "we want", "we need", "want", "need"), _say("")))
_ONE = _seq(_opt(_w("the a")), _w("scenario run option case"))
_TOP_RUN = _alt(                                                                # one best run, always with what it is best on
    _seq(_ONE, _HAS, _TOP_MEASURE),
    _seq(_opt(_w("the a")), _BEST, _w("scenario run option case"), _ON, _measure),
    _seq(_opt(_w("the")), _w("most"), _opt(_w("energy cost")), _w("efficient"), _w("scenario run option case")),
    _seq(_TOP_MEASURE, _w("scenario run option case")),
    _seq(_opt(_w("the")), _w("cheapest"), _w("scenario run option case")))
_WHICH = _seq(_POLITE, _w("which what"), _opt(_alt(_seq(_w("of"), _RUNS), _w(_ITEM), _w("one"), _seq(_w("aeration"), _w(_ITEM)))), _alt(
    _seq(_HAS, _TOP_MEASURE), _seq(_w("minimises minimizes"), _alt(_measure, _SUM)),
    _seq(_w("is are"), _opt(_w("the")), _alt(_seq(_BEST, _opt(_w("scenario run option case")), _ON, _measure),
                                             _seq(_w("most"), _opt(_w("energy cost")), _w("efficient"))))), _WHERE)
_OF_LIST_WHICH = _seq(_POLITE, _w("of among between from"), _LIST, _opt(_w(",")), _w("which"), _opt(_w(_ITEM), ), _alt(
    _seq(_HAS, _TOP_MEASURE), _seq(_w("is"), _opt(_w("the")), _BEST, _ON, _measure)))
_ASK_TOP = _seq(_PLEASE, _alt(_seq(_TOP_MEASURE, _opt(_w("possible"))), _TOP_RUN), _WHERE)
_ASK_TOP_BARE = _seq(_w("lowest highest least fewest smallest cheapest minimum"), _alt(_measure, _SUM), _opt(_w("possible")))
_GOAL_IS = _opt(_w("the our my"), _w("goal aim objective priority"), _w("is"), _w("to"))
_AIM_AT = _seq(_POLITE, _opt(_w("across among for of"), _RUNS, _opt(_w(","))), _alt(_GOAL_IS, _say("i want to", "we want to", "i would like to")), _w(_AIM), _alt(_measure, _SUM), _WHERE)
_FIRST = _opt(_opt(_w(",")), _alt(_seq(_w("lowest highest best"), _w("first")), _say("from best to worst", "from lowest to highest", "from highest to lowest")))
_ORDER = _seq(_POLITE, _opt(_say("can you", "could you")), _w("rank compare"), _opt(_RUNS), _opt(_ON, _MEASURES), _opt(_w("for"), _RUNS), _FIRST)
_HOW = _alt(_seq(_say("how do"), _RUNS, _w("compare"), _ON, _MEASURES), _seq(_POLITE, _w("compare"), _MEASURES, _w("across for of between"), _RUNS),
            _seq(_PLEASE, _opt(_w("a the")), _w("ranking comparison"), _w("of"), _RUNS, _ON, _MEASURES))
_LISTED = _seq(_measure, _w(","), _w("lowest highest best"), _w("first"))
_REPORT = _seq(_PLEASE, _opt(_opt(_w("a the")), _w("list table"), _w("of")), _MEASURES, _w("for of in across"), _RUNS)
_TWO = _seq(_POLITE, _w("is are how"), _opt(_w("does do")), _LIST, _alt(
    _seq(_w("compare")), _seq(_w("better worse lower higher cheaper"), _w("than"), _LIST)), _opt(_alt(_ON, _w("in")), _measure))
_TAKE = _seq(_POLITE, _w("use consider"), _opt(_w("only")), _LIST)
_SETTING = _seq(_POLITE, _w("use using with in under on for"), _many(_w(_SETUP)), _w("routing configuration configurations config timestep minute minutes"),
                _many(_w(_SETUP)))

_BOUNDS = _w("""under below above over within exceed exceeds exceeding than most least maximum max up equal equals exactly < > = between to of is capped""")
_AMOUNT = _seq(_many(_w(_REL)), _BOUNDS, _many(_w(_REL)), _number, _opt(_w("and"), _number), _many(_w(_UNIT)), _opt(_w("or"), _w("less fewer more below under lower above higher")))
_PEAK = _opt(_opt(_w("the")), _w("maximum max peak"))
_LIMIT = _alt(_seq(_PEAK, _alt(_MEASURES, _SUM), _many(_w(_REL)), _AMOUNT, _opt(_w("of"), _measure), _opt(_w("for in across"), _RUNS), _opt(_w("permit"), _w("limit"))),
              _seq(_AMOUNT, _w("of"), _measure), _seq(_AMOUNT, _measure),
              _seq(_w("cap limit"), _measure, _w("at"), _number, _many(_w(_UNIT))),
              _seq(_opt(_w("a an the our")), _number, _many(_w(_UNIT)), _measure, _w("limit cap")))
_OUGHT = _alt(_seq(_opt(_w("we i")), _w("must should shall"), _w("not never"), _w("have")), _seq(_many(_w("must should shall only i we can want need to accept allow any , please also")), _many(_w(_KEEP))),      # never "do not limit"
              _many(_w("must should shall not no never do only i we can want to accept allow any , please also")))
_THAT = _alt(_w("with where if when whose having that which"), _say("for which"))
_SUCH = _seq(_THAT, _many(_w("the has have had is are with no it's keep keeps meet meets exceed exceeds do not violate violates violations of")), _LIMIT)
_BREAKS = _seq(_POLITE, _w(_DROP), _opt(_w("out")), _RUNS, _SUCH, _many(_seq(_w("or and"), _LIMIT)))
_IF_DROP = _seq(_w("if when"), _LIMIT, _opt(_w(",")), _w(_DROP), _opt(_w("out")), _RUNS)
_ARE_GONE = _seq(_opt(_w("any all the")), _w(_ITEM), _SUCH, _w("are is must should"), _opt(_w("be")), _w(_GONE))
_KEEP_TO = _seq(_POLITE, _OUGHT, _LIMIT)
_WHICH_MEET = _seq(_POLITE, _opt(_PLEASE), _alt(_w("which what"), _w("all only the"), _say("")), _opt(_w("only accept consider include aeration")), _w(_ITEM),
                   _alt(_SUCH, _seq(_many(_w("have has had keep keeps meet meets satisfy satisfies pass passes stay do does not use uses")), _LIMIT)))
_KEEP_LOW = _seq(_POLITE, _w("keep"), _measure)
_NOT_THAT = _seq(_w("not ignore ignoring disregard"), _w("ammonia oci eqi tss tn cod bod5 energy electricity cost"))
_EXCLUDE = _seq(_POLITE, _alt(_w("exclude excluding omit omitting skip skipping drop dropping remove removing without except"), _say("leave out", "leaving out")), _LIST)

#: What a clause does: a best run (TOP), the same asked as a question (ASK), a ranking or a table (ORDER), a limit, an exclusion
_CLAUSES = (("TOP", _ASK_TOP), ("BARE", _ASK_TOP_BARE), ("BARE", _LISTED), ("ASK", _WHICH), ("ASK", _OF_LIST_WHICH), ("ASK", _AIM_AT), ("ORDER", _ORDER), ("ORDER", _REPORT),
            ("ORDER", _TWO), ("ORDER", _HOW), ("ORDER", _seq(_POLITE, _w("show give"), _opt(_w("me us")), _LIST)), ("TAKE", _TAKE), ("SET", _SETTING), ("DROP", _BREAKS), ("DROP", _IF_DROP), ("DROP", _ARE_GONE), ("LIMIT", _KEEP_TO), ("LIMIT", _WHICH_MEET),
            ("LIMIT", _KEEP_LOW), ("NOTE", _NOT_THAT), ("OUT", _EXCLUDE))
_JOINS = tuple((k, p) for k, p in ((",", _w(",")), ("and", _alt(_w("and"), _seq(_w(","), _w("and")))), ("but", _seq(_opt(_w(",")), _w("but"))),
                                   ("while", _seq(_opt(_w(",")), _alt(_w("while provided where if when keeping that which"), _say("provided that", "subject to")))),
                                   ("with", _seq(_opt(_w(",")), _w("with at having"))), ("without", _seq(_opt(_w(",")), _w("without"))), ("or", _w("or")),
                                   ("then", _seq(_opt(_w(",")), _opt(_w("and")), _w("then"))), ("", _say(""))))


_LEADS = _AIM | frozenset("which what rank compare find show give pick choose list report".split())


def _fits(last: str, join: str, kind: str) -> bool:
    """Whether a clause may follow another in a sentence. Joined to an exclusion or a ranking, "and the best run" could mean
    more of the same, so only a clause that starts anew may follow."""
    if not last:
        return join == ""
    if kind == "LIMIT":
        return join in (",", "and", "but", "while", "with", "without", "then") and not (last in ("DROP", "OUT") and join == "without") or join == "or" and last == "LIMIT"
    if kind in ("DROP", "OUT", "NOTE"):
        return join in (",", "and", "but", "") and not (kind == "NOTE" and join == "")
    if kind == "SET":
        return join in (",", "and", "")
    if last in ("DROP", "OUT"):
        return join == "," and kind != "TOP" or join in ("and", "then") and kind in ("ASK", "ORDER", "TAKE")
    if last in ("LIMIT", "SET", "NOTE") and join in ("but", "while") and kind in ("TOP", "BARE"):
        return False                # "all runs with ... but the lowest OCI run"
    if last in ("LIMIT", "SET", "NOTE"):
        return join in (",", "and", "but", "with", "then", "while") or join == "" and kind in ("ASK", "ORDER", "BARE")
    return join in (",", "and", "then") and (kind == "ASK" or kind == "ORDER")


def _goal(goal: str, kind: str) -> str | None:
    """What the text asks for after one more clause; None when two goals stand side by side."""
    if kind in ("TOP", "BARE", "ASK"):
        return "TOP" if not goal or goal == "ORDER" and kind == "ASK" else None
    if kind == "ORDER":
        return "ORDER" if goal in ("", "ORDER") else None
    return goal


def _read_in_full(sentences: list[list], n: int) -> bool:
    if sum(map(len, sentences)) > _MOST_TOKENS:
        return False
    goals, dropped, after_drop = {""}, False, False
    for s in sentences:
        w = []
        for i, t in enumerate(s):
            if _is_list(t):
                w.append(t)
                continue
            if t in ("?", "-", "+", "(", ")", "&", '"', "!", ".", "'"):
                if t in "+&":
                    w.append("and")
                continue
            ahead = [x for x in s[i + 1:i + 3] if not _is_list(x)]
            if _COUNT.get(t, t) in (n, str(n)) and set(ahead) & _ITEMS or t == "remaining" and dropped and goals == {""} and set(ahead) & _ITEMS:
                continue            # "the three scenarios"; "the remaining runs" after an order to drop some
            w.append(t)
        while w and w[-1] in ("please", "pls", "thanks", ","):
            w.pop()
        if not w:
            continue
        if after_drop and w[0] in ("the", "a", "also", "and", "or", ",") and w[-1] != "?" and set(x for x in w if not _is_list(x)) & (_TOP | {"efficient"}) \
                and not set(x for x in w if not _is_list(x)) & (_LEADS | _KEEP):
            return False            # "Exclude runs with ... . Also the lowest EQI run."
        at = {0: {("", g) for g in goals}}
        done: set = set()
        for i in range(len(w)):
            if i not in at:
                continue
            for join, jp in _JOINS:
                for j in jp(w, i):
                    for kind, cp in _CLAUSES:
                        ok = {(last, g) for last, g in at[i] if _fits(last, join, kind)}
                        if not ok:
                            continue
                        new = {(kind, g2) for _, g in ok if (g2 := _goal(g, kind)) is not None}
                        for k in cp(w, j) if new else ():
                            if k > i:
                                (done.update(new) if k == len(w) else at.setdefault(k, set()).update(new))
        if not done:
            return False
        goals = {g for _, g in done}
        after_drop = any(k in ("DROP", "OUT") for k, _ in done)
        dropped = dropped or any(k == "DROP" for k, _ in done) or bool(set(x for x in w if not _is_list(x)) & _DROP)
    return True


def _clean(text: str) -> str | None:
    text = text.replace("\u2019", "'").replace("\u2264", "<=").replace("\u2265", ">=")
    if not text.isascii():
        return None
    text = re.sub(r"n't\b", " not", re.sub(r"(?i)\bcan(?:not|'t)\b", "can not", re.sub(r"(?i)\b(what|which|bod5|run|scenario)'s\b", r"\1 is", text)))
    text = re.sub(r"(?i)\b(violations|days|limit):\s(?=(?:no more|at most|under|below|less|fewer)\b)", r"\1 ", text)
    text = re.sub(r"(?i)\b(i|we)'d\b", r"\1 would", text)
    return _SETUP_PHRASE.sub(" ", re.sub(r"(\d),(?=\d{3}\b)", r"\1", text))


def _plain(text: str, ids: ScenarioIds) -> bool:
    text = _clean(text)
    return text is not None and _read_in_full([[t.lower() for t in s] for s in _sentences(text)], len(ids.ids))


def needed(text: str, interp: dict | None, ids: ScenarioIds) -> bool:
    """True when the user must confirm the scenarios: the text names one or narrows them, or a reader or the builder did."""
    interp = interp or {}
    return bool(interp.get("scenario_ids") or (interp.get("selection_origin") or {}).get("scenario_ids")
                or mentioned(text, ids) or not _plain(text, ids))


def _and(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def propose(text: str, interp: dict | None, ids: ScenarioIds) -> dict:
    """The set to show. `unresolved` proposals have no set: the user picks one."""
    interp = interp or {}
    told = read(text, ids)
    mentions, strange = mentioned(text, ids), unknown(text, ids)
    if (interp.get("selection_origin") or {}).get("scenario_ids") == "form" and interp.get("scenario_ids"):
        inc = [s for s in ids.ids if s in interp["scenario_ids"]]
        status, open_ = CHOSEN, []
        note = f"You chose {_and(inc)}."
        if told and told["included"] != inc:
            note += f" The words of the question alone read as {_and(told['included'])}."
    elif told and not strange:
        inc, status, open_ = told["included"], CLEAR, []
        note = f"The question reads as: use {_and(inc)}."
    else:
        inc, status, open_ = [], UNRESOLVED, mentions + strange
        note = (f"The question mentions {_and(open_)}, but it is not certain which scenarios to use. " if open_ else
                "Part of the question could rule a scenario out without naming it. ") + "Choose the exact scenarios."
    exc = [s for s in ids.ids if s not in inc] if inc else []
    if exc:
        note += f" {_and(exc)} {'is' if len(exc) == 1 else 'are'} left out."
    elif inc:
        note += " No scenario is left out."
    return {"status": status, "included": inc, "excluded": exc, "unresolved": open_, "available": list(ids.ids),
            "text": note}


_POLLUTANT = {"SNH": "ammonia", "Ntot": "total nitrogen"}
_COUNTED = {"viol_days_": "days of {} violations", "viol_events_": "number of {} violations", "viol_pct_": "share of time in {} violation"}
_OP_WORDS = {"<": "below", "<=": "at most", ">": "above", ">=": "at least"}


def _measured(metric: str) -> str:
    for start, words in _COUNTED.items():
        if metric.startswith(start):
            name = metric[len(start):]
            return words.format(_POLLUTANT.get(name, name))
    label = METRICS[metric].label
    return re.sub(r"\bSNH\b", "ammonia", re.sub(r"\bNtot\b", "total nitrogen", label))


_STEPS = {"ref_1min": "1-minute step, MATLAB reference routing", "ref_15min": "15-minute step, MATLAB reference routing",
          "pkg_1min": "1-minute step, package routing", "pkg_15min": "15-minute step, package routing"}


def _exact(value) -> str:
    """The number itself. A limit is never shown rounded: 9196.838 and 9196.84 can keep different scenarios."""
    s = format(Decimal(repr(value)), "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def reading(request: dict, uploaded: bool = False, included: list | tuple = ()) -> str:
    """Everything besides the scenarios that decides the answer, as it will be computed, in words: configuration, limits, goal,
    values to report, priority, what is not used and what cannot be checked. `included` is the set shown with it, empty while it
    is not decided. Shown with the scenarios, because the wording that made them uncertain can
    turn a limit, a goal or a configuration around too: the user agrees to all of it or to nothing. It is made from the validated
    request, which the token covers, never from the question."""
    config = request["config_id"]
    step = _STEPS[config].split(",")[0] + " of your uploaded results" if uploaded else _STEPS[config]
    limits = [f"{_measured(c['metric'])} {_OP_WORDS[c['operator']]} {_exact(c['value'])}{_unit(c['metric'])}" for c in request.get("constraints") or ()]
    goal, order = request.get("objective"), request.get("display_order") or ""
    said = [f"Configuration: {step}.", f"Only scenarios with {' and '.join(limits)} are kept." if limits else "No limit is applied."]
    if goal and not limits and len(included) == 1:
        said.append("Only one scenario is used, so nothing is ranked.")
    elif goal:
        said.append(f"The one with the {'lowest' if goal['direction'] == 'minimize' else 'highest'} {_measured(goal['metric'])} is named best, unless it is tied.")
        if order in ("highest", "both") and not limits:
            said.append("The highest is reported too, unless it is tied with the lowest.")
    else:
        said.append("No goal is set, so nothing is ranked." + (" If only one scenario passes, it is named." if limits else ""))
    if request.get("extra_metrics"):
        said.append(f"Values reported: {'; '.join(_measured(m) for m in request['extra_metrics'])}.")
    first = [m for m in request.get("priority_order") or () if any(c["metric"] == m for c in request.get("constraints") or ())]
    if first:
        said.append(f"If none passes, the closest one that meets the limit on {', or else on '.join(_measured(m) for m in first)} is named, if there is one.")
    unused = [c["text"] for c in request.get("clauses") or () if c["status"] in ("excluded", "unused")]
    if unused:
        said.append("Not used: " + "; ".join(f'"{t}"' for t in unused) + ".")
    declined = [u["source_span"] for u in request.get("unsupported") or ()]
    if declined:
        said.append("Cannot be checked, so the answer does not consider it: " + "; ".join(f'"{t}"' for t in declined) + ".")
    return " ".join(said)


def _unit(metric: str) -> str:
    unit = METRICS[metric].unit
    return "" if metric.startswith(("viol_days_", "viol_events_")) or not unit else "%" if unit == "%" else f" {unit}"


def token(aid: str, catalog_sha256: str, request: dict, included: list[str]) -> str:
    """Ties a confirmation to one analysis, its whole request (question, limits, goal, configuration, answers) and one
    exact set. Any change to one of them gives another token, so an earlier confirmation no longer fits."""
    body = json.dumps([aid, catalog_sha256, request, sorted(included)], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()
