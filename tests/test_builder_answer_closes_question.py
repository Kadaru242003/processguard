"""A question answered in the structured builder is not asked again (Dec 21, 2026).

"Ammonia violations capped at 10 days." leaves the number 10 unplaced, so the user is asked to set the limit in the
structured builder. Since the fail-closed guards of Dec 20 (rule R12, guard 3: a number no limit uses is asked about),
the builder answer was validated against the question's words again, the same "10" was still unplaced, and the same
question came back: the run never started (browser test "Unplaced limit number falls back to the structured builder").
A builder answer now settles exactly the parts of the question it addresses (processguard/clauses.py,
tests/test_intent_clauses.py), so a settled part is not asked about again and every other part still is. Also checks the usage strings that the analysis page shows as given (it formats no number itself).
"""
import json
import unittest

import _m2
from _support import catalog

from processguard import clauses
from processguard.server.api import render_usd
from processguard.validator import validate

UNPLACED = "Ammonia violations capped at 10 days."
FORM = {"constraints": [{"metric": "viol_days_SNH", "operator": "<=", "value": 10}], "config_id": "ref_1min"}


class BuilderAnswer(unittest.TestCase):
    def test_unplaced_number_asks_for_the_builder(self):
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, UNPLACED)
        a = store.get(aid)
        self.assertEqual(a["state"], "AWAITING_CLARIFICATION")
        clar = json.loads(a["interpreted_json"])["clarifications"]
        self.assertEqual([c["field"] for c in clar], ["form"])

    def test_builder_answer_runs_the_request(self):
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, UNPLACED)
        self.assertEqual(orch.clarify(aid, {"form": FORM}), "COMPLETED")
        a = store.get(aid)
        out = json.loads(a["outcome_json"])
        self.assertEqual(out["cls"], "FEASIBLE_UNIQUE")
        req = json.loads(a["request_json"])
        self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]],
                         [("viol_days_SNH", "<=", 10.0)])
        self.assertEqual(req["config_origin"], "form")
        self.assertEqual(json.loads(a["verification_json"])["status"], "pass")

    def test_an_unread_clause_stays_open_until_it_is_settled(self):
        # 9d35b6e ran this after a builder answer that repeats the ammonia limit and says nothing about the colour
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, "Keep ammonia violations under 10 days provided the effluent colour stays clear.")
        self.assertEqual(orch.clarify(aid, {"form": FORM}), "AWAITING_CLARIFICATION")
        (item,) = clauses.open_items(json.loads(store.get(aid)["interpreted_json"]))
        self.assertEqual(item["text"], "the effluent colour stays clear")
        self.assertEqual(orch.clarify(aid, {"form": {**FORM, "clauses": {item["id"]: {"action": "exclude"}}}}), "VALIDATED")
        scope = orch.scope(aid)     # words the reader does not know could rule a scenario out: the user picks the scenarios
        self.assertEqual(scope["included"], [])
        scope = orch.select_scenarios(aid, scope["available"], scope["token"])
        self.assertEqual(_m2.confirm(orch, aid, None, scope["included"], scope["token"]), "COMPLETED")
        self.assertIn('"the effluent colour stays clear"', store.get(aid)["final_report_md"])

    def test_guards_still_ask_without_a_builder_answer(self):
        cat = catalog()
        text = "Keep ammonia violations under 10 days and cap the return sludge pumping at 400 m3/d."
        interp = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 10.0, "unit": "d",
                                   "source_span": "ammonia violations under 10 days", "origin": "text"}],
                  "objective": None, "clarifications": [], "unsupported": [], "scenario_ids": None, "config_id": None,
                  "priority_order": None}
        rep = validate(cat, interp, text)
        self.assertEqual(rep.status, "needs_clarification")
        codes = [f["code"] for c in rep.checks for f in c["failures"]]
        self.assertIn("ASK_UNACCOUNTED_NUMBER", codes)

    def test_a_reader_cannot_claim_a_builder_answer(self):
        # origin "form" and selection_origin are written only by the server after a builder answer; a reading that
        # carries another origin is refused by the schema check, so it cannot switch the guards off
        cat = catalog()
        interp = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 10.0, "unit": "d",
                                   "source_span": "x", "origin": "builder"}],
                  "objective": None, "clarifications": [], "unsupported": []}
        self.assertEqual(validate(cat, interp, UNPLACED).status, "invalid")


class UsageStrings(unittest.TestCase):
    def test_render_usd_matches_the_former_web_formatting(self):
        # the web app's formatUsd before Dec 21, except that a tiny cost no longer reads as "$0.0000" (Dec 22)
        for v, s in ((0, "$0.00"), (0.0012, "$0.0012"), (0.00004, "under $0.0001"), (0.01, "$0.01"), (0.0623, "$0.06"),
                     (1.5, "$1.50")):
            self.assertEqual(render_usd(v), s, v)

    def test_summary_carries_rendered_usage(self):
        store, orch = _m2.mem_orch()
        aid = _m2.run_text(orch, "Rank the scenarios by EQI.")
        from processguard.server import api
        app = api.App.__new__(api.App)
        app.store = store
        u = api.App.usage(app, aid)
        self.assertEqual((u["rendered_cost"], u["rendered_tokens"]), ("$0.00", "0"))


if __name__ == "__main__":
    unittest.main()
