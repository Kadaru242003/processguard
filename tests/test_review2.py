"""Regressions for the second independent review of the intent changes (Dec 21, 2026).

Each class is one reported weakness, reproduced on e297363 before it was fixed. The cases in tests/data/review2_cases.json
hold both sides: what must be refused or asked about, and the legitimate questions and correct sentences that must still
go through. An answer that refuses everything fails here too.
"""
import itertools
import json
import unittest

import _m2
from _m2 import answer, confirm_as_read  # noqa: E402
from _support import ROOT, catalog

from processguard import clauses, completeness
from processguard.analysis import run_analysis
from processguard.explain import explain_payload, template_explanation
from processguard.interpret import grammar_interpret
from processguard.metrics import METRICS
from processguard.request import AnalysisRequest, ClauseNote, Constraint, Objective, RequestValidationError
from processguard.verifier import verify

CASES = json.loads((ROOT / "tests" / "data" / "review2_cases.json").read_text())
COLOUR = "the effluent colour stays clear"
LEFT_OUT = (ClauseNote(COLOUR, "excluded", "your decision", ""),)
OUT = {"action": "exclude"}


def both(name):
    return CASES[name + "_first"] + CASES[name + "_second"]


class Explained(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()

    def run_(self, **k):
        return run_analysis(self.cat, AnalysisRequest(**k))

    def template(self, a):
        return template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, []))

    def codes(self, a, text, refs=()):
        e = self.template(a)
        e["sections"][-1]["segments"].append({"text": text, "claim_refs": list(refs)})
        return verify(e, a.claims, a.outcome, a.request, self.cat).codes


class GoalStanding(Explained):
    """P0: a sentence that puts the wrong scenario in front passed when its wording was not in a list."""

    def setUp(self):
        self.eqi = self.run_(objective=Objective("EQI"), comparison_requested=True)

    def test_wrong_standings_are_refused_however_they_are_worded(self):
        for t in both("wrong_standing"):
            with self.subTest(text=t):
                self.assertTrue(self.codes(self.eqi, t))

    def test_correct_standings_pass(self):
        for t in both("right_standing"):
            with self.subTest(text=t):
                self.assertEqual(self.codes(self.eqi, t) != [], t in CASES["known_refused_right"])

    def test_words_nobody_has_listed_are_refused(self):
        for w in ("zorbs", "outshines", "glows", "reigns", "is king", "steals the show"):
            for s in ("S075", "S125"):
                self.assertTrue(self.codes(self.eqi, f"{s} {w} on EQI."), w)

    def test_every_accepted_standing_agrees_with_the_computed_values(self):
        """The oracle is the stored values, not the wording: each relation, each pair of scenarios, each goal."""
        ids = ("S075", "S100", "S125")
        ahead = ("{a} ranks ahead of {b} on the goal", "{a} has the edge over {b} in the ranking", "{b} trails {a} in the ranking",
                 "{b} is beaten by {a} in the ranking", "The ranking favours {a} over {b}", "{b} ranks below {a}")
        first = ("{a} ranks best", "{a} leads the ranking", "{a} wins", "The best scenario is {a}", "First place goes to {a}")
        n = 0
        for goal in ("EQI", "OCI", "AE", "PE", "viol_days_SNH", "viol_days_Ntot", "viol_days_TSS", "fw_mean_SNH"):
            a = self.run_(objective=Objective(goal), comparison_requested=True)
            rk = next(c for c in a.claims if c.type == "ranking" and c.metric_id == goal)
            v = {s: self.cat.value(s, "ref_1min", goal).value for s in ids}
            tied = set() if rk.detail["best_is_material"] else {rk.value, *rk.detail["tied_with_best"]}
            for x, y in itertools.permutations(ids, 2):
                true = v[x] < v[y] and not {x, y} <= tied
                for t in ahead:
                    n += 1
                    with self.subTest(goal=goal, text=t.format(a=x, b=y)):
                        self.assertEqual(self.codes(a, t.format(a=x, b=y) + ".") == [], true)
            for x in ids:
                for t in first:
                    n += 1
                    with self.subTest(goal=goal, text=t.format(a=x)):
                        self.assertEqual(self.codes(a, t.format(a=x) + ".") == [], x == rk.value and not tied)
        self.assertEqual(n, 408)

    def test_a_pronoun_carries_the_scenario_it_stands_for(self):
        self.assertTrue(self.codes(self.eqi, "S075 is listed in the table. It has the edge on EQI."))
        self.assertEqual(self.codes(self.eqi, "S100 is listed in the table. It has the edge on EQI."), [])

    def test_the_templates_still_pass(self):
        limits = [(), (Constraint("viol_days_SNH", "<=", 10.0),), (Constraint("viol_days_SNH", "<=", 0.5),),
                  (Constraint("viol_days_Ntot", "<=", 100.0), Constraint("viol_days_SNH", "<=", 50.0))]
        goals = [None] + [m for m in METRICS if METRICS[m].direction is not None]
        for g, c, s, x in itertools.product(goals, limits, (None, ("S075", "S125")), ((), LEFT_OUT)):
            a = self.run_(objective=Objective(g) if g else None, constraints=c, scenario_ids=s, clauses=x,
                          comparison_requested=not c)
            self.assertEqual(verify(self.template(a), a.claims, a.outcome, a.request, self.cat).codes, [], (g, c, s, x))


