"""The clause ledger: every part of a question that was not read cleanly, tracked until the user settles it (Dec 21, 2026).

A question can hold several independent conditions. When one of them cannot be read, the user is asked, and may answer in
the structured builder. The ledger makes sure that an answer settles only the parts it addresses:

- each unread part ("cap the return sludge pumping at 400 m3/d") is one item with its own id, words, position and status;
- an item is settled only by an answer about that item: a builder limit with the quantity, number and direction the item's
  own words give, a choice of scenarios for a scenario item, a goal for a ranking criterion, or an explicit decision
  that names the item's id;
- a configuration, or any other builder field, settles nothing it does not address;
- an item never leaves the ledger. It stays open and is asked about again, or it is recorded as settled, with how;
- nothing is computed while an item is open (validator rule R12, and checked again by the orchestrator);
- leaving an item out is possible only as the user's explicit decision. The answer is then a partial answer: the
  headline, the report, the evidence bundle and the page say so and quote what was left out.

The ledger is written only by the server (`interp["clause_ledger"]`); a reader's output that carries one is stripped.
"""
from __future__ import annotations

import re

from . import completeness, dataset_context
from .metrics import METRICS
from .numbers import find_numbers
from .request import OPERATORS, ClauseNote, RequestValidationError
from .remember import remember

KEY = "clause_ledger"
ANSWERED = completeness.ANSWERED     # [metric, words] of each question about a limit that a builder limit answered
OPEN, SETTLED, EXCLUDED = "open", "settled", "excluded"
SCENARIO_KINDS = ("scenarios", "scenario_id")
ACTIONS = ("limit", "goal", "exclude")
#: Kinds whose words are a goal, not a limit
CRITERION = "mention"

_ENERGY = ("AE", "PE", "ME", "energy_subtotal_AE_PE_ME", "OCI")
_BREAK = re.compile(r"[;?!\n]|:(?!\d)|\.(?!\d)|,(?!\d)|\b(?:and|or|but|while|whilst|unless|provided(?: that)?|as long as|so long as|"
                    r"plus|then|though|although|except|assuming|given that)\b", re.I)
_MORE = r"(?:exceed\w*|above|over|more|higher|greater|beyond|longer)"
_LESS = r"(?:below|under|less|fewer|lower|shorter)"
_NOT = r"(?:\b(?:not|never|no|cannot)\b|n't\b)[^.;?!]{0,20}?"
_UPPER = re.compile(rf"{_NOT}\b{_MORE}\b", re.I)
_LOWER = re.compile(rf"{_NOT}\b{_LESS}\b|\bat least\b|\bmin(?:imum)?\b|\bor (?:more|above|over)\b|>", re.I)
_UPPER_WORD = re.compile(rf"\b{_LESS}\b|\bat most\b|\bup to\b|\bwithin\b|\bcap\w*|\bmax\w*|<", re.I)
_LOWER_WORD = re.compile(rf"\b{_MORE}\b", re.I)
_UNIT_WORDS = {"mg", "kg", "kwh", "kw", "mwh", "gwh", "g", "m", "l", "h", "hr", "hrs", "hour", "hours", "week", "weeks",
               "month", "months", "percent", "ppm", "ppb", "mean", "average", "flow", "weighted", "violation", "violations",
               "exceedance", "exceedances", "limit", "limits", "effluent", "modeled", "energy", "electricity", "use", "usage",
               "allow", "allowed", "want", "hold", "restrict", "restricted", "capped", "cap", "d", "per", "year"}


def ledger(interp: dict | None) -> list[dict]:
    return list(interp.get(KEY) or []) if isinstance(interp, dict) else []


def open_items(interp: dict | None) -> list[dict]:
    return [i for i in ledger(interp) if i.get("status") == OPEN]


def excluded_items(interp: dict | None) -> list[dict]:
    return [i for i in ledger(interp) if i.get("status") == EXCLUDED]


def strip(interp):
    """A reader's output never carries a ledger, or what the user answered: only the server writes those."""
    if isinstance(interp, dict) and (KEY in interp or ANSWERED in interp):
        interp = {k: v for k, v in interp.items() if k not in (KEY, ANSWERED)}
    return interp


