"""Every condition a question states is in the request that is computed, or is an open or left-out part of it (audit, Dec 24, 2026).

The checks read the structured request that would be executed, never only that a question was asked. For each wording the invariant is:

    the executed limits, goal and scenarios equal the ones the sentence was built from,
    OR nothing is executed, and the open parts the user is shown cover the words of every condition that is not in the reading.

The sentences are built from parts with a known meaning, in many orders and joins, so no expected answer is read back from the code. This
is a fixed, deterministic set. It does not show that every English wording is understood.
"""
from __future__ import annotations

import itertools
import json
import time

import pytest

from processguard.analysis import run_analysis
from processguard.catalog import Catalog
from processguard.interpret import grammar_interpret
from processguard.validator import validate

CAT = Catalog.load()
LEADS = ("What scenario has the lowest OCI", "Give me the scenario with the lowest OCI", "Show me the lowest OCI", "Which scenario has the lowest OCI",
         "Find the lowest OCI", "Minimize OCI", "Lowest OCI")


def read(q):
    return validate(CAT, grammar_interpret(q), q)


def limits(request):
    return {(c.metric, c.operator, c.value) for c in request.constraints}


def executed(q):
    """(limits, goal, scenarios) of the request that would run, or None when something is open first."""
    rep = read(q)
    if rep.status != "valid":
        assert rep.request is None, q       # nothing can be computed while a part is open
        assert rep.clarifications, q
        return None
    if rep.request.only_unsupported:
        return None                         # declined by name: nothing is computed
    # one canonical request: what is shown as the reading is what is executed
    shown = {(c["metric"], c["operator"], float(c["value"])) for c in rep.interp["constraints"]}
    assert shown == limits(rep.request), q
    goal = rep.interp.get("objective")
    assert (goal or {}).get("metric") == (rep.request.objective.metric if rep.request.objective else None), q
    return limits(rep.request), rep.request.objective and rep.request.objective.metric, rep.request.scenario_ids


def exact(q, want, goal="OCI", ids=None):
    got = executed(q)
    assert got is not None, f"asked about: {q} {[c['question'] for c in read(q).clarifications]}"
    assert got[0] == set(want) and got[1] == goal, f"{q}: {got}"
    if ids is not None:
        assert set(got[2] or CAT.scenarios) == set(ids), f"{q}: {got}"


def exact_or_asked(q, want, goal="OCI"):
    got = executed(q)
    assert got is None or (got[0] == set(want) and got[1] == goal), f"{q}: {got}"
    return got is not None


def best(q):
    return run_analysis(CAT, read(q).request).outcome.best


# ------------------------------------------------------------------------------------------------ finding 1: mean and 95th percentile
MEAN = ("mean ammonia below 4 mg/L", "average ammonia under 4 mg/L", "ammonia mean below 4 mg/L", "flow-weighted mean ammonia below 4 g/m3")
P95 = ("p95 ammonia below 10 mg/L", "95th percentile ammonia under 10 mg/L", "ammonia p95 below 10 mg/L", "the 95th percentile of ammonia below 10 g/m3")
BOTH = {("fw_mean_SNH", "<", 4.0), ("p95_SNH", "<", 10.0)}


def test_the_reported_question_keeps_the_mean_and_the_percentile():
    q = "Lowest OCI with mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L"
    exact(q, BOTH)
    assert best(q) == "S100"        # S125 was named when 4 mg/L was put on the 95th percentile


@pytest.mark.parametrize("join", (" and ", ", ", " and with ", ", and "))
def test_mean_and_percentile_stay_apart_in_every_order(join):
    ran = 0
    for m, p in itertools.product(MEAN, P95):
        for lead, parts in itertools.product(("Lowest OCI with ", "What scenario has the lowest OCI with "), ((m, p), (p, m))):
            ran += exact_or_asked(lead + join.join(parts), BOTH)
    assert ran >= 48, ran           # of 64: they are read, not only asked about


def test_mean_and_percentile_of_two_pollutants():
    exact("Lowest OCI with mean ammonia below 4 mg/L and p95 total nitrogen below 20 mg/L", {("fw_mean_SNH", "<", 4.0), ("p95_Ntot", "<", 20.0)})
    exact("Lowest OCI with p95 TSS below 21 mg/L and mean TSS below 16 mg/L", {("p95_TSS", "<", 21.0), ("fw_mean_TSS", "<", 16.0)})


def test_a_model_reading_is_held_to_the_same_rule():
    q = "Lowest OCI with mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L"
    base = grammar_interpret(q)
    for first in ("fw_mean_SNH", "p95_SNH"):        # a reader that puts the wrong statistic on the first limit
        interp = {**base, "constraints": [{**base["constraints"][0], "metric": first}, base["constraints"][1]]}
        rep = validate(CAT, interp, q)
        assert rep.request is None or limits(rep.request) == BOTH


# ------------------------------------------------------------------------------------------------ finding 2: one limit for several pollutants
NAMES = {"SNH": "ammonia", "TSS": "TSS", "Ntot": "total nitrogen", "COD": "COD"}


def test_the_reported_shared_limit():
    q = "What scenario has the lowest OCI with ammonia and TSS violations under 30 days?"
    exact(q, {("viol_days_SNH", "<", 30.0), ("viol_days_TSS", "<", 30.0)})
    assert best(q) == "S125"        # S075 was named, with 342 days of ammonia violations


@pytest.mark.parametrize("lead", LEADS)
def test_a_shared_limit_holds_for_every_pollutant_in_the_list(lead):
    ran = total = 0
    for comps in [*itertools.permutations(NAMES, 2), *itertools.permutations(NAMES, 3)]:
        names = [NAMES[c] for c in comps]
        want = {(f"viol_days_{c}", "<", 30.0) for c in comps}
        head, last = names[:-1], names[-1]
        lists = [", ".join(head) + " and " + last, ", ".join(names), " & ".join(names), " and ".join(names), " plus ".join(names),
                 ", ".join(head) + " as well as " + last, "both " + " and ".join(names), " violations and ".join(names)]
        for text in lists:
            total += 1
            ran += exact_or_asked(f"{lead} with {text} violations under 30 days", want)
    assert ran >= 0.9 * total, (ran, total)


@pytest.mark.parametrize("q", ("Lowest OCI with fewer than 30 days of ammonia and TSS violations", "Lowest OCI with fewer than 30 days of violations for ammonia and TSS",
                               "Keep ammonia and TSS violations under 30 days, lowest OCI", "Show me the lowest OCI where ammonia, TSS violation days are less than 30"))
def test_shared_limits_in_other_shapes(q):
    assert exact_or_asked(q, {("viol_days_SNH", "<", 30.0), ("viol_days_TSS", "<", 30.0)}) or "where" in q


