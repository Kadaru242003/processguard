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
from .remember import remember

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


_OUT = (r"(?:(?:drop|remov|skip|omit|reject|exclud|discard|eliminat|disregard|ignor|disqualif|toss|trash|delet|scrap|strik|avoid)\w*(?:\s+(?:out|away|off))?|"
        r"(?:filter|screen|throw|rul|leav|weed|kick|tak|cut)\w*\s+(?:out|away|off)|get(?:ting)?\s+rid\s+of)")
_DETS = r"(?:(?:any|all|every|each|the|those|these|of|simulated|stored|tested)\s+)*"
_RUNS = (r"(?:(?:runs?|scenarios?|options?|configurations?|configs?|cases?|candidates?|settings?|simulations?|anything|everything)\b"
         r"|(?:any|all|those|these|them|both|either|ones?)\b(?=\s+(?:where|with|that|which|whose|having|when|in\s+which|if)\b))(?!\s+\(?[A-Za-z]{1,3}\d)")
#: "drop any run where TSS exceeds 15 mg/L" says which runs to leave out. The same verbs on a quantity ("drop ammonia below 2") do not
_DROPS = re.compile(rf"\b(?:{_OUT}\s+{_DETS}{_RUNS}|(?:throw|leav|tak|cut|rul|kick|filter|screen)\w*\s+{_DETS}{_RUNS}\s+(?:out|away|off)\b)"
                    r"(?:\s+(?:where|in\s+which|for\s+which|with|that|which|whose|having|when|whenever|if))?", re.I)
#: "if TSS exceeds 15 mg/L, drop it", "runs above 15 mg/L should be excluded": the exclusion follows the number
_DROPPED_AFTER = re.compile(rf"\b{_OUT}\s+(?:it|them|those|these|(?:that|the)(?:\s+(?:one|run|scenario|option)s?)?)(?!\s+(?:where|with|that|which|whose|\w+\s+(?:where|with|that|which|whose)))\b"
                            r"|\b(?:be|is|are|get|gets|been)\s+(?:\w+ly\s+)?(?:dropped|removed|skipped|omitted|rejected|excluded|discarded|eliminated|disregarded|"
                            r"ignored|disqualified|deleted|scrapped|avoided|(?:filtered|screened|thrown|ruled|left|taken|cut)\s+out|out)\b", re.I)
#: the only words that may stand between "drop runs" and the comparison. "Drop runs that miss mean ammonia under 2" is not turned round
_DROP_GAP = set("""a an the any its their they is are was were has have having goes go rises rise stays stay remains remain runs run scenario scenarios at or
that where with which whose when if effluent outlet modeled concentration concentrations value values level levels days day total equal mg g l m per
as n""".split())
#: ... and after the number, up to the end of that part. "Drop runs where ammonia under 2 is violated" says something else
_DROP_TAIL = _DROP_GAP - {"is", "are", "was", "were", "where", "if", "when"} | {"of", "limit", "cap", "permit", "in", "on", "more", "above", "over", "kwh", "or", "liter",
                                                                            "litre", "liters", "litres", "milligrams", "milligram", "cubic", "metre", "meter", "for"}
_STAT_WORDS = re.compile(r"\b(?:95(?:th)?[- ]percentile|p95|flow[- ]weighted|mean|average)\b", re.I)
_NEW_STATEMENT = re.compile(r"[;:]|\b(?:then|but|while|whilst|so|because|although|though)\b|(?:,|\b(?:and|or)\b)\s*(?:(?:and|also|please|then)\s+)*"
                            r"(?=(?:keep|hold|maintain|ensure|make|pick|choose|select|minimi[sz]e|rank|show|give|use|find|recommend|want|need|limit|cap|"
                            r"restrict|require|accept|allow)\w*\b)", re.I)


