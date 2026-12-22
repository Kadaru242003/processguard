"""What a sentence says about which scenarios pass and which fail, compared with the computed table (Dec 21, 2026,
red-team audit).

"S075 meets the limit" was checked, because it names a scenario. "No scenario meets the limit", "every scenario meets it"
and "only S125 meets it" say just as much, and were not. Here every pass or fail statement is read as three things:

- who: named scenarios, or a quantity of them (no, every, only, all but, two, the other ...);
- which limits: the ones it names, else all of the request's, with "both", "any", "neither", "one of";
- pass or fail, after its own negation.

The set of scenarios for which the predicate really holds is computed, and the statement is accepted only when it
describes that set. A statement about a limit needs a limit: when the request set none, nothing passes and nothing fails,
whoever is meant, and a sentence may only say that no limit was set, or that one could be added. When limits exist, a sentence
that speaks of one must say something this module can compare with the table. A statement whose subject cannot be read is refused. That holds for quantities above all: a number is
read whatever its size, and an amount that is not a number ("an unknown number of scenarios", "almost all", "a dozen",
"two or three") is refused. A statement about some scenarios never becomes a statement about all of them.
"""
from __future__ import annotations

import re

from .binding import _same_quantity
from .numbers import WORDS_RX, find_numbers

PH = re.compile(r"\{\{[^{}]*\}\}")
_NOUN = r"(?:scenarios?|runs?|cases?|options?|ones?)"
_NOUNS = r"(?:scenarios?|runs?|cases?|options?|ones)"          # "one" alone may be a number: "meets one limit"
_LIMIT = r"(?:constraints?|limits?|requirements?|conditions?|criteria|criterion|thresholds?)"
_VERB = re.compile(r"\b(?:(?P<p>meets?|met|meeting|satisf(?:y|ies|ied|ying)|pass(?:es|ed|ing)?|compl(?:y|ies)|feasible|"
                   r"(?:within|inside)(?=[^.;,]*\blimit))|"
                   r"(?P<f>fail(?:s|ed|ing)?|miss(?:es|ed|ing)?|exceed(?:s|ed|ing)?|violat(?:e|es|ed|ing)|infeasible|(?:beyond|outside)(?=[^.;,]*\blimit)))\b", re.I)
_BLANK = re.compile(r"\bpass(?:es|ing)?\s*(?:/|or|and)\s*fail(?:s|ing|ures?)?\b(?:\s+(?:results?|assessments?|statements?|outcomes?))?|"
                    r"\bno (?:objective|goal|ranking)\b|\bfeasible set\b|\b(?:passing|failing)\s+(?:limits?|results?)\b|"
                    r"\bwithin (?:the )?(?:materiality|evaluation window|tested|catalog|scope)\w*", re.I)
#: "the scenarios that satisfy your constraints are tied": says which scenarios are meant, not that they all do
_RESTRICT = re.compile(rf"\b{_NOUN}\s+(?:that|which|who)\s+(?:\w+\s+){{0,2}}$|\b(?:those|ones?)\s+(?:that|which)\s+$|\b(?:those|the|among|of)\s+$", re.I)
_VERB_WORD = r"(?:meets?|met|satisf\w+|pass\w*|fail\w*|miss(?:es|ed|ing)?|exceed\w*|violat\w*|scenarios?|runs?|is|are|was|were)"
_LIM_Q = re.compile(rf"\b(?P<q>only|all|every|each|both|any|either|neither|no|none|one|two|three|a single|at least one|not all)\b"
                    rf"(?:\s+(?!{_VERB_WORD}\b)[\w()-]+){{0,9}}?\s+{_LIMIT}\b", re.I)
