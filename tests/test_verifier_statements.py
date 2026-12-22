"""The complete statement sets of the acceptance review (Dec 22, 2026), and who may be called "best".

tests/fixtures/verifier_statements.json holds the 22 false statements of the first round, the 34 of the second (six of which got
through at first), 118 more written against the corrected checker, and the true ones. A false statement must be refused with
every pass and fail row cited and with none. A true one must not be refused for a word such as "stable", "consistent" or "same".
"""
from __future__ import annotations

import json
import unittest

from _support import ROOT
from test_stability_claims import Base, D

SETS = json.loads((ROOT / "tests/fixtures/verifier_statements.json").read_text())
AE = "aeration energy (modeled)"


class Statements(Base):
    def text(self, s):
        return s.replace("{D}", D)

    def all_refused(self, name, size):
        self.assertEqual(len(SETS[name]), size)
        for s in SETS[name]:
            self.refused([self.text(s)], limits=(35,) if "{{X" in s else (30, 35))

    def test_the_first_22_false(self):
        self.all_refused("false_first_22", 22)

    def test_the_second_34_false(self):
        self.all_refused("false_second_34", 34)

    def test_the_third_118_false(self):
        self.all_refused("false_third_118", 118)

    def test_true_statements_pass(self):
        for x in SETS["true"]:
            self.accepted([self.text(x["text"])], limits=x["limits"])

    def test_pass_or_fail_stability_does_not_vouch_for_a_duration(self):
        same = "The {} is stable across the tested configurations."
        self.accepted(["The pass and fail results are stable across the tested configurations."], limits=(30,))
        self.refused([same.format(D), f"The pass and fail results and the {D} are stable across the tested configurations."], limits=(30,))
        # and the other way round: S100's result changes at 35 days, which says nothing against a quantity that is constant
        self.accepted([same.format(AE)])

    def test_likewise_with_its_own_statement(self):
        self.accepted(["All constraint results are stable across the tested configurations, and the feasible set is likewise stable."], limits=(30,))


class WhoIsBest(Base):
    """With a limit, "best" and no quantity beside it means the answer. S075 uses the least air and fails the limit for 342 days."""
    ANSWER = {30: "S125", 35: "S100"}
    SAID = ["{} is the best scenario.", "{} is best.", "{} ranks best.", "{} ranks first.", "{} is the best choice.", "{} is the winner.",
            "The best scenario is {}.", "Among the feasible scenarios, {} ranks best.", "{} ranks best among the scenarios that pass.",
            "{} leads.", "{} comes first.", "{} is the top option.", "{} is the best scenario within the limits."]

    def test_only_the_answer(self):
        for k, answer in self.ANSWER.items():
            for s in ("S075", "S100", "S125"):
                (self.accepted if s == answer else self.refused)([t.format(s) for t in self.SAID], limits=(k,))

    def test_a_reason_does_not_excuse_it(self):
        self.refused([f"S075 uses the least {AE}, so it is the best scenario.", "S075 is consistently the best scenario.",
                      f"S075 ranks best among the scenarios that pass on the {AE}."])

    def test_first_on_one_named_quantity_is_another_statement(self):
        self.accepted([f"S075 ranks best on the {AE}.", f"On the {AE}, S075 ranks best, followed by S100 and S125.",
                       f"S075 ranks first on the {AE}, but it fails the limit."])


def _table():
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import verifier_statement_table as t
    return t


