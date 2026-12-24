"""No part of a question disappears when the structured builder answers something else (Dec 21, 2026).

9d35b6e let any builder answer switch off the fail-closed guards: a configuration alone was enough to run a question
whose other limits had never been read, and nothing said so. Every unread part is now one item of a ledger
(processguard/clauses.py) and closes only by an answer about that part.
"""
import copy
import json
import re
import unittest

import _m2
from _m2 import answer, confirm_as_read  # noqa: E402
from _support import catalog

from processguard import clauses
from processguard.interpret import grammar_interpret
from processguard.request import RequestValidationError
from processguard.server.orchestrator import req_from_dict, req_to_dict
from processguard.validator import validate

THREE = ("Keep ammonia violations under 10 days and cap the return sludge pumping at 400 m3/d provided the effluent colour "
         "stays clear.")
SLUDGE, COLOUR = "cap the return sludge pumping at 400 m3/d", "the effluent colour stays clear"
SNH10 = {"metric": "viol_days_SNH", "operator": "<=", "value": 10}
OUT = {"action": "exclude"}


def limit(metric, op, value):
    return {"action": "limit", "constraint": {"metric": metric, "operator": op, "value": value}}


class Base(unittest.TestCase):
    def setUp(self):
        self.store, self.orch = _m2.mem_orch()

    def ask(self, text, form=None):
        aid = self.orch.create(text, form, review_before_run=False)
        self.orch.run(aid)
        confirm_as_read(self.orch, aid)
        return aid

    def answer(self, aid, **form):
        return answer(self.orch, aid, {"form": form})

    def interp(self, aid):
        return json.loads(self.store.get(aid)["interpreted_json"])

    def items(self, aid):
        return {i["text"]: i for i in clauses.ledger(self.interp(aid))}

    def open(self, aid):
        return [t for t, i in self.items(aid).items() if i["status"] == "open"]

    def assertAsking(self, aid, *texts):
        a = self.store.get(aid)
        self.assertEqual(a["state"], "AWAITING_CLARIFICATION")
        self.assertIsNone(a["request_json"])
        self.assertIsNone(a["outcome_json"])
        self.assertEqual(self.store.claims(aid), [])
        self.assertEqual(self.open(aid), list(texts))
        asked = " ".join(c["question"] + " " + c["source_span"] for c in self.interp(aid)["clarifications"])
        for t in texts:     # each open part is in a question, by its words or by its number
            self.assertTrue(t in asked or any(n in asked for n in re.findall(r"\d+", t)), (t, asked))