_DROP_LEAD = set("""compare between among please and but then also now just i i'd we we'd you want to should would like must need can could so first lowest least best cheapest smallest
minimal minimum minimise minimize minimising minimizing rank ranked ranking by which what what's is are run scenario option has have the a with for find give show pick
choose select me us uses use using after while when if once energy cost aeration operating index of kindly simply always""".split())
_UNDOES = re.compile(r"\b(?:previously|formerly|instead|rather|before|stop\w*|cancel\w*|undo\w*|revert\w*|mistake|wrong|hate|without|even|used to|no longer|until|should (?:we|i))\b", re.I)
#: "... any run where", "... whatever has": what is done with those runs is in the word before them. Only words known to keep them, or
#: to say nothing, are taken as such. Anything else ("bin", "veto", "set aside") may leave them out, so it is asked about
#: ("in the 15-minute package configuration" names a place, unless a condition on it follows)
_CHOSEN = re.compile(rf"\b([A-Za-z][\w'’-]*)\s+{_DETS}(?:(?!(?:configurations?|configs?|settings?|simulations?)\b(?!\s+(?:where|with|that|whose|having|in\s+which)\b)){_RUNS}|(?:any|every|whatever|whichever|a\s+run|an\s+option|a\s+scenario)\b)", re.I)
_KEEPS = set("""keep keeps keeping hold pick picks choose select find show shows list give gives me us use uses using want compare rank ranking consider include
which what who that these among amongst only for of from in on to at by the a and or with across between over than as within inside need see get identify recommend name display report
suggest propose advise filter search seek find many are is be was were there tell limit restrict accept allow prefer favor favour have has having highlight return evaluate check test tested stored simulated
where when if then does do can could would should please just both one two three best lowest these all any every each""".split())
#: "the lowest aeration energy option that", "lowest OCI scenario with": a noun of the goal, not something done with the runs
_GOAL_NOUN = re.compile(r"\b(?:lowest|least|best|cheapest|smallest|minimal|fewest|greenest|highest)\b[^,.;:?!]*$|\b(?:I['’]?d|would|we['’]?d) like$", re.I)
#: "the most energy-efficient option with": the word describes the run
_DESCRIBES = re.compile(r"\b(?:the|a|an|our|my|most|more|any|every|which|what)\s+(?:(?!to\b|and\b|then\b|please\b)[\w'’-]+\s+){0,2}[\w'’-]+$", re.I)
#: the same after the number: "should be binned", "if ..., bin it"
_DONE_WITH = re.compile(r"\b(?:should|must|shall|can|may|will|has to|have to|needs? to|are to|is to)\s+be\s+(\w+)|\b([A-Za-z]+)\s+(?:it|them|that\s+(?:run|one|scenario))\b", re.I)
_KEPT = set("""kept ranked used chosen picked selected shown compared considered preferred included listed minimised minimized reduced lowered under below above over
respected guaranteed assumed observed satisfied maintained ensured achieved enforced applied at within less more no lower higher met held the as reported given recommended highlighted returned minimal low minimum lowest of about with""".split())
#: left to the negation rules below, unless a new clause hides the negation from them
_NEGATES = re.compile(r"\b(?:not|never|no|nor|neither|without|avoid\w*|exclud\w*|reject\w*|discard\w*|eliminat\w*|cannot)\b|n['’]t\b", re.I)


_IF = re.compile(r"\b(?:subject\s+to|if|when|whenever|where|once|unless|in\s+case|in\s+the\s+(?:event|case)|on\s+(?:the\s+)?condition|on\s+the\s+basis|only\s+for|depending|depends|contingent|dependent|provided|providing|as\s+long\s+as|so\s+long\s+as|should|until|while|with|having|that\s+ha(?:s|ve)|assuming|given|whose)\b", re.I)


#: one run, or runs given before, whatever word follows
GIVEN = r"(?:(?:that|this|the|these|those|said|each|either)\s+(?:one|run|scenario|option|candidate|pair|two)s?|it|that|this|they|them|these|those|both|either)\b"
_GIVEN = re.compile(rf"\b{GIVEN}", re.I)
_TAKES_OUT = re.compile(r"\b(?:leav|tak|cut|rul|throw|kick|filter|screen|weed|toss|pull|set|put|writ|strik|cross)\w*\s+(?:[\w-]+\s+){1,5}?(?:out|away|off|aside|to\s+(?:the|one)\s+side)\b", re.I)


