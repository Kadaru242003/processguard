"""Regressions for the final review of Dec 21, 2026: a quantity of scenarios never turns into "all of them", and every
registered unit is accepted beside its own values and nowhere else. Truth is computed from the stored values."""
import copy
import hashlib
import itertools
import json
import re
import unittest

from _support import ROOT, catalog
from test_redteam import IDS, Sentences

from processguard import binding, passfail, verifier
from processguard.analysis import run_analysis
from processguard.explain import UNSUPPORTED_WORDS, explain_payload, template_explanation
from processguard.metrics import METRICS
from processguard.request import AnalysisRequest, Constraint, Objective, Unsupported
from processguard.verifier import _scen, verify

WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen twenty").split() + ["twenty-one", "ninety-nine", "one hundred", "one hundred and three", "two thousand"]
NUMBERS = [(w, n) for n, w in enumerate(WORDS[:21])] + list(zip(WORDS[21:], (21, 99, 100, 103, 2000))) + \
          [(str(n), n) for n in (*range(0, 14), 20, 21, 100, 103)] + [("2,000", 2000)]
COMPARE = (("", lambda k, n: k == n), ("exactly ", lambda k, n: k == n), ("only ", lambda k, n: k == n),
           ("at least ", lambda k, n: k >= n), ("no fewer than ", lambda k, n: k >= n), ("at most ", lambda k, n: k <= n),
           ("no more than ", lambda k, n: k <= n), ("up to ", lambda k, n: k <= n), ("more than ", lambda k, n: k > n),
           ("fewer than ", lambda k, n: k < n), ("less than ", lambda k, n: k < n))
#: amounts that are not a number, and numbers said in a way that is not one amount: refused whatever the results are
UNREADABLE = ("An unknown number of scenarios", "A number of scenarios", "A handful of scenarios", "A couple of scenarios",
              "A dozen scenarios", "Dozens of scenarios", "A pair of scenarios", "Half of the scenarios", "A third of the scenarios",
              "One third of the scenarios", "Two thirds of the scenarios", "A quarter of all scenarios", "A majority share of scenarios",
              "33% of scenarios", "Fifty percent of the scenarios", "1/3 of the scenarios", "2.5 scenarios", "2-3 scenarios",
              "Two or three scenarios", "Two to three scenarios", "One, two or three scenarios", "Not two scenarios",
              "Not exactly two scenarios", "Not only two scenarios", "Almost two scenarios", "About three scenarios",
              "Roughly three scenarios", "Nearly three scenarios", "Almost all scenarios", "Nearly every scenario",
              "Hardly any scenario", "Practically no scenario", "As many as three scenarios", "Several scenarios", "Many scenarios",
              "Some scenarios", "Few scenarios", "Various scenarios", "Numerous scenarios", "Countless scenarios", "N scenarios",
              "Umpteen scenarios", "Enough scenarios", "An unspecified set of scenarios", "Three million scenarios",
              "A subset of scenarios", "A lot of scenarios", "Another scenario", "A scenario", "Additional scenarios",
              "1 of 4 scenarios", "Two of nine scenarios", "Nine of three scenarios", "3 of 2 scenarios", "One in five scenarios",
              "All nine scenarios", "All eight of the scenarios", "Each of the four scenarios", "None of the nine scenarios",
              "None of the two scenarios", "All 9 scenarios", "All two scenarios")