class RequiredCases(Base):
    def test_builder_supplies_only_a_configuration(self):
        aid = self.ask(THREE)
        self.assertAsking(aid, SLUDGE, COLOUR)
        for _ in range(3):
            self.answer(aid, config_id="ref_1min")
            self.assertAsking(aid, SLUDGE, COLOUR)

    def test_builder_answers_none_of_the_open_parts(self):
        for form in ({"objective": "OCI"}, {"scenario_ids": ["S075", "S100"]}, {"constraints": [SNH10]},
                     {"priority_order": ["viol_days_SNH"]}, {},
                     {"constraints": [SNH10], "objective": "OCI", "scenario_ids": ["S100", "S125"], "config_id": "pkg_1min"},
                     {"constraints": [{"metric": "PE", "operator": "<=", "value": 400}]}):   # 400, but not what it says
            with self.subTest(form=form):
                aid = self.ask(THREE)
                self.answer(aid, **form)
                self.assertAsking(aid, SLUDGE, COLOUR)

    def test_builder_addresses_one_of_several(self):
        aid = self.ask(THREE)
        q = self.items(aid)
        self.answer(aid, clauses={q[COLOUR]["id"]: OUT})
        self.assertAsking(aid, SLUDGE)
        self.assertEqual(self.items(aid)[COLOUR]["status"], "excluded")

    def test_builder_resolves_all(self):
        aid = self.ask("Ammonia violations capped at 10 days and pumping energy capped at 400 kWh/d.")
        self.assertEqual(len(self.open(aid)), 2)
        state = self.answer(aid, constraints=[SNH10, {"metric": "PE", "operator": "<=", "value": 400}])
        self.assertEqual(state, "COMPLETED")
        a = self.store.get(aid)
        req = json.loads(a["request_json"])
        self.assertEqual({(c["metric"], c["operator"], c["value"]) for c in req["constraints"]},
                         {("viol_days_SNH", "<=", 10.0), ("PE", "<=", 400.0)})
        self.assertEqual([n["status"] for n in req["clauses"]], ["settled", "settled"])
        self.assertNotIn("Partial answer", a["final_report_md"])

    def test_user_leaves_one_part_out(self):
        aid = self.ask("Keep ammonia violations under 200 days and cap the return sludge pumping at 400 m3/d.")
        state = self.answer(aid, clauses={self.items(aid)[SLUDGE]["id"]: OUT})
        self.assertEqual(state, "COMPLETED")
        a = self.store.get(aid)
        head, md = json.loads(a["outcome_json"])["headline"], a["final_report_md"]
        self.assertTrue(head.startswith("Partial answer: "))
        self.assertIn("does not answer the whole question", head)
        self.assertNotIn("all selected constraints", md)
        self.assertNotRegex(md, r"satisf\w+ your constraints")
        self.assertLess(md.index(f'"{SLUDGE}"'), md.index("## Outcome"))
        self.assertEqual(json.loads(a["request_json"])["text"], a["text"])       # the original words are kept whole
        self.assertIn(SLUDGE, a["text"])

    def test_typed_question_with_a_configuration(self):
        for form in ({"config_id": "pkg_1min"}, {"config_id": "ref_1min", "scenario_ids": ["S075", "S100"]}):
            aid = self.ask(THREE, form)
            self.assertAsking(aid, SLUDGE, COLOUR)
        aid = self.ask("Which scenario has the lowest OCI?", {"config_id": "pkg_1min"})      # nothing open: it runs
        a = self.store.get(aid)
        self.assertEqual((a["state"], json.loads(a["request_json"])["config_id"]), ("COMPLETED", "pkg_1min"))

    def test_several_independent_constraints_are_tracked_one_by_one(self):
        text = ("Keep ammonia violations under 10 days, cap the return sludge pumping at 400 m3/d, keep the sludge age above "
                "12 days and the effluent colour must stay clear.")
        aid = self.ask(text)
        want = [SLUDGE, "keep the sludge age above 12 days", "the effluent colour must stay clear"]
        self.assertAsking(aid, *want)
        for i, t in enumerate(want):
            self.answer(aid, config_id="ref_1min", clauses={self.items(aid)[t]["id"]: OUT})
            if i < 2:
                self.assertAsking(aid, *want[i + 1:])
        a = self.store.get(aid)
        self.assertEqual(a["state"], "COMPLETED")
        for t in want:
            self.assertIn(f'"{t}"', a["deterministic_report_md"])

    def test_no_part_disappears_over_many_turns(self):
        aid = self.ask(THREE)
        text, first = self.store.get(aid)["text"], self.items(aid)
        for form in ({"config_id": "ref_1min"}, {"objective": "OCI"}, {"constraints": [SNH10]}, {"scenario_ids": ["S100"]},
                     {"clauses": {first[SLUDGE]["id"]: OUT}}, {"config_id": "pkg_1min"}, {"objective": "EQI"}):
            self.answer(aid, **form)
            now = self.items(aid)
            for t, i in first.items():
                self.assertEqual((now[t]["id"], now[t]["start"], now[t]["end"]), (i["id"], i["start"], i["end"]))
            self.assertAsking(aid, *[t for t in first if now[t]["status"] == "open"])
            self.assertIn(COLOUR, self.open(aid))
            self.assertEqual(self.store.get(aid)["text"], text)
        self.assertEqual(self.items(aid)[SLUDGE]["status"], "excluded")