_MUST_GO = re.compile(r"\b(?:must|has\s+to|have\s+to|should|shall|ought\s+to|needs?\s+to|can|may|will)\s+(?:\w+ly\s+)?(?:go|leave|disappear|be\s+(?:out|gone|dropped|removed|skipped|left\s+out|taken\s+out|ruled\s+out|cut|"
                      r"discarded|ignored|excluded|rejected|omitted|eliminated))\b|\bget(?:ting)?\s+rid\s+of\b|\b(?:is|are)\s+(?:out|disqualified|gone|excluded|dropped)\b|\bgoes\b", re.I)


#: before a refusal that comes last, only these make it depend on the number: "lowest OCI with TSS under 10, without S125" does not
_WHEN = re.compile(r"\b(?:if|when|whenever|once|unless|in\s+case|in\s+the\s+(?:event|case)|on\s+(?:the\s+)?condition|on\s+the\s+basis|only\s+for|depending|depends|contingent|dependent|provided|providing|as\s+long\s+as|so\s+long\s+as|should|until|assuming)\b", re.I)


#: "runs with violations under 60 days, exclude." and "... . Exclude those runs."
_DROPPED_NEXT = re.compile(rf"\b{_OUT}\s*$", re.I)
_DROPPED_NEXT_SENTENCE = re.compile(rf"[.;?!\s]*(?:(?:please|then|so|now|and)\s+)*(?:{_OUT}\s+(?:those|these|them|that|such|it)\b|"
                                    r"(?:leav|tak|cut|rul|throw|kick|filter|screen|weed|set|put)\w*\s+(?:those|these|them|that|such|it)\b[^.;?!]{0,30}?\b(?:out|away|off|aside)\b|"
                                    r"(?:those|these|they|that|such|it)\b[^.;?!]{0,30}?\b(?:is|are|be|must|should|get|gets|has|have|do|does|can|cannot|will)\b[^.;?!]{0,30}?"
                                    r"\b(?:out|excluded|dropped|removed|gone|go|skipped|omitted|rejected|discarded|ignored|unacceptable|disqualified|not (?:allowed|acceptable|wanted|eligible))\b)", re.I)
#: "not necessary: violations under 60 days"
_NOT_NECESSARY = re.compile(r"\b(?:not|never|un)\s?-?(?:necessary|needed|required|important)\b|\b(?:optional|unnecessary|unimportant)\b", re.I)
#: "do not limit violations to 60 days", "never cap it at 60": the limit itself is refused
_NOT_LIMITED = re.compile(r"(?:\b(?:not|never|no|nor|neither|cannot|without)|n['’]t)\s+(?:(?!exceed|over\b|above\b|more\b|under\b(?!\s+(?:any|no)\b)|below\b|surpass|violat|break|breach|higher\b|greater\b|go\b)[\w'’]+\s+){0,4}?(?:limit|cap|restrict|constrain|bound|requir)\w*\b", re.I)
#: "need not be under 60 days", "do not have to be": no limit, and not the opposite one either
_NOT_NEEDED = re.compile(r"\b(?:need\s+not|needn['’]?t|(?:(?:not|never)|\w+n['’]t)\s+(?:need(?:\s+to)?|(?:have|required|necessary|obliged)\s+to))\b", re.I)
#: "do we need to keep violations under 60 days?" asks whether there is a limit
_IS_THERE = re.compile(r"\s*(?:and\s+|so\s+|but\s+)?(?:do|does|must|should|need|why)\s+(?:we|i|you|it|they)\b(?!.*\b(?:which|what)\b)", re.I)


@remember
def _refused(sentence: str) -> tuple:
    """((start, end) of each refusal, (start, end) of each run it may be about) in a sentence."""
    from .interpret import _REFUSAL, _THEM, _scenario_patterns
    found = [v.span() for rx in (_REFUSAL, _TAKES_OUT, _MUST_GO) for v in rx.finditer(sentence)]
    return tuple(found), tuple(m.span() for rx in (_THEM, _GIVEN, _scenario_patterns().TOKEN) for m in rx.finditer(sentence)) if found else ()