@pytest.mark.parametrize("lead", LEADS)
@pytest.mark.parametrize("words", ("ammonia or TSS violations under 30 days", "either ammonia or TSS violations under 30 days", "combined ammonia and TSS violations under 30 days",
                                   "ammonia and TSS violations under 30 days combined", "ammonia and TSS violations under 30 and 10 days respectively",
                                   "ammonia and TSS violations under 30 days in total", "the sum of ammonia and TSS violations under 30 days"))
def test_an_unclear_shared_limit_is_asked_about(lead, words):
    assert executed(f"{lead} with {words}") is None


# ------------------------------------------------------------------------------------------------ finding 7: which number belongs to which pollutant
def _shapes(name, n):
    return (f"{name} violations under {n} days", f"less than {n} days {name} violations", f"fewer than {n} days of {name} violations", f"{name} under {n} days",
            f"under {n} days for {name}", f"less than {n} days {name}", f"{name} violation days below {n}")


@pytest.mark.parametrize("join", (" and ", ", ", "; "))
def test_each_pollutant_keeps_its_own_number(join):
    ran = total = 0
    for (a, na), (b, nb) in itertools.permutations((("SNH", 40), ("TSS", 10), ("Ntot", 25)), 2):
        want = {(f"viol_days_{a}", "<", float(na)), (f"viol_days_{b}", "<", float(nb))}
        for x, y in itertools.product(_shapes(NAMES[a], na), _shapes(NAMES[b], nb)):
            for q in (f"Lowest OCI with {x}{join}{y}", f"What scenario has the lowest OCI with {x}{join}{y}?", f"{x}{join}{y}{join}lowest OCI"):
                total += 1
                ran += exact_or_asked(q[0].upper() + q[1:], want)
    assert ran >= 0.7 * total, (ran, total)


@pytest.mark.parametrize("q", ("Lowest TSS violations with less than 40 days ammonia violations", "Lowest TSS violations, less than 40 days ammonia violations",
                               "Less than 40 days ammonia violations with the lowest TSS violations", "Which scenario has the lowest TSS violations with under 40 days of ammonia violations?"))
def test_a_goal_on_one_pollutant_and_a_limit_on_another(q):
    exact_or_asked(q, {("viol_days_SNH", "<", 40.0)}, "viol_days_TSS")


def test_a_number_between_two_pollutants_is_asked_about():
    assert executed("Which scenario has TSS violations less than 40 days ammonia violations and lowest OCI?") is None


# ------------------------------------------------------------------------------------------------ finding 3: events, days, frequency, concentration
@pytest.mark.parametrize("q", ("Lowest OCI with ammonia violation events below 100", "Lowest OCI with fewer than 100 ammonia violation events",
                               "Lowest OCI with ammonia violations below 100 events", "What scenario has the lowest OCI with the number of ammonia violations below 100?",
                               "Lowest OCI with fewer than 100 events of ammonia violation"))
def test_events_are_events(q):
    exact(q, {("viol_events_SNH", "<", 100.0)})
    rep = read(q)
    assert [c.text() for c in rep.request.constraints] == ["viol_events_SNH < 100 events"]
    assert best(q) == "S075"        # 26 events. On days S100 passes and S075 does not


def test_days_events_frequency_and_concentration_are_four_things():
    exact("Lowest OCI with ammonia violation days below 100", {("viol_days_SNH", "<", 100.0)})
    exact("Lowest OCI with ammonia violations below 100 days", {("viol_days_SNH", "<", 100.0)})
    exact("Lowest OCI with ammonia and TSS violation events below 100", {("viol_events_SNH", "<", 100.0), ("viol_events_TSS", "<", 100.0)})
    exact("Lowest OCI with mean ammonia below 4 mg/L", {("fw_mean_SNH", "<", 4.0)})
    for q in ("Lowest OCI with ammonia violation frequency below 100", "Lowest OCI with ammonia violation events below 30 days",
              "Lowest OCI with ammonia violations below 5% of the time", "Lowest OCI with ammonia violation events below 10 mg/L"):
        assert executed(q) is None, q


def test_a_model_that_reads_events_as_days_is_corrected():
    q = "Lowest OCI with ammonia violation events below 100"
    base = grammar_interpret(q)
    interp = {**base, "constraints": [{**base["constraints"][0], "metric": "viol_days_SNH", "source_span": "ammonia violation events below 100"}]}
    assert limits(validate(CAT, interp, q).request) == {("viol_events_SNH", "<", 100.0)}


# ------------------------------------------------------------------------------------------------ finding 4: when a condition holds
TIMES = ("at night", "during the night", "overnight", "during peak flow", "during peak flow hours", "during peak load", "at low flow", "in January", "during July",
         "from June to August", "on weekends", "on weekdays", "on Mondays", "in the morning", "between 6 am and 9 am", "during hourly intervals", "in any 24-hour period",
         "in every week", "in each month", "in the first week", "every day", "each week", "at all times", "during daytime", "over any rolling week")
LIMITS = ("ammonia violations under 30 days", "mean ammonia below 4 mg/L", "aeration energy below 4500 kWh/d")


@pytest.mark.parametrize("when", TIMES)
def test_a_time_condition_is_never_dropped(when):
    for lim in LIMITS:
        for q in (f"Lowest OCI with {lim} {when}", f"{when[0].upper() + when[1:]}, which scenario has the lowest OCI with {lim}?", f"What scenario has the lowest OCI {when} with {lim}?"):
            rep = read(q)
            words = [w.lower() for w in when.split() if w not in ("the", "in", "on", "at", "any", "and", "to", "from", "over")]
            if rep.status == "valid":       # declined by name, or quoted as something the answer does not consider
                said = [u.source_span for u in rep.request.unsupported]
                assert any(w in s.lower() for s in said for w in words), (q, limits(rep.request))
            else:
                parts = " ".join(i["text"] for i in rep.interp.get("clause_ledger") or [])
                assert any(w in (parts + " ".join(c.get("source_span") or "" for c in rep.clarifications)).lower() for w in words), (q, rep.clarifications)


@pytest.mark.parametrize("words", ("ammonia violations under 30 consecutive days", "fewer than 30 consecutive days of ammonia violations", "ammonia violations under 30 days in a row",
                                   "ammonia violations under 30 days per year", "ammonia violations under 3 days per month", "ammonia violations under 30 days at a time"))
def test_another_way_of_counting_is_not_the_total(words):
    for lead in LEADS:
        assert executed(f"{lead} with {words}") is None, words