# ------------------------------------------------------------------------------------------------ finding items
@remember
def _breaks(text: str) -> list[tuple[int, int]]:
    """Where one part of the question ends and the next begins. The "and" of "between 5 and 10" is not a break."""
    return [(m.start(), m.end()) for m in _BREAK.finditer(text) if not (
        m.group(0).lower() == "and" and re.search(r"\bbetween\s+\S+(?:\s+\w+)?\s*$", text[:m.start()], re.I))]


def _trim(text: str, a: int, b: int) -> tuple[int, int]:
    while a < b and text[a].isspace():
        a += 1
    while b > a and text[b - 1].isspace():
        b -= 1
    return a, b


def piece(text: str, a: int, b: int) -> tuple[int, int]:
    """The part of the question around text[a:b]: up to the nearest break on each side."""
    br = _breaks(text)
    lo = max([y for x, y in br if y <= a], default=0)
    hi = min([x for x, y in br if x >= b], default=len(text))
    return _trim(text, lo, hi)


def pieces(text: str, a: int, b: int) -> list[tuple[int, int]]:
    """An unread stretch split into its separate parts, so each needs its own answer ("the sludge age above 12 days and
    the colour clear" is two). Parts of plain wording alone are not parts; when nothing else is left it stays whole."""
    out, pos = [], a
    for x, y in [r for r in _breaks(text) if a <= r[0] and r[1] <= b] + [(b, b)]:
        lo, hi = _trim(text, pos, x)
        if lo < hi and (not _plain(text[lo:hi]) or re.search(r"\d", text[lo:hi])):
            out.append((lo, hi))
        pos = y
    return out or [(a, b)]


def _find(text: str, span: str) -> tuple[int, int] | None:
    span = (span or "").strip()
    if not span:
        return None
    m = re.search(rf"(?<![\w.]){re.escape(span)}(?!\w)", text) or re.search(re.escape(span), text)
    return (m.start(), m.end()) if m else None


def _values(text: str, a: int, b: int) -> list[float]:
    return [f.value for f in find_numbers(text) if a <= f.start and f.end <= b]


def _plain(words: str) -> bool:
    left = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]*", words)]
    return all(w in completeness._PLAIN or w in _UNIT_WORDS or find_numbers(w) for w in left)


def _tracks(item: dict, a: int | None, b: int | None, text: str) -> bool:
    """Does this item already track text[a:b]? Yes when it contains it. A larger range widens an open item, so no word is
    lost; beside a settled item, the extra words are a new part unless they are plain wording with no number."""
    if a is None or item.get("start") is None:
        return a is None and item.get("start") is None and item["kind"] != "note"
    ia, ib = item["start"], item["end"]
    if ia <= a and b <= ib:
        return True
    if not (a <= ia and ib <= b):
        return False
    if item["status"] == OPEN:
        item.update(start=a, end=b, text=" ".join(text[a:b].split()))
        return True
    extra = text[a:ia] + " " + text[ib:b]
    return _plain(extra) and not re.search(r"\d", extra)


def register(items: list[dict], text: str, kind: str, a: int | None, b: int | None, question: str = "") -> dict:
    """Add one unread part, or return the item that already tracks it. Never removes or reopens an item."""
    for it in items:
        if (kind in SCENARIO_KINDS) != (it["kind"] in SCENARIO_KINDS):
            continue
        if _tracks(it, a, b, text):
            return it
    it = {"id": f"q{len(items) + 1}", "kind": kind, "start": a, "end": b,
          "text": " ".join(text[a:b].split()) if a is not None else "", "question": question, "status": OPEN,
          "how": "", "answer": None}
    items.append(it)
    return it


def _criteria(text: str, found: list[tuple]) -> list[tuple[int, int]]:
    """The parts that say what to choose by when no quantity is named ("which is gentler on fish and which is nicer to
    operate" is two), each on its own. Parts already found as unread are not repeated."""
    from .interpret import instruction_spans, quoted_spans
    skip = list(instruction_spans(text)) + list(quoted_spans(text))
    return [(a, b) for a, b in pieces(text, 0, len(text)) if completeness.criterion_words(text[a:b])
            and not any(x < b and a < y for x, y in skip)
            and not any(f[1] is not None and f[1] < b and a < f[2] for f in found)]