class PartialAnswers(Explained):
    """P0: any sentence holding "part" or "partial" counted as a disclosure, so it could claim everything."""

    def scopes(self, clauses_=LEFT_OUT):
        n = (Constraint("viol_days_Ntot", "<=", 200.0),)
        for k in ({"constraints": n}, {"constraints": n, "objective": Objective("EQI")},
                  {"objective": Objective("EQI"), "comparison_requested": True}):
            a = self.run_(clauses=clauses_, **k)
            yield a, [c.claim_id for c in a.claims if c.type == "constraint_result" and c.scenario_id == "S100"]

    def test_overstatements_are_refused(self):
        for a, refs in self.scopes():
            for t in CASES["overstated_partial"]:
                with self.subTest(goal=bool(a.request.objective), text=t):
                    self.assertTrue(self.codes(a, t, refs))

    def test_honest_disclosures_pass(self):
        for a, refs in self.scopes():
            for t in CASES["honest_partial"]:
                if refs or "S100" not in t:
                    with self.subTest(goal=bool(a.request.objective), text=t):
                        self.assertEqual(self.codes(a, t, refs), [])

    def test_the_headline_names_what_was_left_out(self):
        for a, _ in self.scopes():
            self.assertTrue(a.outcome.headline.startswith(f'Partial answer: "{COLOUR}" was left out by your choice and not '
                                                          "checked, so this does not answer the whole question."))
        two = LEFT_OUT + (ClauseNote("no foam", "excluded", "your decision", ""),)
        a, _ = next(self.scopes(two))
        self.assertIn(f'"{COLOUR}" and "no foam" were left out', a.outcome.headline)

    def test_the_left_out_words_are_not_sent_to_the_model(self):
        a, _ = next(self.scopes())
        self.assertNotIn("colour", json.dumps(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, [])))

    def test_a_left_out_limit_on_a_known_quantity_is_not_said_to_be_met(self):
        for a, refs in self.scopes((ClauseNote("TSS violations must not exceed 1 day", "excluded", "your decision", ""),)):
            for t in ("S100 satisfies the TSS limit.", "The TSS limit is met."):
                self.assertTrue(self.codes(a, t, refs), t)

    def test_a_pass_statement_must_cite_the_limit_it_names(self):
        a = self.run_(constraints=(Constraint("viol_days_Ntot", "<=", 200.0), Constraint("viol_days_TSS", "<=", 0.5)))
        by = {(c.scenario_id, a.request.constraints[c.constraint["index"]].metric): c.claim_id
              for c in a.claims if c.type == "constraint_result"}
        self.assertTrue(self.codes(a, "S100 satisfies the TSS limit.", [by["S100", "viol_days_Ntot"]]))
        self.assertEqual(self.codes(a, "S100 satisfies the total nitrogen limit.", [by["S100", "viol_days_Ntot"]]), [])


class Flow(unittest.TestCase):
    def ask(self, q, form=None, reader=None):
        self.store, self.orch = _m2.mem_orch()
        if reader is not None:
            self.orch._interpret_call = lambda *a, **k: json.loads(json.dumps(reader))
        aid = self.orch.create(q, form, review_before_run=False)
        self.orch.run(aid)
        confirm_as_read(self.orch, aid)
        return aid

    def interp(self, aid):
        return json.loads(self.store.get(aid)["interpreted_json"])

    def request(self, aid):
        r = json.loads(self.store.get(aid)["request_json"])
        return ({(c["metric"], c["value"]) for c in r["constraints"]}, r["objective"] and r["objective"]["metric"],
                r["scenario_ids"], r["config_id"])

    def items(self, aid):
        return {i["text"]: i for i in clauses.ledger(self.interp(aid))}

    def form(self, aid, **f):
        return answer(self.orch, aid, {"form": f})


