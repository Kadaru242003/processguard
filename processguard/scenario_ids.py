"""The scenario ids, read from the evidence catalogue instead of being typed into the question grammar.

The rules-only interpreter, the model output contract and the verifier all need to recognise scenario ids in text
("S075", "S100", "S125", and the short form "S75"). They take the ids and every pattern built from them from here,
and this module reads them from evidence/catalog.v1.json. A catalogue built for another plant, with other scenario
ids, is then picked up by those three stages with no code change. For the current catalogue every pattern is
character-for-character the one that was written by hand before (tests/test_scenario_ids.py checks this), so no
answer changes.

Only the ids are read here, with the standard library, at import time. The full integrity check (content hash and
source file SHA-256) stays in Catalog.load(), which the server and every analysis call.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "evidence" / "catalog.v1.json"
_ID = re.compile(r"([A-Za-z]+)(0*)(\d+)")
NUMBER_WORDS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
                "twelve")


class ScenarioIds:
    """Patterns over one list of scenario ids. Ids are letters then digits (S075, P2); a leading zero may be dropped
    in text (S75), and that short form is read back as the full id."""

    def __init__(self, ids):
        ids = tuple(ids)
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("scenario ids must be a non-empty list without repeats")
        parts = []
        for sid in ids:
            m = _ID.fullmatch(sid)
            if not m:
                raise ValueError(f"scenario id {sid!r} is not letters followed by digits")
            parts.append(m.groups())
        self.ids = ids
        #: "S075|S100|S125": the exact ids, for a capturing group
        self.alternation = "|".join(ids)
        #: r"\bS075\b|\bS100\b|\bS125\b": exact ids as whole words
        self.exact_words = "|".join(rf"\b{sid}\b" for sid in ids)
        #: r"\bS0?75\b|\bS100\b|\bS125\b": ids as whole words, short form allowed
        self.loose_words = "|".join(
            rf"\b{p}{'0?' * len(z)}{d}\b" if len(z) <= 1 else rf"\b{p}0{{0,{len(z)}}}{d}\b" for p, z, d in parts)
        #: r"\bS(?!075\b|100\b|125\b|75\b)\d{2,3}\b": a token shaped like an id that is not one ("S150"), so it is
        #: declined by name instead of dropped. One alternative per id prefix.
        unknown = []
        for prefix in dict.fromkeys(p for p, _, _ in parts):
            mine = [(z, d) for p, z, d in parts if p == prefix]
            full = [z + d for z, d in mine]
            short = [d for z, d in mine if z]
            lengths = [len(x) for x in full + short]
            lo, hi = min(lengths), max(lengths)
            ahead = "|".join(rf"{x}\b" for x in full + short)
            unknown.append(rf"\b{prefix}(?!{ahead})\d{{{lo},{hi}}}\b" if lo != hi else rf"\b{prefix}(?!{ahead})\d{{{lo}}}\b")
        self.unknown_id = "|".join(unknown)
        self._canon = {(p.upper(), int(z + d)): sid for sid, (p, z, d) in zip(ids, parts)}
        #: "S075, S100, S125"
        self.listed = ", ".join(ids)
        #: "S075, S100 and S125"
        self.listed_and = ids[0] if len(ids) == 1 else ", ".join(ids[:-1]) + " and " + ids[-1]
        #: "three" (digits past twelve)
        self.count_word = NUMBER_WORDS[len(ids)] if len(ids) < len(NUMBER_WORDS) else str(len(ids))

    def canon(self, token: str) -> str:
        """The full id for a token as written ("s75" -> "S075"); an unknown token comes back upper-cased."""
        m = _ID.fullmatch(token.strip())
        if m:
            sid = self._canon.get((m.group(1).upper(), int(m.group(2) + m.group(3))))
            if sid:
                return sid
        return token.upper()


def load(path: Path = DEFAULT_CATALOG) -> ScenarioIds:
    data = json.loads(Path(path).read_text())
    return ScenarioIds(s["id"] for s in data["scenarios"])


IDS = load()


# ------------------------------------------------------------------------------------------------ per-dataset ids
# Dec 19 (bring your own runs): an uploaded dataset has its own scenario ids. The interpreter, the model contract and
# the verifier read the ids of the dataset being analysed from a context variable that defaults to the built-in
# catalogue, so every pattern built for the built-in catalogue is exactly the one built at import before this change.
import contextvars  # noqa: E402
from contextlib import contextmanager  # noqa: E402

_CURRENT: contextvars.ContextVar = contextvars.ContextVar("pg_scenario_ids", default=None)


def current() -> ScenarioIds:
    """The scenario ids of the dataset being analysed in this thread (the built-in catalogue unless set)."""
    return _CURRENT.get() or IDS   # read IDS at call time, so a replaced module IDS is honoured


@contextmanager
def use(ids: ScenarioIds):
    tok = _CURRENT.set(ids)
    try:
        yield ids
    finally:
        _CURRENT.reset(tok)


class _Active:
    """Attribute access forwards to current(): ACTIVE.alternation is the active dataset's alternation."""

    def __getattr__(self, name):
        return getattr(current(), name)


ACTIVE = _Active()


def per_ids(build):
    """A pattern (or any value) built from the active scenario ids, built once per id list and cached.
    `build(ids)` receives a ScenarioIds."""
    cache: dict = {}

    def get():
        ids = current()
        hit = cache.get(ids.ids)
        if hit is None:
            hit = cache[ids.ids] = build(ids)
        return hit
    get.build = build
    return get