class Quantities(Sentences):
    LIMITS = (360.0, 40.0, 0.0)          # ammonia limits (days) that all, two and none of the three scenarios meet

    def analysed(self):
        for days in self.LIMITS:
            self.analyse(constraints=(Constraint("viol_days_SNH", "<=", days),), objective=Objective("OCI"))
            rows = [c for c in self.a.claims if c.type == "constraint_result"]
            self.refs = [c.claim_id for c in rows]
            yield days, sum(c.constraint["pass"] for c in rows)

    def reads(self, text):
        return passfail.problem(text, self.a.claims, self.a.request.constraints, IDS, _scen(), []) is None

    def accepted(self, text):
        e = copy.deepcopy(self.base)
        e["sections"][-1]["segments"].append({"text": text, "claim_refs": self.refs})
        return not verify(e, self.a.claims, self.a.outcome, self.a.request, self.cat).codes

    def test_the_reviewers_sentences(self):
        S = {"Nine scenarios meet the ammonia limit.": lambda k: k == 9, "9 scenarios meet the ammonia limit.": lambda k: k == 9,
             "Exactly nine scenarios pass.": lambda k: k == 9, "Zero scenarios pass.": lambda k: k == 0,
             "1 of 3 scenarios passes.": lambda k: k == 1, "At least 9 scenarios satisfy the condition.": lambda k: k >= 9,
             "An unknown number of scenarios satisfies the condition.": lambda k: False}
        for days, k in self.analysed():
            for s, true in S.items():
                with self.subTest(limit=days, text=s):
                    self.assertEqual(self.reads(s), true(k))
                    if not true(k):
                        self.assertFalse(self.accepted(s))

    def test_every_number_and_comparison(self):
        seen = set()
        for days, k in self.analysed():
            seen.add(k)
            for (word, n), (how, true) in itertools.product(NUMBERS, COMPARE):
                for t in (f"{how}{word} scenarios meet the ammonia limit.", f"{how}{word} of the scenarios pass.", f"{how}{word} pass.",
                          f"The ammonia limit is met by {how}{word} scenarios.", f"{how}{word} of the three scenarios pass."):
                    t = t[0].upper() + t[1:]
                    with self.subTest(limit=days, text=t):
                        self.assertEqual(self.reads(t), true(k, n))
                for t in (f"{how}{word} scenarios fail the ammonia limit.", f"{how}{word} scenarios do not meet the ammonia limit."):
                    t = t[0].upper() + t[1:]
                    with self.subTest(limit=days, text=t):
                        self.assertEqual(self.reads(t), true(3 - k, n))
        self.assertEqual(seen, {0, 2, 3})

    def test_a_quantity_that_cannot_be_read_is_refused(self):
        for days, k in self.analysed():
            for q in UNREADABLE:
                low = q[0].lower() + q[1:]
                for t in (f"{q} meet the ammonia limit.", f"{q} fail the ammonia limit.", f"The ammonia limit is met by {low}.",
                          f"{q} that meet the ammonia limit are tied.", f"S100 was tested, and {low} pass."):
                    with self.subTest(limit=days, text=t):
                        self.assertFalse(self.reads(t))
                        self.assertFalse(self.accepted(t))

    def test_a_number_is_not_replaced_by_the_scenarios_named_before(self):
        for days, k in self.analysed():
            for (w, n), seen in itertools.product((("one", 1), ("two", 2), ("three", 3), ("nine", 9)), (["S100"], ["S100", "S125"], ["S075"])):
                for t in (f"Only {w} scenarios meet the ammonia limit.", f"{w.capitalize()} scenarios meet the ammonia limit."):
                    with self.subTest(limit=days, text=t, before=seen):
                        got = passfail.problem(t, self.a.claims, self.a.request.constraints, IDS, _scen(), seen) is None
                        self.assertEqual(got, k == n)

    def test_all_but_and_one_of(self):
        for days, k in self.analysed():
            for w, n in (("one", 1), ("two", 2), ("three", 3), ("nine", 9)):
                with self.subTest(limit=days, n=n):
                    self.assertEqual(self.reads(f"All but {w} scenarios pass."), k == 3 - n)
                    self.assertEqual(self.reads(f"S100 is one of the {w} scenarios that pass."), k == n)

    def test_plain_statements_still_go_through(self):
        for days, k in self.analysed():
            for t, true in (("The scenarios meet the ammonia limit.", k == 3),
                            ("All three scenarios meet the ammonia limit.", k == 3), ("Two scenarios meet the ammonia limit.", k == 2),
                            ("No scenario meets the ammonia limit.", k == 0), ("None of the three scenarios meets the ammonia limit.", k == 0)):
                with self.subTest(limit=days, text=t):
                    self.assertEqual(self.accepted(t), true)
            # with nobody named, this is about the scenarios named last, or about all of them when none was
            self.assertEqual(self.reads("The ammonia limit is met."), k == 3)

    def test_a_number_of_limits(self):
        self.analyse(constraints=(Constraint("viol_days_SNH", "<=", 40.0), Constraint("viol_days_Ntot", "<=", 360.0)),
                     objective=Objective("OCI"))
        self.refs = [c.claim_id for c in self.a.claims if c.type == "constraint_result"]
        for t in ("S100 meets both limits.", "S100 meets all two limits.", "S100 meets the two limits.", "S075 meets one limit."):
            self.assertTrue(self.reads(t), t)
        for t in ("S100 meets all four limits.", "S100 meets nine limits.", "S100 meets 9 limits.", "S100 meets all three limits.",
                  "S100 meets fewer than two limits.", "S100 meets one or two limits.", "S075 fails several limits.",
                  "S075 meets both limits."):
            self.assertFalse(self.reads(t), t)
            self.assertFalse(self.accepted(t), t)

    def test_a_count_when_no_limit_was_set(self):
        self.analyse(comparison_requested=True)
        self.refs = []
        for t in ("Nine scenarios pass.", "Two scenarios are feasible.", "An unknown number of scenarios is feasible."):
            self.assertFalse(self.reads(t), t)


