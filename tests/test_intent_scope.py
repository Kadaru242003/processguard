"""An answer says only what the question asked for (Dec 21, 2026, processguard/scope.py).

9d35b6e rejected a list of ranking phrases, so the next paraphrase passed ("leads on", "takes first place", "is superior
to"), and with a goal set it accepted "S075 ranks best" although S100 does. The scope of the request now decides which
claims may be used, and without a goal a sentence may use only a closed vocabulary.
"""
import copy
import gzip
import json
import sys
import unittest

from _support import ROOT, catalog

from processguard import scope
from processguard.analysis import run_analysis
from processguard.explain import explain_payload, repair_hint, template_explanation
from processguard.report import RANKINGS_FORMAT, render_report, report_format_of
from processguard.request import AnalysisRequest, Constraint, Objective
from processguard.server.orchestrator import req_from_dict
from processguard.verifier import verify

sys.path.insert(0, str(ROOT / "tools"))
import verify_bundle  # noqa: E402

ASKED_FOR = ["S125 ranks best.", "S100 leads on effluent quality.", "S100 is superior to S075.", "S075 takes first place.",
             "S125 outperforms S100.", "S075 has the lowest operating cost index.", "S100 is the strongest option."]
MORE = ["S075 is preferable.", "S125 is the clear favourite.", "S075 beats S100.", "S075 edges out S100.",
        "S100 comes out on top.", "S075 is the cheapest to run.", "S075 tops the table.", "S100 has the edge.",
        "S075 shows a more attractive value.", "Not surprisingly, S125 ranks best.", "No scenario beats S100.",
        "S100 is unmatched.", "S100 is second to none.", "S075, then S100, then S125.", "S075 is better than S100.",
        "S075 costs less to operate than S125.", "S075 is ahead of the others.", "S100 dominates S125.",
        "S125 trails S100.", "S100 is a cut above S125.", "Pick S100.", "S100 shines on effluent quality.",
        "Only S125 is competitive.", "S075 is number one.", "The honours go to S100.", "S100 is above S075.", "S100 is over the others.", "S125 lags behind S100."]
FINE = ["The values are listed for S075, S100 and S125.", "Nothing was ranked; the values are listed as the data gives them.",
        "No scenario is ranked first, because the question asked only for values.", "S075 and S125 were not ranked.",
        "The operating cost index for S075 is reported in the table.",
        "S100 still has some modeled total nitrogen (Ntot) violation time, which your request did not limit."]


