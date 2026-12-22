"""Who an explanation puts ahead of whom, checked against the computed order (Dec 21, 2026, review 2).

With a goal, the answer ranks the scenarios on one quantity. A sentence about their standing may be worded in any number
of ways ("has the edge on EQI", "EQI favours S075", "S100 trails S075"), so recognising the wrong ones is a losing game.
This module turns it round. A clause about a scenario is accepted only when it is

- neutral: every word is in the closed vocabulary of scope.py; or
- a relation this module can read, with its subject and object, that the computed order confirms.

Anything else is refused by name and rewritten. The words below only let correct sentences through: a word that is missing
costs a rewrite, and a word that is present never excuses a wrong order, because the order is checked every time.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

#: subject is ahead (better on the goal). "led by", "beaten by" and the like swap subject and object.
FRONT = (r"leads?|leading|led|best|first|ahead|top|tops|topped|wins?|won|winner|winning|superior|preferable|preferred|"
         r"stronger|strongest|better|beats?|beaten|excels?|favou?rs?|favou?red|favou?rite|surpass(?:es|ed)?|outperform(?:s|ed)?|"
         r"(?<!pareto )front|second to none|advantage|edge|unmatched|unbeaten|followed|lowest|least|fewest|smallest|minimal|lower|less|fewer|smaller")
BACK = (r"last|worst|weakest|trails?|trailing|lags?|lagging|behind|worse|weaker|inferior|follows|highest|most|largest|"
        r"greatest|higher|more|larger|greater")
_END = {"last", "worst", "weakest", "highest", "most", "largest", "greatest"}
_RELATIVE = {"lower", "less", "fewer", "smaller", "higher", "more", "larger", "greater", "stronger", "better", "worse", "weaker"}
_ORDINAL = {"second": 1, "intermediate": 1, "middle": 1, "runner-up": 1, "third": 2, "fourth": 3}
RELATION = re.compile(rf"(?<![\w-])(?:(?P<front>{FRONT})|(?P<back>{BACK})|(?P<ord>{'|'.join(_ORDINAL)})|(?P<tie>tied|ties|tie|level|equal)|(?P<place>(?:above|below|over|under|beneath)(?=\s+(?:both\s+)?#)))(?![\w-])", re.I)
#: Words that only join a relation to its subject, object or quantity
_GLUE = re.compile(r"\b(?:rank(?:s|ed|ing)?|place[sd]?|position|option|choice|performer|performance|performs|out|by|over|than|"
                   r"to|overall order|order|then|directly|just|immediately|comes?|coming|narrowly|clearly|clear|belongs?|goes|"
                   r"go|holds?|takes?|took|finish(?:es|ed)?|closely|slightly|achiev(?:es?|ed|ing)|effectively|bounded|vs)\b", re.I)
_DENY = re.compile(r"\b(?:no|none|nothing|neither|nor|not|never|cannot)\b|n't\b", re.I)
_LIST = r"#\d+(?:\s*,\s*#\d+)*(?:\s*,?\s+(?:and|or)\s+#\d+)?"
#: Scenarios named as the field or as a contrast are neither subject nor object: "among S075 and S100", "not S075"
_FIELD = re.compile(rf"(?<!ahead )(?<!front )\b(?:of|among|amongst|between|out of)\s+(?:the\s+)?(?:(?:two|three|tested|runs?|scenarios?|compared)\s+){{0,4}}\(?{_LIST}\)?|"
                    rf"\b(?:not|unlike|rather than|instead of)\s+{_LIST}", re.I)
_LINK = re.compile(rf"^\W*(?:(?:than|of|over|to|by|against|is|are|was|were|than is|the|scenario|both)\b\W*){{0,4}}({_LIST})", re.I)
_THEN = re.compile(rf"^[^#]*(?:\b(?:then|followed by|before|ahead of)\b)[^#]*#", re.I)
#: "every other scenario ranks behind S100", "nothing ranks ahead of S100": the subject is all the scenarios but that one
_ALL_OTHERS = re.compile(r"\b(?:(?:every|all|any|each|both|no|none|the)\b(?:\s+of)?(?:\s+the)?\s+(?:others?|rest|remaining|scenarios?|runs?)|"
                         r"nothing|none|the two others?|others)\b", re.I)
#: "Compared with S075, S100 has the lower OCI": the scenario in front is what the other is compared with
_LEAD = re.compile(rf"^\W*(?:compared (?:with|to)|relative to|versus|against|next to|unlike)\s+({_LIST})\s*,", re.I)
_NAMED_BY_DESCRIPTION = re.compile(r"\b(?:the|this|that)\s+(?:[\w-]+\s+){1,4}?(?:scenario|run|option|setting|case|level|one)\b", re.I)
_PRONOUN = re.compile(r"^\W*(?:(?:and|also|so|thus|therefore|here|overall)\W+)*(?:it|(?:this|that|the same) (?:scenario|run|one|option|case|setting)|which|this|they|these|those|both|their|its|"
                      r"the latter|the former)\b", re.I)


@dataclass
class Order:
    order: list            # best first
    winners: set           # who may be called best; empty when the top is tied within materiality
    tied: set
    value: object          # callable: scenario id -> value on the goal, or None

    def ahead(self, a: str, b: str) -> bool:
        if a in self.tied and b in self.tied:
            return False
        va, vb = self.value(a), self.value(b)
        if va is None or vb is None:
            return a in self.order and b in self.order and self.order.index(a) < self.order.index(b)
        return va < vb


def leftover(clause: str) -> str:
    """The clause without the words that state a relation, so only words nobody accounts for are left."""
    return _GLUE.sub(" ", RELATION.sub(" ", clause))


def judge(clause: str, ids_rx, order: Order, subject: list[str], on_goal: bool = True) -> tuple[str | None, list[str]]:
    """(what is wrong with the standing this clause states or None, the scenarios it is about). `subject`: the scenarios the
    clause before it was about, for "... and also leads". `on_goal`: the sentence says what it ranks on. Without that,
    "S125 is superior to S075" claims more than the goal, unless the one put ahead is the winner."""
    names: list[str] = []

    def mark(m):
        names.append(m.group(0))
        return f"#{len(names) - 1}"
    t = _FIELD.sub(lambda m: " , ", ids_rx.sub(mark, clause))
    who = lambda s: [names[int(n)] for n in re.findall(r"#(\d+)", s)]  # noqa: E731
    lead = _LEAD.match(t)
    against = who(lead.group(1)) if lead else []
    t = " " * lead.end() + t[lead.end():] if lead else t
    rels = list(RELATION.finditer(t))
    about = who(t[:rels[0].start()]) if rels else who(t)
    if not rels:
        return None, about or subject
    pos, carry = 0, about or subject
    for m in rels:
        if m.start() < pos:
            continue
        word, before, after = m.group(0).lower(), t[pos:m.start()], t[m.end():]
        subj = who(before) or carry
        link = _LINK.match(after)
        obj = who(link.group(1)) if link else []
        passive = bool(re.match(r"\W*by\b", after)) and word != "followed"
        denied = bool(_DENY.search(" ".join(before.split(",")[-1].split()[-5:])))
        pos = m.end() + (link.end() if link else 0)
        obj = obj or [x for x in against if x not in subj]
        if obj and not who(before) and _ALL_OTHERS.search(before):
            subj = [x for x in order.order if x not in obj]
        versus = re.match(rf"\W*(?:over|than|against|ahead of)\s+({_LIST})", t[pos:], re.I) if link else None
        pos += versus.end() if versus else 0        # "favours S100 over S075"
        if not who(before) and not (about or subject) and obj == [] and who(after):
            obj = who(after)[:1]                # "the best scenario on EQI is S100"
            pos = len(t)
        if m.group("place"):
            # "ranked below S125" is a rank; "is above S125" may be a rank or a value, so it is not accepted
            if not re.search(r"\b(?:rank\w*|place[sd]?|position)\b[^#]*$", before, re.I):
                return word, subj
        if m.group("tie"):
            group = set(subj) | set(obj)
            if group and not denied and not (group <= order.tied or len({order.value(x) for x in group}) == 1):
                return word, subj
            carry = subj
            continue
        if not subj and not obj:
            carry = []
            continue
        if not subj or (not who(before) and obj and not carry and not _ALL_OTHERS.search(before)):
            # nothing in front of the word: "EQI favours S100", "first place goes to S100"
            subj, obj = obj, who(versus.group(1)) if versus else []
        front = (bool(m.group("front")) or word in ("above", "over")) != passive
        if m.group("ord"):
            ok = all(x in order.order and order.order.index(x) == _ORDINAL[word] for x in subj)
        elif obj:
            pairs = [(a, b) if front else (b, a) for a in subj for b in obj]
            # a denial ("nothing ranks ahead of S100") is wrong as soon as one pair holds
            ok = (any if denied else all)(order.ahead(a, b) for a, b in pairs) and (on_goal or denied or {a for a, _ in pairs} <= order.winners)
            if ok and _THEN.match(after) and front:
                seq = subj + who(after)
                ok = all(order.ahead(a, b) for a, b in zip(seq, seq[1:]))
        elif word in _RELATIVE and word not in ("better", "stronger"):
            ends = order.order[-1:] if front else order.order[:1]
            ok = not set(subj) & set(ends)
        elif front:
            ok = set(subj) <= order.winners
            if denied and not order.winners:
                carry = subj
                continue
        elif word in _END:
            ok = set(subj) <= {s for s in order.order if not any(order.ahead(s, x) for x in order.order)}
        else:
            ok = not set(subj) & (order.winners or set(order.order[:1]))
        if ok == denied:
            return word, subj
        carry = subj
    return None, carry


#: Closed-class words. A sentence of these alone about a scenario and the goal ("S075 has it on EQI") reports nothing
_EMPTY = frozenset("a an the this that it its is are was were be has have had do does did on in at for of to by with and or "
                   "as if so one ones here there which who what where when all any".split())


def says_nothing(clause: str) -> bool:
    """The clause has no word that reports something: what it means is left to the reader, so it cannot be checked."""
    return all(w.lower() in _EMPTY for w in re.findall(r"[A-Za-z][A-Za-z'-]*", clause))


_DESCRIBED = re.compile(r"\b(?:the|this|that|a|an|our|your)\s+((?:[\w.%-]+\s+){1,4}?)(?:scenario|run|option|setting|case|level|one)\b", re.I)
#: Words before "scenario" that say which place it has, or which set it is from, and describe nothing else
_SELECTS = re.compile(rf"(?:{FRONT}|{BACK}|{'|'.join(_ORDINAL)}|same|only|other|one|two|three|single|tested|compared|stored|simulated|"
                      r"named|requested|ranked|feasible|passing|next|and|in|on|of|for|to|with|by|is|was|each|every|any|no|the)", re.I)


#: "less aeration", "at low air": a scenario named by its setting, when no metric label holds the word
SETTING = re.compile(r"\b(?:aeration|air|airflow|kla)\b", re.I)


def described(clause: str) -> str | None:
    """A scenario named by a description instead of its id ("the low-air run"). Nothing here says which one that is."""
    for m in _DESCRIBED.finditer(clause):
        if any(not _SELECTS.fullmatch(w) for w in m.group(1).split()):
            return m.group(0)
    return None


def points_at_a_run(clause: str) -> bool:
    """The clause means a scenario without its id: "it has the edge", "the low-air run wins"."""
    return bool(_PRONOUN.match(clause) or _NAMED_BY_DESCRIPTION.search(clause))