DENIES_LIMITS = re.compile(rf"\b(?:no|neither|none)\b(?:\s+(?!{_VERB_WORD}\b)[\w()-]+){{0,6}}?\s+{_LIMIT}\b", re.I)
_NEG = re.compile(r"\b(?:not|never|cannot|without)\b|n't\b", re.I)
_STRONG = re.compile(r";|:|\b(?:(?<!all )(?<!none )(?<!nothing )(?<!every one )but|while|whereas|although|though|because|however|yet|so)\b", re.I)
_WEAK = re.compile(r",|\band\b|\bor\b", re.I)
_LIM_N = {"one": 1, "two": 2, "three": 3}
_NUMBER = rf"(?:\d[\d,.]*|{WORDS_RX.pattern})"
#: "S075 fails the limit, and so do the others", "S100 meets it while S075 does not": the verb is only implied
_IMPLIED = re.compile(r"(?:;|,|\b(?:and|but|while|whereas|although|though)\b)\s*(?P<body>(?:(?!;|,|\band\b\s+(?!\x01)|\bbut\b|\bwhile\b|\bwhereas\b).)*?"
                      r"(?:\b(?:so|as|neither|nor)\s+(?:do|does|did)\b[^;,]*|\b(?:do|does|did)(?P<not>\s+not|n't)?(?=\s*(?:[,;.]|$))))", re.I)
_KEYS = (("BD", r"(?<!\d)15-minute"), ("AC", r"(?<!\d)1-minute"), ("CD", r"\bpackage\b"), ("AB", r"\bMATLAB\b"))
_AFTER = re.compile(rf";|\b(?:but|while|whereas|although|though|because|however|despite|yet|so)\b|,?\s*\band\s+(?:no|none|nothing|its?|they|the\s+(?!others?|rest)"
                    r"[\w ]{2,30}?\s(?:is|are|was|were|ranks?))\b", re.I)
_QUANT = rf"(?:only|sole|single|no|none|all|every|each|{_NUMBER})"
_CONFIG = re.compile(r"\bconfigurations\b|\btimesteps\b|\bonly (?:in|under|at|with)\b|"
                     r"\x03", re.I)
#: "passes in A and C but fails in B and D": the configurations by their letters, each checked against its own result
_LETTERS = re.compile(r"\b(?:in|under|for|at)\s+(?:(?:the\s+)?configurations?\s+)?([A-D](?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)[A-D])*)(?![\w'-])")
_FIELD = re.compile(r"\{\{\s*C\d+\.[A-D]\s*\}\}")
#: an amount of scenarios that is not a number, or a word that blurs the quantity after it
_ALL_OR_N = rf"(?:all|every|each|any|none|no|both|half|{_NUMBER})"
_VAGUE = re.compile(
    r"\b(?:numbers?|handfuls?|couples?|dozens?|pairs?|trios?|minorit(?:y|ies)|fractions?|half|halves|thirds?|quarters?|fifths?|tenths?|"
    r"percent(?:age)?|per cent|shares?|proportions?|portions?|parts?|lots?|plenty|hundreds|thousands|millions?|scores|amounts?|bunch|"
    rf"multitudes?|subsets?|groups?)\s+(?:of\b[^.;,]*?\b(?:{_NOUN}|{_LIMIT}|them|these|those)\b|(?:{_VERB_WORD}|do|does|did)\b|{_NOUN}\b)|"
    rf"%\s*(?:of\b[^.;,]*?\b)?{_NOUN}\b|"
    r"\b(?:almost|nearly|hardly|barely|scarcely|virtually|practically|roughly|approximately|approx\.?|about|around|some|as many as|"
    rf"as few as|close to|perhaps|maybe|possibly|probably)\s+(?:a\s+)?{_ALL_OR_N}\b(?!\s*-?\s*minute)|"
    rf"\b(?:most|several|many|few|fewer|various|half)\s+(?:of\s+)?(?:the\s+|your\s+)?(?:\w+\s+)?{_LIMIT}\b", re.I)
_HOW_MANY = (("at least", r"at least|no fewer than|no less than|not fewer than|not less than|a minimum of"),
             ("at most", r"at most|no more than|not more than|up to|a maximum of"),
             ("more than", r"more than|over|above"), ("fewer than", r"fewer than|less than|under|below"),
             ("all but", r"(?:all|every|everything)\s+(?:but|except(?: for)?)"),
             ("exactly", r"exactly|precisely|only|just"))
_TOTAL = re.compile(r"\b(?:none|neither|all|each|any|every one)(?:\s+of)?(?:\s+the)?\s*$", re.I)
#: what may stand right before a number of scenarios; after any other word the number is not understood
_PLAIN = re.compile(r"(?:^|[,:(]|\b(?:the|these|those|by|in|for|with|under|across|and|but|while|whereas|although|because|so|that|"
                    r"is|are|was|were|has|have|not|here|overall|both|of|other|which|where|limit))\s*$", re.I)
