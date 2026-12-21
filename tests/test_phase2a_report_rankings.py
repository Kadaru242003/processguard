"""Phase 2A follow-up (Dec 21, 2026): the deterministic report shows only the ranking the request asked for.

A lookup's headline says nothing was ranked, but its report went on to list "Rankings among tested scenarios" for every
metric, and every ranking claim in its provenance appendix. The engine still ranks every metric it retrieves (those
claims stay in the analysis, the store and the evidence bundle); the report now shows a ranking only for the request's
objective, reports a tie as a tie, and labels the EQI and OCI Pareto set as context that is not a ranking.

Every question here is new; none comes from the frozen 50, 60 or 80-question sets.
"""
import json
import re
import sys
import unittest

import _m2
from _support import ROOT, catalog

from processguard.analysis import run_analysis
from processguard.explain import explain_payload, template_explanation
from processguard.report import render_report, requested_rankings, shown_claims
from processguard.request import AnalysisRequest, Constraint, Objective
from processguard.verifier import verify

sys.path.insert(0, str(ROOT / "tools"))
import verify_bundle  # noqa: E402

RANK_HEADING = re.compile(r"^## Rank", re.M)
APPENDIX_RANK_ROW = re.compile(r"^\| (C\d+) \| ranking \|", re.M)
RANK_WORDS = re.compile(r"\branks? (?:best|first)\b|\branked (?:best|first)\b|\btop-ranked\b", re.I)


def appendix(md):
    return md.split("## Provenance appendix", 1)[1]


def dynamic(md):
    return md.split("<!-- dynamic:start -->", 1)[1].split("<!-- dynamic:end -->", 1)[0]


def appendix_ids(md):
    return set(re.findall(r"^\| (C\d+) \|", appendix(md), re.M))


def run_text(text):
    """Rules-only reader end to end: (stored analysis, outcome dict, stored claims, bundle)."""
    store, orch = _m2.mem_orch()
    aid = _m2.run_text(orch, text)
    a = store.get(aid)
    return a, json.loads(a["outcome_json"]), store.claims(aid), orch.bundle(aid)