def collect(interp: dict, text: str, clar: list[dict], trusted_spans, described) -> list[dict]:
    """The ledger after this reading: every earlier item, plus every unread part found now. `described`: (start, end) of
    each scenario the question refers to without a stored id."""
    items = [dict(i) for i in ledger(interp)]
    injected = _instruction_ranges(text)
    ref_ranges = list(described)
    criterion = None
    # places, not words: "ammonia" in one limit says nothing about "ammonia" in another part
    trusted_spans = list(trusted_spans) + [text[i["start"]:i["end"]] if i["kind"] == "note" else (i["start"], i["end"]) for i in items
                                          if (i["kind"] == "note" or i.get("limit")) and i["start"] is not None] + \
        [tuple(c["at"]) for c in clar if isinstance(c, dict) and c.get("at")]
    found: list[tuple] = []       # (kind, start, end, question)
    for c in clar:
        if not isinstance(c, dict) or c.get("field") != "form" or c.get("failures"):
            continue
        kind = (c.get("pending") or {}).get("kind") or "number"
        if kind == "clause" or (kind == "number" and "pending" in c and not c.get("at")):
            continue    # the guards' own questions list several parts; those are found below, one by one
        r, question = tuple(c["at"]) if c.get("at") else _find(text, c.get("source_span") or ""), c.get("question", "")
        if kind in SCENARIO_KINDS:     # one entry for each scenario the question refers to and the data does not hold
            missing = [_find(text, n) for n in (c.get("pending") or {}).get("missing") or ()]
            refs = [x for x in missing if x] + ref_ranges or [r or (None, None)]
            found += [(kind, *x, question) for x in dict.fromkeys(refs)]
            continue
        if kind == CRITERION:
            criterion = question
            continue
        if r is None:
            found.append((kind, None, None, question))
            continue
        inside = next(((x, y) for x, y in injected if x <= r[0] < y), None)
        if inside:      # all of the instruction-like text is one part: none of it was applied
            kind, r = "injected_limit", _trim(text, *inside)
        elif kind != "or_limits" and not c.get("at"):     # the part around the number (a reader's span can run on into the next part)
            num = next((f for f in find_numbers(text) if r[0] <= f.start and f.end <= r[1]), None)
            r = piece(text, *((num.start, num.end) if num else r))
        found.append((kind, *r, question))
    if found:       # the user is asked anyway: a limit in instruction-like text is then named too
        found += [("injected_limit", *_trim(text, x, y), "") for x, y in injected
                  if re.search(r"\d", text[x:y]) and (_UPPER_WORD.search(text[x:y]) or _LOWER_WORD.search(text[x:y]))]
    bare = {**interp, "clarifications": [c for c in interp.get("clarifications") or [] if c.get("field") != "form"]}
    for a, b, _ in completeness.unaccounted_clause_spans(text, bare, trusted_spans):
        if not any(x <= a and b <= y for x, y in ref_ranges):
            found += [("clause", *r, "") for r in pieces(text, a, b)]
    for a, b, said in completeness.unused_quantities(text, bare, trusted_spans):
        if not said and not any(f[1] is not None and f[1] < b and a < f[2] for f in found):
            found.append(("clause", a, b, ""))
    for a, b, _ in completeness.unaccounted_number_spans(text, bare, trusted_spans):
        if not any(x <= a and b <= y for x, y in ref_ranges):   # else part of a scenario reference with its own item
            found.append(("number", *piece(text, a, b), ""))
    if criterion is not None:       # what to choose by names no quantity: each part that says so needs its own goal
        parts = _criteria(text, found)
        # a part the guards found that only says what to choose by is a criterion too, so a goal can settle it
        found = [(CRITERION if f[0] == "clause" and completeness.criterion_words(text[f[1]:f[2]])
                  and completeness.chooses(text[f[1]:f[2]]) else f[0], *f[1:]) for f in found]
        found += [(CRITERION, a, b, criterion) for a, b in parts]
        if not any(f[0] == CRITERION for f in found) and not any(i["kind"] == CRITERION for i in items):
            found.append((CRITERION, None, None, criterion))
    for kind, a, b, question in sorted(found, key=lambda f: (f[1] is None, f[1] or 0, f[2] or 0)):
        it = register(items, text, kind, a, b, question)
        lim = next((c["pending"].get("limit") for c in clar if a is not None and tuple(c.get("at") or ()) == (a, b)), None)
        if lim and it["status"] == OPEN and not it.get("limit"):
            it["limit"] = lim       # what the user is offered: the summaries to choose from, and the limit as written
    return items


def _instruction_ranges(text):
    from .interpret import instruction_spans
    return list(instruction_spans(text))