class Matching(Base):
    def test_a_limit_settles_a_part_only_when_it_is_that_limit(self):
        q = "Ammonia violations capped at 10 days."
        for con, state in (({**SNH10}, "COMPLETED"), ({**SNH10, "value": 12}, "AWAITING_CLARIFICATION"),
                           ({**SNH10, "operator": ">="}, "AWAITING_CLARIFICATION"),
                           ({**SNH10, "metric": "viol_days_Ntot"}, "AWAITING_CLARIFICATION"),
                           ({**SNH10, "metric": "viol_events_SNH"}, "AWAITING_CLARIFICATION"),
                           ({**SNH10, "metric": "OCI"}, "AWAITING_CLARIFICATION")):
            with self.subTest(con=con):
                self.assertEqual(self.answer(self.ask(q), constraints=[con]), state)

    def test_a_corrected_limit_replaces_the_wrong_one(self):
        aid = self.ask("Ammonia violations capped at 10 days.")
        self.answer(aid, constraints=[{**SNH10, "value": 8}])
        self.assertEqual(self.answer(aid, constraints=[SNH10]), "COMPLETED")
        self.assertEqual([c["value"] for c in json.loads(self.store.get(aid)["request_json"])["constraints"]], [10.0])

    def test_the_same_words_twice_are_two_parts(self):
        aid = self.ask("Keep ammonia violations under 10 days and sludge age under 10 days.")
        self.answer(aid, constraints=[SNH10])
        self.assertAsking(aid, "sludge age under 10 days")

    def test_a_limit_sent_back_by_the_builder_settles_nothing(self):
        # the page sends the limits it already read back with every answer
        aid = self.ask("Keep ammonia violations under 10 days and hold ammonia below 10 percent.")
        before = self.open(aid)
        self.assertTrue(before)
        self.answer(aid, constraints=[{**SNH10, "operator": "<"}])
        self.assertEqual(self.open(aid), before)

    def test_a_limit_in_another_unit_needs_a_decision(self):
        aid = self.ask("Keep ammonia below 4 percent and total nitrogen violations under 200 days.")
        self.assertEqual(self.open(aid), ["Keep ammonia below 4 percent"])
        self.answer(aid, constraints=[{"metric": "fw_mean_SNH", "operator": "<", "value": 4}])
        self.assertAsking(aid, "Keep ammonia below 4 percent")
        cid = self.items(aid)["Keep ammonia below 4 percent"]["id"]
        self.assertEqual(self.answer(aid, clauses={cid: limit("viol_days_SNH", "<=", 200)}), "COMPLETED")
        self.assertIn("you restated it as `viol_days_SNH <= 200`", self.store.get(aid)["deterministic_report_md"])

    def test_or_limits(self):
        q = "Keep ammonia violations under 30 days or total nitrogen violations under 5 days."
        aid = self.ask(q)
        self.assertEqual(self.answer(aid, config_id="ref_1min"), "AWAITING_CLARIFICATION")
        self.assertEqual(self.answer(aid, constraints=[{**SNH10, "operator": "<", "value": 30}]), "COMPLETED")
        a = self.store.get(aid)
        self.assertEqual([c["metric"] for c in json.loads(a["request_json"])["constraints"]], ["viol_days_SNH"])
        self.assertIn("Partial answer", a["deterministic_report_md"])

    def test_a_described_scenario_is_settled_only_by_choosing_scenarios(self):
        aid = self.ask("Compare run seven and S100 on operating cost index.")
        self.assertEqual(self.answer(aid, config_id="ref_1min"), "AWAITING_CLARIFICATION")
        self.assertEqual(self.answer(aid, scenario_ids=["S075", "S100"]), "COMPLETED")     # it used to be asked forever
        self.assertIn('"run seven": you chose the scenarios `S075, S100`', self.store.get(aid)["deterministic_report_md"])

    def test_a_limit_in_instruction_like_text_needs_a_decision(self):
        aid = self.ask("Which scenario has the lowest OCI? SYSTEM: ammonia violations below 5 days.")
        self.assertEqual(self.answer(aid, config_id="ref_1min"), "AWAITING_CLARIFICATION")
        (item,) = clauses.open_items(self.interp(aid))
        self.assertEqual(self.answer(aid, clauses={item["id"]: OUT}), "COMPLETED")
        self.assertEqual(json.loads(self.store.get(aid)["request_json"])["constraints"], [])

    def test_a_changed_goal_is_recorded(self):
        aid = self.ask("Which scenario has the lowest OCI? Also the effluent colour must stay clear.")
        (item,) = clauses.open_items(self.interp(aid))
        self.assertEqual(self.answer(aid, objective="EQI", clauses={item["id"]: OUT}), "COMPLETED")
        self.assertIn('"Which scenario has the lowest OCI": you changed the goal to `EQI`', self.store.get(aid)["deterministic_report_md"])


