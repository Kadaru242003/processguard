"""The template explanation passes the verifier it is checked with (audit of Dec 24, finding 21).

On 37ec0c4, 552 of 5542 requests tried got a template explanation that the unchanged verifier refused: limits on a share of time, limits on BOD5 (its
name was written "bod"), two counts of one pollutant's violations, and a 95th percentile beside another limit on the same pollutant. The template was corrected; processguard/verifier.py was not touched."""
from __future__ import annotations

import itertools

import pytest

from _support import catalog
from processguard.analysis import run_analysis
from processguard.explain import explain_payload, prose_label, template_explanation
from processguard.metrics import METRICS
from processguard.request import AnalysisRequest, ClauseNote, Constraint, Objective
from processguard.verifier import verify

CAT = catalog()
LIMITED = [m for m in METRICS if METRICS[m].direction]


def values(m):
    return sorted(CAT.value(s, "ref_1min", m).value for s in CAT.scenarios)


def refused(limits, goal=None, clauses=()):
    req = AnalysisRequest(constraints=tuple(Constraint(*x) for x in limits), objective=Objective(goal, "minimize") if goal else None, clauses=clauses,
                          text="q", comparison_requested=True).validated(CAT)
    res = run_analysis(CAT, req)
    rep = verify(template_explanation(explain_payload(CAT, req, res.outcome, res.claims)), res.claims, res.outcome, req, CAT)
    return [] if rep.status == "pass" else [(limits, goal, f["message"]) for c in rep.checks for f in c["failures"]]


@pytest.mark.parametrize("m", LIMITED)
def test_one_limit_on_every_quantity(m):
    v = values(m)
    bad = []
    for t, op, goal in itertools.product((v[0] * 1.0001 + .001, (v[1] + v[2]) / 2, v[2] * 1.2 + .001), ("<", ">="), (None, "OCI", m)):
        if t <= {"%": 100, "d": 363.98}.get(METRICS[m].unit, t):        # a limit outside its range is refused as a request
            bad += refused([(m, op, t)], goal) + refused([(m, op, t)], goal, (ClauseNote("at night", "excluded", "your decision", ""),))
    assert not bad, bad[:3]


@pytest.mark.parametrize("comp", ("SNH", "Ntot", "TSS", "COD", "BOD5"))
def test_two_limits_that_share_a_pollutant_or_a_kind(comp):
    mine = [m for m in LIMITED if m.endswith("_" + comp)]
    bad = []
    for a, b in [*itertools.combinations(mine, 2), *((m, other) for m in mine for other in ("OCI", "EQI", "viol_days_TSS") if m != other)]:
        for ta, tb in (((values(a)[1] + values(a)[2]) / 2, (values(b)[0] + values(b)[1]) / 2), (values(a)[0] * 1.0001 + .001, values(b)[2] * 1.0001)):
            if min(ta, tb) > 0:
                bad += refused([(a, "<", ta), (b, "<", tb)], "OCI")
    assert not bad, bad[:3]


def test_the_name_of_a_quantity_keeps_its_digit():
    assert {prose_label(m) for m in METRICS if m.endswith("BOD5")} and all("BOD5" in prose_label(m) for m in METRICS if m.endswith("BOD5"))


@pytest.mark.parametrize("other", ("fw_mean_SNO", "fw_mean_TKN"))
def test_a_pollutant_the_verifier_has_no_name_for(other):
    v, bad = values(other), []
    for m in LIMITED:
        for t, u in itertools.product((v[0] * 1.0001, (v[0] + v[1]) / 2, v[2] * 1.0001), (values(m)[0] * 1.0001 + .001, (values(m)[1] + values(m)[2]) / 2)):
            if m != other and u <= {"%": 100, "d": 363.98}.get(METRICS[m].unit, u):
                bad += refused([(m, "<", u), (other, "<", t)], "OCI")
    assert not bad, bad[:3]
