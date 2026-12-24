"""Which statistic of an effluent concentration a question asks for (Milestone 1, Dec 20, 2026).

The stored runs and uploads hold two statistics of an effluent concentration: the flow-weighted mean (fw_mean_<c>) and,
for SNH, Ntot and TSS where the data has them, the 95th percentile (p95_<c>). A question can name others (median, peak,
maximum, minimum, another percentile). Those are never stored, so they are never answered, and no statistic is ever
used in place of the one the question named.

find_mentions() locates "statistic + component" phrases in a question ("95th percentile of effluent ammonia",
"p95 Ntot", "median TSS", "ammonia at the 95th percentile"). It is used by the rules-only interpreter and, through the
validator (rule R11), on every interpretation path, so a model's reading gets the same safeguard.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .remember import remember

def with_short_name(rx: str) -> str:
    """A pollutant's names, with one of them repeated in brackets read as the same mention: "suspended solids (TSS)", "NH4 (ammonia)"."""
    return rf"(?:{rx})(?:\s*[(\[]\s*(?:{rx})(?:[- ]N)?\s*[)\]])?"


#: "BOD 5" only where the 5 cannot be the number of a limit
BOD = r"(?:\bBOD(?:-?5)?\b(?!\s5\b)|\bBOD\s5(?=\s*(?:,|&|and\b|or\b|plus\b|violat|exceed|concentration|\)))|biochemical oxygen demand)"

#: component words -> component id (concentration components the format knows)
COMPONENTS = [(with_short_name(rx), comp) for rx, comp in (
    (r"total nitrogen|\bN\s?tot\b|\bTN\b|\btotal[- ]N\b", "Ntot"),
    (r"ammoni(?:a|um)(?:[- ]nitrogen)?|\bNH4(?:-N)?\b|\bNH3\b|\bSNH\b", "SNH"),
    (r"nitrate|\bNO3(?:-N)?\b|\bSNO\b", "SNO"),
    (r"\bTKN\b|kjeldahl", "TKN"),
    (r"(?:\btotal )?(?:suspended solids|\bTSS\b)", "TSS"),
    (r"\bCOD\b|chemical oxygen demand", "COD"),
    (BOD, "BOD5"),
)]
_COMP = "|".join(f"(?:{rx})" for rx, _ in COMPONENTS)

_ADJ = r"(?:hourly|daily|weekly|fortnightly|quarterly|yearly|annual|diurnal|instantaneous|(?:hour|day|week)[- ]averaged?)\b"
_SPAN = (r"(?:rolling|moving|running|composite|(?:\d+|one|two|three|four|six|seven|eight|twelve|twenty[- ]four|thirty)[- ]?"
         r"(?:minutes?|mins?|hours?|hrs?|hr|h|days?|d|weeks?|wk|months?))\b")
_AVERAGE = r"(?:mean|average|avg|averages|means|max(?:imum)?|min(?:imum)?|peak|composite|median)\b"
#: an average or extreme over part of the simulated period. The data holds none, so it is never read as the whole-period mean.
#: Repeats are limited, so a question that repeats such a word is read in bounded time. A bare "10 days" is an amount, so a length of time counts only beside a word such as "average"
WINDOW = (rf"\b(?:{_SPAN}[- ]+){{0,3}}{_ADJ}(?:[- ]+(?:{_ADJ}|{_SPAN})){{0,3}}(?:[- ]+{_AVERAGE}){{0,3}}|\b{_SPAN}(?:[- ]+(?:{_ADJ}|{_SPAN})){{0,3}}[- ]+{_AVERAGE}"
          rf"|\b{_AVERAGE}[- ]+{_ADJ}(?:[- ]+(?:{_ADJ}|{_SPAN})){{0,3}}"
          r"|\b(?:mean|average|averaged|avg)\s+(?:over|across|for|per|each|every|on)\s+(?:(?:a|an|any|each|every|the|given|single|last|rolling|moving|"
          r"consecutive|\d+|one|two|three|seven|24)[- ]+){0,6}(?:hours?|hrs?|h|days?|d|weeks?|months?|quarters?|years?)\b"
          r"|\b(?:highest|lowest|worst)\s+(?:hour|day|week)(?:ly)?\b")
WINDOW_WORDS = re.compile(rf"{WINDOW}|\b(?:(?:on|in|over|for|during|within)\s+)?(?:each|every|any|a|per|single|given|worst)\s+(?:(?:single|given|one|\d+)[- ]+)?"
                          r"(?:hours?|days?|weeks?|months?|quarters?|years?)\b", re.I)