@pytest.mark.parametrize("q", ("Lowest OCI with ammonia violations under 30 days", "Which scenario has the lowest daily aeration energy with ammonia violations under 30 days?",
                               "Lowest OCI with ammonia violations under 30 days in the 15-minute configuration", "Lowest OCI with ammonia violations under 30 days over the whole simulated period",
                               "Lowest OCI with ammonia violations that may not exceed 30 days", "Lowest OCI with aeration energy below 4500 kWh per day"))
def test_plain_wording_is_not_taken_for_a_time_condition(q):
    assert executed(q) is not None, [c["question"] for c in read(q).clarifications]


# ------------------------------------------------------------------------------------------------ finding 15: exclusions
@pytest.mark.parametrize("words, out", (("ignoring S075", "S075"), ("ignore S125", "S125"), ("excluding S075", "S075"), ("avoiding S100", "S100"), ("avoid S100", "S100")))
def test_simple_exclusions(words, out):
    rest = set(CAT.scenarios) - {out}
    for q in (f"Lowest OCI {words}", f"Lowest OCI, {words}", f"{words[0].upper() + words[1:]}, what scenario has the lowest OCI?", f"Lowest OCI with TSS violations under 30 days {words}"):
        exact(q, {("viol_days_TSS", "<", 30.0)} if "TSS" in q else set(), ids=rest)


@pytest.mark.parametrize("q", ("Lowest OCI, do not avoid S100", "Lowest OCI without avoiding S100", "Lowest OCI, never avoid S100", "Lowest OCI, stop avoiding S100",
                               "Lowest OCI, avoid S100's violations", "Lowest OCI, no longer excluding S075", "Lowest OCI, do not ignore S125"))
def test_an_unclear_exclusion_never_turns_round(q):
    got = executed(q)
    assert got is None or set(got[2] or CAT.scenarios) == set(CAT.scenarios), (q, got)


# ------------------------------------------------------------------------------------------------ finding 20: numbers with a suffix
@pytest.mark.parametrize("number, value", (("4.5k", 4500), ("4.5K", 4500), ("4.5 K", 4500), ("4.5 k", 4500), ("4.5 thousand", 4500), ("4,500", 4500), ("4500", 4500), ("4500.5", 4500.5),
                                           ("4.35k", 4350), ("4,500.25", 4500.25)))
def test_number_suffixes(number, value):
    for q in (f"Lowest OCI with aeration energy below {number} kWh/d", f"What has the lowest OCI with less than {number} kWh/d aeration energy?"):
        exact(q, {("AE", "<", float(value))})


@pytest.mark.parametrize("number", ("4.5M", "4.5 M", "4.5 million", "4.5e3", "4.5E3", "4.5x10^3", "4.5 bn", "4.5kk", "4,5"))
def test_an_unclear_number_is_not_cut_short(number):
    q = f"Lowest OCI with aeration energy below {number} kWh/d"
    assert read(q).request is None, limits(read(q).request)


# ------------------------------------------------------------------------------------------------ all of it together
OPS = {"under": "<", "below": "<", "at most": "<=", "no more than": "<="}


def test_two_different_limits_a_goal_and_an_exclusion_in_many_orders():
    parts = {"viol_days_SNH": lambda w: f"ammonia violations {w} 40 days", "AE": lambda w: f"aeration energy {w} 4.5k kWh/d", "p95_SNH": lambda w: f"p95 ammonia {w} 30 mg/L"}
    value = {"viol_days_SNH": 40.0, "AE": 4500.0, "p95_SNH": 30.0}
    ran = total = 0
    for (m1, m2), (w1, w2), lead in itertools.product(itertools.permutations(parts, 2), itertools.product(OPS, repeat=2), LEADS):
        for tail in ("", " excluding S075"):
            q = f"{lead} with {parts[m1](w1)} and {parts[m2](w2)}{tail}"
            total += 1
            got = executed(q)
            if got is None:
                continue
            ran += 1
            assert got[0] == {(m1, OPS[w1], value[m1]), (m2, OPS[w2], value[m2])} and got[1] == "OCI", (q, got)
            assert set(got[2] or CAT.scenarios) == (set(CAT.scenarios) - {"S075"} if tail else set(CAT.scenarios)), (q, got)
    assert ran >= 0.9 * total, (ran, total)


@pytest.mark.parametrize("words, op", (("must not exceed 30 days", "<="), ("not above 30 days", "<="), ("no more than 30 days", "<="), ("of at most 30 days", "<="), ("must stay below 30 days", "<")))
def test_negated_and_modal_limits_on_a_shared_list(words, op):
    exact_or_asked(f"What scenario has the lowest OCI? Ammonia and TSS violations {words}.", {("viol_days_SNH", op, 30.0), ("viol_days_TSS", op, 30.0)})
    exact_or_asked(f"Give me the lowest OCI where ammonia and TSS violations {words}", {("viol_days_SNH", op, 30.0), ("viol_days_TSS", op, 30.0)})


@pytest.mark.parametrize("part", ("ammonia violations under 30 days and ", "less than 40 days ammonia violations, ", "ammonia and TSS violations under 30 days, ",
                                  "avoiding S100, ", "at night and during peak flow, ", "30 consecutive days, "))
def test_a_question_full_of_conditions_is_read_in_bounded_time(part):
    """Work grew with the square of the number of limits while this was written: 2.1 s for one question of 2000 characters, 0.2 s now."""
    q = (part * 200)[:2000]
    t = time.perf_counter()
    validate(CAT, grammar_interpret(q), q)
    assert time.perf_counter() - t < 1.5, part


# ------------------------------------------------------------------------------------------------- the independent review of Dec 24
@pytest.mark.parametrize("lead, joiner", list(itertools.product(("Lowest OCI with ", "Which scenario has the lowest OCI with "), (" and ", ", ", ", and "))))
@pytest.mark.parametrize("a, b, c", list(itertools.permutations(("ammonia", "TSS", "COD", "total nitrogen"), 3)))
def test_a_list_after_one_number_does_not_take_the_next_limit(lead, joiner, a, b, c):
    ids = {"ammonia": "SNH", "TSS": "TSS", "COD": "COD", "total nitrogen": "Ntot"}
    want = {(f"viol_days_{ids[a]}", "<", 10.0), (f"viol_days_{ids[b]}", "<", 10.0), (f"viol_days_{ids[c]}", "<", 40.0)}
    exact_or_asked(f"{lead}fewer than 10 days of {a} and {b} violations{joiner}{c} violations under 40 days", want)
    exact_or_asked(f"{lead}fewer than 10 days of {a} and {b} violations{joiner}{c} violation events under 40", {*(w for w in want if w[2] == 10.0), (f"viol_events_{ids[c]}", "<", 40.0)})