# ------------------------------------------------------------------------------------------------ does an answer fit?
def _named(words: str) -> tuple[set, set, str]:
    """(metric ids, pollutants, the words left over) named in one part of the question."""
    from .question import find_metrics
    found = find_metrics(words)
    rest = words
    for f in sorted(found, key=lambda x: -x.start):
        rest = rest[:f.start] + " " * (f.end - f.start) + rest[f.end:]
    return {f.metric for f in found if f.metric}, {f.comp for f in found if f.comp}, rest


def _component(metric: str) -> str | None:
    pre = next((p for p in completeness.COMPONENT_PREFIXES if metric.startswith(p)), None)
    return metric[len(pre):] if pre else None


def _direction_ok(words: str, op: str) -> bool:
    """Does the operator point the way the words do? Words that point both ways never match; words that point neither
    way ("ammonia violations at 10 days") do not object."""
    up, low = bool(_UPPER.search(words)), bool(_LOWER.search(words))
    if not (up or low):
        up, low = bool(_UPPER_WORD.search(words)), bool(_LOWER_WORD.search(words))
    if up and low:
        return False
    return not (up or low) or op in (("<", "<=") if up else (">", ">="))


def addresses(item: dict, con: dict, text: str) -> bool:
    """Is this builder limit the one the unread part states? Its words must give the limit's number with no unit the runs
    do not use, name the limit's quantity (or no quantity at all), point the same way, and hold no word that no reader
    knows ("return sludge pumping"). Anything less is not a match: then only the user can say what the part means."""
    if item.get("start") is None:
        return False
    a, b = piece(text, item["start"], item["end"])
    a, b = min(a, item["start"]), max(b, item["end"])
    words, metric = text[a:b], con["metric"]
    metrics, comps, rest = _named(words)
    energy = bool(re.search(r"\b(?:energy|electricity|cost)\b", words, re.I)) and not (metrics or comps)
    if not _plain(rest) or not _direction_ok(words, con["operator"]):
        return False
    if (metrics or comps) and metric not in metrics and not (_component(metric) and _component(metric) in comps):
        return False
    if energy and metric not in _ENERGY:
        return False
    from .concentration import is_unit
    from .interpret import FOREIGN_UNIT
    nums = [f for f in find_numbers(text) if a <= f.start and f.end <= b]
    if len({f.value for f in nums}) != 1 or nums[0].value != float(con["value"]):
        return False            # "between 5 and 10 days": one limit does not answer two numbers
    for f in nums:
        after = text[f.end:]
        if FOREIGN_UNIT.match(text, f.end) or re.match(r"\s*(?:m3\b|m³|%)", after):
            return False
        if is_unit(text, f.end) and METRICS[metric].kind != "concentration":
            return False            # 2 mg/L is never answered by 2 days
        if re.match(r"\s*-?\s*(?:days?|d)\b", after, re.I) and not metric.startswith("viol_days_"):
            return False
    return True


def split_misread(cons: list, text: str) -> tuple[list, list[tuple[int, int]]]:
    """(limits kept, parts whose limit was put on a quantity from another part).

    "the lowest OCI while keep the sludge age above 12 days" can be read as a limit on OCI: the quantity comes from one
    part of the question and the number from the next, whose own words ("sludge age") name nothing in the data. Such a
    limit was never asked for, so it is not applied, and the part is asked about. The same holds for a number of days on
    a quantity that is not counted in days."""
    keep, parts = [], []
    for c in cons:
        r = _find(text, c.get("source_span") or "") if isinstance(c, dict) and c.get("origin", "text") == "text" else None
        nums = [f for f in find_numbers(text) if r and r[0] <= f.start and f.end <= r[1]
                and f.value == c.get("value")] if r else []
        if not nums:
            keep.append(c)
            continue
        a, b = piece(text, nums[-1].start, nums[-1].end)
        metrics, comps, rest = _named(text[a:b])
        days = re.match(r"\s*days?\b", text[nums[-1].end:], re.I) and not str(c.get("metric")).startswith("viol_")
        foreign = a > r[0] and not (metrics or comps) and not _plain(rest) and \
            not re.search(r"\b(?:energy|electricity|cost)\b", rest, re.I)
        if days or foreign:
            parts.append((a, b))
        else:
            keep.append(c)
    return keep, parts