#: statistic words -> statistic id. Order matters: the 95th percentile before any other percentile.
STATISTICS = [
    (WINDOW, "window"),
    (r"\b95(?:th)?[- ]?(?:percentile|pct\b|%ile)|\bp[- ]?95\b|\bninety[- ]fifth percentile", "p95"),
    (r"\b\d{1,2}(?:st|nd|rd|th)?[- ]?(?:percentile|pct\b|%ile)|(?-i:\bp(?:5|10|25|50|75|90|98|99)\b)|\bpercentiles?\b"
     r"|\bquantiles?\b", "percentile"),
    (r"\bmedian\b", "median"),
    (r"\bpeaks?\b|\bspikes?\b", "peak"),
    (r"(?<![\d-])\bmax(?:imum)?\b|\bhighest\s+(?:hourly|daily|instantaneous)\b", "maximum"),
    (r"(?<![\d-])\bmin(?:imum)?\b", "minimum"),
    (r"\b(?:flow[- ]weighted\s+)?(?:mean|average|avg)\b", "mean"),
]
_STAT = "|".join(f"(?:{rx})" for rx, _ in STATISTICS)
_FWD = re.compile(rf"(?P<stat>{_STAT})(?P<gap>(?:[\s,]+(?:of|for|in|on|the|effluent|daily|hourly|outflow|outlet|"
                  rf"discharge|concentration|value|level)\b){{0,8}}\s*(?:-\s*)?)(?P<comp>{_COMP})", re.I)
_BACK = re.compile(rf"(?P<comp>{_COMP})(?P<gap>(?:\s+(?:effluent|concentration|levels?|values?))?\s*(?:,\s*)?"
                   rf"(?:(?:at|as|by|on|in)\s+(?:the|its|a)\s+|\(\s*)?)(?P<stat>{_STAT})", re.I)
#: "ammonia below 5 g/m3 at the 95th percentile": the statistic closes the clause, after the limit. In "ammonia below 2 and TSS
#: under 10 at the 95th percentile" it is a statistic of TSS, so the words between never cross another pollutant (a decimal
#: point in the limit does not end the clause)
_TAIL = re.compile(rf"(?P<comp>{_COMP})(?P<gap>(?:(?!{_COMP})(?:[^.;?!]|\.(?=\d))){{0,50}}?\b(?:at|as|on|by|in)\s+(?:the\s+|its\s+|a\s+)?)(?P<stat>{_STAT})"
                   rf"(?!\s*(?:of\s+)?(?:the\s+)?(?:effluent\s+)?(?:{_COMP}))", re.I)
#: a component followed by these words is a violation count, not a concentration ("maximum ammonia violation days"). "Mean TSS
#: exceeds 15 mg/L" is a concentration
_NOT_CONCENTRATION = re.compile(r"\s*(?:violations?|viol\b|exceed\w*\b(?!\s+(?:(?:the|an?|our)\s+)?(?:(?:\w+\s+)?(?:limit|cap|threshold)\s+of\s+)?[\d.,]+\s*(?:mg|milli|micro|[µμu]g|kg|g\b|gram|pp[mbt]))|events?|days?\b|time\b|share\b|percent\w*\s+of)", re.I)
#: a limit: a comparator and a number within the same clause after the mention
_LIMIT_AFTER = re.compile(r"[^.;?!\d]{0,40}?(?:<=|>=|<|>|≤|≥|\b(?:under|below|less than|fewer than|lower than|above|"
                          r"over|more than|greater than|higher than|at most|at least|no more than|no less than|not exceed"
                          r"\w*|exceed\w*|within|up to|maximum of|max of)\b)\s*\d", re.I)
_LIMIT_BEFORE = re.compile(r"(?:<=|>=|<|>|≤|≥|\b(?:under|below|less than|above|over|at most|at least)\b)\s*\d[\d.,]*"
                           r"\s*(?:g/m3|g/m³|mg/l)?\s*(?:at|as|by|on|in)?\s*(?:the|its)?\s*$", re.I)

STAT_WORDS = {"p95": "95th percentile", "percentile": "percentile", "median": "median", "peak": "peak",
              "maximum": "maximum", "minimum": "minimum", "window": "hourly, daily, weekly, rolling or other shorter-period value", "mean": "flow-weighted mean"}
COMPONENT_WORDS = {"SNH": "ammonia (SNH)", "Ntot": "total nitrogen (Ntot)", "SNO": "nitrate (SNO)", "TKN": "TKN",
                   "TSS": "suspended solids (TSS)", "COD": "COD", "BOD5": "BOD5"}