class Units(Sentences):
    UNITS = {"MP": "kg CH4/d", "SP": "kg TSS/d", "EC": "kg COD/d"}
    WRONG = ("kg", "kg/d", "kg PU/d", "kg BOD5/d", "kg N/d", "g/d", "t/d", "tonnes", "tonnes/d", "kWh/d", "MWh/d", "m3/d", "days", "d", "%",
             "percent", "events", "g/m3", "mg/L", "hours", "times")

    def setUp(self):
        super().setUp()
        self.analyse(extra_metrics=(*self.UNITS, "HE", "EQI", "OCI", "AE"), comparison_requested=True)
        self.v = {c.metric_id: "{{%s}}" % c.claim_id for c in self.a.claims if c.type == "metric_value" and c.scenario_id == "S075"}

    def texts(self, m, unit):
        return (f"For S075 the {METRICS[m].label} is {self.v[m]} {unit}.", f"S075 has {self.v[m]} {unit} of {m}.")

    def test_the_registry_says_what_this_test_says(self):
        self.assertEqual({m: METRICS[m].unit for m in self.UNITS}, self.UNITS)

    def test_correct_units_pass_the_whole_verifier(self):
        for m, u in self.UNITS.items():
            for w in (u, u.replace("/d", "/day"), u.replace("/d", " per day"), u.upper().replace("KG", "kg").replace("/D", "/d")):
                self.check(True, f"For S075 the {METRICS[m].label} is {self.v[m]} {w}.")

    def test_wrong_units_are_refused(self):
        for m, own in self.UNITS.items():
            for u in (*self.WRONG, *(x for x in self.UNITS.values() if x != own), own.removesuffix("/d"), own.replace("/d", "/h"), own.replace("/d", "/year"),
                      own.replace("kg", "g"), own.replace("kg", "t")):
                for t in self.texts(m, u):
                    self.check(False, t)

    def test_every_registered_unit_is_understood(self):
        """The unit pattern reads each registered unit whole, so a unit added to METRICS cannot be refused by accident."""
        for m in METRICS.values():
            if not m.unit:
                continue
            with self.subTest(metric=m.id, unit=m.unit):
                got = binding._UNIT_WORD.match(f" {m.unit}.")
                self.assertIsNotNone(got)
                self.assertEqual(got.group(1), m.unit)
                self.assertRegex(got.group(1), re.compile(rf"^(?:{binding._UNITS.get(m.unit, re.escape(m.unit))})$", re.I))
                for other in {x.unit for x in METRICS.values()} - {m.unit, ""}:
                    self.assertIsNone(re.fullmatch(binding._UNITS.get(m.unit, re.escape(m.unit)), other, re.I))

    def test_units_supported_before(self):
        rx = {"d": ("d", "day", "days"), "kWh/d": ("kWh/d", "kWh", "kWh per day"), "%": ("%", "percent", "per cent"), "g/m3": ("g/m3", "mg/L"),
              "kg PU/d": ("kg PU/d",), "events": ("events",)}
        for unit, forms in rx.items():
            for w in forms:
                with self.subTest(unit=unit, written=w):
                    self.assertEqual(binding._UNIT_WORD.match(f" {w} ").group(1), w)
                    self.assertTrue(re.fullmatch(binding._UNITS.get(unit, re.escape(unit)), w, re.I))


class FixedExplanations(unittest.TestCase):
    def test_they_pass_the_verifier_for_every_kind_of_request(self):
        """The fixed text is what stands in for a refused explanation, so the verifier must never refuse it."""
        cat, goals = catalog(), (None, "EQI", "OCI", "AE")
        limits = ((), (("viol_days_SNH", 360.0),), (("viol_days_SNH", 40.0),), (("viol_days_SNH", 0.0),),
                  (("viol_days_SNH", 40.0), ("viol_days_Ntot", 20.0)), (("viol_days_TSS", 1.5), ("viol_days_SNH", 1.0)))
        topics = tuple(Unsupported(code, "x") for code in UNSUPPORTED_WORDS)
        self.assertEqual(UNSUPPORTED_WORDS["OPTIMIZATION"], verifier.OPTIMUM_TOPIC)
        for lim, goal, cfg, more in itertools.product(limits, goals, ("ref_1min", "pkg_15min"), ("", "order", "topics")):
            if not lim and goal is None or more == "order" and len(lim) < 2:
                continue
            req = AnalysisRequest(constraints=tuple(Constraint(m, "<=", v) for m, v in lim), config_id=cfg,
                                  objective=Objective(goal) if goal else None, unsupported=topics if more == "topics" else (),
                                  priority_order=tuple(m for m, _ in lim) if more == "order" else ())
            a = run_analysis(cat, req)
            e = template_explanation(explain_payload(cat, a.request, a.outcome, a.claims, 1, []))
            with self.subTest(limits=lim, goal=goal, config=cfg, more=more):
                self.assertEqual(verify(e, a.claims, a.outcome, a.request, cat).codes, [])


class RedTeamRecord(unittest.TestCase):
    def test_the_recorded_counts_belong_to_these_scripts(self):
        d = ROOT / "tools" / "redteam"
        rec = json.loads((d / "recorded.json").read_text())
        self.assertEqual({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.glob("*.py") if p.name != "run_all.py"}, rec["scripts"])


del Sentences       # imported as a base only


if __name__ == "__main__":
    unittest.main()