def _drops_one_if(sentence: str, at: int) -> bool:
    """"Drop it if TSS violations are under 10 days", "if they are under 10 days, drop S125": what happens to one run, or to runs given
    before, depends on the number. That is no limit on the others, and which way it points is not in the words beside the number."""
    from .question import find_metrics
    refusals, runs = _refused(sentence)
    about = [(x, y) for x, y in runs if not x < at < y]
    for a, b in refusals:
        if b <= at:
            for x, y in about:
                # the run right after the verb, or right before it ("S125 must go if")
                if a <= x < at and not _NEW_STATEMENT.search(sentence, a, x) or y <= a:
                    end = max(y, b)
                    c = _IF.search(sentence, end, at)
                    if c and re.match(r"(?:subject|with|having|given)\b", c.group(0), re.I) and re.match(r"(?:without|excluding|except)\b", sentence[a:b], re.I):
                        continue            # "lowest OCI without S125 subject to TSS violations under 10 days"
                    if c and not re.search(r"[,;:](?!\d)|\b(?:and|or)\s+(?!only\b)", sentence[end:c.start()]) and \
                            not any(f.start < c.start() and f.start >= end for f in find_metrics(sentence)):
                        return True
        elif about and _WHEN.search(sentence, 0, at):
            return True
    return False


