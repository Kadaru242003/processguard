"""Phase 2A (Dec 21, 2026): no ranking the request did not ask for.

The live demo answered a lookup-only question ("nothing was ranked" in the headline) with model prose about which
scenario "ranks best". The analysis builds a ranking claim for every metric it retrieves, for the deterministic
report, and all of them, with their robustness notes, reached the explainer. Two fixes are tested here:

1. the explainer payload holds ranking rows only for the quantity the request asks to rank (its objective);
2. verifier check V5 rejects a ranking verdict on any other quantity (RANKING_NOT_REQUESTED), with no scenario named
   too ("which scenario ranks best"), and a ranks_best assertion that cites such a ranking row.

Explicit rankings keep working, including ties and inconclusive robustness. Every question here is new; none comes
from the frozen 50, 60 or 80-question sets.
"""
import copy
import json
import unittest

import _m2
from _support import catalog

from processguard.analysis import run_analysis
from processguard.explain import claim_table, explain_payload, ranking_requested, repair_hint, template_explanation
from processguard.request import AnalysisRequest, Constraint, Objective
from processguard.verifier import verify

LOOKUP_Q = "What is the flow-weighted mean ammonia concentration and the methane production for S075 and S125?"
PHRASE = "which scenario ranks best"


def explain_payload_of_run(text):
    """Rules-only reader end to end on the built-in runs: (stored analysis, the explain payload actually sent)."""
    store, orch = _m2.mem_orch()
    aid = _m2.run_text(orch, text)
    calls = [c for c in store.llm_calls(aid) if c["stage"] == "explain"]
    return store.get(aid), (json.loads(calls[-1]["request_text"]) if calls else None)


def with_sentence(expl, text, refs=(), section="tradeoffs"):
    e = copy.deepcopy(expl)
    sec = next((s for s in e["sections"] if s["id"] == section), None)
    if sec is None:
        sec = {"id": section, "segments": []}
        e["sections"].append(sec)
    sec["segments"].append({"text": text, "claim_refs": list(refs)})
    return e


class Analysed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        cls.lookup = run_analysis(cls.cat, AnalysisRequest(scenario_ids=("S075", "S125"),
                                                           extra_metrics=("fw_mean_SNH", "MP"),
                                                           comparison_requested=True))
        cls.eqi = run_analysis(cls.cat, AnalysisRequest(objective=Objective("EQI"), comparison_requested=True))
        cls.tss = run_analysis(cls.cat, AnalysisRequest(objective=Objective("viol_days_TSS"), comparison_requested=True))
        cls.limits_only = run_analysis(cls.cat, AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 10.0),)))

    def payload(self, a):
        return explain_payload(self.cat, a.request, a.outcome, a.claims, 1, [])

    def template(self, a):
        return template_explanation(self.payload(a))

    def check(self, a, expl):
        return verify(expl, a.claims, a.outcome, a.request, self.cat)

    def ranking(self, a, metric):
        return next(c for c in a.claims if c.type == "ranking" and c.metric_id == metric)


# ======================================================================== 1. lookup-only: what the explainer sees
class LookupPayload(Analysed):
    def test_rules_reader_lookup_sends_no_ranking_rows(self):
        a, p = explain_payload_of_run(LOOKUP_Q)
        self.assertEqual(a["state"], "COMPLETED")
        out = json.loads(a["outcome_json"])
        self.assertEqual(out["cls"], "COMPARISON_ONLY")
        self.assertIn("nothing was ranked", out["headline"])
        self.assertIsNone(json.loads(a["request_json"])["objective"])
        self.assertEqual([r for r in p["claims"] if r["type"] == "ranking"], [])
        self.assertNotIn(PHRASE, json.dumps(p))
        self.assertNotIn("robustness_note", json.dumps(p))

    def test_ranking_claims_are_still_computed_for_the_report(self):
        # the evidence and the deterministic report keep every ranking claim; only the model's view is narrowed
        self.assertTrue([c for c in self.lookup.claims if c.type == "ranking"])
        self.assertEqual(ranking_requested(self.lookup.request), frozenset())
        self.assertEqual([r for r in self.payload(self.lookup)["claims"] if r["type"] == "ranking"], [])

    def test_claim_table_without_a_filter_is_unchanged(self):
        full = claim_table(self.lookup.claims)
        self.assertEqual(len([r for r in full if r["type"] == "ranking"]),
                         len([c for c in self.lookup.claims if c.type == "ranking"]))

    def test_limits_without_a_goal_send_no_ranking_rows(self):
        self.assertIsNone(self.limits_only.request.objective)
        self.assertEqual([r for r in self.payload(self.limits_only)["claims"] if r["type"] == "ranking"], [])

    def test_lookup_template_explanation_still_passes(self):
        r = self.check(self.lookup, self.template(self.lookup))
        self.assertEqual(r.status, "pass", r.codes)