def test_the_reviewed_sentences_run_as_written():
    for q, want, best in (
        ("Which scenario has the lowest OCI with fewer than 10 days of COD and ammonia violations and TSS violations under 40 days?",
         {("viol_days_COD", "<", 10.0), ("viol_days_SNH", "<", 10.0), ("viol_days_TSS", "<", 40.0)}, "S125"),
        ("Lowest OCI with under 200 ammonia violation events and total nitrogen violation events under 10",
         {("viol_events_SNH", "<", 200.0), ("viol_events_Ntot", "<", 10.0)}, "S100"),
        ("What scenario has the lowest OCI with fewer than 10 days of COD and ammonia violations and mean ammonia below 20 mg/L?",
         {("viol_days_COD", "<", 10.0), ("viol_days_SNH", "<", 10.0), ("fw_mean_SNH", "<", 20.0)}, "S125"),
        ("Lowest OCI with ammonia violation percentage below 10", {("viol_pct_SNH", "<", 10.0)}, "S100"),
        ("Lowest OCI with fewer than 100 instances of ammonia violation", {("viol_events_SNH", "<", 100.0)}, "S075"),
        ("P95 ammonia below 10 mg/L. Lowest OCI?", {("p95_SNH", "<", 10.0)}, "S100")):
        rep = validate(CAT, grammar_interpret(q), q)
        assert rep.status == "valid", q
        assert {(c.metric, c.operator, c.value) for c in rep.request.constraints} == want, q
        assert run_analysis(CAT, rep.request).outcome.best == best, q


ASKED = """Lowest OCI with under 10 days of COD, ammonia and TSS violations under 40 days
What scenario has the lowest OCI with average ammonia and TSS violations under 30 days?
What scenario has the lowest OCI with peak-flow ammonia violations under 40 days?
Lowest OCI with January ammonia violations under 40 days
Lowest OCI with winter ammonia violations under 40 days
Lowest OCI with ammonia violations under 40 days when it rains
Lowest OCI with ammonia violations under 40 days when the flow peaks
Lowest OCI with ammonia violations under 40 days during cold weather
Lowest OCI with ammonia violations under 40 days in Q1
Lowest OCI with ammonia violations under 40 days after dark
Lowest OCI with ammonia violations under 40 days, nights only
Lowest OCI with no TSS violation longer than 30 days
Lowest OCI with TSS violation streaks under 30 days
What is the OCI in January?
What are the ammonia violations of S100 at night?
Lowest OCI with TSS and other violations under 30 days
Lowest OCI with ammonia & solids violations under 30 days
Lowest OCI with ammonia and TSS violations adding up to under 30 days
Lowest OCI with total ammonia and TSS violations under 30 days
Lowest OCI with fewer than 100 distinct ammonia violations
There is no need to avoid S100. Lowest OCI?
Should I avoid S100? Lowest OCI?
Lowest OCI, avoid S075, S100 is fine
I don't want to exclude S075. Lowest OCI?
No reason to ignore S125. Lowest OCI?
Avoid excluding S075. Lowest OCI?
Do not use only S075. Lowest OCI?
Lowest aeration energy with OCI below 9 thousand five hundred
Lowest aeration energy with OCI below 9.5 grand
Lowest OCI with aeration energy below 4.5 kkWh/d
Lowest OCI with aeration energy below 4500 kWh per year
Lowest OCI with aeration energy below 4500 W
What scenario has the lowest OCI with total P and ammonia violations under 10 days?
What scenario has the lowest OCI with ammonia and foo bar and TSS violations under 30 days?
What is the lowest winter OCI?
Which scenario has the lowest peak aeration energy?
Which scenario has the lowest OCI today?
Which day has the lowest OCI?
Lowest OCI with ammonia violations under 40 days in heavy rain
Lowest OCI with ammonia violations under 40 days in the coldest months
Lowest OCI with ammonia violations under 40 days outside winter
Lowest OCI with ammonia violations under 40 days, excluding storm days
Lowest OCI with TSS violations no longer than 30 days each
Do not accidentally exclude S075. Lowest OCI?
It is wrong to exclude S075. Lowest OCI?""".split("\n")


@pytest.mark.parametrize("q", ASKED)
def test_what_the_words_leave_open_or_the_data_lacks_is_asked_about(q):
    rep = validate(CAT, grammar_interpret(q), q)
    assert rep.request is None and rep.status == "needs_clarification", (q, rep.request)


@pytest.mark.parametrize("q, left", (("Lowest OCI, disregard S075", ("S100", "S125")), ("Avoid only S075. Lowest OCI?", ("S100", "S125")), ("Lowest OCI avoiding S100", ("S075", "S125")),
                                     ("Could you exclude S075? Lowest OCI", ("S100", "S125"))))
def test_a_plain_exclusion_is_still_one(q, left):
    assert validate(CAT, grammar_interpret(q), q).request.scenario_ids == left


@pytest.mark.parametrize("q", ("Lowest OCI with ammonia violations under 40 days over the whole year", "When comparing the scenarios, what is the lowest OCI?",
                               "Lowest OCI when ammonia violations are under 40 days", "What is the daily aeration energy of S100?", "Which scenario has the lowest daily average aeration energy?",
                               "Which scenario has the lowest OCI when the time step is 15 minutes?", "Which scenario has the lowest OCI when only S100 and S125 are considered?",
                               "Which scenario has the lowest OCI during these simulations?", "Which scenario has no ammonia violation?", "Compare the length of ammonia violations",
                               "Lowest OCI with ammonia and TSS violations under 30 days each", "Lowest OCI with ammonia violations under 40 days during the simulation period"))
def test_words_that_name_no_part_of_the_period_ask_nothing(q):
    assert validate(CAT, grammar_interpret(q), q).status == "valid", q


def test_a_second_limit_on_one_quantity_is_never_read_as_a_repeat():
    for q in ("Keep NH4 violation events no more than 90, ammonium violation events shorter than 40. Lowest OCI", "Lowest OCI with ammonia violation events no more than 90 and ammonia violation events under 40",
              "Lowest OCI with ammonia violations at most 90 days and no higher than 20 days of both ammonia and BOD5 violations"):
        rep = validate(CAT, grammar_interpret(q), q)
        assert rep.request is None or len({c.value for c in rep.request.constraints}) == 2, q


def test_a_goal_on_the_first_pollutant_of_the_list_leaves_the_list_whole():
    exact_or_asked("Lowest TSS violations where at most 12 days of TSS, ammonium and COD violations",
                   {("viol_days_TSS", "<=", 12.0), ("viol_days_SNH", "<=", 12.0), ("viol_days_COD", "<=", 12.0)}, "viol_days_TSS")