P95_COMPONENTS = ("SNH", "Ntot", "TSS")


@dataclass(frozen=True)
class Mention:
    start: int
    end: int
    stat: str        # p95 | percentile | median | peak | maximum | minimum | mean
    comp: str        # SNH | Ntot | SNO | TKN | TSS | COD | BOD5
    phrase: str      # the words as written
    is_limit: bool   # a comparator and a number go with it ("... below 5 g/m3")
    of_violations: bool = False  # "ammonia violation days at the 95th percentile": a statistic of a violation count
    metric_start: int = -1  # where the words that name the metric are (the whole phrase, or only the component when the
    metric_end: int = -1    # statistic comes after the limit: "ammonia below 5 g/m3 at the 95th percentile")


    def metric(self) -> str | None:
        """The stored metric for this statistic, or None when no such metric exists in any data."""
        if self.of_violations:
            return None
        if self.stat == "mean":
            return f"fw_mean_{self.comp}"
        if self.stat == "p95" and self.comp in P95_COMPONENTS:
            return f"p95_{self.comp}"
        return None


def _stat_id(word: str) -> str:
    for rx, sid in STATISTICS:
        if re.fullmatch(rx, word, re.I) or re.match(rx, word, re.I):
            return sid
    return "percentile"


def _comp_id(word: str) -> str:
    for rx, cid in COMPONENTS:
        if re.fullmatch(rf"(?:{rx})", word, re.I) or re.search(rx, word, re.I):
            return cid
    return word


@remember
def find_mentions(text: str) -> list[Mention]:
    """Every statistic-of-a-concentration phrase in the text, left to right, without overlaps."""
    text = text or ""
    found: list[Mention] = []
    for rx in (_FWD, _BACK, _TAIL):
        for m in rx.finditer(text):
            if _NOT_CONCENTRATION.match(text, m.end()) and rx is _FWD:
                continue
            if rx is _BACK and _NOT_CONCENTRATION.match(text, m.end("comp")) and \
                    not m.group("gap").strip():
                continue
            stat = _stat_id(m.group("stat"))
            if stat in ("maximum", "minimum") and re.match(r"\s*(?:of\s+)?\d", text[m.end("stat"):]):
                continue  # "maximum of 5 days" is a limit word, not a statistic
            if any(f.start < m.end() and m.start() < f.end for f in found):
                continue
            after = text[m.end():]
            before = text[max(0, m.start() - 40):m.start()]
            is_limit = bool(_LIMIT_AFTER.match(after)) or bool(_LIMIT_BEFORE.search(before)) or \
                (rx is _TAIL and bool(re.search(r"\d", m.group("gap"))))
            viol = rx is _TAIL and bool(re.search(r"violation|\bviol\b|\bdays?\b|\bevents?\b", m.group("gap"), re.I))
            ms, me = (m.start("comp"), m.end("comp")) if rx is _TAIL else (m.start(), m.end())
            found.append(Mention(m.start(), m.end(), stat, _comp_id(m.group("comp")), m.group(0), is_limit, viol, ms, me))
    return sorted(found, key=lambda f: f.start)


def disclosure(m: Mention, held: bool) -> str:
    """The sentence shown for a statistic that is not answered."""
    what = f"The {STAT_WORDS[m.stat]} of {COMPONENT_WORDS.get(m.comp, m.comp)}" + (" violation time" if m.of_violations else "")
    if m.stat == "p95" and m.comp in P95_COMPONENTS and not m.of_violations and not held:
        return f"{what} is not in this data. It was not calculated, and no other statistic (such as the mean) was used in its place."
    return (f"{what} is not held in any ProcessGuard data, built-in or uploaded. It was not calculated, and no other statistic (such as the "
            "mean) was used in its place.")


def mentions_near(text: str, span: str, mentions: list[Mention] | None = None) -> list[Mention]:
    """Mentions that overlap the span, or sit next to it in the same clause (at most 40 characters before it or 30
    after it), for every place the span occurs in the text."""
    if not span or span not in text:
        return []
    mentions = find_mentions(text) if mentions is None else mentions
    out = []
    i = text.find(span)
    while i != -1:
        a, b = i, i + len(span)
        for m in mentions:
            if m in out:
                continue
            if m.start < b and a < m.end:
                out.append(m)
            elif 0 <= a - m.end <= 40 and not re.search(r"[.;?!]", text[m.end:a]):
                out.append(m)
            elif 0 <= m.start - b <= 30 and not re.search(r"[.;?!]", text[b:m.start]):
                out.append(m)
        i = text.find(span, i + 1)
    return out