#: "nine limits", "9 days", "1-minute", "in two configurations": the number counts something else
_OTHER_THING = re.compile(rf"\s*-?\s*(?:%|percent|minutes?\b|days?\b|d\b|kwh|kg|mg|g/m3|times\b|"
                          rf"(?:(?!{_VERB_WORD}\b)[\w()-]+\s+){{0,4}}?(?:{_LIMIT}|configurations?|timesteps?|quantit(?:y|ies)|metrics?|values?|"
                          rf"objectives?|goals?|indices|index|days?|events?|terms?|sections?)\b)", re.I)
#: words that may stand right before "scenarios" when no quantity is meant, and what may stand before those
_DESCRIBES = re.compile(r"(?:the|these|those|this|that|your|its|their|tested|stored|selected|requested|chosen|checked|compared|simulated|"
                        r"modeled|same|catalog|feasible|passing|failing|infeasible|best|\w+est|\x01\d+\x02)$", re.I)
_LEADS = {"by", "in", "for", "under", "across", "with", "and", "but", "while", "whereas", "although", "because", "so", "that",
          "which", "when", "where", "if", "between", "among", "from", "is", "are", "as", "than", "to", "on"}
_ALL_CONFIGS = re.compile(r"\b(?:every|all|each|any)\b[^.;,]*\bconfigurations?\b", re.I)


#: "is below the limit", "does not go above your limit": a place next to a limit is a pass or a fail. Rewritten to a verb of the
#: same length, so that every rule below reads it. "S125 is best under your limits" is not such a place.
_PLACE = re.compile(rf"(\b(?:is|are|was|were|be|been|being|stay(?:s|ed|ing)?|remain(?:s|ed|ing)?|go(?:es|ing)?|went|falls?|fell|comes?|came|rises?|rose|sits?|"
                    rf"lies?|lay|lands?|ends?|runs?|gets?|keeps?|kept|holds?|held|at or)\b(?:\s+(?!(?:{_VERB_WORD}|best|first|\w{{3,}}ed)\b)[\w()-]+){{0,7}}?\s+)(below|under|beneath|above|over)"
                    rf"(?=\s+(?:(?!{_VERB_WORD}\b)[\w()-]+\s+){{0,6}}?{_LIMIT}\b)", re.I)
_PLACE_VERB = {"below": "meets", "under": "meets", "beneath": "satisfy", "above": "fails", "over": "fail"}
_LIMIT_NOUN = re.compile(r"\b(?:constraints?|limits?|thresholds?)\b", re.I)
_NOT_A_LIMIT = re.compile(r"\b(?:materiality|tie)\s+(?:thresholds?|limits?)\b", re.I)
_SET = (r"(?:set|sets|setting|given?|gave|gives|request(?:s|ed)?|select(?:s|ed)?|specif(?:y|ies|ied)|defined?|defines|list(?:s|ed)?|stated?|states|named?|names|provided?|"
        r"provides|contain(?:s|ed)?|includ(?:e|es|ed)|asked?|asks|chosen|choose|appl(?:y|ies|ied)|impos(?:e|es|ed)|report(?:ed)?|described|check(?:ed)?|"
        r"evaluated|assessed|performed|compared|available|part\s+of)")
_W = rf"(?:\s+(?!(?:{_VERB_WORD}|than)\b)[\w()-]+)"
_OF_LIMIT = r"(?:\s+(?:results?|outcomes?|checks?|filtering|filters?|evaluations?|assessments?))?"
_N = r"(?:constraints?|limits?|thresholds?)"
#: the only things that can be said of a limit nobody set: that there is none, or that one could be added
_NO_LIMIT = re.compile(
    rf"\b(?:no|neither|nor){_W}{{0,5}}?\s+{_N}{_OF_LIMIT}(?=\s*(?:[.,;:]|$)|\s+(?:to|on|for|in|here|nor|or|and|but)\b|"
    rf"(?:{_W}{{0,6}}?\s+(?:is|are|was|were|has been|have been))?\s+(?:\w+\s+)?{_SET}\b)|"
    rf"\b(?:without|rather than|instead of)(?:\s+as)?{_W}{{0,4}}?\s+{_N}{_OF_LIMIT}\b|"
    rf"\b{_N}{_W}{{0,4}}?\s+(?:is|are|was|were|has|have|had)\s*(?:not|never|n't)(?:\s+been)?\s+(?:\w+\s+)?{_SET}\b|"
    rf"(?:\b(?:not|never|cannot|no scenario|nothing|none)\b|n't\b)(?:\s+[\w()-]+){{0,3}}?\s+(?:{_SET}|limit(?:ed)?)\b{_W}{{0,6}}?\s+{_N}{_OF_LIMIT}\b|"
    rf"\b(?:did|does|do|is|are|was|were)\s*(?:not|n't)\s+(?:limited\s+by(?:\s+\w+){{0,2}}?\s+{_N}|limit|limited)\b|\bonly\s+the\s+{_N}\s+that\s+were\s+checked\b|"
    rf"\b(?:adding|defining|setting|specifying|giving|choosing|requesting|(?:can|could|may|might|should|would|to|please)\s+(?:also\s+)?"
    rf"(?:add|define|set|specify|give|choose|request|state)){_W}{{0,5}}?\s+{_N}\b", re.I)