USUAL = {"SNH": ("ammonia", "ammonium", "NH4"), "TSS": ("TSS", "suspended solids", "total suspended solids", "total TSS"), "Ntot": ("total nitrogen", "TN", "total N", "Ntot"), "COD": ("COD",), "BOD5": ("BOD5", "BOD")}


@pytest.mark.parametrize("a, b", list(itertools.permutations(USUAL, 2)))
def test_every_usual_name_of_a_pollutant_keeps_the_list_whole(a, b):
    ran = 0
    for x, y, lead in itertools.product(USUAL[a], USUAL[b], ("What scenario has the lowest OCI with ", "Lowest OCI with ", "Give me the lowest OCI with ")):
        for body in (f"{x} and {y} violations under 30 days", f"fewer than 30 days of {x} and {y} violations", f"both {x} violations and {y} violations under 30 days"):
            ran += exact_or_asked(lead + body, {(f"viol_days_{a}", "<", 30.0), (f"viol_days_{b}", "<", 30.0)})
    assert ran


def test_a_share_of_time_is_not_read_as_days():
    for q, want in (("Lowest OCI with ammonia and TSS violation percentages below 10", {("viol_pct_SNH", "<", 10.0), ("viol_pct_TSS", "<", 10.0)}),
                    ("Lowest OCI with percentage of time ammonia is in violation below 10", {("viol_pct_SNH", "<", 10.0)})):
        assert exact_or_asked(q, want) and best(q) == "S100"


def test_a_number_that_belongs_to_one_pollutant_stays_with_it():
    exact_or_asked("Lowest OCI with below 20 COD violation events and ammonium violation events shorter than 3", {("viol_events_COD", "<", 20.0), ("viol_events_SNH", "<", 3.0)})
    exact_or_asked("What is the lowest-OCI scenario with fewer than 25 effluent ammonia violation events, with less than 4500 kWh/d of aeration energy?", {("viol_events_SNH", "<", 25.0), ("AE", "<", 4500.0)})
    exact_or_asked("Lowest OCI with up to 25 violation days for COD and violations of TSS below 5 days", {("viol_days_COD", "<=", 25.0), ("viol_days_TSS", "<", 5.0)})
    exact_or_asked("Lowest OCI with not more than 5 effluent ammonia violation events, COD violation events less than 2", {("viol_events_SNH", "<=", 5.0), ("viol_events_COD", "<", 2.0)})
    exact_or_asked("Lowest OCI with max 40 days of violations for both COD and BOD5 and violations of total nitrogen no more than 20 days",
                   {("viol_days_COD", "<=", 40.0), ("viol_days_BOD5", "<=", 40.0), ("viol_days_Ntot", "<=", 20.0)})
    exact_or_asked("TSS and COD and BOD5 violations of at most 40 days; total nitrogen and BOD5 violations of at most 40 days. Which run has the lowest OCI?",
                   {(f"viol_days_{c}", "<=", 40.0) for c in ("TSS", "COD", "BOD5", "Ntot")})
    exact_or_asked("Lowest OCI with below 25 days of violations for TSS, with not more than 20 days in violation for total N", {("viol_days_TSS", "<", 25.0), ("viol_days_Ntot", "<=", 20.0)})


FULL = {"SNH": ("ammonia (NH4)", "ammonia (SNH)", "ammonium [NH4]", '"ammonia"', "NH4 (ammonia)"), "TSS": ("total suspended solids (TSS)", "suspended solids (TSS)", "TSS (suspended solids)", '"TSS"'),
        "Ntot": ("total nitrogen (TN)", "total nitrogen (Ntot)"), "COD": ("chemical oxygen demand (COD)", "COD"), "BOD5": ("BOD-5", "BOD 5", "biochemical oxygen demand (BOD5)")}


@pytest.mark.parametrize("a, b", list(itertools.permutations(FULL, 2)))
def test_a_name_with_its_abbreviation_is_one_pollutant(a, b):
    for x, y, lead in itertools.product(FULL[a], FULL[b], ("What scenario has the lowest OCI with ", "Lowest OCI with ")):
        for body in (f"{x} and {y} violations under 30 days", f"fewer than 30 days of {x} and {y} violations", f"{x} violations and {y} violations under 30 days"):
            exact_or_asked(lead + body, {(f"viol_days_{a}", "<", 30.0), (f"viol_days_{b}", "<", 30.0)})


@pytest.mark.parametrize("name", ["(NH4)", "(SNH)", "[NH4]"])
def test_a_mean_and_a_p95_keep_their_numbers_beside_an_abbreviation(name):
    q = f"What scenario has the lowest OCI with mean ammonia {name} below 4 mg/L and p95 ammonia {name} below 10 mg/L?"
    assert exact_or_asked(q, {("fw_mean_SNH", "<", 4.0), ("p95_SNH", "<", 10.0)}) and best(q) == "S100"


def test_the_usual_technical_names_are_answered():
    for q in ("What scenario has the lowest OCI with ammonia and total suspended solids (TSS) violations under 30 days?",
              "What scenario has the lowest OCI with fewer than 30 days of total suspended solids (TSS) and ammonia violations?"):
        assert exact_or_asked(q, {("viol_days_SNH", "<", 30.0), ("viol_days_TSS", "<", 30.0)}) and best(q) == "S125"
    assert exact_or_asked("Lowest OCI with ammonia violations that last under 40 days in total", {("viol_days_SNH", "<", 40.0)})


@pytest.mark.parametrize("q", ["Today I need the scenario with the lowest OCI", "Which scenario has the lowest OCI when ranked?",
                               "Lowest OCI with ammonia violations under 40 days, and show TSS violations too"])
def test_the_last_check_does_not_ask_about_plain_words(q):
    assert read(q).request is not None


# ------------------------------------------------------------------------------------------------ names of one list parted by a semicolon
OPENINGS = ("", "What scenario has the lowest OCI with ", "Which scenario has the lowest OCI with ", "Give me the scenario with the lowest OCI with ", "Lowest OCI with ")
BOTH_DAYS = {("viol_days_SNH", "<", 30.0), ("viol_days_TSS", "<", 30.0)}


