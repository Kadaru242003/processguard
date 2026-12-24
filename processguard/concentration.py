"""Every concentration condition in a question ("total nitrogen under 10 mg/L"), read once from the words, and what a reader
made of it held to that.

conditions() finds each number written in a concentration unit and states what the words give it: the pollutants it limits, the
comparison (turned round when the runs above or below it are to be dropped), the unit and its basis, and any averaging period.
A number is given to a pollutant only when the words between them are known here. It is never given to the nearest one.

hold() compares a reading with that. A limit stays only when its pollutant, comparison and statistic are the ones the words
state. Every other condition becomes an open part of its own, and nothing is computed while one is open:

- no statistic is named: the user chooses one of the summaries the data holds, or leaves the part out;
- something about it cannot be checked as written (what it is about, its direction, its unit, a daily average): the user is told
  which, and can leave it out. No other quantity, unit, statistic or direction is offered in its place.

hold() runs on every reader's output and again in the validator, so no path skips it. Which summaries exist comes from the metric
registry and the active data. Each covers the whole simulated period; none shows that a permit is met.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from . import clauses, completeness, dataset_context, direction
from .metrics import METRICS
from .numbers import FoundNumber, find_numbers
from .remember import remember
from .request import OPERATORS
from .statistics import _COMP, _STAT, COMPONENTS, STAT_WORDS, WINDOW_WORDS, find_mentions

KIND = "concentration"
UNIT = "g/m3"           # the catalog's unit for every concentration; the same as mg/L
NAMES = {"SNH": "ammonia", "Ntot": "total nitrogen", "TSS": "suspended solids", "SNO": "nitrate"}
_STATISTICS = {"mean": "fw_mean_", "p95": "p95_"}

# ------------------------------------------------------------------------------------------------ units
_BASIS = r"(?:NH[34]\s?-?\s?N|NO[23]\s?-?\s?N|NH[34]|NO[23]|N|TSS|SS|COD|BOD5?|O2)"
_CONC = re.compile(
    rf"\s*-?\s*\(?(?:(?P<mass>mgs?|milligrams?|[µμu]g|micrograms?|ng|kgs?|kilograms?|g|grams?)(?:[\s-]*(?P<inner>{_BASIS}))?\s*"
    r"(?:(?:[/∕⁄]|\bper\b)\s*(?:a\s+)?(?P<vol>lit(?:er|re)s?|l|dm\s?\^?\s?3|dm³|m\s?\^?\s?3|m³|cubic\s+met(?:er|re)s?)|[.·]?\s*(?P<vol2>l\s*\^?\s*[-⁻]\s*[1¹]))"
    r"|(?P<parts>ppm|ppb|ppt|parts\s+per\s+(?:m|b|tr)illion))(?![A-Za-z0-9³])"
    rf"(?:(?:\s*\(?\s*\bas\s+|\s*-\s*)(?P<basis>{_BASIS}|nitrogen)(?![A-Za-z0-9])\)?|\s+(?P<bare>N)(?![A-Za-z0-9]))?"
    r"(?P<rate>\s*(?:/|\bper\b)\s*\w+)?", re.I)
_AS_BASIS = re.compile(rf"\(?\s*\bas\s+({_BASIS}|nitrogen)(?![A-Za-z0-9])\s*\)?", re.I)      # "ammonia (as N) below 2 mg/L"
_NITROGEN = ("SNH", "Ntot", "SNO", "TKN")


def _unit(text: str, end: int):
    """(end of the unit, as written, is it mg/L or g/m3, the basis named or "") for the unit after a number, or None."""
    m = _CONC.match(text, end)
    if not m:
        return None
    mass, vol = (m.group("mass") or "").lower(), (m.group("vol") or m.group("vol2") or "").lower()
    same = not m.group("rate") and (bool(re.fullmatch(r"mgs?|milligrams?", mass)) and vol[:1] in ("l", "d")
                                    or bool(re.fullmatch(r"g|grams?", mass)) and vol[:1] in ("m", "c"))
    basis = m.group("inner") or m.group("basis") or m.group("bare") or ""
    return m.end(), " ".join(m.group(0).split()).strip("- "), same, basis


def is_unit(text: str, end: int) -> bool:
    """Is a concentration unit written after this number, in any spelling?"""
    return _CONC.match(text, end) is not None


def _basis_fits(basis: str, comp: str) -> bool:
    """The data gives nitrogen species as N, and solids, COD and BOD as themselves."""
    b = re.sub(r"[\s-]", "", basis).upper()
    if comp in _NITROGEN:
        return b in {"N", "NITROGEN"} or comp == "SNH" and b in {"NH4N", "NH3N"} or comp == "SNO" and b == "NO3N"
    return b in {comp.upper(), "SS" if comp == "TSS" else "", "BOD" if comp == "BOD5" else ""}


# ------------------------------------------------------------------------------------------------ words
_LIMIT_WORD = r"(?:limits?|caps?|level|threshold|standard|requirement|value|maximum|max|ceiling|target)"
_KIND_WORD = r"(?:discharge|effluent|permit(?:ted)?|consent(?:ted)?|regulatory|legal)"
_TAIL = re.compile(rf"\s+(?:(?:{_KIND_WORD}\s+)*{_LIMIT_WORD}\b|(?:{_KIND_WORD}\s+)?(?:permit|consent)\b|or\s+(?:less|lower|below|under|more|above|over)\b(?!\s+(?:than|\d)))", re.I)
#: "under the 2 mg/L", "under the permit limit of 2 mg/L": words between the comparison and its number that change neither
_BETWEEN = re.compile(rf"\b(?:the|an?|our|its|their|your)\s+(?:(?:(?:{_KIND_WORD}|{_STAT}|{_COMP}|concentration|of|the)\s+)*{_LIMIT_WORD}\s+of\s+)?$", re.I)
#: "violating the ammonia limit of 2 mg/L": the word "limit" then does not say which side to keep
_CROSSES = re.compile(r"\b(?:violat\w*|breach\w*|exceed\w*|break\w*|cross\w*|miss\w*|fail\w*|over|above|beyond|outside|surpass\w*|higher|greater|more|worse)\b", re.I)
#: "the TSS limit is 20 mg/L", "cap TSS at 20 mg/L": a maximum with no comparison word
_MAXIMUM = re.compile(r"\b(?:limit|cap|maximum|max|ceiling)\s*(?:is|of|at|to|:|=)?\s*$|\b(?:limit|cap|restrict)\b[^.;?!]*\b(?:to|at)\s*$", re.I)
_MINIMUM = re.compile(r"\b(?:lower|minimum|min)\b", re.I)
#: "at most 10 mg/L total nitrogen", "a 10 mg/L limit on TSS": the pollutant right after the number
_AFTER = re.compile(rf"(?:\s+{_KIND_WORD})*(?:\s+{_LIMIT_WORD})?\s+(?:(?:of|for|in|on)\s+)?(?:the\s+)?(?:(?:modeled|effluent|outlet)\s+)*$", re.I)
#: "at or below", "less than or equal to": this "or" joins no two limits, so it does not end the part of the question
_COMPARISON_OR = re.compile(r"\b(?:(?:at|equal(?:s| to)?)\s+or\s+(?=(?:below|under|above|over|less|lower|more|greater|higher)\b)"
                            r"|(?:than|below|under|above|over)\s+or\s+(?=(?:equal|at)\b))", re.I)
_OR_EQUAL = re.compile(r"\b(?:(less|lower|under|below)|more|greater|higher|above|over)(?:\s+than)?\s+or\s+equal\s+to\s*$", re.I)
#: what stands between two pollutants that share one number: "ammonia, the mean total nitrogen and TSS under 20 mg/L"
_SEPARATOR = re.compile(r",|&|\+|/|\band\b|\bplus\b|\bas well as\b|\balong with\b", re.I)
_FILLER = re.compile(r"\b(?:the|effluent|both|of|modeled|concentrations?|levels?|values?)\b", re.I)
_VERB = re.compile(r"\s*(?:and\s+)?(?:keep|hold|maintain|ensure|make|have|get|want|need|require|rank|pick|show|give|minimi[sz]e|cap|limit|restrict)\b", re.I)
_VIOLATIONS = re.compile(r"\b(?:violat\w*|exceedances?|events?|days?|hours?)\b", re.I)
#: another place in the plant, or another kind of mean
_ELSEWHERE = re.compile(r"\b(?:influent|inlet|inflow|raw sewage|reactor|tank|basin|clarifier|(?:geometric|time[- ]weighted|arithmetic|unweighted|harmonic)\s+(?:mean|average))\b", re.I)
_OF_THE_TIME = re.compile(r"\d\s*(?:%|percent|per cent)\s*(?:of\b|$)|\bmost of the time\b", re.I)
_GAP_WORDS = {"concentration", "concentrations", "permit", "consent", "discharge", "regulatory", "legal", "outlet", "threshold",
              "standard", "requirement", "ceiling", "target", "percentile", "median", "peak", "never", "always", "maximum",
              "equal", "equals", "than", "less", "lower", "below", "under", "more", "greater", "higher", "above", "over"}


@dataclass
class Condition:
    """One number with a concentration unit, and what the words say about it."""
    num: FoundNumber
    unit: str
    a: int                      # where its own words stand
    b: int
    op: str | None = None
    dropped: bool = False       # stated as what to drop ("drop any run where TSS exceeds 15 mg/L")
    subjects: list = field(default_factory=list)    # (component, start, end), the one beside the number last
    joined: list = field(default_factory=list)      # pollutants listed before a word this data does not know
    basis: str = ""
    problem: str = ""           # why it cannot be checked as written
    why: str = ""               # the same, as a sentence for the user


def summaries(comp: str) -> list[str]:
    """The concentration summaries the registry defines for one pollutant."""
    return [p + comp for p in _STATISTICS.values() if p + comp in METRICS and METRICS[p + comp].kind == "concentration"]


def _part(text: str, a: int, b: int) -> tuple[int, int]:
    """clauses.piece, with the "or" of a comparison read as part of it."""
    return clauses.piece(_COMPARISON_OR.sub(lambda m: re.sub(r"\bor\b", "  ", m.group(0), flags=re.I), text), a, b)


def _component(metric) -> str | None:
    return next((c for _, c in COMPONENTS if str(metric or "").endswith("_" + c)), None)


def _after_as(text: str, at: int) -> bool:
    """"as NH4" is the basis, not a second pollutant; "as well NH4" is not one. Only the words right before are looked at."""
    before = text[:at].rstrip()
    return len(before) < at and bool(re.search(r"(?<!\bwell )\bas$", before[-12:], re.I))


@remember
def _pollutants(text: str, a: int = 0, b: int | None = None) -> list[tuple[int, int, str]]:
    return sorted((a + m.start(), a + m.end(), comp) for rx, comp in COMPONENTS for m in re.finditer(rx, text[a:b], re.I)
                  if not _after_as(text, a + m.start()))


def _light(words: str) -> bool:
    words = re.sub(_STAT, " ", words, flags=re.I)
    return all(w.lower() in _GAP_WORDS or w.lower() in direction._LIGHT or w.lower() in completeness._PLAIN
               or w.lower() in clauses._UNIT_WORDS for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", words))


def _pollutant(text: str, num: FoundNumber, unit_end: int) -> tuple[str, int, int] | None:
    """(component, start, end) of the pollutant this number is about: named in the same part of the question with only wording
    known here between them. "Ammonia low and dissolved oxygen above 2 mg/L" says nothing of ammonia at 2."""
    a, b = _part(text, num.start, unit_end)
    found = _pollutants(text, a, b)
    before = [f for f in found if f[1] <= num.start]
    if before:
        s, e, comp = before[-1]
        gap = re.sub(rf"{_STAT}|{_AS_BASIS.pattern}", " ", text[e:num.start], flags=re.I)      # "ammonia (95th percentile) below 5"
        return (comp, s, e) if _light(gap) and not find_numbers(gap) else None
    s, e, comp = next((f for f in found if f[0] >= unit_end), (0, 0, None))
    return (comp, s, e) if comp and _AFTER.fullmatch(text[unit_end:s]) else None


def _plain(text: str, num: FoundNumber) -> str:
    """The text with the words between a comparison and its number blanked: "exceed the TSS limit of 15"."""
    gap = _BETWEEN.search(text[:num.start])
    return text[:gap.start()] + " " * (num.start - gap.start()) + text[num.start:] if gap else text


def _operator(text: str, num: FoundNumber, unit_end: int) -> tuple[str, int] | None:
    """(operator, where its words start), or None when the words do not settle it."""
    plain = _plain(text, num)
    a, b = _part(text, num.start, unit_end)
    out = direction.exclusion(plain, num)
    if out == direction.UNCLEAR:
        return None
    if out:                     # what the words describe are the runs to leave out
        kept = _operator(text[:out[0]] + " " * (out[1] - out[0]) + text[out[1]:], num, unit_end)
        return kept and (direction.FLIP[kept[0]], out[0])
    either = _COMPARISON_OR.search(plain, a, num.start)
    if either and direction._NEG.search(text, a, b):
        return None             # "not at or above 20"
    m = _OR_EQUAL.search(plain[:num.start])
    if m:
        return ("<=" if m.group(1) else ">="), m.start()
    said = direction.stated(plain, num)
    if said is not None:
        if said not in OPERATORS:
            return None
        # read as stated() reads it: "under, not S125, 2 mg/L" has its comparison once the scenario left out is set aside
        at = (direction.comparison(plain, num) or direction.comparison(direction._clean(plain), num) or (None, num.start))[1]
        return (said[0] + "=", min(at, either.start())) if either else (said, at)
    if direction._NEG.search(text, a, b) or _MINIMUM.search(text, a, b):
        return None
    if _CROSSES.search(text, a, num.start):
        return None
    m = _MAXIMUM.search(text[a:num.start])
    if m:
        return "<=", a + m.start()
    return ("<=", num.start) if re.search(rf"\b{_LIMIT_WORD}\b", text[unit_end:b], re.I) else None


def _joins(between: str) -> bool:
    """Is this what stands between two members of one list? Each other member in between is at most three words."""
    if len(between) > 200:
        return False
    first, *middle = _SEPARATOR.split(between)
    if not middle:
        return False
    last = middle.pop()
    bare = lambda x: not _FILLER.sub(" ", re.sub(_STAT, " ", x, flags=re.I)).strip(" ()")  # noqa: E731
    return bare(first) and bare(last) and all(len(x.split()) <= 3 and not _VERB.match(x) and not re.search(r"[^\w\s()-]|\d{2}", x) for x in middle)


def _listed(text: str, start: int) -> list[tuple[str, int, int]]:
    """The pollutants listed right before text[start:], which share its number. Words nothing here knows ("nitrite") may stand
    between two of them; they are asked about on their own. A list that follows goal words is not a list of limits."""
    from .interpret import OBJECTIVE_CUE
    out, at = [], start
    for s, e, comp in reversed([f for f in _pollutants(text) if f[1] <= start]):
        if not _joins(text[e:at]) or re.search(OBJECTIVE_CUE, text[e:at], re.I):
            break
        out.append((comp, s, e))
        at = s
    if out:
        cue = [m.end() for m in re.finditer(OBJECTIVE_CUE, text[:out[-1][1]], re.I) if m.start() >= _part(text, out[-1][1], out[-1][2])[0]]
        # "lowest ammonia and TSS under 20": ammonia is the goal. "Lowest OCI with ammonia and TSS under 20": it is not
        if cue and not re.search(r"\b(?:with|where|keeping|holding|having|whose|when|if|for|at|given|subject to)\b", text[cue[-1]:out[-1][1]], re.I):
            return []
    return out[::-1]


def conditions(text: str) -> list[Condition]:
    """Every concentration condition the question states, in order. Instruction-like text is left to its own check."""
    from .interpret import OBJECTIVE_CUE, instruction_spans
    text, out = text or "", []
    skip = instruction_spans(text)
    for num in find_numbers(text):
        unit = _unit(text, num.end)
        if unit is None or any(a <= num.start < b for a, b in skip):
            continue
        end, written, same, basis = unit
        # the direction words are read with every spelling of the unit written the short way
        short = text[:num.end] + " mg/L".ljust(end - num.end)[:max(end - num.end, 5)] + text[end:] if end - num.end >= 5 else text
        a, b = _part(text, num.start, end)
        c = Condition(num, written, a, b, basis=basis)
        out.append(c)
        who = _pollutant(text, num, end)
        said = _operator(short, num, end)
        drop = direction.exclusion(_plain(short, num), num)
        if who is None:
            c.problem, c.why = "subject", "names no quantity this data can check in that unit"
            c.joined = [] if _VERB.match(text[a:b]) else _listed(text, a)
            continue
        comp, s, e = who
        c.subjects = [*_listed(text, s), who]
        tail = _TAIL.match(text, max(end, e))
        op, at = said or (None, s)
        if any(at < f.start and f.end <= min(s, num.start) for f in find_numbers(text)):
            at = s              # "drop runs where A is above 1 or B is above 2": the first words stay with the first limit
        c.op = op
        between = text[e:num.start] if e <= num.start else ""
        early = _AS_BASIS.search(between)
        basis = c.basis = basis or (early.group(1) if early else "")
        if op and op[0] == ">" and not drop and direction.doubtful_minimum(text, num.start):
            op = c.op = None
        c.dropped = bool(op and isinstance(drop, tuple))
        named = [m for m in find_mentions(text) if m.start < e and s < m.end and m.comp == comp]
        c.a = min(s, at, num.start, *[m.start for m in named])
        c.b = max(e, end, tail.end() if tail else 0, *[m.end for m in named])
        # up to where the goal starts: "daily" in "with the lowest daily aeration energy" is not about this limit
        goal = re.search(rf"{OBJECTIVE_CUE}|\bwith\b", text[c.b:max(b, c.b)], re.I)
        around = text[c.a:c.b + goal.start() if goal else max(b, c.b)]
        if _VIOLATIONS.search(between):
            c.problem, c.why = "violations", "puts a concentration on a count of violations, which is measured in days or events"
        elif not same:
            c.problem, c.why = "unit", f"is written in {written}. The data is in g/m3, the same as mg/L, and nothing is converted"
        elif basis and not all(_basis_fits(basis, x[0]) for x in c.subjects):
            c.problem, c.why = "basis", (f'is written "as {basis}". The data gives nitrogen species as N and every other concentration '
                                         "as itself, and nothing is converted")
        elif op is None:
            c.problem, c.why = "direction", "does not say clearly whether to keep the runs above it or the runs below it"
        elif _OF_THE_TIME.search(around):
            c.problem, c.why = "time", "asks for a share of the time. The data holds summaries over the whole simulated period"
        elif WINDOW_WORDS.search(around) and not any(m.stat == "window" for m in named):
            c.problem, c.why = "window", "asks for a shorter averaging period. The data holds summaries over the whole simulated period"
        elif m := _ELSEWHERE.search(text[max(a, c.a - 20):c.a] + around):
            c.problem, c.why = "place", f'is about "{m.group(0)}". The data holds flow-weighted means and 95th percentiles of the effluent only'
        if c.problem:
            c.a, c.b = min(a, c.a) if c.problem != "unit" else c.a, max(b, c.b)
    for x, y in zip(out, out[1:]):
        between = re.sub(r"\bor\s+(?:less|lower|below|under|more|above|over)\b(?!\s*\d)", " ", _COMPARISON_OR.sub(" ", text[x.num.end:y.num.start]), flags=re.I)
        if re.search(r"\bor\b", between, re.I) and not re.search(r"\band\b|[;?!\n]|\.(?!\d)", between, re.I) and not (x.dropped and y.dropped):
            for c in (x, y):
                c.problem = c.problem or "or"
                c.why = c.why or 'is one of two limits joined by "or". The data is screened against every limit at once'
    return out


# ------------------------------------------------------------------------------------------------ questions
def _ask(text: str, a: int, b: int, options: list[str], op: str, value: float, unit: str, words: str) -> dict:
    """A question about text[a:b]. `at` keeps its place: the same word can stand elsewhere in the question."""
    return {"field": "form", "options": [], "source_span": text[a:b], "at": [a, b], "question": f'"{text[a:b]}"{words}',
            "pending": {"kind": KIND, "limit": {"options": options, "operator": op, "value": value, "unit": unit}}}


def _choose(text: str, c: Condition, comp: str, a: int, b: int, options: list[str], lead: str = "") -> dict:
    held = " and ".join("the " + next(STAT_WORDS[s] for s, p in _STATISTICS.items() if m.startswith(p)) for m in options)
    pick = "Choose which one to screen" if len(options) > 1 else "Choose it to screen the limit"
    drop = (f"The runs to drop are left out, so a run passes when it is {'at or below' if c.op == '<=' else 'below' if c.op == '<' else 'at or above' if c.op == '>=' else 'above'} "
            f"{c.num.value:g} {c.unit}. ") if c.dropped else ""
    basis = f'You wrote it as {c.basis}: the data gives this pollutant on that basis. ' if c.basis else ""
    return _ask(text, a, b, options, c.op, c.num.value, c.unit,
                f"{lead} can only be checked against a summary of the modeled {NAMES.get(comp, comp)} concentration over the whole "
                f"simulated period. This data holds {held} ({UNIT}, the same as mg/L). {drop}{basis}{pick}, or leave this part out. "
                "Nothing is chosen for you, and the limit is not turned into days. Screening a modeled summary does not establish "
                "permit compliance.")


def _cannot(text: str, c: Condition, a: int, b: int, why: str) -> dict:
    q = _ask(text, a, b, [], c.op or "", c.num.value, c.unit,
                f" {why}. It was not applied, and nothing was put in its place. Leave this part out, or ask a new question that states it "
                "another way.")
    return {**q, "pending": {**q["pending"], "kind": "number"}} if c.problem == "subject" and (a, b) == (c.a, c.b) else q


_EACH = re.compile(rf"\b(?:both|all|each)(?:\s+of\s+(?:them|these|those|which))?\s+(?:(?:at|as|by|on|in)\s+)?(?:the\s+|an?\s+)?(?:{_STAT})", re.I)


def _sentence_end(text: str, at: int) -> int:
    m = re.compile(r"[;?!\n]|\.(?!\d)").search(text, at)
    return m.start() if m else len(text)


def _named(text: str, comp: str, s: int, e: int, c: Condition, beside: bool) -> list:
    """The statistics named for this pollutant: in its own words, or, for the one beside the number, elsewhere in the same part
    ("the lowest mean ammonia with ammonia under 2 mg/L")."""
    mine = [m for m in find_mentions(text) if m.comp == comp]
    own = [m for m in mine if m.start < e and s < m.end]
    if _EACH.search(text, c.num.end, _sentence_end(text, c.num.end)):       # "..., both at the 95th percentile"
        last = [m for m in find_mentions(text) if c.num.start < m.end and m.start < _sentence_end(text, c.num.end)] or \
            [m for m in find_mentions(text) if m.end > c.num.end]
        own += [replace(m, comp=comp) for m in last[-1:]]        # beside another statistic of its own, the two are asked about
    if own or not beside:
        return own
    a, b = _part(text, c.num.start, c.num.end)
    return [m for m in mine if m.start < b and a < m.end]


# ------------------------------------------------------------------------------------------------ holding a reading to the words
def _shape_ok(interp) -> bool:
    return isinstance(interp, dict) and isinstance(interp.get("constraints"), list) and \
        isinstance(interp.get("clarifications") or [], list) and all(
            isinstance(c, dict) and isinstance(c.get("source_span") or "", str) and isinstance(c.get("metric") or "", str)
            for c in interp["constraints"])


def _places(text: str, span: str, at: int, end: int) -> bool:
    """Do these words, somewhere in the question, contain text[at:end]?"""
    i = text.find(span) if span else -1
    while i >= 0:
        if i <= at and end <= i + len(span):
            return True
        i = text.find(span, i + 1)
    return False


def hold(interp: dict, text: str) -> dict:
    """The reading, with every concentration condition either applied exactly as the words state it or open."""
    if not _shape_ok(interp):
        return interp           # reported as malformed by the validator (rule R1)
    text = text or ""
    found = conditions(text)
    strays = _stray_periods(interp, text, found)
    if not (found or strays):
        return interp
    cons, clar = list(interp["constraints"]), list(interp.get("clarifications") or [])
    items = [i for i in clauses.ledger(interp) if i.get("start") is not None]
    declined = [u.get("source_span") or "" for u in interp.get("unsupported") or [] if isinstance(u, dict) and u.get("code") == "OUT_OF_DOMAIN"]
    text_read = lambda c: c.get("origin", "text") == "text"  # noqa: E731
    changed = False

    # each limit that was read from the words belongs to one condition: the one that names its pollutant, else the first it quotes
    owner = {}
    for n, k in enumerate(cons):
        quotes = [i for i, c in enumerate(found) if text_read(k) and k.get("value") == c.num.value
                  and _places(text, k.get("source_span") or "", c.num.start, c.num.end)]
        if quotes:
            comp = _component(k.get("metric"))
            owner[n] = next((i for i in quotes if comp in [x[0] for x in found[i].subjects]), quotes[0])
    gone = set()
    for i, c in enumerate(found):
        mine = [n for n, j in owner.items() if j == i]
        at = (c.num.start, c.num.end)
        about = [q for q in clar if isinstance(q, dict) and _places(text, q.get("source_span") or "", *at)]
        either = [q for q in about if (q.get("pending") or {}).get("kind") == "or_limits"]
        if any(q.get("at") for q in about) or either and not (c.problem == "or" or c.dropped):
            continue
        item = next((x for x in items if x["start"] <= at[0] and at[1] <= x["end"]), None)
        if item is not None:    # the user is deciding, or has decided, about it: a reader's own limit adds nothing
            if item.get("limit") and mine:
                gone |= set(mine)
                changed = True
            continue
        asks = []
        if c.problem:
            if c.problem == "subject" and not mine and any(_places(text, d, c.a, c.b) or d and d in text[c.a:c.b] for d in declined):
                continue        # declined by name already
            asks = [_shared(text, c, x, True) for x in c.joined] + [_cannot(text, c, c.a, c.b, c.why)]
        else:
            stop = False
            for x in c.subjects:
                comp, s, e = x
                beside = x is c.subjects[-1]
                stats = _named(text, comp, s, e, c, beside)
                if any(m.metric() is None for m in stats):
                    stop = True             # a median, a peak or a daily mean is declined by name (rule R11)
                    break
                wanted = {m.metric() for m in stats}
                # "both at the 95th percentile" is not beside this pollutant, so rule R11 cannot put it right: the reading must have it
                shared = any(m not in find_mentions(text) for m in stats)
                kept = [n for n in mine if (not shared or cons[n]["metric"] in wanted) and _component(cons[n].get("metric")) == comp and str(cons[n]["metric"]) in METRICS
                        and METRICS[cons[n]["metric"]].kind == "concentration" and cons[n].get("operator") == c.op]
                if kept and not c.basis and (len(wanted) == 1 or not wanted and len(summaries(comp)) == 1):
                    mine = [n for n in mine if n != kept[0]]    # its statistic is stated, or there is only one: rule R11 checks it
                    continue
                options = [m for m in summaries(comp) if (not wanted or m in wanted) and dataset_context.has_metric(m)]
                if not options:
                    if kept:                # declined by name as a quantity the upload does not hold (rule R6)
                        mine = [n for n in mine if n not in kept]
                        continue
                    asks.append(_cannot(text, c, *((c.a, c.b) if beside else (s, e)), f"is about {NAMES.get(comp, comp)}, and this data holds no "
                                                                                   "matching concentration for it"))
                elif beside:
                    asks.append(_choose(text, c, comp, c.a, c.b, options))
                else:
                    asks.append(_shared(text, c, x, False))
            if stop:
                continue
        # "drop runs where A is above 1 or B is above 2" leaves out both kinds: no choice between them is needed
        both = [q for q in either if all(any(o.dropped and not o.problem and o.num.start == f.start for o in found) for f in find_numbers(text)
                                         if _places(text, q.get("source_span") or "", f.start, f.end))]
        if both:
            clar, changed = [q for q in clar if q not in both], True
        if not asks and not mine:
            continue
        gone |= set(mine)
        if c.problem:           # "under 2 to 5 mg/L": the other number of a part that cannot be checked is not a limit on its own
            gone |= {n for n, k in enumerate(cons) if n not in owner and text_read(k) and any(
                f.value == k.get("value") and c.a <= f.start and f.end <= c.b and _places(text, k.get("source_span") or "", f.start, f.end)
                for f in find_numbers(text))}
        # the general question about the same number, and the request for a number of days for the same words, give way
        days = {f"threshold:viol_days_{comp}" for comp, *_ in c.subjects}
        clar = [q for q in clar if not (q in about and q.get("field") == "form" and not q.get("failures") and
                                        (q.get("pending") or {}).get("kind") in (None, "unit", "number_words", "constraint_check", "or_limits"))
                and not (isinstance(q, dict) and q.get("field") in days and _touches(text, q.get("source_span") or "", c.a, c.b))] + asks
        changed = True
    clar += strays
    if not (changed or strays):
        return interp
    return {**interp, "constraints": [k for n, k in enumerate(cons) if n not in gone], "clarifications": clar}


_PERIOD = re.compile(rf"(?:\b(?:on|as|in|over)\s+(?:an?\s+|the\s+)?)?(?:{WINDOW_WORDS.pattern}|\b(?:rolling|moving)\b|\bat\s+(?:all\s+times|any\s+(?:time|moment|point)|every\s+moment)\b"
                     r"|\b(?:from\s+)?(?:day|week|hour)\s+(?:by|to)\s+(?:day|week|hour)\b|\bby\s+(?:the\s+)?(?:day|week|hour)\b|\b(?:first|last|second|final)\s+(?:day|week|month)\b|\bcontinuously\b)"
                     r"(?:\s+(?:basis|averages?|means?|values?|period))?", re.I)
#: "daily aeration energy", "kWh per day", "report daily": the period of something else
_OTHER_PERIOD = re.compile(r"\b(?:energy|electricity|power|kwh|cost|costs|oci|flow|flows|load|loads|aeration|pumping|mixing|blowers?|violat\w*|exceedances?|reports?|"
                           r"operations?|operators?|check\w*|summary|meeting|shift|review\w*|monitor\w*|need (?:this|it))\b", re.I)


def _stray_periods(interp: dict, text: str, found: list[Condition]) -> list[dict]:
    """A question for each shorter period named away from the words of a limit ("mean ammonia under 2 mg/L, assessed daily"), when the
    request uses a concentration. The data holds whole-period summaries only, so the period is never passed over."""
    from .interpret import instruction_spans
    used = [k.get("metric") for k in [*interp["constraints"], interp.get("objective") or {}] if isinstance(k, dict)] + list(interp.get("extra_metrics") or [])
    if not found and not any(str(m).startswith(tuple(_STATISTICS.values())) for m in used):
        return []
    done = [(i["start"], i["end"]) for i in clauses.ledger(interp) if i.get("start") is not None] + \
        [tuple(q["at"]) for q in interp.get("clarifications") or [] if isinstance(q, dict) and q.get("at")] + \
        [(c.a, c.b) for c in found if c.problem] + list(instruction_spans(text)) + \
        [(m.start, m.end) for m in find_mentions(text) if m.stat == "window" or m.of_violations]
    out = []
    for m in _PERIOD.finditer(text):
        a, b = _part(text, m.start(), m.end())
        if any(x < m.end() and m.start() < y for x, y in done) or _OTHER_PERIOD.search(text[max(a, m.start() - 30):min(b, m.end() + 30)]) \
                or find_numbers(text[m.start():m.end()]) and re.match(r"\s*days?\b", text[m.end():], re.I):
            continue
        num = found[0].num if found else FoundNumber("", 0.0, 0, 0, "digits")
        out.append(_cannot(text, Condition(num, found[0].unit if found else "", *m.span()), *m.span(),
                           "names a shorter period than the data covers. The data holds summaries over the whole simulated period only"))
    return out


def _touches(text: str, span: str, a: int, b: int) -> bool:
    return any(m.start() < b and a < m.end() for m in re.finditer(re.escape(span), text)) if span else False


def _shared(text: str, c: Condition, x: tuple, unsure: bool) -> dict:
    """The question for a pollutant listed before the one beside the number."""
    comp, s, e = x
    stats = _named(text, comp, s, e, c, False)
    a = min([s] + [m.start for m in stats])
    limit = f"{c.op or ''} {c.num.value:g} {c.unit}".strip()
    wanted = {m.metric() for m in stats}
    options = [m for m in summaries(comp) if (not wanted or m in wanted) and dataset_context.has_metric(m)]
    said = direction.comparison(text, c.num)
    if unsure and c.op is None and said:
        op = _operator(text, c.num, c.num.end)
        c = Condition(c.num, c.unit, c.a, c.b, op[0] if op else None)
        limit = f"{c.op or ''} {c.num.value:g} {c.unit}".strip()
    if not options or c.op is None or unsure and not _unit(text, c.num.end)[2]:
        return _cannot(text, c, a, e, "stands in a list whose limit cannot be checked as written")
    lead = f" is listed with \"{text[c.a:c.b]}\". If the same limit ({limit}) is meant for it, it" if unsure else \
        f" ({limit}, the limit it shares with the next one)"
    return _choose(text, c, comp, a, e, options, lead)


def asked_ranges(interp: dict, clar: list, text: str) -> list[tuple[int, int]]:
    """Where the limits put to the user stand in the text, whether or not they are decided yet. "permit" inside one is part
    of that question, not a further condition that would decline the request."""
    return [(i["start"], i["end"]) for i in clauses.ledger(interp) if i.get("limit") and i.get("start") is not None] + \
        [tuple(c["at"]) for c in clar if isinstance(c, dict) and c.get("at")]


def answers(item: dict, con: dict) -> bool:
    """Is this limit the one the open part states, on a summary the user was offered?"""
    lim = item.get("limit") or {}
    return con.get("metric") in lim.get("options", ()) and con.get("operator") == lim.get("operator") and \
        float(con.get("value")) == float(lim.get("value"))