def misread_goal(obj, text: str) -> tuple[int, int] | None:
    """The part "rank by microplastics removal" when a reader took its goal from the next part ("... provided pumping
    energy no more than twelve"): the words after "by" name nothing in the data, and the metric follows a break."""
    r = _find(text, obj.get("source_span") or "") if isinstance(obj, dict) and obj.get("origin", "text") == "text" else None
    if r is None:
        return None
    a, b = piece(text, r[0], r[0] + 1)
    metrics, comps, rest = _named(text[a:b])
    if b < r[1] and re.search(r"\bby\b", rest, re.I) and not (metrics or comps) and not _plain(rest):
        return a, b
    return None


def goal_note(interp: dict, span: str, metric: str, text: str) -> None:
    """The user chose the goal for a part whose words name something the data does not hold ("rank by microplastics
    removal"): the choice is recorded beside those words."""
    r = _find(text, span)
    if r is None:
        return
    a, b = piece(text, *r)
    if _plain(_named(text[a:b])[2]):
        return
    items = [dict(i) for i in ledger(interp)]
    if not any(i.get("start") == a and i.get("end") == b for i in items):
        _note(items, text, text[a:b], "goal", goal=metric)
        interp[KEY] = items


# ------------------------------------------------------------------------------------------------ applying an answer
def _limit_dict(c, where: str) -> dict:
    if not isinstance(c, dict) or not isinstance(c.get("metric"), str) or c["metric"] not in METRICS or METRICS[c["metric"]].direction is None \
            or not dataset_context.has_metric(c["metric"]):
        raise RequestValidationError(f"{where}: a limit needs a metric this data holds")
    if not isinstance(c.get("operator"), str) or c["operator"] not in OPERATORS:
        raise RequestValidationError(f"{where}: operator must be one of {', '.join(OPERATORS)}")
    if not isinstance(c.get("value"), (int, float)) or isinstance(c.get("value"), bool) or not abs(c["value"]) < 1e300:
        raise RequestValidationError(f"{where}: value must be a number")
    return {"metric": c["metric"], "operator": c["operator"], "value": c["value"], "unit": c.get("unit", ""),
            "source_span": "form", "origin": "form"}


def _key(c) -> tuple:
    return c["metric"], c["operator"], float(c["value"])


def _brief(c) -> dict:
    return {"metric": c["metric"], "operator": c["operator"], "value": c["value"]}


def _settle(item: dict, how: str, **answer):
    item.update(status=SETTLED, how=how, answer=answer or None)


def _note(items: list[dict], text: str, span: str, how: str, status: str = SETTLED, **answer):
    """Record something the question said that the user changed or left out in the builder. It keeps its place in the
    question, so it is neither lost nor asked about as unread."""
    r = _find(text, span) or (None, None)
    items.append({"id": f"q{len(items) + 1}", "kind": "note", "start": r[0], "end": r[1], "text": " ".join(span.split()),
                  "question": "", "status": status, "how": how, "answer": answer or None})


MAX_LIMITS = 40         # in one builder answer; the builder offers one limit per quantity and direction