@pytest.mark.parametrize("lead", OPENINGS)
def test_a_semicolon_between_two_pollutants_keeps_the_limit_of_both(lead):
    goal = "OCI" if lead else None
    for body in ("ammonia; TSS violations under 30 days", "ammonia;TSS violations under 30 days", "ammonia ; TSS violations under 30 days", "ammonia;; TSS violations under 30 days",
                 "TSS; ammonia violations under 30 days", "ammonia; and TSS violations under 30 days", "ammonia violations; TSS violations under 30 days",
                 "ammonia (NH4); total suspended solids (TSS) violations under 30 days", "fewer than 30 days of ammonia; TSS violations"):
        exact(lead + body, BOTH_DAYS, goal)
        assert best(lead + body) == "S125", lead + body
    exact(lead + "ammonia; TSS; and COD violations under 30 days", BOTH_DAYS | {("viol_days_COD", "<", 30.0)}, goal)
    exact(lead + "ammonia, COD; TSS violations under 30 days", BOTH_DAYS | {("viol_days_COD", "<", 30.0)}, goal)
    exact(lead + "ammonia; TSS violation events under 100", {("viol_events_SNH", "<", 100.0), ("viol_events_TSS", "<", 100.0)}, goal)


@pytest.mark.parametrize("a, b", list(itertools.permutations(USUAL, 2)))
def test_a_semicolon_never_drops_a_pollutant(a, b):
    ran = 0
    for x, y, lead in itertools.product(USUAL[a], USUAL[b], OPENINGS[1:]):
        for body in (f"{x}; {y} violations under 30 days", f"{x} violations; {y} violations under 30 days", f"{x} violations under 30 days; {y}", f"under 30 days of {x} violations; {y} violations"):
            ran += exact_or_asked(lead + body, {(f"viol_days_{a}", "<", 30.0), (f"viol_days_{b}", "<", 30.0)})
    assert ran


@pytest.mark.parametrize("body", ["ammonia; or TSS violations under 30 days", '"ammonia"; TSS violations under 30 days', "total P; ammonia violations under 10 days", "ammonia violations under 30 days; TSS",
                                  "ammonia violations under 30 days; TSS violations", "mean ammonia; TSS below 10 mg/L", "mean ammonia; p95 ammonia below 10 mg/L"])
def test_an_unclear_semicolon_list_is_asked_about(body):
    for lead in OPENINGS[1:]:
        assert executed(lead + body + "?") is None, lead + body


@pytest.mark.parametrize("rest", ["fewer than 30 days of TSS violations", "at most 30 days of TSS violations", "violations of TSS under 30 days", "days of TSS violations under 30", "as well as TSS violations under 30 days",
                                  "also TSS violations under 30 days", "and also TSS violations under 30 days", "then TSS violations under 30 days", "both TSS and COD violations under 30 days",
                                  "modeled TSS violations under 30 days", "& TSS violations under 30 days", "keep TSS violations under 30 days", "with TSS violations under 30 days",
                                  "aeration energy below 4500 kWh/d; TSS violations under 30 days"])
def test_a_condition_without_a_limit_before_a_semicolon_is_asked_about(rest):
    for lead, item in itertools.product(OPENINGS[1:], ("ammonia", "ammonia violations", "ammonia and COD")):
        assert executed(f"{lead}{item}; {rest}?") is None, (lead, item)


@pytest.mark.parametrize("q", ["Ignore ammonia violations; TSS violations must be under 30 days. Which scenario has the lowest OCI?", "Which scenario has the lowest OCI? Ignore ammonia; TSS violations under 30 days",
                               "What scenario has the lowest OCI, ignoring ammonia; TSS violations under 30 days?", "Lowest OCI, disregarding ammonia; TSS violations under 30 days",
                               "Lowest OCI, not ammonia; TSS violations under 30 days", "Lowest OCI with no limit on ammonia; TSS violations under 30 days",
                               "Lowest OCI with no ammonia limit; TSS violations under 30 days", "Leave out ammonia; TSS violations under 30 days; lowest OCI",
                               "I don't care about ammonia; TSS violations under 30 days. Which scenario has the lowest OCI?", "What scenario has the lowest OCI without ammonia; TSS violations under 30 days?"])
def test_what_is_ignored_before_a_semicolon_gets_no_limit(q):
    exact_or_asked(q, {("viol_days_TSS", "<", 30.0)})


@pytest.mark.parametrize("q, goal", [("Sort by ammonia violations; TSS violations under 30 days", "viol_days_SNH"), ("Which scenario is best on ammonia violations; TSS violations under 30 days?", "viol_days_SNH"),
                                     ("Show me the ammonia violations; TSS violations must be under 30 days", None)])
def test_what_is_ranked_or_shown_before_a_semicolon_gets_no_limit(q, goal):
    exact(q, {("viol_days_TSS", "<", 30.0)}, goal)


def test_a_list_with_its_number_before_a_semicolon_is_complete():
    exact("Lowest OCI with fewer than 30 days of violations for ammonia and TSS; COD violations under 5 days", BOTH_DAYS | {("viol_days_COD", "<", 5.0)})
    exact("Lowest OCI with fewer than 30 days of violations for ammonia and TSS; p95 ammonia below 10 mg/L", BOTH_DAYS | {("p95_SNH", "<", 10.0)})
    exact("Lowest OCI with fewer than 30 days of violations for both ammonia and TSS; COD and total nitrogen violations under 5 days", BOTH_DAYS | {("viol_days_COD", "<", 5.0), ("viol_days_Ntot", "<", 5.0)})


@pytest.mark.parametrize("body, more", [("aeration energy below 4500 kWh/d and ammonia", {("AE", "<", 4500.0)}), ("EQI below 6000 and ammonia", {("EQI", "<", 6000.0)}), ("OCI below 9500 and ammonia", {("OCI", "<", 9500.0)}),
                                        ("no more than 4500 kWh/d of aeration energy, ammonia", {("AE", "<=", 4500.0)}), ("COD violations under 5 days and ammonia", {("viol_days_COD", "<", 5.0)})])
def test_another_limit_before_the_list_does_not_hide_it(body, more):
    for lead in OPENINGS[1:]:
        exact_or_asked(f"{lead}{body}; TSS violations under 30 days", BOTH_DAYS | more)
        assert executed(f"{lead}{body}; fewer than 30 days of TSS violations") is None
    exact(f"{OPENINGS[1]}{body}; TSS violations under 30 days", BOTH_DAYS | more)


def test_a_long_list_before_a_semicolon_is_kept_whole():
    four = {(f"viol_days_{c}", "<", 30.0) for c in ("SNH", "Ntot", "TSS", "COD")}
    exact(OPENINGS[1] + "ammonia (NH4), total nitrogen (TN) and total suspended solids (TSS); COD violations under 30 days?", four)
    exact(OPENINGS[1] + "ammonia, total nitrogen, total suspended solids, and BOD5 violations; COD violations under 30 days?", four | {("viol_days_BOD5", "<", 30.0)})


