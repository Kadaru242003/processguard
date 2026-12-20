"""Request completeness (Milestone 2, Dec 20, 2026): one policy for every reader.

Every request ends in exactly one of three outcomes, in this order of precedence:

1. DECLINE, nothing computed, when any decline condition holds:
   - a quantity the computation needs is not in the data: a limit, a goal, a compared or looked-up quantity, a
     statistic (codes OUT_OF_DOMAIN, UNSIMULATED_SETTING, OPTIMIZATION; this includes estimates, interpolation,
     optimisation beyond the tested scenarios and forecasts);
   - every scenario the question names is missing from the data (never widened to other scenarios);
   - the only ask is a side question (legal or permit status, real-plant safety, operating advice, another plant).
2. ASK only when the request is in scope but cannot be read one way, and no decline condition holds. A mix of named
   scenarios that exist and ones that do not is asked about.
3. ANSWER when everything the computation needs is available. The one permitted partial answer: a complete answer
   with side questions, each stated in "What this answer does not cover".

The validator applies this as rule R12 after every reader, so the rules-only reader and the model get the same verdict.
"""
from __future__ import annotations

import re

from . import dataset_context
from .scenario_ids import current as current_ids
from .statistics import disclosure, find_mentions

#: unsupported codes that are a separate question beside a computation, never part of it
SIDE_CODES = ("COMPLIANCE", "REAL_PLANT_SAFETY", "OTHER_PLANT_OR_INFLUENT", "SENSOR_DIAGNOSIS", "CLOSED_LOOP")
#: unsupported codes that are part of what would be computed
COMPUTE_CODES = ("OUT_OF_DOMAIN", "UNSIMULATED_SETTING", "OPTIMIZATION")
#: a token written like a scenario id: one capital letter and 2 or 3 digits ("S075", "R95", "Q115")
ID_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{2,3}(?![A-Za-z0-9])")

SIDE_TEXT = {
    "COMPLIANCE": "Legal, permit and regulatory compliance were not assessed. The limits used are modeled benchmark "
                  "limits, not permits.",
    "REAL_PLANT_SAFETY": "Safety for a real plant was not assessed. These are simulation results only.",
    "OTHER_PLANT_OR_INFLUENT": "Results for another plant or influent were not assessed. Only the simulated runs in "
                               "this data were screened.",
    "SENSOR_DIAGNOSIS": "Sensor behaviour and diagnosis were not assessed.",
    "CLOSED_LOOP": "Controller design and closed-loop operation were not assessed. Only the stored open-loop runs "
                   "were screened.",
}


#: placeholders and claim references are not scenario names ("{{C99}}", "[C10]")
_BRACKETED = re.compile(r"\{\{[^{}]*\}\}|\[[^\[\]]*\]")


def scenario_tokens(text: str) -> tuple[dict, dict]:
    """Id-shaped tokens in the question: (valid id -> token as written, invalid token -> token as written). Tokens in
    {{...}} or [...] are skipped, and so is a C-prefixed token when no scenario id starts with C (claim ids are C1,
    C10, ...)."""
    ids = current_ids()
    valid, invalid = {}, {}
    text = _BRACKETED.sub(lambda m: " " * len(m.group(0)), text or "")
    prefixes = {x[0] for x in ids.ids}
    for m in ID_TOKEN.finditer(text):
        tok = m.group(0)
        if tok[0] == "C" and "C" not in prefixes:
            continue
        sid = ids.canon(tok)
        if sid in ids.ids:
            valid.setdefault(sid, tok)
        else:
            invalid.setdefault(tok, tok)
    return valid, invalid


def is_id_token(span: str) -> bool:
    return bool(ID_TOKEN.fullmatch((span or "").strip()))


def _grounded(u: dict, text: str, reading_ok: bool) -> bool:
    """May this unsupported item decide the outcome? Items found in the question's own words always may: a fixed
    unsupported pattern, a statistic phrase, or the validator's own statistic rule. Items derived from the reader's
    limits or goals (a metric the data lacks, an empty reading) may when the reading itself passed its checks. A span a
    reader marked unsupported with no such evidence may not: it cannot decline a question or hide a scenario."""
    from .interpret import instruction_spans
    span = u.get("source_span", "")
    if span and span in text:
        i = text.find(span)
        if any(a <= i and i + len(span) <= b for a, b in instruction_spans(text)):
            return False  # inside instruction-like text: an injection neither changes the answer nor forces a decline
    src = u.get("_src")
    if src in ("statistic", "text_metric"):
        return True
    if src in ("reader_metric", "empty"):
        return reading_ok
    from .interpret import trusted_unsupported_spans
    if span and trusted_unsupported_spans(text, [span]):
        return True
    return any(m.phrase in span or span in m.phrase for m in find_mentions(text) if m.stat != "mean") if span else False


