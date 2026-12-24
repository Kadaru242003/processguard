"""Deterministic number grounding (M4).

Finds every number written in a piece of text, as digits ("10", "4,500", "0.5") or as English words ("five",
"twenty-five", "one hundred"), with its exact character range and its normalized value. The validator (R3) and the
model-interpretation adapter both use it, so a threshold is accepted only if this code finds the same value in the
quoted source span. Nothing here guesses: words that are not on the fixed list are not numbers.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from .remember import remember

UNITS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
         "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
SCALES = {"hundred": 100, "thousand": 1000}
_WORD = "|".join(sorted([*UNITS, *TENS, *SCALES], key=len, reverse=True))
#: "4.5k", "4.5 K", "4.5 thousand": part of the number, never dropped (Dec 24). Any other scale ("4.5M") is a unit question: interpret.FOREIGN_UNIT
THOUSAND = r"(?:\s?[kK](?![A-Za-z0-9/])|\s+(?i:thousand)\b)"
DIGITS_RX = re.compile(rf"(?:(?<![A-Za-z\d.,])\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?(?![\d,])|(?<![A-Za-z\d.,])\d+(?:\.\d+)?(?![\d])){THOUSAND}?")
_THOUSAND_END = re.compile(rf"{THOUSAND}$")
WORDS_RX = re.compile(rf"\b(?:{_WORD})(?:(?:[- ]|\s+and\s+)(?:{_WORD}))*\b", re.I)


@dataclass(frozen=True)
class FoundNumber:
    text: str      # exactly as written
    value: float   # normalized
    start: int
    end: int
    form: str      # "digits" | "words"


def parse_number_text(s: str) -> float | None:
    """Normalize one number as written. Returns None if `s` is not exactly one number."""
    s = (s or "").strip()
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", s):
        return float(s.replace(",", ""))
    m = _THOUSAND_END.search(s)
    if m and re.fullmatch(r"[\d,.]+", s[:m.start()]):
        n = parse_number_text(s[:m.start()])
        return None if n is None else float(Decimal(str(n)) * 1000)     # 4.35k is 4350, not 4349.999
    return _words_value(s)


def _words_value(s: str) -> float | None:
    toks = [t for t in re.split(r"[- ]+", s.lower().strip()) if t]
    if not toks or any(t not in UNITS and t not in TENS and t not in SCALES and t != "and" for t in toks):
        return None
    if toks[0] == "and" or toks[-1] == "and":
        return None
    total, cur, last = 0, 0, None   # last: kind of the previous token, to refuse "five four" or "twenty thirty"
    for t in toks:
        if t == "and":
            if last != "scale":
                return None
            last = "and"
            continue
        if t in UNITS:
            if last in ("unit",) or (last == "tens" and UNITS[t] >= 10):
                return None
            cur += UNITS[t]
            last = "unit"
        elif t in TENS:
            if last in ("unit", "tens"):
                return None
            cur += TENS[t]
            last = "tens"
        else:
            if cur == 0:
                return None
            if t == "hundred":
                if cur >= 100:
                    return None
                cur *= 100
            else:
                total += cur * 1000
                cur = 0
            last = "scale"
    return float(total + cur)


@remember
def find_numbers(text: str) -> list[FoundNumber]:
    out, taken = [], []
    for m in DIGITS_RX.finditer(text or ""):
        out.append(FoundNumber(m.group(0), parse_number_text(m.group(0)), m.start(), m.end(), "digits"))
        taken.append((m.start(), m.end()))
    for m in WORDS_RX.finditer(text or ""):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        v = _words_value(m.group(0))
        if v is not None:
            out.append(FoundNumber(m.group(0), v, m.start(), m.end(), "words"))
    return sorted(out, key=lambda f: f.start)


def values_in(text: str) -> list[float]:
    return [f.value for f in find_numbers(text)]