@remember
def exclusion(text: str, num: FoundNumber):
    """(start, end) of the words that make this number's condition say which runs to drop ("drop any run where"), UNCLEAR when there
    are such words but their reach or sense is not plain, None when there are none."""
    s0 = max([m.end() for m in _SENTENCE.finditer(text, 0, num.start)], default=0)
    s1 = next((m.start() for m in _SENTENCE.finditer(text, num.end)), len(text))
    drops = list(_DROPS.finditer(text, s0, num.start))
    if not drops and _drops_one_if(text[s0:s1], num.start - s0):
        return UNCLEAR
    if not drops:
        for m in list(_CHOSEN.finditer(text, s0, num.start))[:-6:-1]:
            if _NEW_STATEMENT.search(text, m.end(), num.start):
                break
            lead = [x for x in _NEGATES.finditer(text, s0, m.end(1)) if not _NEW_STATEMENT.search(text, x.end(), m.start(1) or 0)]
            if lead and not _ASIDE.search(text, s0, m.end(1)):
                if _STOP.search(text, m.end(), num.start) or not _NEG.search(text, s0, m.end(1)):
                    return UNCLEAR
            elif m.group(1).lower() not in _KEEPS and not find_numbers(m.group(1)) and not _GOAL_NOUN.search(text[max(s0, m.start() - 60):m.end(1)]) \
                    and not (len(m.group(0).split()) == 2 and _DESCRIBES.search(text[s0:m.end(1)])):
                return UNCLEAR
        ahead = _DROPS.search(text, num.end, s1)
        # "where TSS is above 15, exclude the run", "TSS above 15, exclude the run": nothing after those words says which runs, so the condition before them does
        if ahead and not _IF.search(text, ahead.end() - 1, s1) \
                and not _IF.search(ahead.group(0)) and not any(ahead.end() <= f.start < s1 for f in find_numbers(text)):
            return UNCLEAR
        if _DROPPED_NEXT.search(text, num.end, s1) or _DROPPED_NEXT_SENTENCE.match(text, s1):
            return UNCLEAR
        part = next((x.start() for x in re.finditer(r"[,;:](?!\d)", text) if x.start() >= num.end), len(text))
        for m in _DONE_WITH.finditer(text, num.end, ahead.start() if ahead else s1):
            if m.group(1) and m.start() > part:
                continue        # "..., results will be presented to the board"
            word = (m.group(1) or m.group(2)).lower()
            if word not in _KEEPS | _KEPT and not word.endswith("ly") and (m.group(1) or re.search(r"\b(?:if|when|whenever|once|where)\b", text[s0:num.start], re.I)):
                return UNCLEAR
        return UNCLEAR if _DROPPED_AFTER.search(text, num.end, ahead.start() if ahead else s1) else None
    m = drops[-1]
    # "stop excluding runs", "instead of dropping runs", "my colleague wants to drop runs": only plain wording may stand before the verb
    a = max([s0] + [x.end() for x in re.finditer(r"[,;:](?!\d)", text[:m.start()])] + [x.end() for x in _NEW_STATEMENT.finditer(text, s0, m.start())])
    from .question import find_metrics
    from .interpret import _scenario_patterns
    # "compare S075 and S125 excluding runs above": which scenarios are meant is read elsewhere (interpret._later_names)
    lead = _scenario_patterns().TOKEN.sub(" ", _blank(text, [(f.start, f.end) for f in find_metrics(text)])[a:m.start()])
    if any(w.lower() not in _DROP_LEAD for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", lead)) or _UNDOES.search(text, s0, m.start()):
        return UNCLEAR
    if _NEW_STATEMENT.search(text, m.end(), num.start):
        return None
    stop = _NEW_STATEMENT.search(text, num.end, s1)
    reach = stop.start() if stop else s1
    others = [f for f in find_numbers(text) if m.end() <= f.start and f.end <= reach and f.start != num.start
              and (comparison(text, f) or f.start < num.start)]
    # "drop runs where A exceeds 1 and B exceeds 2": either one, or only both? And a second negation turns it round again
    negated = [x for x in [*_NEG.finditer(text, s0, m.start()), *_NEG.finditer(text, m.end(), num.start)]
               if not re.match(r"no\s+(?:more|less|higher|lower|fewer)\b", text[x.start():], re.I)]
    between = text[m.end():num.start]
    # "A exceeds 1 or B exceeds 2" leaves out both kinds, so each limit is turned round on its own
    span = text[min([f.start for f in others] + [num.start]):max([f.start for f in others] + [num.start])]
    alike = bool(re.search(r"\bor\b", span, re.I)) and not re.search(r"\band\b|,", span, re.I)
    between = text[max([m.end()] + [f.end for f in others if f.end <= num.start]):num.start] if alike else between
    if others and not alike or negated or "," in between or _DROPPED_AFTER.search(text, num.end, reach) or \
            re.search(r"\b(?:unless|except|without|only|both|or not)\b", text[m.start():s1], re.I):
        return UNCLEAR
    from .interpret import _metric_spans
    from .statistics import find_mentions
    said = comparison(text, num)
    a = max([m.end()] + [f.end for f in others if f.end <= num.start])
    if said is None:
        return UNCLEAR
    # "ammonia violations" is one quantity; "in violation of" is not
    named = [(x, y + v.end() if (v := re.match(r"\s+violations?\b", text[y:], re.I)) else y) for x, y, *_ in _metric_spans(text)]
    gap = _blank(text, named + [(x.start, x.end) for x in find_mentions(text) if x.end <= num.start])[a:said[1]]
    from .interpret import OBJECTIVE_CUE
    end = min([reach] + [f.start for f in others if f.start > num.start] + [x.start() for x in re.finditer(rf",(?!\d)|{OBJECTIVE_CUE}", text[:reach], re.I) if x.start() >= num.end])
    tail = _blank(text, named + [(x.start, x.end) for x in find_mentions(text)] + [x.span() for x in _STAT_WORDS.finditer(text)])[num.end:end]
    words = lambda x: [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", x)]  # noqa: E731
    if any(w not in _DROP_GAP for w in words(gap)) or any(w not in _DROP_TAIL for w in words(tail) if not (others and w in ("exceeds", "exceed", "is", "are"))):
        return UNCLEAR
    # leaving out the runs below a number is rarely meant where low is good ("drop runs to get ammonia under 2"): it is asked about,
    # so a limit is turned round only towards the lower side
    if said[0][0] == "<":
        return UNCLEAR
    return m.start(), m.end()


@remember
def comparison(text: str, num: FoundNumber) -> tuple[str, int] | None:
    """(operator, where the comparison's words start) for this number, before any negation; None when there is none."""
    from .interpret import COMPARATORS, _word_boundary_alts
    # only the words that end at the number can match, so the rest of a long question is not searched again for every number
    cut = max(0, len(text[:num.start].rstrip()) - 120)
    head = text[cut:num.start]
    best = None
    for rx, op in COMPARATORS:
        for m in re.finditer(rf"(?:{_word_boundary_alts(rx)})\s*(?:(?:a|about|of)\s+)?$", head, re.I):
            if best is None or m.start() < best[1]:     # "no more than" before "more than"
                best = (op, m.start())
        m = re.search(rf"(?:{_word_boundary_alts(rx)})\s*(?:(?:a|about|of)\s+)?$", head, re.I)
        if m and (best is None or m.start() < best[1]):
            best = (op, m.start())
    if best:
        return best[0], best[1] + cut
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


@remember
def stated(text: str, num: FoundNumber, lower_is_better: bool = True) -> str | None:
    """The operator the question's words give this number: one of < <= > >=, UNCLEAR, or None when no comparison stands
    beside the number (then the words are no evidence either way)."""
    out = exclusion(text, num)
    if out == UNCLEAR:
        return UNCLEAR if comparison(text, num) else None
    if out:         # the runs it describes are the ones to leave out
        said = stated(_blank(text, [out]), num, False)
        return FLIP.get(said, said)
    t = _clean(text)
    found = comparison(t, num)
    a = max([m.end() for m in _SENTENCE.finditer(t, 0, num.start)], default=0)
    end = next((m.start() for m in _SENTENCE.finditer(t, num.end)), len(t))
    refused = _NOT_LIMITED.search(t, a, num.start)
    if refused and not _STOP.search(t, refused.end(), num.start) and (
            found is None or not find_numbers(t[refused.end():num.start])):
        return UNCLEAR
    from .interpret import exclusion_ranges
    for x, y in exclusion_ranges(text):         # "exclude S075 and ammonia violations under 60 days": is the second left out too?
        if a <= x and y <= num.start and re.match(r"\s*(?:and|or)\s+(?!with\b|keep|hold|limit|cap\b)", text[y:], re.I) and not _NEW_STATEMENT.search(text, y, num.start) \
                and "," not in text[y:num.start]:
            return UNCLEAR
    for m in _NOT_NECESSARY.finditer(t, a, end):       # about the limit, not "if the night shift is not needed"
        x, y = (m.end(), num.start) if m.end() <= num.start else (num.end, m.start())
        x += len(re.match(r"\s*:?", t[x:]).group())          # "not necessary: ..."
        if not _IF.search(t, a if y == num.start else x, m.start()) and not re.search(r"[,;]|\b(?:and|but|while)\b", t[x:y], re.I) and not _NEW_STATEMENT.search(t, x, y):
            return UNCLEAR
    free = _NOT_NEEDED.search(t, a, num.start)
    if free and not _STOP.search(t, free.end(), num.start) and not find_numbers(t[free.end():num.start]):
        return UNCLEAR
    if t[end:end + 1] == "?" and _IS_THERE.match(t[a:end]):
        return UNCLEAR
    other = re.match(r"\s*[\w/³^]*(?:\s+(?:per|a)\s+\w+)?\s+or\s+(?:(less|fewer|below|under|lower)|(more|above|over|higher|greater))\b", t[num.end:], re.I)
    if found and other and found[1] < num.start and (found[0][0] == "<") == bool(other.group(2)):
        return UNCLEAR              # "under 60 days or higher"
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
    if op[0] == "<" and lower_is_better and re.search(r"\b(?:any|every|all|runs?|scenarios?|options?|anything|whatever)\b", t[negs[0].end():at], re.I):
        return UNCLEAR      # "don't use any run under 2": never turned into "at least 2" on a quantity that is better low
    from .interpret import _metric_spans
    from .statistics import find_mentions
    gap = _blank(t, [(a, b) for a, b, *_ in _metric_spans(t)] 
                 + [(min(f.start, (comparison(t, f) or (0, f.start))[1]), f.end) for f in between]
                 + [(m.start, m.end) for m in find_mentions(t)])[negs[0].end():at]
    if any(w.lower() not in _LIGHT for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", gap)) or \
            re.match(r"\s*(?:scenarios?|runs?|options?)\b", gap, re.I) and negs[0].group(0).lower() == "no":
        return UNCLEAR
    return FLIP[op]


#: written like a number or an energy a run could have, and not one: no quantity fits it ("9 thousand five hundred", "4500 kWh per year", "4.5 kkWh/d")
_NO_UNIT = re.compile(r"\s*(?:kWh\s*(?:(?:/|per\b|an?\b|each\b|every\b)\s*(?:year|yr|month|week|wk|hour|hr|h\b|minute|m3|m³|kg|ton|PE\b|capita|person|event)|(?:yearly|annually|monthly|weekly|hourly)\b)|"
                      r"[A-Za-z]kWh|k?W\b|(?:grand|dozen|lakh|hundred)\b|(?:thousand\s+)?(?:and\s+)?(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|\w+ty)\s+hundred\b)", re.I)
_UNIT = [(_NO_UNIT, ()), (re.compile(r"\s*-?\s*(?:days?|d)\b(?!\s*/)", re.I), ("violation_days",)),
         (re.compile(r"\s*kWh\b", re.I), ("energy",)),
         ]


def unit_fits(text: str, end: int, metric: str) -> bool:
    """Is the unit written after the number (if any) the unit of this quantity? "4500 kWh/d" is not a limit on EQI."""
    from .concentration import is_unit
    kind = METRICS[metric].kind if metric in METRICS else None
    if is_unit(text, end):
        return kind == "concentration"
    return next((kind in kinds for rx, kinds in _UNIT if rx.match(text, end)), True)


#: "must never exceed 4 mg/L" speaks of every moment; the data holds a mean and a 95th percentile, so it is asked about
_NEVER = re.compile(r"\b(?:never|at any (?:time|point|moment)|at all times|always)\b", re.I)
_EVERY_MOMENT = re.compile(rf"{_NEVER.pattern}|\bexceed(?:s|ed)?\b", re.I)


#: a question that asks which scenarios are above something
_ASKS_WHICH = re.compile(r"\b(?:which|what|who|any|are there|is there|list|show|find|how many|name|does|do|is|are)\b", re.I)


def doubtful_minimum(text: str, at: int) -> bool:
    """Is "above 15 mg/L" said without asking which scenarios are above it? For a quantity that is better low it then more often
    says what to keep out."""
    a = max([m.end() for m in _SENTENCE.finditer(text, 0, at)], default=0)
    return not _ASKS_WHICH.search(text, a, at)


def problem(con: dict, text: str, goal: bool = False) -> tuple[str, str] | None:
    """(code, question) when a limit read from the text disagrees with the words it was read from; None when it agrees or
    the words give no evidence."""
    span = con.get("source_span") or ""
    if con.get("origin", "text") != "text" or not span or span not in text or con.get("metric") not in METRICS:
        return None
    from .question import find_metrics
    from .statistics import find_mentions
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
            if named is None and con["metric"].startswith("viol_"):      # "less than 40 days ammonia violations"
                from .interpret import _metric_spans, _pollutant_after
                day = re.match(r"\s*days?\b", text[f.end:], re.I)
                after = _pollutant_after(text, _metric_spans(text), f.start, f.end + day.end())[0] if day else []
                named = next((q for q in find_metrics(text) if after and q.start == after[0][0]), None)
            if named and named.comp and con["metric"].startswith("viol_") and not con["metric"].endswith(named.comp):
                from .bindings import shares_limit
                if shares_limit(text, f, named.comp, con["metric"]):
                    named = None        # "fewer than 30 days of ammonia and TSS violations" limits both
            if named and not con["metric"].endswith(named.comp or named.metric or ""):
                verdicts.append(("LIMIT_QUANTITY_MISMATCH", f'"{text[f.start:named.end]}": the number stands beside {named.phrase}, but it was '
                                 f"read as a limit on {METRICS[con['metric']].label}, so it was not applied. Please set the limit in the "
                                 "structured builder."))
                continue
            op = stated(text, f, lower)
            a = max([m.end() for m in _SENTENCE.finditer(text, 0, f.start)], default=0)
            # "mean TSS exceeds 15 mg/L" names what is compared; "TSS exceeds" and "must never exceed" speak of every moment
            named = any(m.metric() == con["metric"] and a <= m.start < f.start for m in find_mentions(text))
            if METRICS[con["metric"]].kind == "concentration" and (_NEVER if named else _EVERY_MOMENT).search(text, a, f.start):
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