#: "the constraint requires the duration to be below a threshold": what a limit is, not who passes it
_REQUIRES = re.compile(r"\b(?:must|should|shall|requir(?:e|es|ed|ing)|need(?:s|ed)?\s+to|has\s+to|have\s+to)\b", re.I)
#: what else may be said of a limit without saying who passes: that it was set, is compared with, is tight, or bounds the choice
_NEUTRAL = re.compile(rf"\b(?:{_SET}|adding|defining|specifying|giving|against|same|tight\w*|loos\w*|relax\w*|results?|outcomes?|assessments?|comparison|"
                      rf"(?:best|first|lowest|least|fewest|smallest|highest)\b[^.;,]*\b(?:under|within)\s+(?:the|your|these|those|all|both)(?:\s+\w+)?)\b", re.I)


#: "the requested limit", "the same ammonia limit": a word that only describes the limit makes nothing neutral ("if tighter limits are considered" is)
_OWN_WORD = re.compile(rf"\b(?:{_SET}|same|tight|loose|relaxed|changed|the\s+(?:tighter|looser))\s+(?=(?:[\w()-]+\s+){{0,2}}{_N}\b)", re.I)
#: a scenario or a value, some words, and then the limit; or the limit, and what a scenario does to it
_BESIDE_LIMIT = re.compile(rf"(?:\x02|\b(?:it|they|this|these|those|both|all|none|one|{_NOUN[3:-1]}|durations?|values?|energy|index|winner))\s+"
                           rf"(?!(?:or|and|with|against|subtotal)\b)(?:[\w()-]+\s+)+?{_N}\b(?!\s+of\s\s)|\b{_N}\b[^.;,:]*\b(?:by|than|above|below|over|under)\s+(?:[\w()-]+\s+)*?(?:\x01|durations?\b|values?\b)|"
                           rf"\b(?:no|without){_W}{{0,4}}?\s+{_N}\s+(?:violations?|breach\w*|exceed\w*|failures?)\b|\x02\s*,[^,]*,\s*(?:is|are|was|were|has)\s+[^.;,]*\b{_N}\b(?!\s+of\s\s)", re.I)


def _unread_limit(t) -> bool:
    """Limits were set. Does a part of the sentence speak of one with a verb nobody read ("misses the limit", "is lower than the
    limit")? It says who passes, in words that cannot be compared with the table, so it cannot be confirmed."""
    t = re.sub(r"\b(?:of|in|from)\s+(?:your|the)\s+request\b|\bthat\s+you\s+\w+\b", " ", _NO_LIMIT.sub(" ", t), flags=re.I)
    for part in re.split(r"[,;:]|\b(?:but|while|whereas|although|though|because|so)\b", t) + re.split(r"[;:]|\b(?:but|while|whereas|so)\b", t):
        if _BESIDE_LIMIT.search(part) and not _VERB.search(part) and not _REQUIRES.search(part) and not _NEUTRAL.search(_OWN_WORD.sub(" ", part)):
            return True
    return False


