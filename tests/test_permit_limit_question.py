"""An ammonia concentration limit that names no statistic is asked about on every path: never read as the mean or the 95th
percentile, never turned into days, ranked on, or dropped. The energy goal stays a question of its own. Also: questions never list internal metric ids, and the tour text matches the page."""
import re
import unittest
from pathlib import Path

import _m2
from processguard.interpret import empty_interpretation, grammar_interpret
from processguard.metrics import METRICS
from processguard.question import augment
from processguard.request import RequestValidationError
from processguard.validator import validate

ROOT = Path(__file__).resolve().parents[1]
Q = "Which scenario keeps effluent ammonia under the 2 mg/L permit limit at the lowest energy?"
LIMIT = "ammonia under the 2 mg/L permit limit"
STOPPED = {"tool.started", "plan.created", "outcome.decided"}


def ask(text):
    store, orch = _m2.mem_orch()
    aid = _m2.run_text(orch, text)
    return store, orch, aid


def reading(store, aid):
    return _m2.jload(store.get(aid)["interpreted_json"])


VARIANTS = [    # question, the limit's own words, the goal read from the words (None: "energy" is asked about)
    ("Which scenario keeps effluent ammonia under 2 mg/L permit limit at the lowest aeration energy?",
     "ammonia under 2 mg/L permit limit", "AE"),
    ("Which scenario keeps ammonia below 2 mg/L and minimizes energy?", "ammonia below 2 mg/L", None),
    ("Minimize aeration energy while keeping ammonia under the 2 mg/L permit limit.", LIMIT, "AE"),
    (Q, LIMIT, None),
]
SUMMARIES = ["fw_mean_SNH", "p95_SNH"]


def choose(metric, value=2, operator="<"):
    return {"action": "limit", "constraint": {"metric": metric, "operator": operator, "value": value}}