def test_what_is_left_out_beside_a_semicolon_list_is_only_that():
    exact("What scenario has the lowest OCI excluding S075 with ammonia; TSS violations under 30 days?", BOTH_DAYS, ids=("S100", "S125"))
    exact("What scenario has the lowest OCI, ignoring COD, with ammonia; TSS violations under 30 days?", BOTH_DAYS)
    for body in ("ammonia but not COD; TSS violations under 30 days", "unlimited ammonia; TSS violations under 30 days", "TSS violations under 30 days; also ammonia violations", "TSS violations under 30 days; with ammonia"):
        assert executed(f"{OPENINGS[1]}{body}?") is None, body
    for q in ("What are the values for ammonia; which scenario has the lowest OCI with TSS violations under 30 days?", "Show values for ammonia; which scenario has the lowest OCI with TSS violations under 30 days?"):
        exact(q, {("viol_days_TSS", "<", 30.0)})


SHAPES = ("What scenario has the lowest OCI with {}?", "Which run gives the lowest OCI while keeping {}?", "What scenario has the lowest OCI excluding S075, with {}?", "{}: what scenario has the lowest OCI?",
          "I need {}. What scenario has the lowest OCI?")


@pytest.mark.parametrize("shape", SHAPES)
def test_ammonia_beside_a_semicolon_is_limited_or_asked_about(shape):
    items = ("ammonia", "both ammonia", "ammonia (NH4)", "ammonia, COD", "mean ammonia", "aeration energy below 4500 kWh/d and ammonia", "COD violations under 5 days and ammonia violations", "ammonia but not COD")
    others = ("TSS violations under 30 days", "fewer than 30 days of TSS violations", "TSS violations under 30 days; total nitrogen violations under 90 days", "aeration energy below 4500 kWh/d", "no TSS violations over 30 days")
    for a, b in itertools.product(items, others):
        for body in (f"{a}; {b}", f"{b}; {a}"):
            q = shape.format(body)
            got = executed(q[0].upper() + q[1:])
            assert got is None or any(m.endswith("_SNH") for m, _, _ in got[0]), (q, got)


@pytest.mark.parametrize("words", ["ignoring ammonia", "excluding ammonia", "disregarding ammonia and COD", "not ammonia", "with no limit on ammonia", "regardless of ammonia", "ammonia does not matter",
                                   "we don't care about ammonia", "leave out ammonia", "ammonia is irrelevant", "with unlimited ammonia", "apart from ammonia", "show ammonia", "also list ammonia and COD",
                                   "what is the ammonia", "ammonia can be anything"])
def test_what_is_not_a_condition_beside_a_semicolon_gets_no_limit(words):
    for shape, b in itertools.product(("{b}; {x}. What scenario has the lowest OCI?", "{x}; {b}. What scenario has the lowest OCI?", "What scenario has the lowest OCI, {x}; {b}?",
                                       "What scenario has the lowest OCI with {b}; {x}?", "What scenario has the lowest OCI with {b}, {x}; COD violations under 5 days?"),
                                      ("TSS violations under 30 days", "fewer than 30 days of TSS violations")):
        got = executed(shape.format(b=b, x=words))
        assert got is None or not any(m.endswith("_SNH") for m, _, _ in got[0]), (shape.format(b=b, x=words), got)


@pytest.mark.parametrize("intro", [" under these constraints: ", ": ", ", and I also need ", " (", " - ", " with values of ", " bearing in mind ", " honouring ", " zorp ", ", minding the matter of ", " in view of "])
def test_a_list_is_never_passed_over_because_of_its_introduction(intro):
    """Also with words nothing here knows: what is not plainly left out, shown or ranked is limited or asked about."""
    for lead, body in itertools.product(("What scenario has the lowest OCI", "Which scenario has the lowest OCI", "Give me the lowest OCI", "Lowest OCI"),
                                        ("ammonia; TSS violations under 30 days", "ammonia; fewer than 30 days of TSS violations", "ammonia and COD; TSS violations under 30 days")):
        got = executed(lead + intro + body)
        assert got is None or got[0] >= BOTH_DAYS, (lead + intro + body, got)
    if intro in (" under these constraints: ", ": ", ", and I also need "):
        exact("What scenario has the lowest OCI" + intro + "ammonia; TSS violations under 30 days?", BOTH_DAYS)


def test_a_p95_limit_is_not_one_on_the_violations():
    assert executed("What scenario has the lowest OCI with p95 ammonia below 10 mg/L and ammonia; fewer than 5 days of TSS violations?") is None


@pytest.mark.parametrize("q", ["Ammonia is irrelevant; TSS violations under 30 days; lowest OCI", "Ammonia is already handled; which scenario has the lowest OCI with TSS violations under 30 days?",
                               "What scenario has the lowest OCI with TSS violations under 30 days; and what are its ammonia violations?"])
def test_a_plain_reason_to_pass_over_a_name_is_not_asked_about(q):
    exact(q, {("viol_days_TSS", "<", 30.0)})


def test_a_semicolon_still_ends_a_clause():
    lead = "What scenario has the lowest OCI with "
    exact(lead + "ammonia violations under 40 days; TSS violations under 30 days?", {("viol_days_SNH", "<", 40.0), ("viol_days_TSS", "<", 30.0)})
    exact(lead + "ammonia; TSS violations under 30 days; COD violations under 5 days?", BOTH_DAYS | {("viol_days_COD", "<", 5.0)})
    exact(lead + "aeration energy below 4500 kWh/d; ammonia violations under 40 days?", {("AE", "<", 4500.0), ("viol_days_SNH", "<", 40.0)})
    exact(lead + "ammonia violations under 40 days; show TSS violations", {("viol_days_SNH", "<", 40.0)})
    exact("What scenario has the lowest OCI; ammonia violations under 30 days?", {("viol_days_SNH", "<", 30.0)})
    exact("What scenario has the lowest ammonia violations; TSS violations under 30 days?", {("viol_days_TSS", "<", 30.0)}, goal="viol_days_SNH")


@pytest.mark.parametrize("q", ["ammonia; TSS violations under 30 days", "What scenario has the lowest OCI with ammonia; TSS violations under 30 days?"])
def test_a_semicolon_list_is_confirmed_and_computed_as_read(q):
    """The same limits in the reading, in what the person is asked to confirm, and in the request that is computed."""
    from _m2 import confirm, confirm_as_read, mem_orch
    store, orch = mem_orch()
    limit = lambda cs: {(c["metric"], c["operator"], float(c["value"])) for c in cs}  # noqa: E731
    aid = orch.create(q, review_before_run=True, no_cache=True)
    orch.run(aid)
    waiting = store.get(aid)
    assert waiting["state"] == "VALIDATED" and not waiting["outcome_json"]          # shown for confirmation, nothing computed yet
    assert limit(json.loads(waiting["interpreted_json"])["constraints"]) == limit(json.loads(waiting["request_json"])["constraints"]) == BOTH_DAYS
    if orch.scope(aid) is None:
        confirm(orch, aid)
    else:
        confirm_as_read(orch, aid)
    done = store.get(aid)
    assert done["state"] == "COMPLETED" and limit(json.loads(done["request_json"])["constraints"]) == BOTH_DAYS
    outcome = json.loads(done["outcome_json"])
    assert outcome["best"] == "S125" and set(outcome["feasible_set"]) == {"S125"}