class SeparateEntries(Flow):
    """P1: every scenario reference shared one entry, and so did every criterion."""

    def test_each_scenario_reference_has_its_own_entry(self):
        for q, refs in (("Compare run seven and case nine with S100.", ["run seven", "case nine"]),
                        ("Compare scenario B, the low-air case and S100 on EQI.", ["scenario B", "the low-air case"]),
                        ("Compare Q115, R300 and S100 on EQI.", ["Q115", "R300"])):
            with self.subTest(question=q):
                aid = self.ask(q)
                self.assertEqual(list(self.items(aid)), refs)
                self.assertEqual(self.form(aid, config_id="ref_1min"), "AWAITING_CLARIFICATION")
                self.assertEqual(self.form(aid, scenario_ids=["S075", "S100"]), "COMPLETED")
                report = self.store.get(aid)["deterministic_report_md"]
                for r in refs:
                    self.assertIn(f'"{r}": you chose the scenarios', report)

    def test_one_goal_does_not_settle_two_criteria(self):
        for q, parts in (("Compare S075 and S100: which is gentler on fish and which is nicer to operate?",
                          ["which is gentler on fish", "which is nicer to operate"]),
                         ("Compare the scenarios and pick the kindest to the climate and the easiest on the operators.",
                          ["pick the kindest to the climate", "the easiest on the operators"])):
            with self.subTest(question=q):
                aid = self.ask(q)
                self.assertEqual(list(self.items(aid)), parts)
                self.assertEqual(self.form(aid, objective="EQI"), "AWAITING_CLARIFICATION")
                ids = [self.items(aid)[p]["id"] for p in parts]
                self.assertEqual(self.form(aid, clauses={ids[0]: {"action": "goal", "metric": "EQI"}}), "AWAITING_CLARIFICATION")
                self.assertEqual(self.form(aid, clauses={ids[1]: OUT}), "COMPLETED")
                self.assertIn(f'"{parts[1]}" was left out', json.loads(self.store.get(aid)["outcome_json"])["headline"])

    def test_one_goal_settles_one_criterion(self):
        aid = self.ask("Which scenario is the greenest?")
        self.assertEqual(self.form(aid, objective="EQI"), "COMPLETED")      # e297363 asked again

    def test_register_never_merges_different_words(self):
        t = "Rank by labour hours, then rank by carbon footprint."
        for kind in ("mention", "scenarios", "clause"):
            items = []
            for w in ("labour hours", "carbon footprint", "labour hours"):
                clauses.register(items, t, kind, t.find(w), t.find(w) + len(w))
            self.assertEqual([i["text"] for i in items], ["labour hours", "carbon footprint"], kind)