def _ungrounded(t) -> str | None:
    """No limit was set. What in the sentence gives something a pass or a fail, or speaks of a limit as if there were one?"""
    # "no scenario is described as satisfying or failing any limit"
    t = re.sub(r"\bno\b[^.;,:]*?\b(?:described|reported|called|said)\b(?:(?!\b(?:but|while|although|though|because|since|yet|so|and)\b)[^.;,:])*",
               lambda m: " " * len(m.group(0)), t, flags=re.I)
    for v in _VERB.finditer(t):
        tail = t[v.end():]
        if re.match(r"exceed", v.group(0), re.I) and re.match(r"\s+\S", tail) and not _LIMIT_NOUN.search(tail):
            continue                    # "exceeds S100", "exceeds the others": a comparison
        return "a pass or fail statement, but the request set no limit"
    rest = _NO_LIMIT.sub(lambda m: " " * len(m.group(0)), t)
    return "speaks of a limit, but the request set none" if _LIMIT_NOUN.search(rest) else None


def _amount_agrees(sentence, claims) -> bool:
    """"S125 has {{C36.exceedance}} more violation time than the limit allows": the amount itself says fail, and its row does too."""
    rows = {c.claim_id: c for c in claims if c.type == "constraint_result"}
    found = re.findall(r"\{\{\s*(C\d+)\.(exceedance|margin)\s*\}\}", sentence)
    more, less = (bool(re.search(rf"\b(?:{w})\b", sentence, re.I)) for w in ("more|over|above|beyond|longer|higher", "less|fewer|below|under|shorter|lower"))
    return bool(found) and more != less and not _NEG.search(sentence) and \
        all(k in rows and rows[k].constraint["pass"] == less and (field == "margin") == less for k, field in found)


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


def _how_many(seg, verb_at, universe, named, seen):
    """The number of scenarios a piece of text speaks of: (readable, (comparison, number) or None, the text without a mere
    total, the size of "one of the two scenarios that ..."). A number is never passed over: when what it counts or how it
    is meant cannot be told, the text is not readable."""
    flat = re.sub(r"\x01\d+\x02", lambda m: "\x04" * len(m.group(0)), seg)
    flat = re.sub(r"\b(a )single\b", "  one   ", flat, flags=re.I)
    found = [n for n in find_numbers(flat) if not _OTHER_THING.match(flat[n.end:])
             and not re.search(rf"\b{_LIMIT}\s+(?:number\s+)?$", flat[:n.start], re.I)]        # "constraint 0"
    blank = lambda n: seg[:n.start] + " " * (n.end - n.start) + seg[n.end:]  # noqa: E731
    count, of_those = None, None
    k = 0
    while k < len(found):
        n, nxt = found[k], found[k + 1] if k + 1 < len(found) else None
        k += 1
        head, tail = flat[:n.start], flat[n.end:]
        scenarios = re.match(rf"\s+(?:of\b|(?:(?!{_VERB_WORD}\b)[\w-]+\s+){{0,2}}{_NOUN}\b)|\s*[.,;:?!)]*\s*$|\s*,|\s+(?:{_VERB_WORD}|do|does|did|others?|remaining)\b",
                             tail, re.I)
        if n.value == 1 and n.form == "words":
            if re.search(r"\bnot\s+$", head, re.I):
                continue                # "not one scenario": read as "no"
            if not scenarios and (re.search(r"\b(?:the|this|that|only|which|no|any|every|another)\s+$", head, re.I)
                                  or re.match(r"\s+(?:that|which|another)\b", tail, re.I)):
                continue                # "the one that ...": a pronoun
        if not scenarios:
            if n.start > verb_at and named and not re.search(r"\b(?:by|in|for)\s+$", head, re.I):
                continue                # it counts something else, and the subject has a name
            return False, None, seg, None
        if n.value != int(n.value) or re.search(r"[/.-]$", head) or re.match(r"[/-]", tail):
            return False, None, seg, None
        n_ = int(n.value)
        if _TOTAL.search(re.sub(r"\bother\s+$", "", head, flags=re.I)):       # "none of the three scenarios": how many there are
            sizes = {len(universe - seen)} if re.search(r"\bother\s+$", head, re.I) else {len(universe), len(named)}
            if n_ not in sizes or re.search(r"\bnot\s+(?:none|neither|any)\b", head, re.I):
                return False, None, seg, None
            seg = blank(n)
            continue
        if count is not None:
            return False, None, seg, None        # "two or three scenarios"
        how = next((name for name, rx in _HOW_MANY if re.search(rf"\b(?:{rx})\s+(?:the\s+)?$", head, re.I)), None)
        if how:
            before_it = re.split(rf"\b(?:{dict(_HOW_MANY)[how]})\s+(?:the\s+)?$", head, flags=re.I)[0]
            if re.search(r"\b(?:not|no|never|and|or|to|but)\s*$", before_it, re.I) and not re.search(r"\b(?:and|but)\s*$", before_it, re.I):
                return False, None, seg, None    # "not exactly two"
        elif not _PLAIN.search(head) or re.search(r"\bnot\s+(?:the\s+)?$", head, re.I):
            return False, None, seg, None
        if nxt is not None and re.fullmatch(r"\s+(?:(?:out\s+)?of|in)\s+(?:(?:the|all|these|those|tested|stored)\s+)*", flat[n.end:nxt.start], re.I):
            k += 1
            total = int(nxt.value)
            if named and re.match(rf"\s+{_NOUN}\s+(?:that|which)\b", flat[nxt.end:], re.I) and n_ == 1 and not how:
                of_those = total                # "S100 is one of the two scenarios that ..."
                seg = blank(nxt)
                continue
            if total != len(universe):
                return False, None, seg, None
            seg = blank(nxt)
        count = (how or "exactly", n_)
    return True, count, seg, of_those