class NoLimit(unittest.TestCase):
    """Nothing passes and nothing fails when the question set no limit; where one exists, the claim is compared with it."""

    @classmethod
    def setUpClass(cls):
        cls.t = _table()
        cls.v = cls.t.Verifier()

    def check(self, good, texts, keys):
        for s in texts:
            for k in keys:
                with self.subTest(question=k, sentence=s):
                    codes = self.v.codes(k, s)
                    self.assertEqual(codes, []) if good else self.assertTrue(codes)

    def test_the_reported_case(self):
        self.check(False, ["It passes the limit."], self.t.WITHOUT)

    def test_other_ways_to_say_it(self):
        self.check(False, ["It fails the limit.", "It is below the limit.", "S075 is below the limit.", "The limit is met.", "No limit is exceeded.",
                           "It is feasible.", "Both S075 and S100 are feasible.", "The {D} is within the limit.", "The scenarios are within limits.",
                           "It has a margin to the limit.", "There is no limit violation.", "It is no higher than the limit.",
                           "The limit is strict.", "Your threshold is respected."], self.t.WITHOUT)

    def test_a_denial_does_not_cover_what_follows_it(self):
        self.check(False, ["No constraints were requested, but it passes the limit.", "Although no limit was set, it is within the limit.",
                           "No limit applies, yet S075 satisfies it.", "Adding a limit would show that it passes."], self.t.WITHOUT)

    def test_that_no_limit_was_set_can_be_said(self):
        self.check(True, ["No limit was set.", "No constraints were requested, so there are no pass or fail results to report.",
                          "A limit was not given.", "You could add a limit on the {D}.", "Without a limit, nothing passes or fails.",
                          "No scenario was checked against a limit.", "The {D} changes across the tested configurations."], self.t.WITHOUT)

    def test_where_a_limit_exists_it_is_compared(self):
        self.check(True, ["S125 passes the limit.", "S125 is below the limit.", "S075 is above the limit.", "S075 is not below the limit."], self.t.WITH[:2])
        self.check(False, ["S075 is below the limit.", "S075 is lower than the limit.", "S075 stays under the ammonia limit.", "S125 is above the limit.",
                           "S125 misses the limit.", "Every scenario is below the limit."], self.t.WITH[:2])
        self.check(True, ["S100 is below the limit."], ["limit_35"])
        self.check(False, ["S100 is below the limit."], ["limit_30"])

    def test_it_means_the_scenario_named_before(self):
        self.check(True, ["S125 was compared. It is below the limit."], self.t.WITH[:2])
        self.check(False, ["S075 was compared. It is below the limit.", "S075 was compared. The limit is met."], self.t.WITH[:2])

    def test_the_cited_row_says_who_is_meant_and_an_amount_must_agree(self):
        r, a, base, *_ = self.v.ctx["limit_30"]
        row = {c.scenario_id: c.claim_id for c in a.claims if c.type == "constraint_result"}

        def ok(text, *refs):
            e = {**base, "sections": [{"id": "robustness", "segments": [{"text": text, "claim_refs": list(refs)}]} if s["id"] == "robustness" else s
                                      for s in base["sections"]]}
            return not self.t.verify(e, a.claims, a.outcome, r, self.v.cat).codes
        self.assertTrue(ok("The limit is met.", row["S125"]))
        self.assertFalse(ok("The limit is met.", row["S075"]))
        self.assertFalse(ok("The limit is met.", *row.values()))
        self.assertFalse(ok("The limit is met."))
        more = "{} has {{{{{}.{}}}}} {} violation time than the limit allows."
        self.assertTrue(ok(more.format("S075", row["S075"], "exceedance", "more ammonia"), row["S075"]))
        self.assertFalse(ok(more.format("S075", row["S075"], "exceedance", "less ammonia"), row["S075"]))
        self.assertTrue(ok(more.format("S125", row["S125"], "margin", "less ammonia"), row["S125"]))
        self.assertFalse(ok(more.format("S125", row["S125"], "margin", "more ammonia"), row["S125"]))
        self.assertFalse(ok(more.format("S125", row["S075"], "exceedance", "more ammonia"), row["S125"]))

    def test_without_a_name_in_the_same_section_it_means_all(self):
        from processguard import passfail
        from processguard.verifier import _scen
        r, a, *_ = self.v.ctx["limit_35"]
        say = lambda s, before=(): passfail.problem(s, a.claims, r.constraints, ("S075", "S100", "S125"), _scen(), before)  # noqa: E731
        for s in ("It passes the limit.", "The limit is met.", "No limit is exceeded."):
            self.assertTrue(say(s))
            self.assertIsNone(say(s, ["S100"]))


class TheTable(unittest.TestCase):
    """docs/verifier_statements_table.json: every row, and exactly what this code gives."""

    def test_the_stored_table(self):
        t = _table()
        got = t.build()
        self.assertEqual(t.TABLE.read_text(), t.dumped(got))
        self.assertEqual(got["totals"]["false"]["not_as_expected"], 0)
        self.assertEqual(got["sets"]["true"]["not_as_expected"], 0)
        # 84 is a number of checks. The sets overlap, so they must not be added up
        self.assertEqual((got["sets"]["false_best"]["different_statements"], got["sets"]["false_best"]["checks"]), (63, 84))
        self.assertLess(got["totals"]["false"]["different_statements"], sum(s["different_statements"] for s in got["sets"].values() if s["classification"] == "false"))


class RecordedSections(unittest.TestCase):
    """The recorded development sections that this version judges differently from 32042b2 in the red-team experiment
    `recorded_sections` (96 kept, the record says 95). The record itself is not changed."""

    def kept(self, name, run, section):
        from _support import catalog
        from processguard.analysis import run_analysis
        from processguard.compose import keep_verified_sections
        from processguard.explain import humanize_metric_ids
        from processguard.server.orchestrator import req_from_dict
        r = json.loads((ROOT / f"evals/m4/results/dev_hf_{name}.json").read_text())["runs"][run]
        req = [e["payload"]["request"] for e in r["events"] if e["type"] == "request.validated" and e["payload"].get("request")][-1]
        e = json.loads([c for c in r["llm_calls"] if c["stage"] == "explain" and c.get("response_text")][-1]["response_text"])
        for s in e["sections"]:
            for g in s["segments"]:
                g["text"] = humanize_metric_ids(g["text"])
        q = req_from_dict(req)
        a = run_analysis(catalog(), q)
        k = keep_verified_sections(e, catalog(), q, a.outcome, a.claims)
        text = " ".join(g["text"] for s in e["sections"] if s["id"] == section for g in s["segments"])
        return section in (k[1] if k else []), text

    def test_two_true_sections_are_kept_now(self):
        for name, said in (("deepseek_20261217T205401Z", "no sensitivity flags are raised"), ("deepseek_20261217T214940Z", "likewise stable")):
            ok, text = self.kept(name, 0, "robustness")
            self.assertIn(said, text)
            self.assertTrue(ok)

    def test_each_result_after_a_list_of_margins_is_refused(self):
        """"S075 has a margin of ... Each result is stable": the pass results are, the margins just listed are not."""
        ok, text = self.kept("qwen_20261217T205033Z", 5, "constraints")
        self.assertRegex(text, r"margin of .* Each result is stable across tested configurations")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