class Direct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()

    def analyse(self, **kw):
        a = run_analysis(self.cat, AnalysisRequest(**kw))
        return a, render_report(self.cat, a)

    # ------------------------------------------------------------------ lookups: no ranking shown
    def test_pure_lookup_has_no_ranking_section_or_appendix_rows(self):
        a, md = self.analyse(scenario_ids=("S075", "S125"), extra_metrics=("fw_mean_SNH", "MP"), comparison_requested=True)
        self.assertIn("nothing was ranked", a.outcome.headline)
        self.assertIsNone(RANK_HEADING.search(md))
        self.assertEqual(APPENDIX_RANK_ROW.findall(md), [])
        # the engine's ranking claims are kept for the analysis; only the report leaves them out
        self.assertTrue(a.claims_of("ranking"))
        self.assertEqual(requested_rankings(a.request), frozenset())
        self.assertFalse([c for c in shown_claims(a) if c.type == "ranking"])

    def test_lookup_keeps_requested_values_and_their_provenance(self):
        a, md = self.analyse(scenario_ids=("S075", "S125"), extra_metrics=("fw_mean_SNH", "MP"), comparison_requested=True)
        self.assertIn("## Requested values", md)
        mv = {(c.scenario_id, c.metric_id): c for c in a.claims_of("metric_value")}
        for s in ("S075", "S125"):
            for m in ("fw_mean_SNH", "MP"):
                c = mv[(s, m)]
                self.assertIn(f"`{m}`): {c.rendered} [{c.claim_id}]", md)
                self.assertIn(f"| {c.claim_id} | metric_value | {c.rendered} |", appendix(md))

    def test_multi_metric_lookup_shows_no_ranking_for_the_named_metrics(self):
        a, md = self.analyse(scenario_ids=("S075", "S125"), extra_metrics=("EQI", "OCI", "AE"), comparison_requested=True)
        self.assertIsNone(a.request.objective)
        self.assertIsNone(RANK_HEADING.search(md))
        self.assertNotIn("lowest S", dynamic(md))
        self.assertEqual(APPENDIX_RANK_ROW.findall(md), [])
        self.assertIn("## Requested values", md)

    def test_lookup_with_limits_but_no_goal_has_no_ranking_section(self):
        a, md = self.analyse(constraints=(Constraint("viol_days_SNH", "<=", 10.0),), extra_metrics=("EQI",),
                             comparison_requested=True)
        self.assertIsNone(a.request.objective)
        self.assertIn("## Constraint screening", md)
        self.assertIn("Feasible set:", md)
        self.assertIsNone(RANK_HEADING.search(md))
        self.assertEqual(APPENDIX_RANK_ROW.findall(md), [])
        for c in a.claims_of("constraint_result") + a.claims_of("feasibility"):
            self.assertIn(f"| {c.claim_id} | {c.type} |", appendix(md))

    # ------------------------------------------------------------------ explicit rankings: only the requested metric
    def test_explicit_ranking_shows_only_the_requested_metric(self):
        a, md = self.analyse(objective=Objective("EQI"), comparison_requested=True)
        rk = next(c for c in a.claims_of("ranking") if c.metric_id == "EQI")
        self.assertIn("## Ranking among tested scenarios (requested metric)", md)
        lines = re.search(r"## Ranking[^\n]*\n\n((?:- .*\n)+)", md).group(1).strip().splitlines()
        self.assertEqual(lines, [f"- Effluent Quality Index: lowest {rk.rendered} [{rk.claim_id}]; robustness: Best robust"])
        self.assertEqual(APPENDIX_RANK_ROW.findall(md), [rk.claim_id])
        self.assertEqual(a.outcome.comparison["claim_refs"]["ranking"], rk.claim_id)

    def test_tie_is_reported_as_a_tie_with_its_robustness(self):
        a, md = self.analyse(objective=Objective("viol_days_TSS"), comparison_requested=True)
        self.assertEqual(a.outcome.comparison["status"], "TIE")
        rk = next(c for c in a.claims_of("ranking") if c.metric_id == "viol_days_TSS")
        self.assertFalse(rk.detail["best_is_material"])
        line = next(x for x in md.splitlines() if x.startswith("- TSS violation duration") and rk.claim_id in x)
        self.assertIn("tied for lowest within the materiality threshold (" + ", ".join(rk.detail["tied_with_best"]) + ")",
                      line)
        self.assertIn("no scenario is ranked ahead", line)
        self.assertIn("robustness: Best inconclusive", line)
        self.assertNotIn(f"lowest {rk.rendered} [", line)
        self.assertIn("- Result: tied within the materiality threshold", md)
        self.assertEqual(APPENDIX_RANK_ROW.findall(md), [rk.claim_id])

    def test_goal_with_limits_shows_only_the_goal_and_says_it_is_before_the_limits(self):
        a, md = self.analyse(constraints=(Constraint("viol_days_SNH", "<=", 360.0),), objective=Objective("AE"))
        self.assertEqual(a.outcome.cls, "FEASIBLE_BEST")
        lines = re.search(r"## Ranking[^\n]*\n\n((?:- .*\n)+)", md).group(1).strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("- Aeration energy"))
        self.assertIn("before any limit is applied", lines[0])

    # ------------------------------------------------------------------ Pareto and citations
    def test_pareto_section_is_kept_and_labelled_as_not_a_ranking(self):
        for kw in ({"comparison_requested": True}, {"objective": Objective("EQI"), "comparison_requested": True}):
            a, md = self.analyse(**kw)
            p = a.claims_of("pareto")[0]
            self.assertIn(f"- Non-dominated: {p.rendered} [{p.claim_id}]", md)
            self.assertIn("This is not a ranking.", md)

    def test_a_values_question_gets_no_pareto_set(self):
        # Dec 21 (intent): which scenario dominates which is a comparison that a values question did not ask for
        a, md = self.analyse(scenario_ids=("S075", "S125"), extra_metrics=("MP",), comparison_requested=True)
        p = a.claims_of("pareto")[0]        # still computed, and still in the evidence
        self.assertNotRegex(md, r"Pareto|[Dd]ominated| minus S")
        self.assertNotIn(f"| {p.claim_id} |", md)

    def test_every_claim_the_report_cites_is_in_its_appendix(self):
        for kw in ({"scenario_ids": ("S075", "S125"), "extra_metrics": ("fw_mean_SNH", "MP"), "comparison_requested": True},
                   {"objective": Objective("EQI"), "comparison_requested": True},
                   {"objective": Objective("viol_days_TSS"), "comparison_requested": True},
                   {"constraints": (Constraint("viol_days_SNH", "<=", 360.0),), "objective": Objective("AE")}):
            a, md = self.analyse(**kw)
            cited = set(re.findall(r"\[(C\d+)\]", dynamic(md)))
            self.assertTrue(cited)
            self.assertLessEqual(cited, appendix_ids(md), kw)

    def test_explanation_citing_a_hidden_ranking_row_is_rejected(self):
        a, _ = self.analyse(scenario_ids=("S075", "S125"), extra_metrics=("MP",), comparison_requested=True)
        rk = next(c for c in a.claims_of("ranking") if c.metric_id == "EQI")
        e = template_explanation(explain_payload(self.cat, a.request, a.outcome, a.claims))
        e["sections"][-1]["segments"].append({"text": f"On EQI the record is {{{{{rk.claim_id}}}}}.", "claim_refs": []})
        self.assertIn("RANKING_NOT_REQUESTED", verify(e, a.claims, a.outcome, a.request, self.cat).codes)