def apply_form(interp: dict, form: dict, text: str) -> dict:
    """One structured-builder answer applied to a reading and its ledger. Raises RequestValidationError for an answer that
    names an unknown or already settled item, or that would leave nothing to compute."""
    from . import concentration
    if not isinstance(form, dict):
        raise RequestValidationError("form answer must be an object")
    for k in ("objective", "config_id"):
        if form.get(k) is not None and not isinstance(form[k], str):
            raise RequestValidationError(f"{k} must be a string")
    for k in ("scenario_ids", "priority_order"):
        if form.get(k) is not None and not (isinstance(form[k], (list, tuple)) and all(isinstance(x, str) for x in form[k])):
            raise RequestValidationError(f"{k} must be a list of strings")
    items = [dict(i) for i in ledger(interp)]
    cons = [dict(c) for c in split_misread(interp.get("constraints") or [], text)[0]]
    new = {**interp}
    if misread_goal(interp.get("objective"), text):
        new["objective"] = None
    decisions = form["clauses"] if form.get("clauses") is not None else {}
    if not isinstance(decisions, dict):
        raise RequestValidationError("clauses must be an object keyed by clause id")
    by_id = {i["id"]: i for i in items}
    added: list[dict] = []
    fresh: set[int] = set()

    def add(c: dict) -> dict:
        added.append(c)
        if len(added) > MAX_LIMITS:
            raise RequestValidationError(f"at most {MAX_LIMITS} limits in one answer")
        if not any(_key(x) == _key(c) for x in cons):
            # a corrected builder limit replaces the one set earlier on the same quantity and side, unless that one was
            # the user's answer for a part of the question
            for x in [x for x in cons if x.get("origin") == "form" and x["metric"] == c["metric"]
                      and x["operator"][0] == c["operator"][0] and not any(x is y for y in added)
                      and not any(_brief(x) == lim for i in items for lim in (i.get("answer") or {}).get("limits") or ())]:
                cons.remove(x)
            cons.append(c)
            fresh.add(id(c))
        return c

    if not isinstance(form.get("constraints") or [], (list, tuple)):
        raise RequestValidationError("constraints must be a list of limits")
    for i, fc in enumerate(form.get("constraints") or []):
        add(_limit_dict(fc, f"limit {i + 1}"))
    used: list[int] = []

    # 1. explicit decisions, each about the one item it names
    dropped_ranges = []
    for cid, d in decisions.items():
        it = by_id.get(cid)
        if it is None or it["status"] != OPEN:
            raise RequestValidationError(f"clause {cid!r} is not an open part of this question")
        action = d.get("action") if isinstance(d, dict) else None
        if action not in ACTIONS:
            raise RequestValidationError(f"clause {cid}: action must be one of {', '.join(ACTIONS)}")
        if it["kind"] in SCENARIO_KINDS:
            raise RequestValidationError(f"clause {cid} is about which scenarios to use: choose them in scenario_ids")
        given = d.get("constraints") or [d.get("constraint")]
        if action == "limit" and not isinstance(given, list):
            raise RequestValidationError(f"clause {cid}: constraints must be a list of limits")
        if it.get("limit") and action != "exclude":
            if not it["limit"]["options"]:
                raise RequestValidationError(f"clause {cid}: this part cannot be checked as written. Leave it out, or ask a new question")
            if action != "limit" or len(given) != 1 or not concentration.answers(it, _limit_dict(given[0], f"clause {cid}")):
                raise RequestValidationError(f"clause {cid}: choose {' or '.join(it['limit']['options'])} with the limit as "
                                             "written, or leave this part out")
            c = add(_limit_dict(given[0], f"clause {cid}"))
            used.append(id(c))
            _settle(it, "summary", limits=[_brief(c)])
        elif action == "limit":
            cs = [add(_limit_dict(x, f"clause {cid}")) for x in given]
            used += [id(c) for c in cs]
            _settle(it, "stated" if len(cs) == 1 and addresses(it, cs[0], text) else "restated",
                    limits=[_brief(c) for c in cs])
        elif action == "goal":
            m = d.get("metric")
            if not isinstance(m, str) or m not in METRICS or METRICS[m].direction is None or not dataset_context.has_metric(m):
                raise RequestValidationError(f"clause {cid}: a goal needs a metric this data holds")
            if form.get("objective") not in (None, "", m):
                raise RequestValidationError(f"clause {cid}: two different goals were given")
            form = {**form, "objective": m}
            _settle(it, "goal", goal=m)
        else:
            it.update(status=EXCLUDED, how="your decision", answer=None)
        if it["kind"] == "or_limits":
            dropped_ranges.append((it, action))

    # 2. scenarios, goal and configuration, exactly as chosen; a change to what the question said is recorded
    if form.get("scenario_ids"):
        sids = list(form["scenario_ids"])
        settled = False
        for it in items:
            if it["status"] == OPEN and it["kind"] in SCENARIO_KINDS:
                _settle(it, "scenarios", scenario_ids=sids)
                settled = True
        before = interp.get("scenario_ids")
        if before and set(before) != set(sids) and not settled:
            _note(items, text, ", ".join(before), "changed_scenarios", scenario_ids=sids)
        new["scenario_ids"] = sids
        new["selection_origin"] = {**(new.get("selection_origin") or {}), "scenario_ids": "form"}
    if form.get("objective"):
        old = new.get("objective")
        if isinstance(old, dict) and old.get("metric") not in (None, form["objective"]) and old.get("origin") != "form":
            r = _find(text, old.get("source_span") or "")
            _note(items, text, text[slice(*piece(text, *r))] if r else old["metric"], "changed_goal", goal=form["objective"])
        if not (isinstance(old, dict) and old.get("metric") == form["objective"]):
            new["objective"] = {"metric": form["objective"], "direction": "minimize", "source_span": "form",
                                "origin": "form"}
        # one goal answers one criterion. With several still open ("gentler on fish", "nicer to operate") it does not say
        # which it stands for, so each is decided by name
        crit = [it for it in items if it["status"] == OPEN and it["kind"] == CRITERION]
        if len(crit) == 1 and not any(d.get("action") == "goal" for d in decisions.values() if isinstance(d, dict)):
            _settle(crit[0], "goal", goal=form["objective"])
    if form.get("config_id"):
        old = interp.get("config_id")
        if old and old != form["config_id"] and (interp.get("selection_origin") or {}).get("config_id") != "form":
            _note(items, text, old, "changed_configuration", config_id=form["config_id"])
        new["config_id"] = form["config_id"]
        new["selection_origin"] = {**(new.get("selection_origin") or {}), "config_id": "form"}
    if form.get("priority_order"):
        new["priority_order"] = form["priority_order"]
        new["selection_origin"] = {**(new.get("selection_origin") or {}), "priority_order": "form"}

    # 3. a limit given without naming an item settles an item only when it is the limit that item states; each limit
    # settles at most one, and a limit that was already read from the question (the builder sends it back) settles none
    for it in items:
        if it["status"] != OPEN or it["kind"] in SCENARIO_KINDS + (CRITERION, "or_limits"):
            continue
        c = next((c for c in added if id(c) in fresh and id(c) not in used
                  and (concentration.answers(it, c) if it.get("limit") else addresses(it, c, text))), None)
        if c is not None:
            used.append(id(c))
            _settle(it, "summary" if it.get("limit") else "stated", limits=[_brief(c)])

    # 4. two limits joined by "or": the ones set in the builder replace both; the other is left out by that choice
    for it in items:
        if it["kind"] != "or_limits" or not (it["status"] == OPEN or any(it is x for x, _ in dropped_ranges)):
            continue
        a, b = it["start"], it["end"]
        pair = [c for c in cons if c.get("origin", "text") == "text" and (c.get("source_span") or "")
                and c["source_span"] in text[a:b]]
        chosen = {c["metric"] for c in added}
        if it["status"] == OPEN:
            if not any(c["metric"] in chosen for c in pair):
                continue
            _settle(it, "or_choice", limits=[_brief(c) for c in added])
        elif it["status"] == EXCLUDED:
            chosen = set()
        else:
            chosen = {x["metric"] for x in (it["answer"] or {}).get("limits") or ()}
        for c in pair:
            if c["metric"] in chosen and any(_key(x) == _key(c) for x in added):
                continue
            cons = [x for x in cons if x is not c]
            if it["status"] != EXCLUDED and c["metric"] not in chosen:
                _note(items, text, c["source_span"], "the other limit was chosen", EXCLUDED)

    prov = new.get("provenance")
    if form.get("scenario_ids") and isinstance(prov, dict) and prov.get("failures"):
        # Dec 21 (id fix): the ids the user chose replace the model's scenario reading, so a grounding failure of
        # that reading (a model that read "Q0115" as Q115) no longer applies. It is kept in the record, not dropped.
        gone = [f for f in prov["failures"] if f.get("item") == "scenarios"]
        if gone:
            new["provenance"] = {**prov, "failures": [f for f in prov["failures"] if f not in gone],
                                 "superseded_by_form": gone}
    new["constraints"] = cons
    if items:
        new[KEY] = items
    # the builder questions are rebuilt from the ledger by the validator; a question about which quantity to rank is
    # answered by a goal; every other question stays
    limited = {c["metric"] for c in added}      # "what maximum should apply?" is answered by a limit on that quantity
    # ... at the place it asked about, which is kept: another condition on the same quantity stays open
    asked = [[(c.get("pending") or {}).get("metric"), c.get("source_span")] for c in interp.get("clarifications") or []
             if str(c.get("field")).startswith("threshold:") and (c.get("pending") or {}).get("metric") in limited and c.get("source_span")]
    if asked:
        new[ANSWERED] = [*(interp.get(ANSWERED) or []), *asked]
    new["clarifications"] = [c for c in interp.get("clarifications") or [] if c.get("field") != "form" and not (
        str(c.get("field")).startswith("threshold:") and (c.get("pending") or {}).get("metric") in limited) and not (
        form.get("objective") and (c.get("pending") or {}).get("kind") in ("objective", CRITERION))]
    if form.get("objective"):
        for c in interp.get("clarifications") or []:
            if (c.get("pending") or {}).get("kind") == "objective":
                goal_note(new, c.get("source_span") or "", form["objective"], text)
    if any(i["status"] == EXCLUDED for i in items) and not any(i["status"] == OPEN for i in items) and \
            not (cons or new.get("objective") or new.get("extra_metrics") or new.get("comparison_requested")
                 or new["clarifications"]):
        raise RequestValidationError("leaving this part out leaves nothing to compute: set a limit or a goal, or ask a "
                                     "new question")
    return new