class Scope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        run = lambda **k: run_analysis(cls.cat, AnalysisRequest(**k))  # noqa: E731
        cls.values = run(extra_metrics=("OCI",), comparison_requested=True)
        cls.limits = run(constraints=(Constraint("viol_days_Ntot", "<=", 200.0),))
        cls.compare = run(comparison_requested=True)
        cls.eqi = run(objective=Objective("EQI"), comparison_requested=True)
        cls.tie = run(objective=Objective("viol_days_TSS"), comparison_requested=True)

    def codes(self, a, text, refs=(), asserts=()):
        e = template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, []))
        e["sections"][-1]["segments"].append({"text": text, "claim_refs": list(refs)})
        e["assertions"] += list(asserts)
        return verify(e, a.claims, a.outcome, a.request, self.cat).codes

    def test_scope_comes_from_the_request(self):
        for a, want in ((self.values, "values"), (self.limits, "limits"), (self.compare, "comparison"), (self.eqi, "ranking")):
            self.assertEqual(scope.scope_of(a.request), want)

    def test_every_template_explanation_passes(self):
        for a in (self.values, self.limits, self.compare, self.eqi, self.tie):
            e = template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims, 1, []))
            r = verify(e, a.claims, a.outcome, a.request, self.cat)
            self.assertEqual(r.status, "pass", [f for c in r.checks for f in c["failures"]])

    def test_no_ranking_wording_without_a_goal(self):
        for name in ("values", "limits", "compare"):
            for t in ASKED_FOR + MORE:
                if name != "values" and t == "S100 dominates S125.":
                    continue        # the computed Pareto result, shown as context outside a values question
                with self.subTest(scope=name, text=t):
                    self.assertTrue(set(self.codes(getattr(self, name), t)), t)

    def test_neutral_wording_passes_without_a_goal(self):
        for name in ("values", "limits", "compare"):
            for t in FINE:
                with self.subTest(scope=name, text=t):
                    self.assertEqual(self.codes(getattr(self, name), t), [])

    def test_a_checked_comparison_is_for_comparisons_only(self):
        t = "S075 has a lower operating cost index than S100."
        self.assertEqual(self.codes(self.compare, t), [])
        self.assertIn("RANKING_NOT_REQUESTED", self.codes(self.values, t))
        self.assertIn("CONTRADICTS_COMPUTED_RESULT", self.codes(self.compare, "S100 has a lower operating cost index than S075."))

    def test_with_a_goal_only_the_winner_is_put_in_front(self):
        for t in ("S100 ranks best.", "S100 leads on effluent quality.", "S100 is superior to S075.",
                  "S075 is not the best option on effluent quality."):
            self.assertEqual(self.codes(self.eqi, t), [], t)
        for t in ("S075 ranks best.", "S075 leads on effluent quality.", "S125 is superior to S075.", "S075 takes first place.",
                  "S075 tops the table.", "S125 is the strongest option.", "Not surprisingly, S125 ranks best.",
                  "S075 leads on operating cost.", "S075 ranks best on operating cost.", "S100 is best overall."):
            self.assertTrue(self.codes(self.eqi, t), t)
        self.assertIn("RANKING_CONTRADICTS_RESULT", self.codes(self.eqi, "S075 ranks best."))

    def test_a_tie_has_no_winner(self):
        for s in ("S075", "S100", "S125"):
            self.assertTrue(self.codes(self.tie, f"{s} ranks best."), s)

    def test_dominance_must_be_the_computed_pair(self):
        self.assertEqual(self.codes(self.compare, "S125 is dominated by S100."), [])
        self.assertIn("CONTRADICTS_COMPUTED_RESULT", self.codes(self.compare, "S075 dominates S100."))

    def test_withheld_claims_are_not_sent_cited_or_reported(self):
        a = self.values
        hidden = [c for c in a.claims if not scope.permitted(c, a.request)]
        self.assertEqual({c.type for c in hidden}, {"ranking", "pareto", "difference"})
        sent = {r["id"] for r in explain_payload(self.cat, a.request, a.outcome, a.claims)["claims"]}
        md = render_report(self.cat, a)
        for c in hidden:
            self.assertNotIn(c.claim_id, sent)
            self.assertNotIn(f"[{c.claim_id}]", md)
            self.assertIn("RANKING_NOT_REQUESTED", self.codes(a, "The values are listed.", refs=[c.claim_id]))
        self.assertNotRegex(md, r"Pareto|[Dd]ominated|[Ll]owest|[Rr]anks|best")

    def test_the_repair_hint_names_the_word(self):
        e = {"sections": [{"id": "summary", "segments": [{"text": "S100 shines.", "claim_refs": []}]}], "assertions": []}
        a = self.values
        f = [x for c in verify(e, a.claims, a.outcome, a.request, self.cat).checks for x in c["failures"]]
        self.assertIn('The word "shines"', " ".join(repair_hint(x, a.claims) for x in f))


class BundlesOf9d35b6e(unittest.TestCase):
    """Bundles made by the previous candidate re-check offline in their own report format and wording rules."""
    def test_they_all_pass_and_name_the_format(self):
        old = json.loads(gzip.decompress((ROOT / "tests" / "data" / "bundles_made_by_9d35b6e.json.gz").read_bytes()))
        self.assertTrue(old["made_by"].startswith("9d35b6e"))
        cat = catalog()
        for k, b in old["bundles"].items():
            with self.subTest(bundle=k):
                self.assertEqual(report_format_of(b["deterministic_report_md"]), RANKINGS_FORMAT)
                rows = verify_bundle.check(b, cat=cat)
                self.assertEqual([r["name"] for r in rows if r["ok"] is False], [])
                self.assertIn("report format requested-rankings", next(r for r in rows if r["name"] == "Report")["detail"])
                bad = copy.deepcopy(b)
                bad["deterministic_report_md"] = bad["deterministic_report_md"].replace("requested-rankings", "requested-scope")
                if k == "lookup":
                    self.assertTrue([r for r in verify_bundle.check(bad, cat=cat) if r["ok"] is False])

    def test_claims_are_unchanged(self):
        old = json.loads(gzip.decompress((ROOT / "tests" / "data" / "bundles_made_by_9d35b6e.json.gz").read_bytes()))
        for k, b in old["bundles"].items():
            if b["state"].startswith("COMPLETED"):
                a = run_analysis(catalog(), req_from_dict(b["request"]))
                self.assertEqual(a.outcome.headline, b["outcome"]["headline"], k)
                self.assertEqual(len(a.claims), len(b["claims"]), k)


if __name__ == "__main__":
    unittest.main()