class PermitLimitAndEnergy(unittest.TestCase):
    def each(self):
        return [(*ask(text), limit, goal) for text, limit, goal in VARIANTS]

    def assertNothingRan(self, store, aid):
        a = store.get(aid)
        self.assertEqual((a["state"], a["request_json"], a["outcome_json"]), ("AWAITING_CLARIFICATION", None, None))
        self.assertFalse(STOPPED & {e["type"] for e in store.events(aid)})

    def settle(self, store, orch, aid, goal, decision):
        """The energy question first when it is open, then the decision about the limit."""
        if goal is None:
            orch.clarify(aid, {"0": "AE"})
            self.assertNothingRan(store, aid)
        orch.clarify(aid, {"form": {"clauses": {"q1": decision}}})
        a = store.get(aid)
        self.assertIn(a["state"], ("COMPLETED", "COMPLETED_FALLBACK"))
        return a, _m2.jload(a["request_json"]), _m2.jload(a["outcome_json"])

    def test_the_summary_is_asked_and_energy_is_its_own_question(self):
        for store, _, aid, limit, goal in self.each():
            i = reading(store, aid)
            self.assertEqual(i["constraints"], [])
            self.assertEqual((i["objective"] or {}).get("metric"), goal)
            energy = [c for c in i["clarifications"] if c["field"] == "energy_metric"]
            self.assertEqual([c["options"] for c in energy], [] if goal else [["AE", "energy_subtotal_AE_PE_ME", "OCI"]])
            rest = [c for c in i["clarifications"] if c not in energy]
            self.assertEqual([(c["field"], c["source_span"], c["pending"]) for c in rest], [("form", limit, {
                "kind": "concentration", "limit": {"options": SUMMARIES, "operator": "<", "value": 2.0, "unit": "mg/L"}})])
            self.assertEqual([(x["kind"], x["text"], x["status"]) for x in i["clause_ledger"]], [("concentration", limit, "open")])
            self.assertNothingRan(store, aid)

    def test_the_question_says_what_is_held_and_what_it_does_not_show(self):
        for store, _, aid, limit, _ in self.each():
            q = reading(store, aid)["clarifications"][-1]["question"]
            for words in (limit, "flow-weighted mean and the 95th percentile", "Nothing is chosen for you", "not turned into days",
                          "does not establish permit compliance"):
                self.assertIn(words, q)

    def test_each_summary_runs_as_chosen_and_matches_the_catalog(self):
        cat = _m2.catalog()
        for metric in SUMMARIES:
            for store, orch, aid, limit, goal in self.each():
                a, req, out = self.settle(store, orch, aid, goal, choose(metric))
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]], [(metric, "<", 2.0)])
                self.assertEqual(req["objective"]["metric"], "AE")
                ok = [s for s in cat.scenarios if cat.value(s, req["config_id"], metric).value < 2]
                self.assertEqual(sorted(out["feasible_set"]), sorted(ok))
                self.assertEqual(out["best"], min(ok, key=lambda s: cat.value(s, req["config_id"], "AE").value) if ok else None)
                md = a["deterministic_report_md"]
                self.assertIn(f'"{limit}": checked only against the modeled summary you chose, which does not establish permit '
                              f"compliance: `{metric} < 2`", md)
                self.assertNotIn("the question named no other statistic", md)
                self.assertNotIn("viol_days_SNH < 2", md)

    def test_left_out_on_purpose_is_named_in_the_answer(self):
        for store, orch, aid, limit, goal in self.each():
            a, req, _ = self.settle(store, orch, aid, goal, {"action": "exclude"})
            self.assertEqual((req["constraints"], req["objective"]["metric"]), ([], "AE"))
            self.assertEqual([(c["text"], c["status"]) for c in req["clauses"]], [(limit, "excluded")])
            self.assertIn("Partial answer", a["deterministic_report_md"])

    def test_nothing_else_answers_it(self):
        """Not days, another number, the other direction, a goal, or an answer about something else."""
        for store, orch, aid, limit, _ in self.each():
            for bad in (choose("viol_days_SNH"), choose("fw_mean_Ntot"), choose("fw_mean_SNH", 3), choose("fw_mean_SNH", operator=">"),
                        {"action": "goal", "metric": "fw_mean_SNH"}):
                with self.assertRaises(RequestValidationError):
                    orch.clarify(aid, {"form": {"clauses": {"q1": bad}}})
                self.assertNothingRan(store, aid)
            orch.clarify(aid, {"form": {"objective": "AE", "constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 2}]}})
            self.assertNothingRan(store, aid)
            self.assertEqual([x["text"] for x in reading(store, aid)["clause_ledger"] if x["status"] == "open"], [limit])
            self.assertIn("Choose which one to screen", reading(store, aid)["clarifications"][-1]["question"])

    def test_the_energy_answer_alone_leaves_the_limit_open(self):
        for text, limit, goal in VARIANTS:
            if goal is None:
                store, orch, aid = ask(text)
                orch.clarify(aid, {"0": "AE"})
                self.assertNothingRan(store, aid)
                self.assertEqual([(c["field"], c["source_span"]) for c in reading(store, aid)["clarifications"]], [("form", limit)])

    def test_the_limit_answer_alone_leaves_energy_open(self):
        for text, _, goal in VARIANTS:
            if goal is None:
                store, orch, aid = ask(text)
                orch.clarify(aid, {"form": {"clauses": {"q1": choose("p95_SNH")}}})
                self.assertNothingRan(store, aid)
                self.assertEqual([c["field"] for c in reading(store, aid)["clarifications"]], ["energy_metric"])
                orch.clarify(aid, {"0": "AE"})
                self.assertEqual([c["metric"] for c in _m2.jload(store.get(aid)["request_json"])["constraints"]], ["p95_SNH"])


class EveryReaderIsHeldToIt(unittest.TestCase):
    TEXT = "Keep ammonia below 2 mg/L and minimize aeration energy."

    def test_the_validator_holds_a_reading_that_picked_a_summary(self):
        for metric in SUMMARIES:
            interp = {**empty_interpretation(), "constraints": [
                {"metric": metric, "operator": "<", "value": 2.0, "unit": "mg/L", "source_span": "ammonia below 2 mg/L", "origin": "text"}],
                "objective": {"metric": "AE", "direction": "minimize", "source_span": "minimize aeration energy"}}
            rep = validate(_m2.catalog(), interp, self.TEXT)
            self.assertEqual((rep.status, rep.request), ("needs_clarification", None))
            self.assertEqual([c["pending"]["kind"] for c in rep.clarifications], ["concentration"])

    def test_a_named_statistic_is_not_asked_about(self):
        for text, metric in (("Keep mean ammonia below 2 mg/L.", "fw_mean_SNH"), ("Keep ammonia below 2 mg/L on average.", "fw_mean_SNH"),
                             ("Keep the 95th percentile of ammonia below 2 mg/L.", "p95_SNH")):
            store, _, aid = ask(text)
            self.assertEqual([c["metric"] for c in _m2.jload(store.get(aid)["request_json"])["constraints"]], [metric])

    def test_a_statistic_named_for_one_limit_does_not_settle_another(self):
        store, _, aid = ask("Keep mean ammonia under 5 mg/L and ammonia under 2 mg/L.")
        i = reading(store, aid)
        self.assertEqual([c["value"] for c in i["constraints"]], [5.0])
        self.assertEqual([c["source_span"] for c in i["clarifications"]], ["ammonia under 2 mg/L"])

    def test_a_separate_permit_condition_is_still_declined(self):
        store, _, aid = ask("Minimize aeration energy while keeping ammonia under 2 mg/L and meeting our permit.")
        self.assertEqual(store.get(aid)["state"], "REJECTED_UNSUPPORTED")

    def test_a_median_is_still_declined(self):
        store, _, aid = ask("Keep median ammonia below 2 mg/L.")
        self.assertEqual(store.get(aid)["state"], "REJECTED_UNSUPPORTED")

    def test_two_days_never_answers_a_number_in_mg_per_l(self):
        text = "The ammonia limit is 2 mg/L. Lowest OCI?"
        store, orch, aid = ask(text)
        self.assertEqual(store.get(aid)["state"], "AWAITING_CLARIFICATION")
        orch.clarify(aid, {"form": {"constraints": [{"metric": "viol_days_SNH", "operator": "<=", "value": 2}]}})
        self.assertEqual(store.get(aid)["state"], "AWAITING_CLARIFICATION")


class NearbyWordingIsUnchanged(unittest.TestCase):
    def test_a_real_ammonia_goal_is_still_asked_about(self):
        store, _, aid = ask("Which scenario has the least ammonia?")
        clar = reading(store, aid)["clarifications"]
        self.assertEqual([c["field"] for c in clar], ["objective"])
        self.assertEqual(clar[0]["options"], ["viol_days_SNH", "viol_events_SNH", "viol_pct_SNH", "fw_mean_SNH", "p95_SNH"])

    def test_ammonia_after_the_energy_goal_is_still_asked_about(self):
        interp, _ = augment(grammar_interpret("Which scenario has the lowest energy and ammonia?"),
                            "Which scenario has the lowest energy and ammonia?")
        self.assertEqual([c["field"] for c in interp["clarifications"]], ["energy_metric", "objective"])

    def test_an_unplaced_number_with_no_permit_keeps_its_question(self):
        store, _, aid = ask("Ammonia violations capped at 10 days.")
        self.assertIn('The number "10" could not be matched', reading(store, aid)["clarifications"][0]["question"])


class NoInternalIdsInQuestions(unittest.TestCase):
    def test_ranking_questions_do_not_list_metric_ids(self):
        for text in (Q, "Which scenario has the least ammonia?", "Which scenario is best on total nitrogen?"):
            store, _, aid = ask(text)
            clar = reading(store, aid)["clarifications"]
            self.assertTrue(clar, text)
            for c in clar:
                for mid in (m for m in METRICS if "_" in m):
                    self.assertNotIn(mid, c["question"])

    def test_an_answer_is_still_the_internal_id(self):
        store, orch, aid = ask("Which scenario has the least ammonia?")
        with self.assertRaises(RequestValidationError):
            orch.clarify(aid, {"0": "Ammonia violation events"})
        orch.clarify(aid, {"0": "viol_events_SNH"})
        self.assertEqual(_m2.jload(store.get(aid)["request_json"])["objective"]["metric"], "viol_events_SNH")


class TourText(unittest.TestCase):
    def setUp(self):
        src = (ROOT / "web" / "src" / "tour.ts").read_text()
        self.look = re.findall(r"lookFor: '([^']*)'", src)

    def test_check_3_explains_the_outcome_without_claiming_detection(self):
        self.assertIn("supported limit and goal and the stored simulation results", self.look[2])
        self.assertNotRegex(self.look[2].lower(), r"detect|attack|block|inject")

    def test_check_6_uses_the_words_on_the_page(self):
        page = (ROOT / "web" / "src" / "components" / "Results.tsx").read_text()
        labels = (ROOT / "web" / "src" / "labels.ts").read_text()
        for words, src in (("Outside what was simulated", page), ("Outside scope", labels)):
            self.assertIn(words, self.look[5])
            self.assertIn(words, src)
        self.assertNotIn("Not answered", self.look[5])


if __name__ == "__main__":
    unittest.main()