class EndToEnd(unittest.TestCase):
    """Rules-only reader: headline, explanation, verifier and report agree, and the bundle re-checks offline."""
    QUESTIONS = {
        "lookup": ("What is the flow-weighted mean ammonia concentration and the methane production for S075 and S125?",
                   None),
        "multi_lookup": ("Show the EQI, OCI and aeration energy of S075 and S125.", None),
        "limits_only": ("Keep ammonia violations under 10 days.", None),
        "ranking": ("Rank the scenarios by EQI.", "EQI"),
        "tie": ("Rank S075, S100 and S125 by TSS violation days.", "viol_days_TSS"),
    }

    @classmethod
    def setUpClass(cls):
        cls.cat = catalog()
        cls.runs = {k: run_text(q) for k, (q, _) in cls.QUESTIONS.items()}

    def test_ranking_section_only_when_asked(self):
        for k, (q, goal) in self.QUESTIONS.items():
            a, out, claims, bundle = self.runs[k]
            self.assertEqual(a["state"], "COMPLETED", k)
            det = a["deterministic_report_md"]
            rows = APPENDIX_RANK_ROW.findall(det)
            if goal is None:
                self.assertIsNone(RANK_HEADING.search(det), k)
                self.assertEqual(rows, [], k)
            else:
                self.assertIsNotNone(RANK_HEADING.search(det), k)
                want = [c["claim_id"] for c in claims if c["type"] == "ranking" and c["metric_id"] == goal]
                self.assertEqual(rows, want, k)
            # the stored claims keep every ranking the engine computed
            self.assertTrue([c for c in claims if c["type"] == "ranking"], k)

    def test_headline_explanation_verifier_and_report_agree(self):
        for k, (q, goal) in self.QUESTIONS.items():
            a, out, claims, bundle = self.runs[k]
            final = a["final_report_md"]
            expl = final.split("## Explanation (verified)", 1)[1]
            self.assertEqual(json.loads(a["verification_json"])["status"], "pass", k)
            if goal is None:
                self.assertIsNone(RANK_WORDS.search(expl), k)
                self.assertNotIn("ranks first", out["headline"], k)
            # every claim the final report cites, explanation included, is listed in its appendix
            self.assertLessEqual(set(re.findall(r"\[(C\d+)\]", dynamic(a["deterministic_report_md"]))),
                                 appendix_ids(a["deterministic_report_md"]), k)
        self.assertIn("nothing was ranked", self.runs["lookup"][1]["headline"])
        self.assertIn("tied", self.runs["tie"][1]["headline"])

    def test_bundles_recheck_offline(self):
        for k in self.QUESTIONS:
            bundle = self.runs[k][3]
            rows = verify_bundle.check(bundle, cat=self.cat)
            self.assertEqual([r["name"] for r in rows if r["ok"] is False], [], k)


if __name__ == "__main__":
    unittest.main()