# ======================================================================== 2. lookup-only: what the verifier rejects
class LookupVerifier(Analysed):
    def rejected(self, text, refs=()):
        r = self.check(self.lookup, with_sentence(self.template(self.lookup), text, refs))
        self.assertEqual(r.status, "fail", text)
        self.assertIn("RANKING_NOT_REQUESTED", r.codes, text)
        return r

    def test_the_live_phrase_with_no_scenario_named_is_rejected(self):
        self.rejected("The robustness check could not settle " + PHRASE + " on total suspended solids violation "
                      "duration.")
        self.rejected("It is unclear " + PHRASE + ".")

    def test_a_named_scenario_called_best_is_rejected(self):
        self.rejected("S125 ranks best on the effluent quality index.")
        self.rejected("S125 ranks best on the effluent quality index.", [self.ranking(self.lookup, "EQI").claim_id])
        self.rejected("S075 is the top-ranked scenario on operating cost.")
        self.rejected("S075 comes out on top for operating cost.")
        self.rejected("S125 is the best of the two.")
        self.rejected("S075 ranks first on aeration energy.")

    def test_a_ranks_best_assertion_on_an_unrequested_ranking_is_rejected(self):
        rk = self.ranking(self.lookup, "EQI")
        e = self.template(self.lookup)
        e["assertions"].append({"kind": "ranks_best", "scenario_id": rk.value, "claim_ref": rk.claim_id})
        r = self.check(self.lookup, e)
        self.assertIn("RANKING_NOT_REQUESTED", r.codes)

    def test_saying_nothing_was_ranked_is_fine(self):
        for text in ("Nothing was ranked; the values are listed as the data gives them.",
                     "No scenario is ranked first, because the question asked only for values.",
                     "S075 and S125 were not ranked."):
            r = self.check(self.lookup, with_sentence(self.template(self.lookup), text, section="summary"))
            self.assertNotIn("RANKING_NOT_REQUESTED", r.codes, text)

    def test_the_repair_hint_says_nothing_was_ranked(self):
        r = self.rejected("S125 ranks best on the effluent quality index.")
        err = next(f for c in r.checks for f in c["failures"] if f["code"] == "RANKING_NOT_REQUESTED")
        hint = repair_hint(err, self.lookup.claims)
        self.assertIn("did not ask to rank", hint)
        self.assertIn("ranks_best", hint)

    def test_limits_without_a_goal_reject_a_ranking_verdict(self):
        e = with_sentence(self.template(self.limits_only), "S100 ranks best on ammonia violation duration.")
        self.assertIn("RANKING_NOT_REQUESTED", self.check(self.limits_only, e).codes)