class ReaderReplaced(Flow):
    """P1: when the grammar replaced an unusable reading, what the user had decided went with it."""
    Q = "Keep total nitrogen violations below 200 days and keep ammonia violations low provided " + COLOUR + "."

    def decided(self):
        aid = self.ask(self.Q)
        self.form(aid, config_id="pkg_1min", scenario_ids=["S100", "S125"], clauses={self.items(aid)[COLOUR]["id"]: OUT},
                  constraints=[{"metric": "viol_days_TSS", "operator": "<=", "value": 5}])
        return aid

    def test_decisions_survive_the_fallback(self):
        aid = self.decided()
        i = self.interp(aid)        # a reading that cannot be validated, as an unusable model answer leaves it
        i["constraints"] = [c for c in i["constraints"] if c.get("origin") == "form"]
        i["clarifications"] = [{"field": "form", "question": "x", "options": [], "failures": [{"code": "X"}]}]
        self.store.update_analysis(aid, interpreted_json=json.dumps(i))
        self.assertEqual(self.form(aid, objective="EQI"), "AWAITING_CLARIFICATION")
        self.assertEqual(self.items(aid)[COLOUR]["status"], "excluded")
        self.assertEqual(answer(self.orch, aid, {"0": 40}), "COMPLETED")
        self.assertEqual(self.request(aid), ({("viol_days_Ntot", 200.0), ("viol_days_TSS", 5.0), ("viol_days_SNH", 40.0)},
                                             "EQI", ["S100", "S125"], "pkg_1min"))
        self.assertIn(COLOUR, json.loads(self.store.get(aid)["outcome_json"])["headline"])

    def test_a_typed_builder_request_survives_an_unusable_reader(self):
        q = "Keep total nitrogen violations below 200 days."     # e297363 ran this without the limit, scenarios and routing
        bad = {**grammar_interpret(q), "constraints": [{"metric": "viol_days_Ntot", "operator": "<=", "value": 9999,
                                                        "unit": "d", "source_span": "below 200 days"}]}
        aid = self.ask(q, {"config_id": "pkg_15min", "scenario_ids": ["S100", "S125"],
                           "constraints": [{"metric": "viol_days_TSS", "operator": "<=", "value": 5}]}, bad)
        self.assertTrue(self.interp(aid)["clarifications"][0]["failures"])
        self.assertEqual(self.form(aid, priority_order=[]), "COMPLETED")
        self.assertEqual(self.request(aid), ({("viol_days_Ntot", 200.0), ("viol_days_TSS", 5.0)}, None, ["S100", "S125"],
                                             "pkg_15min"))

    def test_a_value_that_cannot_be_used_changes_nothing(self):
        aid = self.decided()
        before = self.interp(aid)
        with self.assertRaises(RequestValidationError):
            answer(self.orch, aid, {"0": 9999})
        self.assertEqual(self.interp(aid), before)

    def test_the_new_reading_does_not_bring_back_a_part_that_was_left_out(self):
        q = "Keep ammonia violations under 50 days or total nitrogen violations under 30 days."
        aid = self.ask(q)
        (item,) = clauses.open_items(self.interp(aid))
        old = clauses.apply_form(self.interp(aid), {"objective": "EQI", "clauses": {item["id"]: OUT}}, q)
        new = clauses.rebase(old, grammar_interpret(q), q)
        self.assertEqual((new["constraints"], new["objective"]["metric"]), ([], "EQI"))

    def test_a_limit_set_in_the_builder_answers_the_question_about_it(self):
        aid = self.decided()
        self.assertEqual(self.form(aid, constraints=[{"metric": "viol_days_SNH", "operator": "<=", "value": 20}]), "COMPLETED")


class UnreadParts(Flow):
    """P1: a condition with no cue word ("... and effluent colour is clear") was dropped and the rest was answered."""

    def test_no_unread_part_is_dropped(self):
        for q, word in both("unread"):
            with self.subTest(question=q):
                aid = self.ask(q)
                state = self.store.get(aid)["state"]
                self.assertIn(state, ("AWAITING_CLARIFICATION", "REJECTED_UNSUPPORTED"))
                if state == "AWAITING_CLARIFICATION":
                    asked = " ".join(c["question"] for c in self.interp(aid)["clarifications"])
                    self.assertIn(word, asked)

    def test_odour_is_declined_by_name(self):
        aid = self.ask("Keep ammonia violations under 10 days and no odour is present.")
        self.assertEqual(self.store.get(aid)["state"], "REJECTED_UNSUPPORTED")
        self.assertIn("odour", self.store.get(aid)["deterministic_report_md"])

    def test_legitimate_questions_run_without_a_question(self):
        for q in both("legitimate"):
            with self.subTest(question=q):
                done = self.store_state(q) == "COMPLETED"
                # Dec 22: these two used to "run" with a part dropped and not mentioned: the first named the scenario with 342
                # violation days, the second only the EQI winner. Both are asked about now (tests/test_unused_quantities.py)
                asked = q in ("Which scenario meets an ammonia limit of 40 violation days with the least aeration energy?",
                              "Which scenario has the lowest EQI and which has the lowest OCI?")
                self.assertEqual(done, not asked and q not in CASES["known_needless_questions"])

    def store_state(self, q):
        aid = self.ask(q)
        return self.store.get(aid)["state"]

    def test_an_exclusion_keeps_its_own_words(self):
        q = "Keep ammonia violations under 10 days without foam."
        self.assertEqual(completeness.unaccounted_clauses(q, grammar_interpret(q)), ["without foam"])

    def test_a_reader_that_quotes_too_much_hides_nothing(self):
        q = "Keep ammonia violations under 10 days and effluent colour is clear."
        g = grammar_interpret(q)
        g["constraints"][0]["source_span"] = q[5:-1]
        self.assertEqual(completeness.unaccounted_clauses(q, g), ["effluent colour is clear"])


if __name__ == "__main__":
    unittest.main()