def rebase(old: dict, fresh: dict, text: str) -> dict:
    """A new reading of the same question (`fresh`), with everything the user has decided so far carried over from the
    reading it replaces (`old`). Only what a reader said is replaced:

    - every ledger entry stays, with its id and status, so a part that was left out or settled is not reopened and a
      part that is still open is still asked about;
    - limits, a goal, scenarios, a configuration and a priority that the user set stay;
    - where the user has decided about a part, or still has to, the new reading adds nothing for that part. A limit that
      was left out does not come back because another reader can read it."""
    items = [dict(i) for i in ledger(old)]
    new = {**fresh, "constraints": [], "selection_origin": dict(fresh.get("selection_origin") or {})}
    owned = [i for i in items if i.get("start") is not None]

    def decided(span: str, brief: dict | None = None) -> bool:
        r = _find(text, span)
        for i in owned if r else ():
            if i["start"] < r[1] and r[0] < i["end"]:
                kept = (i.get("answer") or {}).get("limits") or ()
                if brief is None or i["kind"] != "or_limits" or not any(brief == lim for lim in kept):
                    return True
        return False

    mine = [dict(c) for c in old.get("constraints") or [] if isinstance(c, dict) and c.get("origin", "text") != "text"]
    new["constraints"] = [c for c in fresh.get("constraints") or [] if not decided(c.get("source_span") or "", _brief(c))
                          and not any(_key(c) == _key(m) for m in mine)] + mine
    if old.get(ANSWERED):
        new[ANSWERED] = old[ANSWERED]
    goal = old.get("objective")
    if isinstance(goal, dict) and goal.get("origin", "text") != "text":
        new["objective"] = goal
    elif isinstance(fresh.get("objective"), dict) and decided(fresh["objective"].get("source_span") or ""):
        new["objective"] = None
    for k, origin in (old.get("selection_origin") or {}).items():
        if origin == "form" and old.get(k):
            new[k] = old[k]
            new["selection_origin"][k] = "form"
    if not new["selection_origin"]:
        new.pop("selection_origin")
    # a question the user has already answered is not asked again
    answered = {c.get("source_span") for c in [*mine, goal if isinstance(goal, dict) else {}]
                if c.get("origin") == "clarification"}
    new["clarifications"] = [c for c in fresh.get("clarifications") or [] if c.get("source_span") not in answered or
                             c.get("field") == "form"]
    if items:
        new[KEY] = items
    return new