def _unread_amount(seg, known=frozenset()) -> bool:
    """Does a word nobody read stand before "scenarios" ("several scenarios", "enough scenarios")? "S100 is a scenario that
    passes" says what S100 is, and is no amount."""
    seg = re.sub(rf"(\x01\d+\x02\s+(?:is|was|remains)\s+(?:also\s+)?)(?:an?|another|one)\s+(?=(?:\w+\s+)?{_NOUN}\b)", r"\1 ", seg, flags=re.I)
    for m in re.finditer(rf"\b{_NOUNS}\b", seg, re.I):
        words = re.split(r"[.,;:()]", seg[:m.start()])[-1].split()
        while words and _DESCRIBES.match(words[-1]):
            words.pop()
        if len(words) > 1 and words[-1].lower() == "of" and words[-2].lower() in known:
            continue                    # "all of the scenarios"
        if words and words[-1].lower() not in _LEADS and words[-1].lower() not in known:
            return True
    return False


_KNOWN = frozenset(("all", "every", "each", "no", "only", "any"))
_COMPARE = {"at least": lambda k, n, u: k >= n, "at most": lambda k, n, u: k <= n, "more than": lambda k, n, u: k > n,
            "fewer than": lambda k, n, u: k < n, "all but": lambda k, n, u: k == u - n, "exactly": lambda k, n, u: k == n}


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
    readable, count, seg, of_those = _how_many(seg, verb_at, U, named, set(named) or set(before))
    if not readable:
        return None, named
    if of_those is not None:
        return tests + [lambda P: len(P & U) == of_those and set(named) <= P], named

    m = re.search(rf"\b(?P<q>all|every|each|no|none|nothing|any)\b[\w\s]*?\b(?:but|except(?: for)?|other than|apart from|besides)\s+(?:scenario\s+)?(?P<n>{run})", seg, re.I) \
        or re.search(rf"\b(?:except(?: for)?|apart from|other than)\s+(?:scenario\s+)?(?P<n>{run})", seg, re.I)
    if m:
        out, q = set(names(m.group("n"))), (m.groupdict().get("q") or "").lower()
        if not q:
            q = "no" if re.search(r"\b(?:no|none|nothing)\b", seg, re.I) else "all"
        return tests + [(lambda P: P & U == out) if q in ("no", "none", "nothing") else (lambda P: P & U == U - out)], named
    only = re.search(r"\b(?:only|just|solely|sole|single|alone|exclusively)\b", seg, re.I)
    q = lambda w: re.search(rf"\b(?:{w})\b", seg, re.I)  # noqa: E731
    others = re.search(r"\b(?:the\s+)?(?:others?|rest|remaining|remainder)\b", seg, re.I)
    if others:
        seen = set(named) or set(before)
        if not seen or not U - seen:
            return None, named
        neg = re.search(r"\b(?:neither|none|no)\b", seg, re.I)
        tests.append((lambda P: not (U - seen) & P) if neg else (lambda P: U - seen <= P))
        if count and count != ("exactly", len(U - seen)):
            return None, named
        return tests, named
    if only and named:
        after = re.match(rf"\s*(?:scenario\s+)?({run})", seg[only.end():], re.I)
        mine = set(names(after.group(1))) if after else set(named)
        return tests + [lambda P: P & U == mine], named
    if only and re.search(rf"\b(?:only|the\s+sole|the\s+single)\s+(?:[\w-]+\s+)?{_NOUN}\b", seg, re.I) and before and not count:
        return tests + [lambda P: P & U == set(before)], named
    if q(r"not (?:a single|one)"):
        return tests + [lambda P: not U & P], named
    if q(r"not (?:all|every|each)"):
        return tests + [lambda P: not U <= P], named
    if count:
        tests.append(lambda P: _COMPARE[count[0]](len(P & U), count[1], len(U)))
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
        if _unread_amount(seg, _KNOWN):
            return None, named
        if re.search(r"\b(?:all|every|each)\s+(?:(?:of|the|these|tested)\s+)*scenarios?\b", seg, re.I):
            tests.append(lambda P: U <= P)      # "S100 was tested, and every scenario passes"
        return tests + [lambda P: set(named) <= P], named
    if q("some|several|few|many|half|certain|various"):
        return None, named
    if q("both"):
        two = U if len(U) == 2 else set(before)
        return (tests + [lambda P: two <= P] if len(two) == 2 else None), named
    if q("all|every|each|always|everything|everyone|any|throughout"):
        return tests + [lambda P: U <= P], named
    # "the scenarios", "these scenarios" or no scenario word at all: the caller decides which ones are meant. Anything else
    # in front of the word is a quantity nobody read.
    if _unread_amount(seg):
        return None, named
    if re.search(r"\bscenarios\b", seg, re.I) and not \
            re.search(r"\b(?:these|those|their|feasible|passing|failing|infeasible)\s+(?:\w+\s+)?scenarios\b", seg, re.I):
        return tests + [lambda P: U <= P], named        # "the scenarios meet it": all of them, whichever were named last
    return [], named