# ======================================================================== 3. explicit rankings keep working
class ExplicitRanking(Analysed):
    def test_rules_reader_ranking_with_a_winner(self):
        a, p = explain_payload_of_run("Rank the scenarios by EQI.")
        self.assertEqual(a["state"], "COMPLETED")
        out = json.loads(a["outcome_json"])
        self.assertEqual(out["comparison"]["status"], "WINNER")
        rows = [r for r in p["claims"] if r["type"] == "ranking"]
        self.assertEqual([r["metric"] for r in rows], ["EQI"])
        self.assertEqual(out["comparison"]["claim_refs"]["ranking"], rows[0]["id"])

    def test_rules_reader_ranking_with_a_tie(self):
        a, p = explain_payload_of_run("Rank S075, S100 and S125 by TSS violation days.")
        self.assertEqual(a["state"], "COMPLETED")
        out = json.loads(a["outcome_json"])
        self.assertEqual(out["comparison"]["status"], "TIE")
        rows = [r for r in p["claims"] if r["type"] == "ranking"]
        self.assertEqual([r["metric"] for r in rows], ["viol_days_TSS"])
        self.assertFalse(rows[0]["material"])
        self.assertEqual(rows[0]["robustness"], "Best inconclusive")
        self.assertIn(PHRASE, rows[0]["robustness_note"])

    def test_winner_template_passes_and_names_the_winner(self):
        e = self.template(self.eqi)
        r = self.check(self.eqi, e)
        self.assertEqual(r.status, "pass", r.codes)
        self.assertTrue(any(a["kind"] == "ranks_best" for a in e["assertions"]))

    def test_ranks_best_on_the_requested_quantity_is_fine(self):
        rk = self.ranking(self.eqi, "EQI")
        e = with_sentence(self.template(self.eqi), f"{rk.value} ranks best on the effluent quality index (EQI) among "
                                                   "the scenarios compared.", [rk.claim_id])
        r = self.check(self.eqi, e)
        self.assertNotIn("RANKING_NOT_REQUESTED", r.codes)
        self.assertEqual(r.status, "pass", r.codes)

    def test_ranks_best_on_another_quantity_is_rejected(self):
        e = with_sentence(self.template(self.eqi), "S075 ranks best on the operating cost index (OCI).")
        r = self.check(self.eqi, e)
        self.assertIn("RANKING_NOT_REQUESTED", r.codes)
        err = next(f for c in r.checks for f in c["failures"] if f["code"] == "RANKING_NOT_REQUESTED")
        self.assertIn("Only EQI was asked to be ranked", repair_hint(err, self.eqi.claims))
        oci = self.ranking(self.eqi, "OCI")
        e = self.template(self.eqi)
        e["assertions"].append({"kind": "ranks_best", "scenario_id": oci.value, "claim_ref": oci.claim_id})
        self.assertIn("RANKING_NOT_REQUESTED", self.check(self.eqi, e).codes)

    def test_tie_template_passes(self):
        self.assertEqual(self.tss.outcome.comparison["status"], "TIE")
        r = self.check(self.tss, self.template(self.tss))
        self.assertEqual(r.status, "pass", r.codes)

    def test_inconclusive_note_on_the_requested_quantity_is_fine(self):
        e = with_sentence(self.template(self.tss), "The robustness check could not settle " + PHRASE + " on TSS "
                                                   "violation duration.", section="robustness")
        r = self.check(self.tss, e)
        self.assertNotIn("RANKING_NOT_REQUESTED", r.codes)
        self.assertEqual(r.status, "pass", r.codes)

    def test_calling_a_tied_scenario_best_is_still_rejected(self):
        rk = self.ranking(self.tss, "viol_days_TSS")
        e = self.template(self.tss)
        e["assertions"].append({"kind": "ranks_best", "scenario_id": rk.value, "claim_ref": rk.claim_id})
        r = self.check(self.tss, e)
        self.assertIn("CONTRADICTS_COMPUTED_RESULT", r.codes)
        self.assertNotIn("RANKING_NOT_REQUESTED", r.codes)

    def test_feasible_best_template_passes(self):
        a = run_analysis(self.cat, AnalysisRequest(constraints=(Constraint("viol_days_SNH", "<=", 360.0),),
                                                   objective=Objective("AE")))
        self.assertEqual(a.outcome.cls, "FEASIBLE_BEST")
        self.assertEqual([r["metric"] for r in self.payload(a)["claims"] if r["type"] == "ranking"], ["AE"])
        r = self.check(a, self.template(a))
        self.assertEqual(r.status, "pass", r.codes)


if __name__ == "__main__":
    unittest.main()