# ------------------------------------------------------------------------------------------------ questions and notes
def question_for(items: list[dict], again: bool = True) -> list[dict]:
    """One builder question per part that is still open after an answer. It names the part, so an answer that addressed
    something else is not mistaken for an answer to this."""
    out = []
    for it in items:
        if it.get("limit"):
            q = it["question"]
        elif it["kind"] in SCENARIO_KINDS or not it["text"]:
            q = it["question"] or "Part of the question is still open. Please settle it in the structured builder."
        else:
            q = (f'This part of your question is still open: "{completeness._q(it["text"])}". '
                 + ("The last answer did not address it. " if again else "") + "Set it as a limit or a goal, or leave it out on purpose. Nothing is computed until then.")
        out.append({"field": "form", "options": [], "source_span": it["text"],
                    "question": q, "pending": {"kind": it["kind"], "clause": it["id"]}})
    return out


def notes(interp: dict) -> tuple[ClauseNote, ...]:
    """What the request, the report and the evidence bundle carry about parts not taken straight from the words."""
    out = []
    for i in ledger(interp):
        if i["status"] == OPEN or (i["kind"] in SCENARIO_KINDS and not i["text"] and not i.get("answer")):
            continue
        ans = i.get("answer") or {}
        detail = " and ".join(f"{x['metric']} {x['operator']} {x['value']:g}" for x in ans.get("limits") or ()) or \
            ans.get("goal") or ans.get("config_id") or ", ".join(ans.get("scenario_ids") or ())
        out.append(ClauseNote(i["text"], i["status"], i["how"], detail or ""))
    return tuple(out)