def problem(sentence, claims, constraints, scenarios, ids_rx, before=()) -> str | None:
    """What the sentence says wrongly about passing and failing, or None. `before`: the scenarios named last."""
    from .question import find_metrics
    ids = list(scenarios)
    others = [x for x in dict.fromkeys(ids_rx.findall(sentence)) if x not in ids]
    known = ids + others
    sentence = _FIELD.sub(lambda m: "\x03".ljust(len(m.group(0))), sentence)
    sentence = _NOT_A_LIMIT.sub(lambda m: " " * len(m.group(0)), sentence)
    t = _BLANK.sub(lambda m: " " * len(m.group(0)), PH.sub(lambda m: " " * len(m.group(0)), sentence))
    t = ids_rx.sub(lambda m: f"\x01{known.index(m.group(0))}\x02", t)
    t = re.sub(r"\(([^()]*)\)", lambda m: f" {m.group(1)} " if "\x01" in m.group(1) else " ", t)
    t = _PLACE.sub(lambda m: m.group(0) if _REQUIRES.search(re.split(r"[;:]", t[:m.end(1)])[-1]) else m.group(1) + _PLACE_VERB[m.group(2).lower()], t)
    if not constraints:
        return _ungrounded(t)
    if _unread_limit(t) and not _amount_agrees(sentence, claims):
        return "speaks of a limit in words that cannot be compared with the computed results"
    # "none of the scenarios - S075, S100 or S125 - meets it": the names only spell out who is meant
    t = re.sub(rf"(\b{_NOUN})\s*(?:\u2014|\u2013|\s-+\s|,)\s*(?:\x01\d+\x02[\s,]*(?:and|or)?\s*)+(?:\u2014|\u2013|\s-+\s|,(?=\s*(?:{_VERB_WORD})))", r"\1 ", t)
    # "in both 15-minute configurations": counts configurations, not scenarios or limits
    t = re.sub(r"\bboth(?=\s+(?:1-minute|15-minute|MATLAB|package)[\w -]*\bconfigurations\b)", "    ", t, flags=re.I)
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
        if _VAGUE.search(seg):
            return "a pass or fail statement about a quantity that cannot be read"
        for m in reversed(list(_STRONG.finditer(seg[:a]))):     # and so is what comes before "so" or "because"
            if re.search(rf"\x01|\b{_NOUN}\b|\b{_QUANT}\b|\b(?:it|they)\b", seg[m.end():a], re.I):
                gone = [known[int(k)] for k in re.findall(r"\x01(\d+)\x02", seg[:m.start()])]
                before = gone[:1] if gone and re.match(r"\s*it\b", seg[m.end():], re.I) else gone or before
                seg = " " * m.end() + seg[m.end():]
                break
        if re.match(rf"\s+{_NOUNS}\b", seg[b:]) and not re.search(rf"\b(?:only|sole|single|no|{_NUMBER})\s+(?:\w+\s+)?$", seg[:a], re.I):
            continue                # "all feasible scenarios remain candidates": which ones are meant
        config, every = _CONFIG.search(seg), bool(_ALL_CONFIGS.search(seg))
        spoken = [set(k) for k, rx in _KEYS if re.search(rx, seg, re.I)]
        keys = "ABCD" if every else sorted(set.intersection(*spoken)) if spoken else None
        if keys == []:
            config = True           # one configuration set against another
        letters = _LETTERS.search(seg[b:])
        if letters:
            keys, config = sorted(set(re.findall(r"[A-D]", letters.group(1)))), None
        if _RESTRICT.search(seg[:a]) and not re.search(rf"\b{_QUANT}\s+(?:\w+\s+){{0,2}}?{_NOUN}\s+(?:that|which|who)\s+(?:\w+\s+){{0,2}}$|\b{_QUANT}\s+(?:that|which)\s+$", seg[:a], re.I) \
                or re.search(rf"\b(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?(?:\w+\s+)?{_NOUN}\s+(?:that|which)\s+$", seg[:a], re.I):
            if _unread_amount(seg[:a], _KNOWN) or not _how_many(seg[:a], a, set(ids), [], set())[0]:
                return "a pass or fail statement about a quantity that cannot be read"
            continue
        if re.match(r"\s*\x01", seg[b:]) and not positive:
            continue                # "exceeds S100": a comparison, read by the ranking check
        lim_q, how, only_limit = None, None, False
        for m in _LIM_Q.finditer(seg):
            lim_q = m.group("q").lower()
            how = {"any": "any", "either": "any", "at least one": "any", "neither": "no", "no": "no", "none": "no", "only": None}.get(lim_q, _LIM_N.get(lim_q, "each"))
            only_limit = lim_q == "only"
        # the word that counts limits does not count scenarios
        bare = _LIM_Q.sub(lambda m: " " * len(m.group("q")) + m.group(0)[len(m.group("q")):], seg)
        if lim_q == "two" and len(constraints) == 2:
            how = "each"
        if not positive and re.search(rf"\bone of\s+(?:(?:the|your|these|those)\s+)?(?:\w+\s+)?{_LIMIT}\b", seg[b:], re.I):
            how = "any"             # "exceeds one of the limits" stays true when it exceeds both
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
        flat = re.sub(r"\x01\d+\x02", lambda m: "\x04" * len(m.group(0)), seg)
        numbers = [n for n in find_numbers(flat) if re.match(rf"(?:\s+(?!{_VERB_WORD}\b)[\w()-]+){{0,4}}?\s+{_LIMIT}\b", flat[n.end:], re.I)]
        for n in numbers:               # "all four limits", "nine limits", "fewer than two limits"
            if len(numbers) > 1 or re.search(r"\b(?:and|or|to)\s+$", flat[:n.start], re.I) or n.value > len(constraints) or n.value != int(n.value) or \
                    re.search(r"\b(?:more|fewer|less|at most|up to|not|least(?!\s+one\b)|over|under|or|to|but)\s+(?:than\s+)?$", flat[:n.start] , re.I) and \
                    not re.search(r"\bat least\s+$", flat[:n.start], re.I) or \
                    re.search(r"\bat least\s+$", flat[:n.start], re.I) and n.value != 1:
                return "a pass or fail statement about a number of limits that does not fit the request"
            if n.value not in (1, 2, 3):
                how = int(n.value)
        if lim_q == "both" and len(limits) != 2 and re.search(rf"\bboth\s+(?:of\s+)?(?:(?:the|your|these|those|selected|requested)\s+)*{_LIMIT}\b", seg, re.I):
            return "a pass or fail statement about a number of limits that does not fit the request"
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
            if not (keys and last):     # "... but fails in the 15-minute configurations": the scenario of the piece before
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