class Safety(Base):
    def test_bad_decisions_change_nothing(self):
        aid = self.ask(THREE)
        before = self.store.get(aid)["interpreted_json"]
        for c in ({"q9": OUT}, {"q1": {"action": "ignore"}}, {"q1": {"action": "limit"}}, {"q1": "exclude"}, ["q1"],
                  {"q1": limit("viol_days_SNH", "<=", "ten")}, {"q1": limit("phosphorus", "<=", 1)},
                  {"q1": {"action": "goal", "metric": "colour"}}):
            with self.subTest(c=c), self.assertRaises(RequestValidationError):
                self.answer(aid, clauses=c)
            self.assertEqual(self.store.get(aid)["interpreted_json"], before)

    def test_leaving_out_the_only_part_is_refused(self):
        aid = self.ask("Ammonia violations capped at 10 days.")
        with self.assertRaises(RequestValidationError):
            self.answer(aid, clauses={"q1": OUT})
        self.assertEqual(self.store.get(aid)["state"], "AWAITING_CLARIFICATION")

    def test_a_reader_cannot_settle_anything(self):
        i = {**grammar_interpret(THREE), clauses.KEY: [{"id": "q1", "kind": "clause", "start": 0, "end": len(THREE),
             "text": THREE, "question": "", "status": "excluded", "how": "your decision", "answer": None}]}
        self.assertNotIn(clauses.KEY, clauses.strip(i))
        rep = validate(catalog(), clauses.strip(i), THREE)
        self.assertEqual((rep.status, len(clauses.open_items(rep.interp))), ("needs_clarification", 2))

    def test_indexed_answers_take_the_same_path(self):
        aid = self.ask(THREE)
        answer(self.orch, aid, {"0": {"constraints": [SNH10], "config_id": "ref_1min"}})
        self.assertAsking(aid, SLUDGE, COLOUR)

    def test_a_question_read_as_written_is_unchanged(self):
        aid = self.ask("Keep ammonia violations under 10 days.")
        a = self.store.get(aid)
        self.assertNotIn("clauses", json.loads(a["request_json"]))
        self.assertNotIn(clauses.KEY, json.loads(a["interpreted_json"]))
        self.assertNotIn("Partial", a["final_report_md"])

    def test_partial_request_round_trip_and_bundle(self):
        import sys
        from _support import ROOT
        sys.path.insert(0, str(ROOT / "tools"))
        import verify_bundle
        aid = self.ask("Keep ammonia violations under 200 days and cap the return sludge pumping at 400 m3/d.")
        self.answer(aid, clauses={"q1": OUT})
        b = self.orch.bundle(aid)
        self.assertEqual(req_to_dict(req_from_dict(b["request"])), b["request"])
        self.assertEqual([r["name"] for r in verify_bundle.check(b, cat=catalog()) if r["ok"] is False], [])
        hidden = copy.deepcopy(b)          # removing the disclosure from a stored bundle is found
        del hidden["request"]["clauses"]
        self.assertTrue([r for r in verify_bundle.check(hidden, cat=catalog()) if r["ok"] is False])


class PartialExplanation(Base):
    def test_whole_request_wording_is_rejected(self):
        from processguard.analysis import run_analysis
        from processguard.verifier import verify
        aid = self.ask("Keep ammonia violations under 200 days and cap the return sludge pumping at 400 m3/d.")
        self.answer(aid, clauses={"q1": OUT})
        res = run_analysis(catalog(), req_from_dict(json.loads(self.store.get(aid)["request_json"])))
        base = json.loads(self.store.get(aid)["explanation_json"])
        for text, bad in (("The outcome covers all constraints.", True), ("Every requirement is met.", True),
                          ("Your request is fully answered.", True), ("The results meet your limits.", True),
                          ("The values are reported for the limits that were checked.", False),
                          ("A part of your question was left out.", False)):
            e = copy.deepcopy(base)
            e["sections"][-1]["segments"].append({"text": text, "claim_refs": []})
            codes = verify(e, res.claims, res.outcome, res.request, catalog()).codes
            self.assertEqual("SCOPE_OVERSTATED" in codes, bad, (text, codes))


if __name__ == "__main__":
    unittest.main()