# ------------------------------------------------------------------------------------------------ a pollutant set aside beside a comma list
TSS_ONLY = {("viol_days_TSS", "<", 30.0)}


@pytest.mark.parametrize("q", ["Which scenario has the lowest OCI, ignoring ammonia, TSS violations under 30 days?", "What scenario has the lowest OCI, ignoring ammonia, TSS violations under 30 days?",
                               "Ignore ammonia violations, TSS violations must be under 30 days. Which scenario has the lowest OCI?", "Lowest OCI, disregarding ammonia, TSS violations under 30 days",
                               "Lowest OCI, not ammonia, TSS violations under 30 days", "Lowest OCI, regardless of ammonia, TSS violations under 30 days", "Lowest OCI, ignoring ammonia but TSS violations under 30 days",
                               "Lowest OCI, ignoring ammonia, fewer than 30 days of TSS violations", "Which scenario has the lowest OCI with TSS violations under 30 days, ignoring ammonia?",
                               "Which scenario has the lowest OCI with fewer than 30 days of TSS violations, not ammonia?", "Which scenario has the lowest OCI with fewer than 30 days of TSS violations, ammonia does not matter?",
                               "Which scenario has the lowest OCI, ignoring ammonia (NH4), total suspended solids (TSS) violations under 30 days?"])
def test_an_ignored_pollutant_does_not_get_the_limit_after_the_comma(q):
    exact(q, TSS_ONLY)
    assert best(q) == "S075"


SET_ASIDE = ("ignoring {}", "excluding {}", "without {}", "apart from {}", "except for {}", "leaving out {}", "no limit on {}", "with no limit on {}", "with unlimited {}", "not counting {}", "we don't care about {}",
             "I'm not worried about {}", "don't limit {}", "never mind {}", "{} doesn't matter", "{} is irrelevant", "{} can be anything", "{} aside")


@pytest.mark.parametrize("words", SET_ASIDE)
def test_what_is_set_aside_beside_a_comma_never_gets_a_limit(words):
    for shape, b, name in itertools.product(("Which scenario has the lowest OCI, {x}, {b}?", "{x}, {b}. Which scenario has the lowest OCI?", "What scenario has the lowest OCI with {b}, {x}?",
                                             "What scenario has the lowest OCI with {b}, {x}, total nitrogen violations under 90 days?"),
                                            ("TSS violations under 30 days", "fewer than 30 days of TSS violations", "TSS violation events under 100", "mean TSS below 20 mg/L"),
                                            ("ammonia", "ammonia (NH4)") if words.startswith("{}") else ("ammonia", "ammonia violations", "ammonia and COD")):
        q = shape.format(x=words.format(name), b=b)
        got = executed(q[0].upper() + q[1:])
        assert got is None or not any(m.endswith(("_SNH", "_COD")) for m, _, _ in got[0]), (q, got)


def test_where_an_exclusion_ends_is_asked_when_the_words_do_not_say():
    for q in ("Lowest OCI, ignoring ammonia and TSS violations under 30 days", "Lowest OCI, ignoring ammonia or TSS violations under 30 days", "Lowest OCI, ignoring ammonia, COD, TSS violations under 30 days"):
        assert executed(q) is None, q
    exact("Lowest OCI, ignoring ammonia, TSS and COD violations under 30 days", TSS_ONLY | {("viol_days_COD", "<", 30.0)})


@pytest.mark.parametrize("q, op, ids", [("Which scenario has the lowest OCI, with ammonia, TSS violations under 30 days?", "<", None), ("Lowest OCI with ammonia and TSS violations under 30 days", "<", None),
                                        ("Lowest OCI excluding S075, ammonia and TSS violations under 30 days", "<", ("S100", "S125")), ("Lowest OCI, ignoring COD, with ammonia and TSS violations under 30 days", "<", None),
                                        ("Lowest OCI with ammonia, TSS violations under 30 days, COD does not matter", "<", None), ("Do not ignore ammonia, TSS violations under 30 days. Which scenario has the lowest OCI?", "<", None),
                                        ("Lowest OCI with no more than 30 days of ammonia, TSS violations", "<=", None), ("Lowest OCI without exceeding 30 days of ammonia and TSS violations", "<=", None),
                                        ("Do not let ammonia and TSS violations exceed 30 days. Which scenario has the lowest OCI?", "<=", None), ("Lowest OCI, ammonia and TSS violations must not exceed 30 days", "<=", None)])
def test_a_genuine_list_still_shares_its_limit(q, op, ids):
    exact(q, {("viol_days_SNH", op, 30.0), ("viol_days_TSS", op, 30.0)}, ids=ids)
    assert best(q) == "S125"


def test_a_limit_of_its_own_is_not_an_exclusion():
    exact("Lowest OCI without ammonia violations over 30 days", {("viol_days_SNH", "<=", 30.0)})


@pytest.mark.parametrize("q", ["Which scenario has the lowest OCI, ignoring ammonia, TSS violations under 30 days?", "What scenario has the lowest OCI, ignoring ammonia, TSS violations under 30 days?"])
def test_an_ignored_pollutant_stays_out_through_confirmation_and_result(q):
    from _m2 import confirm, confirm_as_read, mem_orch
    store, orch = mem_orch()
    limit = lambda cs: {(c["metric"], c["operator"], float(c["value"])) for c in cs}  # noqa: E731
    aid = orch.create(q, review_before_run=True, no_cache=True)
    orch.run(aid)
    waiting = store.get(aid)
    assert waiting["state"] == "VALIDATED" and not waiting["outcome_json"]
    assert limit(json.loads(waiting["interpreted_json"])["constraints"]) == limit(json.loads(waiting["request_json"])["constraints"]) == TSS_ONLY
    if orch.scope(aid) is None:
        confirm(orch, aid)
    else:
        confirm_as_read(orch, aid)
    done = store.get(aid)
    assert done["state"] == "COMPLETED" and limit(json.loads(done["request_json"])["constraints"]) == TSS_ONLY
    assert json.loads(done["outcome_json"])["best"] == "S075"