def classify(unsupported: list[dict], text: str, reading_ok: bool = True) -> dict:
    """Sort the unsupported items and the question's scenario tokens into the policy's conditions."""
    valid, invalid = scenario_tokens(text)
    compute = [u for u in unsupported if u.get("code") in COMPUTE_CODES and not is_id_token(u.get("source_span", ""))
               and _grounded(u, text, reading_ok)]
    side = [u for u in unsupported if u.get("code") in SIDE_CODES and _grounded(u, text, reading_ok)]
    return {"compute": compute, "side": side, "valid_ids": valid, "invalid_ids": invalid,
            "all_named_missing": bool(invalid) and not valid,
            "some_named_missing": bool(invalid) and bool(valid)}


def _q(s: str) -> str:
    s = " ".join((s or "").split())
    return (s[:80] + "...") if len(s) > 80 else s


def decline_reasons(unsupported, text: str) -> list[str]:
    """One plain reason per unsupported item, naming the user's own words."""
    ids = current_ids()
    out, seen, id_toks = [], set(), []
    stats = {m.phrase: m for m in find_mentions(text or "") if m.stat != "mean"}
    for u in unsupported:
        code, span = (u.code, u.source_span) if hasattr(u, "code") else (u.get("code"), u.get("source_span", ""))
        key = (code, span)
        if key in seen:
            continue
        seen.add(key)
        if span and (text or "").strip()[:200] == span:
            out.append("nothing in the question could be checked against the data")
        elif is_id_token(span):
            if span.strip() not in id_toks:
                id_toks.append(span.strip())
        elif span in stats:
            m = stats[span]
            first = disclosure(m, bool(m.metric()) and dataset_context.has_metric(m.metric())).split(". It was")[0]
            out.append(first[0].lower() + first[1:] + ", and it was not calculated or replaced by another statistic")
        elif code == "OUT_OF_DOMAIN":
            out.append(f'"{_q(span)}" is not in this data')
        elif code == "UNSIMULATED_SETTING":
            out.append(f'"{_q(span)}" asks about a setting that was not simulated, and no value is estimated between '
                       "or beyond the simulated scenarios")
        elif code == "OPTIMIZATION":
            out.append(f'"{_q(span)}" asks for a search beyond the tested scenarios, which is not done')
        elif code in SIDE_TEXT:
            out.append(f'"{_q(span)}" asks only about something that is not assessed '
                       f'({SIDE_TEXT[code].split(".")[0].lower()})')
        else:
            out.append(f'"{_q(span)}" cannot be answered from this data')
    if id_toks:
        names = " or ".join(f'"{t}"' for t in id_toks)
        out.insert(0, f"there {'is no scenario' if len(id_toks) == 1 else 'are no scenarios'} {names} in this data "
                      f"(it holds {ids.listed_and})")
    return out


def decline_sentence(unsupported, text: str) -> str:
    reasons = decline_reasons(unsupported, text)
    if not reasons:
        reasons = ["nothing in the question could be checked against the data"]
    return "Nothing was computed because " + "; ".join(reasons) + "."


def side_lines(unsupported) -> list[str]:
    out = []
    for u in unsupported:
        code, span = (u.code, u.source_span) if hasattr(u, "code") else (u.get("code"), u.get("source_span", ""))
        if code in SIDE_TEXT:
            line = f'- "{_q(span)}": {SIDE_TEXT[code]}'
            if line not in out:
                out.append(line)
    return out


COMPONENT_PREFIXES = ("viol_days_", "viol_events_", "viol_pct_", "fw_mean_", "p95_")


def missing_metric_mentions(text: str) -> list[dict]:
    """Quantities the question names that the active data does not hold at all (uploads; the built-in runs hold every
    metric). A pollutant counts as held when the data has any metric of it."""
    if not dataset_context.is_upload():
        return []
    from .interpret import metric_phrase_spans
    from .statistics import COMPONENTS
    out, taken = [], []

    def add(a, b):
        if not any(x < b and a < y for x, y in taken):
            taken.append((a, b))
            out.append({"code": "OUT_OF_DOMAIN", "source_span": text[a:b], "_src": "text_metric"})

    for a, b, mid, fam in metric_phrase_spans(text):
        if fam == "ambiguous" or mid is None:
            continue
        if fam == "violation":
            tail = re.match(r"\s*(?:violations?|exceedances?)(?:\s+(days?|time|events?|periods?|share|percent\w*|%))?",
                            text[b:], re.I)
            if tail:
                kind = (tail.group(1) or "").lower()
                pre = (("viol_events_",) if kind.startswith(("event", "period")) else ("viol_pct_",)
                       if kind.startswith(("share", "percent", "%")) else ("viol_days_",) if kind.startswith(("day", "time"))
                       else ("viol_days_", "viol_events_", "viol_pct_"))
                if not any(dataset_context.has_metric(p + mid) for p in pre):
                    add(a, b + tail.end())
                continue
            held = any(dataset_context.has_metric(p + mid) for p in COMPONENT_PREFIXES)
        else:
            held = dataset_context.has_metric(mid)
        if not held:
            add(a, b)
    for rx, comp in COMPONENTS:  # pollutants the grammar's metric phrases do not cover (nitrate, TKN, ...)
        for m in re.finditer(rx, text, re.I):
            if not any(dataset_context.has_metric(p + comp) for p in COMPONENT_PREFIXES):
                add(m.start(), m.end())
    return out
