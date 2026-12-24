"""Every condition in a question keeps its own pollutant, direction, threshold, unit, statistic and period, from the words through
the clarification to the result and the report (review of Dec 22). A condition that cannot be kept is asked about or declined, and
nothing is computed while one is open."""
import json
import unittest

import _m2
from processguard.interpret import empty_interpretation
from processguard.llm_contract import NONE, adapt_interpretation
from processguard.metrics import METRICS
from processguard.providers import MockProvider
from processguard.validator import validate
from test_judge_tour import tour_questions
from test_m2_api import Server

RAN = {"tool.started", "plan.created", "outcome.decided"}


class Case(unittest.TestCase):
    provider = None

    def ask(self, text, **kw):
        self.store, self.orch = _m2.mem_orch(**kw)
        self.aid = _m2.run_text(self.orch, text)
        return self

    def col(self, name):
        return _m2.jload(self.store.get(self.aid)[name])

    @property
    def state(self):
        return self.store.get(self.aid)["state"]

    def parts(self):
        return {i["text"]: i for i in self.col("interpreted_json").get("clause_ledger") or []}

    def read(self):
        return [(c["metric"], c["operator"], c["value"]) for c in self.col("interpreted_json")["constraints"]]

    def assertOpen(self, *texts):
        """These parts are open, and nothing was computed."""
        self.assertEqual(self.state, "AWAITING_CLARIFICATION")
        self.assertEqual([t for t, i in self.parts().items() if i["status"] == "open"], list(texts))
        a = self.store.get(self.aid)
        self.assertEqual((a["request_json"], a["outcome_json"], a["bundle_sha256"], a["final_report_md"]), (None,) * 4)
        self.assertFalse(RAN & {e["type"] for e in self.store.events(self.aid)})
        self.assertEqual(self.store.tool_results(self.aid), [])

    def assertOffers(self, text, op, value, *metrics):
        lim = self.parts()[text]["limit"]
        self.assertEqual((lim["operator"], lim["value"], lim["options"]), (op, float(value), list(metrics)))

    def pick(self, text, metric):
        """What the page sends for one of the offered cards."""
        it = self.parts()[text]
        self.assertIn(metric, it["limit"]["options"])
        _m2.answer(self.orch, self.aid, {"form": {"clauses": {it["id"]: {"action": "limit", "constraint": {
            "metric": metric, "operator": it["limit"]["operator"], "value": it["limit"]["value"]}}}}})

    def leave_out(self, text):
        _m2.answer(self.orch, self.aid, {"form": {"clauses": {self.parts()[text]["id"]: {"action": "exclude"}}}})

    def assertResult(self, limits, goal=None, left_out=()):
        """The request, the feasible set, the winner and the report are those of exactly these limits."""
        self.assertIn(self.state, ("COMPLETED", "COMPLETED_FALLBACK"))
        req, out, cat = self.col("request_json"), self.col("outcome_json"), _m2.catalog()
        self.assertEqual(sorted((c["metric"], c["operator"], c["value"]) for c in req["constraints"]), sorted((m, o, float(v)) for m, o, v in limits))
        self.assertEqual((req["objective"] or {}).get("metric"), goal)
        test = {"<": lambda x, v: x < v, "<=": lambda x, v: x <= v, ">": lambda x, v: x > v, ">=": lambda x, v: x >= v}
        val = lambda s, m: cat.value(s, req["config_id"], m).value  # noqa: E731
        ok = [s for s in cat.scenarios if all(test[o](val(s, m), v) for m, o, v in limits)]
        if limits:
            self.assertEqual(sorted(out["feasible_set"]), sorted(ok))
        if goal:
            self.assertEqual(out["best"], min(ok, key=lambda s: val(s, goal)) if ok else None)
        md = self.store.get(self.aid)["final_report_md"]
        for m, o, v in limits:
            self.assertIn(m, md)
        self.assertEqual([c["text"] for c in req.get("clauses") or [] if c["status"] == "excluded"], list(left_out))
        self.assertEqual("Partial answer" in md, bool(left_out))
        for t in left_out:
            self.assertIn(t, md)
        return ok

    def assertDeclined(self, *said):
        self.assertEqual(self.state, "REJECTED_UNSUPPORTED")
        req = self.col("request_json")
        self.assertEqual((req["constraints"], req["objective"]), ([], None))
        self.assertEqual([t["tool"] for t in self.store.tool_results(self.aid) if t["tool"] != "list_supported_scenarios"], [])
        spans = " | ".join(u["source_span"] for u in req["unsupported"])
        for w in said:
            self.assertIn(w, spans)


class Exclusions(Case):     # A
    def test_the_stated_exclusion_can_never_be_reversed(self):
        for text, goal in (("Drop any run where TSS exceeds 15.89 mg/L", None),
                           ("Drop any run where TSS exceeds 15.89 mg/L, then minimise aeration energy.", "AE")):
            for metric in ("fw_mean_TSS", "p95_TSS"):
                with self.subTest(text, metric=metric):
                    self.ask(text).assertOpen("Drop any run where TSS exceeds 15.89 mg/L")
                    self.assertOffers("Drop any run where TSS exceeds 15.89 mg/L", "<=", 15.89, "fw_mean_TSS", "p95_TSS")
                    self.assertIn("The runs to drop are left out, so a run passes when it is at or below 15.89 mg/L",
                                  self.col("interpreted_json")["clarifications"][0]["question"])
                    with self.assertRaises(ValueError):
                        _m2.answer(self.orch, self.aid, {"form": {"clauses": {"q1": {"action": "limit", "constraint": {
                            "metric": metric, "operator": ">", "value": 15.89}}}}})
                    self.pick("Drop any run where TSS exceeds 15.89 mg/L", metric)
                    ok = self.assertResult([(metric, "<=", 15.89)], goal)
                    self.assertNotIn("S125", ok)

    def test_other_ways_to_say_it(self):
        for text, part, op in (("Remove runs with TSS at or above 15.89 mg/L, lowest OCI", "Remove runs with TSS at or above 15.89 mg/L", "<"),
                               ("Skip every option whose TSS is over 15.89 mg/L, lowest OCI", "Skip every option whose TSS is over 15.89 mg/L", "<="),
                               ("Drop any run in which TSS is over 15.89 mg/L", "Drop any run in which TSS is over 15.89 mg/L", "<="),
                               ("Exclude scenarios where TSS is above 15.89 mg/L.", "Exclude scenarios where TSS is above 15.89 mg/L", "<=")):
            with self.subTest(text):
                self.ask(text).assertOpen(part)
                self.assertOffers(part, op, 15.89, "fw_mean_TSS", "p95_TSS")

    def test_an_exclusion_that_is_not_plain_offers_no_direction(self):
        for text in ("Do not drop any run where TSS exceeds 15.89 mg/L", "Drop any scenario that fails to keep TSS under 15.89 mg/L",
                     "If TSS exceeds 15.89 mg/L, drop it. Lowest OCI?", "Runs with TSS above 15.89 mg/L should be dropped, lowest OCI",
                     "Drop any run where TSS exceeds 15.89 mg/L and ammonia exceeds 2 mg/L", "TSS above 15.89 mg/L, lowest OCI"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", []))
                self.assertTrue(all(i["limit"]["options"] == [] for i in self.parts().values()))

    def test_either_of_two_exclusions(self):
        self.ask("Drop runs where TSS is above 15.89 mg/L or ammonia is above 2 mg/L")
        self.assertOffers("ammonia is above 2 mg/L", "<=", 2, "fw_mean_SNH", "p95_SNH")
        self.pick("Drop runs where TSS is above 15.89 mg/L", "fw_mean_TSS")
        self.assertOpen("ammonia is above 2 mg/L")
        self.pick("ammonia is above 2 mg/L", "fw_mean_SNH")
        self.assertResult([("fw_mean_TSS", "<=", 15.89), ("fw_mean_SNH", "<=", 2)])

    def test_the_statistic_is_kept_when_the_comparison_is_exceeds(self):
        self.ask("Avoid runs where the mean TSS exceeds 15.89 mg/L, lowest OCI").assertResult([("fw_mean_TSS", "<=", 15.89)], "OCI")
        self.ask("Avoid runs where the median TSS exceeds 15.89 mg/L, lowest OCI").assertDeclined("median TSS")
        self.ask("Drop any run where mean ammonia exceeds 5 mg/L or p95 TSS exceeds 20.1 mg/L, lowest OCI")
        self.assertResult([("fw_mean_SNH", "<=", 5), ("p95_TSS", "<=", 20.1)], "OCI")

    def test_only_known_wording_turns_a_limit_round(self):
        """"Drop runs that miss ammonia under 2" must never keep the runs that miss it."""
        for text in ("Drop runs failing mean ammonia under 2 mg/L, lowest aeration energy", "Drop runs that miss mean TSS under 15 mg/L, lowest aeration energy",
                     "Drop runs that breach ammonia violations under 30 days, lowest aeration energy", "Drop runs that breach ammonia under 2 mg/L",
                     "Drop runs that fall short of mean ammonia under 2 mg/L", "Drop runs outside mean ammonia under 2 mg/L", "Drop runs that violate ammonia under 2 mg/L",
                     "Drop runs lacking mean ammonia under 2 mg/L", "Drop anything other than runs with mean ammonia under 2 mg/L",
                     # the reviewer's second list: words that look harmless, words after the number, and "under" itself
                     "Drop runs in violation of mean ammonia under 2 mg/L, minimise aeration energy", "Drop runs with violations of mean ammonia under 2 mg/L, lowest OCI",
                     "Drop any run in violation of ammonia violations under 30 days, lowest OCI", "Remove scenarios to get ammonia violations below 30 days, lowest aeration energy",
                     "Drop runs to have mean ammonia under 2 mg/L, lowest OCI", "Drop runs for mean ammonia under 2 mg/L, lowest OCI",
                     "Drop runs in violation of ammonia under 2 mg/L", "Drop runs where mean ammonia under 2 mg/L is violated, minimise aeration energy",
                     "Drop runs where ammonia violations under 30 days is broken, lowest aeration energy", "Drop runs with mean ammonia under 2 mg/L unmet, lowest OCI",
                     "Drop runs where mean ammonia under 2 mg/L fails, lowest OCI", "Ignore runs with mean ammonia under 2 mg/L as the target, lowest OCI",
                     "Drop runs if mean ammonia below 2 mg/L is unachievable, lowest OCI", "Drop the other runs with mean ammonia under 2 mg/L, lowest OCI",
                     "Drop any run in which TSS is under 15.89 mg/L", "Drop runs where mean ammonia at or below 2 mg/L is violated, lowest OCI",
                     "Drop all runs besides those with mean ammonia under 2 mg/L", "Drop runs violating the ammonia limit of 2 mg/L"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "AWAITING_CLARIFICATION")
                self.assertFalse([c for c in self.read() if c[1][0] == ">"])
                self.assertFalse([o for i in self.parts().values() for o in (i.get("limit") or {}).get("options") or ()])

    def test_no_verb_for_leaving_out_is_read_as_keeping(self):
        """Verbs no list here names: the reading must be the lower side, or a question that offers no other."""
        verbs = ("Bin", "Ban", "Veto", "Ditch", "Set aside", "Cut", "Take out", "Don't use", "Do not consider", "Never pick", "Weed out", "Banish")
        for verb in verbs:
            for obj in ("any run where", "runs with", "whatever has", "every option that has", "runs in which the", "any"):
                for cond in ("mean TSS above 15.89 mg/L", "mean TSS at or above 15.89 mg/L", "mean ammonia under 2 mg/L", "ammonia violations under 30 days"):
                    text = f"{verb} {obj} {cond}, lowest aeration energy"
                    with self.subTest(text):
                        self.ask(text)
                        offered = [i["limit"]["operator"] for i in self.parts().values() if (i.get("limit") or {}).get("options")]
                        if "under" in cond:
                            self.assertEqual((self.state, offered), ("AWAITING_CLARIFICATION", []))
                        else:
                            self.assertFalse([o for o in offered if o[0] == ">"])
                            if self.state == "COMPLETED":
                                self.assertEqual({c["operator"][0] for c in self.col("request_json")["constraints"]}, {"<"})
        for text in ("Runs with mean ammonia under 2 mg/L should be binned, lowest OCI", "If mean ammonia is under 2 mg/L, bin it, lowest OCI",
                     "Runs with mean TSS above 15.89 mg/L must be vetoed, lowest OCI"):
            with self.subTest(text):
                self.assertEqual(self.ask(text).state, "AWAITING_CLARIFICATION")

    def test_a_scenario_named_after_an_exclusion_is_not_lost(self):
        for text, sid in (("Exclude runs with ammonia violations above 30 days, and S125, lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days, S075, lowest OCI", "S075"),
                          ("Exclude runs with mean TSS above 15.95 mg/L, and S100, lowest aeration energy", "S100"),
                          ("Drop runs where ammonia is above 2 mg/L, and S125, lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days. Also S125. Lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days; also S125; lowest OCI", "S125"),
                          ("Exclude runs with mean TSS above 15.95 mg/L; also S100; lowest aeration energy", "S100"),
                          ("Exclude runs with mean TSS above 15.95 mg/L. S100 too. Lowest aeration energy", "S100"),
                          ("Exclude S125. Also S075. Lowest OCI", "S075"), ("Exclude OCI above 9200. Also S125. Lowest EQI", "S125"),
                          ("Exclude ammonia violations above 30 days. Also S125. Lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days. S125 and S075 too. Lowest OCI", "S075"),
                          ("Exclude runs with ammonia violations above 30 days; also S125 and S075; lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days, and S125 and S075, lowest OCI", "S125"),
                          ("Exclude runs with ammonia violations above 30 days. Same for S125. Lowest OCI", "S125"),
                          ("Exclude ammonia violations above 30 days. S125 and S075 too. Lowest OCI", "S075"),
                          ("Exclude S100. Same for S125. Lowest OCI", "S125"), ("Avoid S125; also S075; lowest OCI", "S075")):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "AWAITING_CLARIFICATION")
                kinds = [i["kind"] for i in self.parts().values()] + [c["pending"].get("kind") for c in self.col("interpreted_json")["clarifications"]]
                self.assertTrue({"scenarios", "scenario_id"} & set(kinds), kinds)
                self.assertIn(sid, json.dumps(self.col("interpreted_json")["clarifications"]))

    LIMIT = ("viol_days_SNH", "<=", 30.0)

    def test_names_after_an_exclusion_and_a_goal_are_asked_about(self):
        """"Exclude runs above 30 days. Lowest OCI. S125 and S075 too.": left out too, or the ones to use? The limit stays either way."""
        first = "Exclude runs with ammonia violations above 30 days"
        for rest, ids in ((". Lowest OCI. S125 and S075 too.", {"S125", "S075"}), (". Lowest OCI. S125 too.", {"S125"}),
                          (". Lowest OCI. S075.", {"S075"}), (". Lowest OCI. S125. S075.", {"S125", "S075"}),
                          (". Lowest OCI. Also S125. And S075.", {"S125", "S075"}), (", lowest OCI, S125 and S075.", {"S125", "S075"}),
                          ("; rank by OCI; S125, S075 as well", {"S125", "S075"}), (". Lowest OCI. S125 and S075 should go too.", {"S125", "S075"}),
                          (". Lowest OCI. Get rid of S125 and S075.", {"S125", "S075"}), (". Lowest OCI. Same for S100.", {"S100"}),
                          (". Lowest OCI. S075, S100 and S125 too.", {"S075", "S100", "S125"})):
            with self.subTest(first + rest):
                self.ask(first + rest)
                self.assertEqual(self.read(), [self.LIMIT])
                self.assertOpen("")
                i = self.col("interpreted_json")
                self.assertEqual(i["objective"]["metric"], "OCI")
                self.assertIsNone(i["scenario_ids"])        # neither chosen nor left out
                self.assertFalse(set((i.get("selection_origin") or {})) & {"scenario_ids"})
                q = [c for c in i["clarifications"] if c["pending"]["kind"] == "scenarios"]
                self.assertEqual([set(c["pending"]["named"]) for c in q], [ids])
                self.assertIn("without saying whether to leave out or to use", q[0]["question"])

    def test_a_selecting_word_counts_only_for_the_names_it_stands_beside(self):
        """"Rank by OCI and S125 and S075 too": "rank" is about OCI. "No use for S125": "use" is refused. Nothing runs on those names."""
        for text in (
            "Exclude runs with ammonia violations above 30 days. Rank by OCI and S125 and S075 too.",
            "Exclude runs with ammonia violations above 30 days. Only show lowest OCI and S125 and S075 too.",
            "Exclude runs with ammonia violations above 30 days. Report the lowest OCI and S125 and S075 as well.",
            "Exclude runs with ammonia violations above 30 days. Show me the lowest OCI and also S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Pick the lowest OCI and the same for S125 and S075.",
            "Exclude runs with ammonia violations above 30 days and rank by OCI and S125 and S075 too.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI for S125 and S075, too.",
            "Exclude runs with ammonia violations above 30 days. Rank by OCI and S125 too.",
            "Exclude runs with ammonia violations above 30 days. Rank by OCI and S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. No use for S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Consider S125 gone too.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Refuse to use S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use none of S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. I decided against S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. The only other ones to go are S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Stop using S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Nobody should use S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 is of no use.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. We voted against S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Anything rather than S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use the same rule on S125.",
            "Stop using S125. Lowest OCI.",
            "Nobody should use S125. Lowest OCI.",
            "No use for S125. Lowest OCI.",
            "S125 is of no use. Lowest OCI.",
            "Consider S125 gone. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Pick S100 over S125.",
            "Exclude runs with ammonia violations above 30 days. Pick S100 over S125, lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use S100 when S125 has violations.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Only S125 and S075 have violations.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Only S125, S075 and S100 are bad.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Consider S100 better than S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 is worse than S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 is off the menu.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Pass on S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use S125 instead of S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. For S125 and S075 there are violations.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Show S125 as the one we have.",
            "Pick S100 over S125. Lowest OCI.",
            "Use S100 instead of S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. We are against using S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Minimise use of S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Limit the use of S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use less of S125.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Which is better than S125 and S075?",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Use S125 and S075 less.",
            "Exclude runs with ammonia violations above 30 days. Lowest OCI. Restrict using S125 and S075.",
            "Exclude runs with ammonia violations above 30 days. And runs from S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days, and all runs from S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. And all of S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. And all runs from S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. There are violations in S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. We have violations in S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Ammonia violations are only in S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Worse values for S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. More violations for S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Worse in S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Filter only S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Keep S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Show S125. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Look at S100. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. And in S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. And for S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days, which are S125 and S075, lowest OCI",
            "Exclude runs with ammonia violations above 30 days, which is worse for S125 and S075. Lowest OCI.",
            "S075 and S100: exclude. Lowest OCI.",
            "S075 and S100 have ammonia violations above 30 days, exclude them. Lowest OCI.",
            "S125 must go. Exclude runs with ammonia violations above 30 days. Lowest OCI.",
            "S125 has to go, exclude runs with ammonia violations above 30 days, lowest OCI.",
            "S125 is bad. Exclude runs with ammonia violations above 30 days. Lowest OCI.",
            "S125 and S075 are bad. Exclude runs with ammonia violations above 30 days. Lowest OCI.",
            "S125 and S075 have problems; exclude runs with ammonia violations above 30 days; lowest OCI.",
            "Look at S125 and S075. Exclude them. Lowest OCI.",
            "Consider S125 and S075. Drop those. Lowest OCI.",
            "Between S125 and S075, exclude both. Lowest OCI.",
            "Use S100. Exclude it. Lowest OCI.",
            "S125 must go. Exclude S075. Lowest OCI.",
            "Exclude S100. Use S100. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days, i.e. only S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days, just S125 and S075. Lowest OCI.",
            "Exclude runs with ammonia violations above 30 days. Ammonia violations for S125 and S075. Lowest OCI.",
            "Exclude S100. S125 too.",
            "Exclude S100. What is the OCI? S125 too.",
            "Exclude S100. Lowest OCI. Test S125 is over.",
        ):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "AWAITING_CLARIFICATION")
                i = self.col("interpreted_json")
                self.assertIsNone(i["scenario_ids"])
                self.assertIn("scenarios", [c["pending"]["kind"] for c in i["clarifications"]])
                self.assertIsNone(self.col("request_json"))
                if text.startswith("Exclude runs with ammonia violations above 30 days. ") and " and rank" not in text:
                    self.assertEqual(self.read(), [self.LIMIT])

    def test_whole_lists_and_questions_after_an_exclusion_are_answered(self):
        every, first = ["S075", "S100", "S125"], "Exclude runs with ammonia violations above 30 days. "
        for text, ids in ((first + "Rank S075, S100 and S125 by lowest OCI.", every), (first + "Which of S075, S100 and S125 has the lowest OCI?", every),
                          ("Exclude S100. Compare S075, S125 on OCI.", ["S075", "S125"]), ("Exclude S100. How do S075 and S125 differ in OCI?", ["S075", "S125"]),
                          ("Exclude S100. Is S125 or S075 lower on OCI?", ["S075", "S125"]), ("Exclude S075. Is S100 better than S125 on OCI?", ["S100", "S125"]),
                          ("Exclude S075. Compare the OCI of S100 with that of S125.", ["S100", "S125"]), ("How does S125 avoid ammonia violations?", ["S125"]),
                          ("Excluding S100, which of S075 and S125 has the lowest OCI?", ["S075", "S125"]),
                          ("Which of S075 and S125 has no longer than 30 days of ammonia violations?", ["S075", "S125"]), ("Exclude S100. S075 vs S125, lowest OCI", ["S075", "S125"]),
                          ("Should we use S075 rather than S125 to get the lowest OCI?", ["S075", "S125"]), ("What is the OCI of S075? S125 too.", ["S075", "S125"]),
                          (first + "I only want S075, S100 and S125. Lowest OCI.", every), (first + "Lowest OCI for S075, S100 and S125.", every),
                          ("Does S125 avoid more than 30 days of ammonia violations?", ["S125"]),
                          ("Avoid ammonia violations over 30 days in S075, S100 and S125, lowest OCI", every)):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, sorted(self.col("request_json")["scenario_ids"])), ("COMPLETED", ids))
                if text.startswith(first):
                    self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]], [self.LIMIT])
                    self.assertEqual(self.col("outcome_json")["best"], "S125")

    def test_a_chosen_scenario_is_the_one_that_runs(self):
        """What the check takes as a choice is also the scope: "select S100" never runs, or recommends, the others."""
        first = "Exclude runs with ammonia violations above 30 days. "
        for rest, ids in (("Select S100. Lowest OCI.", ["S100"]), ("Pick S100. Lowest OCI.", ["S100"]), ("Use S125. Lowest OCI.", ["S125"]),
                          ("Lowest OCI in S125.", ["S125"]), ("Restrict to S100. Lowest OCI.", ["S100"]), ("Just S125. Lowest OCI.", ["S125"]),
                          ("Lowest OCI for S125.", ["S125"]), ("For S075 and S125, which has the lowest OCI?", ["S075", "S125"]),
                          ("What is the lowest OCI of S075 and S125?", ["S075", "S125"]), ("Find the lowest OCI, considering S100 and S125.", ["S100", "S125"]),
                          ("Lowest OCI. Please use S125 and S075 only.", ["S075", "S125"])):
            with self.subTest(first + rest):
                self.ask(first + rest)
                req, out = self.col("request_json"), self.col("outcome_json")
                self.assertEqual((self.state, sorted(req["scenario_ids"])), ("COMPLETED", ids))
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]], [self.LIMIT])
                self.assertEqual((out["feasible_set"], out["best"]), (["S125"], "S125") if "S125" in ids else ([], None))

    def test_a_scope_named_before_the_exclusion_is_kept(self):
        for text, ids in (("S075 and S125: lowest OCI, excluding runs with ammonia violations above 30 days", ["S075", "S125"]),
                          ("S075, S100 and S125: exclude runs with ammonia violations above 30 days, lowest OCI", ["S075", "S100", "S125"]),
                          ("For S075 and S125, exclude runs with ammonia violations above 30 days. Lowest OCI.", ["S075", "S125"]),
                          ("Compare S075 and S125, dropping runs with ammonia violations above 30 days. Lowest OCI.", ["S075", "S125"]),
                          ("Compare S075 and S125 excluding runs with ammonia violations above 30 days. Lowest OCI.", ["S075", "S125"]),
                          ("Lowest OCI of S075 and S125, excluding runs with ammonia violations above 30 days", ["S075", "S125"]),
                          ("Rank S075 and S125 by OCI but drop runs with ammonia violations above 30 days", ["S075", "S125"])):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, sorted(self.col("request_json")["scenario_ids"]), self.col("outcome_json")["best"]), ("COMPLETED", ids, "S125"))
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]], [self.LIMIT])
        for text, ids in (("Exclude S100. What is the difference in OCI between S075 and S125?", ["S075", "S125"]), ("Exclude S125. What is S075's OCI?", ["S075"]),
                          ("Exclude S125. Tell me the OCI and aeration energy of S075 and S100.", ["S075", "S100"])):
            with self.subTest(text):
                self.assertEqual((self.ask(text).state, sorted(self.col("request_json")["scenario_ids"])), ("COMPLETED", ids))
        self.assertEqual(self.ask("Exclude S075. Rank S075, S100 and S125 by OCI.").state, "AWAITING_CLARIFICATION")       # both cannot be meant

    def test_dropping_one_run_on_a_condition_is_no_limit_on_the_others(self):
        first = "Exclude runs with ammonia violations above 30 days. "
        for before in ("", "Use S125. ", first + "Use S125. "):
            for what in ("Drop it if", "Skip it if", "Drop that when", "Take it out if", "Drop S125 if", "Do not use S125 if", "It must go if", "Get rid of that run if", "Exclude S125 on condition that", "Exclude S125 in the event that"):
                for text in (f"{before}{what} TSS violations are under 10 days. Lowest OCI.", f"{before}{what} mean TSS is below 20 mg/L. Lowest OCI."):
                    with self.subTest(text):
                        self.ask(text)
                        self.assertEqual((self.state, self.col("request_json"), self.col("outcome_json")), ("AWAITING_CLARIFICATION", None, None))
        for what in ("do not use it", "do not use S125", "go without S125", "rank without S125", "drop it", "drop S125", "take it out", "it must go"):
            with self.subTest(what):
                self.ask(f"Use S125. If TSS violations are under 10 days, {what}. Lowest OCI.")
                self.assertEqual((self.state, self.col("request_json")), ("AWAITING_CLARIFICATION", None))
        for text in ("Drop S100. Rank runs with TSS violations under 10 days by OCI.", "Drop S100 and rank runs where TSS violations are under 10 days by OCI."):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "COMPLETED")
                self.assertEqual([(c["metric"], c["operator"]) for c in self.col("request_json")["constraints"]], [("viol_days_TSS", "<")])

    def test_a_run_that_is_turned_down_is_never_ranked_without_asking(self):
        for what in ("no S075", "no scenario S075", "with no S075", "disqualify S075", "bench S075", "S075: no", "nothing from S075", "leave S075 alone", "S075 has no place here",
                     "S075 is offline", "S075 is forbidden", "steer clear of S075", "save for S075", "pass over S075", "no S075 or S100"):
            for text in (f"Lowest OCI, {what}.", f"{what[0].upper()}{what[1:]}. Lowest OCI.", f"Rank all runs by OCI and {what}."):
                with self.subTest(text):
                    self.ask(text)
                    request = self.col("request_json")
                    if request:         # left out, or not run at all
                        self.assertNotIn("S075", request["scenario_ids"] or ["S075"])
                    else:
                        self.assertEqual((self.state, self.col("outcome_json")), ("AWAITING_CLARIFICATION", None))
        for text in ("Lowest OCI. Disqualify S075 and S100.", "Lowest OCI with S075 disqualified.", "What is the lowest OCI if S075 is offline?",
                     "Which run has the lowest OCI now that S075 is offline?", "Can you bench S075 and give the lowest OCI?", "Use S075 and S100. Disqualify S075. Lowest OCI.",
                     "Use S075, S100 and S125. S075: no. Lowest OCI.", "Compare S075, S100 and S125 on OCI. S075 is offline.", "Lowest OCI. S075 needs to be left out.",
                     "S075? No. Lowest OCI.", "Use S100 and disqualify S075. Lowest OCI.", "S075 is offline and S100 is fine. Lowest OCI.", "Lowest OCI save S075.",
                     "The run to avoid is S075. Lowest OCI.", "S075 is disqualified on TSS. Lowest OCI.", "Can S075 be left out? Lowest OCI.",
                     "Use S075, S100 and S125. S100 and S125 only. Lowest OCI.", "Pretend S075 does not exist. Lowest OCI.", "Lowest OCI, S075 withdrawn."):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, self.col("request_json"), self.col("outcome_json")), ("AWAITING_CLARIFICATION", None, None))
        for text in ("Show me a comparison of S075, S100 and S125.", "Assess S075 and S100 on OCI.", "What makes S125 cheaper than S100 on OCI?",
                     "I am considering S075 and S100. Lowest OCI.", "We operate S100 now. Lowest OCI.", "Tell me about S075 and its OCI.", "We moved from S100 to S075. Which has lower OCI?", "S125 costs more. Lowest OCI.",
                     "We currently run S100. Which run has the lowest OCI?", "Verify S075 is the lowest on OCI.", "S075 has the lowest aeration energy among the tested scenarios.", "S100 is the BSM2 default; which scenario has the lowest OCI?",
                     "Keep ammonia violations under 30 days, but S075 is fine too."):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "COMPLETED")

    def test_a_limit_followed_by_a_named_exclusion_still_runs(self):
        for text in ("Lowest OCI with TSS violations under 10 days, without S125", "Lowest OCI with TSS violations under 10 days, excluding S125.",
                     "Lowest OCI with TSS violations under 10 days and exclude S125.", "Which run has the lowest OCI with TSS violations under 10 days, excluding S125?"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual(self.state, "COMPLETED")
                self.assertEqual(sorted(self.col("request_json")["scenario_ids"]), ["S075", "S100"])
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]], [("viol_days_TSS", "<", 10.0)])

    def test_a_refusal_that_points_back_to_names_is_asked_about(self):
        for text in (
                     "Exclude runs with ammonia violations above 30 days. Is S125 or S075 the best run we have on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Is S125 or S075 the lowest of the three on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. What is the lowest OCI we can get?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. There must be a lower OCI. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Is their OCI the lowest?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Is there a lower OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Do we have a lower OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Can OCI be lower?",
                     "Exclude runs with ammonia violations above 30 days. Is S125 or S075 the best of all on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Do they have the lowest OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Are they the best on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Are these the lowest on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Is either the best on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. They have the lowest OCI.",
                     "Exclude S100. Is S125 the best on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Which run has lower OCI with TSS violations under 10 days?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Which run has TSS violations under 10 days? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Find the best run with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Is it the best on OCI?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. What is best on OCI?",
                     "Exclude S100. Use S125. Which run has a lower OCI with TSS violations under 10 days?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Which run has lower OCI?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. What run would have lower OCI?",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Give us an option with better OCI.",
                     "Exclude S100. Use S125. Which run has a lower OCI?",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Include more scenarios. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Include more. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. We need more options. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Show more runs. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Compare more runs by OCI. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Use any run. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Include more scenarios with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Do not exclude the others. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Don't drop the others. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Never drop the others. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Stop excluding the others. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Exclude none of the others. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. What is better than these with TSS violations under 10 days? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Better than those with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. TSS violations under 10 days less both. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop them even if TSS violations are under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop both although TSS violations are under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop them if TSS violations are under 10 days or not. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Any but these with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Any run but those with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Any but these with mean TSS under 20 mg/L. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Not what we have with TSS violations under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Drop it even if TSS violations are under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Toss them even if TSS violations are under 10 days. Lowest OCI.",
                     "Exclude S100. Look at S125 and S075. Drop them even if TSS violations are under 10 days. Lowest OCI.",
                     "Look at S125 and S075. Drop them even if TSS violations are under 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop them over TSS violations above 10 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop the 2 above on OCI over 609 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop the 2 for ammonia at 1 minute. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop them for the 609 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop them for the 364 day period. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop those over the 609 days given. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop both for all 609 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop both at 1 minute. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop the 2 for the 609 days given. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Without the 2 at 1 minute. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Drop it for the 609 days. Lowest OCI.",
                     "Look at S125 and S075. Drop them for the 609 days. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop the 2 above. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Not the 2 above. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Exclude the 2 we named. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Leave out the 2. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Without the 2. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125. Drop the 1 above. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Drop number 2. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Keep it to the first. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. What remains? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. What is there but those? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. What is not in those 2? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. The one above. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Which one is between those? Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Only the winner may stay. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Now the one that was not 1. Lowest OCI.",
                     "Exclude S100. Look at S125 and S075. Drop the 2 above. Lowest OCI.",
                     "Look at S125 and S075. Drop the 2 above. Lowest OCI.",
                     "Look at S125 and S075. Without the 2. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Use everything else. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Look at S125 and S075. Use the remaining scenarios. Lowest OCI.",
                     "Look at S125 and S075. Use everything else. Lowest OCI.",
                     "Look at S125 and S075. Use the remaining ones. Lowest OCI.",
                     "Look at S125 and S075. Pick something else. Lowest OCI.",
                     "Look at S125. Use the remaining scenarios. Lowest OCI.",
                     "Use S125 and S075. Use another scenario. Lowest OCI.",
                     "Use S125 and S075. Use what is left. Lowest OCI.",
                     "Use S125 and S075. Try a different run. Lowest OCI.",
                     "Use S125 and S075. Use the alternative. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Put them to the side. Lowest OCI.",
                     "Look at S125 and S075. Put both to the side. Lowest OCI.",
                     "Use S125 and S075. Swap them for S100. Lowest OCI.",
                     "Use S125 and S075. Trade them for S100. Lowest OCI.",
                     "Only S125. Swap it for S100. Lowest OCI.",
                     "Look at S125 and S075. Use the others. Lowest OCI.",
                     "Use S125 and S075. Use the rest. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Use neither. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Exclude the scenarios above. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Exclude the selected scenarios. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Use only the latter. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Only the first. Lowest OCI.",
                     "Use S125 and S075. Use neither. Lowest OCI.",
                     "Use S125 and S075. Compare neither. Lowest OCI.",
                     "Use S125 and S075. Exclude the scenarios I named. Lowest OCI.",
                     "Use S125 and S075. Drop the chosen ones. Lowest OCI.",
                     "Use S125 and S075. Exclude the listed runs. Lowest OCI.",
                     "Use S125 and S075. Exclude the ones just mentioned. Lowest OCI.",
                     "Use S125 and S075. Exclude the aforementioned. Lowest OCI.",
                     "Use S125 and S075. Exclude that pair. Lowest OCI.",
                     "Use S125 and S075. Exclude the 2 runs. Lowest OCI.",
                     "Use S125 and S075. Keep only the first. Lowest OCI.",
                     "Use S125 and S075. They must go. Lowest OCI.",
                     "Use S125 and S075. They are excluded. Lowest OCI.",
                     "Use S125 and S075. Toss them. Lowest OCI.",
                     "Use S125 and S075. Throw them away. Lowest OCI.",
                     "Use S125 and S075. Disregard them. Lowest OCI.",
                     "Use S125 and S075. Leave them aside. Lowest OCI.",
                     "Use S125 and S075. Never mind them. Lowest OCI.",
                     "Use S125 and S075. I do not want either. Lowest OCI.",
                     "Use S125 and S075. Exclude either. Lowest OCI.",
                     "Use S125 and S075. Exclude each. Lowest OCI.",
                     "Use S125 and S075. Exclude such runs. Lowest OCI.",
                     "Use S125 and S075. Exclude the named runs. Lowest OCI.",
                     "Use S125 and S075. Exclude the same. Lowest OCI.",
                     "Look at S125 and S075, exclude those 2. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Toss them. Lowest OCI.",
                     "Use S125 and S075 and then toss them. Lowest OCI.",
                     "Use S125 and S075. Toss them and keep ammonia violations at most 30 days. Lowest OCI.",
                     "S125 ought to go. Lowest OCI.",
                     "Look at S125 and S075. Exclude those runs. Lowest OCI.",
                     "Compare S125 and S075. Ignore them. Lowest OCI.",
                     "Compare S125 and S075. Ignore both. Lowest OCI.",
                     "Compare S125 and S075. Do not use them. Lowest OCI.",
                     "Look at S125 and S075. Get rid of them. Lowest OCI.",
                     "Look at S125 and S075. Ban them. Lowest OCI.",
                     "Use S100 and S125. Exclude the latter. Lowest OCI.",
                     "Use S100 and S125. Exclude the first. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. Get rid of them. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S125 and S075. No, do not use them. Lowest OCI.",
                     "Exclude runs with ammonia violations above 30 days. Use S100 and S125. Exclude the latter. Lowest OCI.",
                     "S125 must go. Lowest OCI without ammonia violations above 30 days.",
                     "Lowest OCI, no ammonia violations above 30 days, S125 must go.",
                     "S125 must go. Ammonia violations at most 30 days. Lowest OCI.",
                     "S125 must go. Lowest OCI.",
                     ):
            with self.subTest(text):
                self.assertEqual(self.ask(text).state, "AWAITING_CLARIFICATION")

    def test_plain_words_about_names_given_before_are_answered(self):
        for text in ("Compare S075 and S125. Rank them by OCI.", "Compare S075 and S125 on OCI and rank them.",
                     "Compare S075 and S125 on OCI. Rank the 2 by OCI.",
                     "Compare S075 and S125. Which of them has the lowest OCI?", "Look at S075 and S125. Lowest OCI of both.",
                     "Compare S075 and S125. They must have ammonia violations at most 30 days. Lowest OCI.",
                     "Compare S075 and S125 on OCI; I also want the difference between them.",
                     "Compare S075 and S125 on OCI. Do the same for EQI.",
                     "Compare S075 and S125 on OCI. Rank the same scenarios by EQI.",
                     "Compare S075 and S125 on OCI. Put them side by side.",
                     "Compare S075 and S125 on OCI. Put them in a table.",
                     "Compare S075 and S125 on OCI. Discuss them briefly.",
                     "Compare S075 and S125 on OCI. Give a short summary of each.",
                     "Compare S075 and S125 on OCI. Summarize them.",
                     "Compare S075 and S125 on OCI. Plot them.",
                     "Compare S075 and S125 on OCI. Give me a table of both.",
                     "Compare S075 and S125 on OCI. Stick to these.",
                     "Compare S075 and S125 on OCI. I only care about these two.",
                     "Compare S075 and S125 on OCI. Include the ammonia violation days for both.",
                     "Compare S075 and S125 on OCI. Explain it.",
                     "Compare S075 and S125 on OCI. Explain it to me.",
                     "Compare S075 and S125 on OCI, both with their ammonia violation days.",
                     "Is S075 better than S125 on OCI, and if it is, by how much?",
                     "Compare S075 and S125 on OCI. It is for a report.",
                     "Compare S075 and S125 on OCI. Thanks for doing this.",
                     "Compare S075 and S125 on OCI and explain the result, it matters for our permit.",
                     "Use S075 and S125. Exclude the other runs. Lowest OCI.",
                     "Use S075 and S125. Drop runs with ammonia violations above 30 days. Lowest OCI.",
                     "Compare S075 and S125 on OCI and tell me which of them is cheaper.",
                     "Compare S075 and S125 on OCI, and tell me the difference between them.",
                     "Compare S075 and S125. I want to know which one has the lower OCI.",
                     "Compare S075 and S125 on OCI and aeration energy, and show both side by side.",
                     "Compare S075 and S125. Tell me which of the two has the lowest OCI.",
                     "How do S075 and S125 differ on OCI? Which is better of the two?",
                     "Compare S075 and S125 on OCI. Which one is it?",
                     "Compare S075 and S125 on OCI. Explain how they differ.",
                     "Use S075 and S125. Minimize OCI for both.",
                     "Compare S075 and S125 on OCI and explain why they differ.",
                     "Is S075 cheaper than S125, and does it have more ammonia violations?",
                     "Compare S075 and S125 on OCI. Thanks, keep it short.",
                     "Exclude S100, it fails. Lowest OCI.", "Use only S075 and S125. Show both. Lowest OCI."):
            with self.subTest(text):
                self.assertEqual((self.ask(text).state, sorted(self.col("request_json")["scenario_ids"])), ("COMPLETED", ["S075", "S125"]))

    def test_words_that_point_back_are_read_the_same_on_an_upload(self):
        from test_byo_upload import run_upload, FOUR
        for text, state in (("Look at R080 and R095. Rank them by OCI.", "COMPLETED"), ("Look at R080 and R095. Compare them on OCI.", "COMPLETED"),
                            ("Compare R080 and R095 on OCI. Compare them on EQI too.", "COMPLETED"), ("Compare R080 and R095 on OCI. Show both side by side.", "COMPLETED"),
                            ("Compare R080 and R095. Which of them has the lowest OCI?", "COMPLETED"),
                            ("Look at R080 and R095. Toss them. Lowest OCI.", "AWAITING_CLARIFICATION"), ("Use R080 and R095. Use neither. Lowest OCI.", "AWAITING_CLARIFICATION"),
                            ("Exclude runs with ammonia violations above 5 days. Lowest OCI. R080 and R095 too.", "AWAITING_CLARIFICATION")):
            with self.subTest(text):
                store, _, aid = run_upload(FOUR, text)
                row = store.get(aid)
                self.assertEqual(row["state"], state)
                if state == "COMPLETED":
                    self.assertEqual(sorted(json.loads(row["request_json"])["scenario_ids"]), ["R080", "R095"])

    def test_beside_an_exclusion_every_other_sentence_has_to_be_understood(self):
        x = "Exclude runs with ammonia violations above 30 days. "
        for said in ("Write it off.", "Write it off as too costly.", "Say it is out.", "Use the opposite.", "Do the opposite.", "Use all three instead.",
                     "Use the full set instead.", "Use new ones.", "Try elsewhere.", "Use the scenarios left.", "What about the others?", "Actually no.",
                     "That was a typo.", "It is closed."):
            for text in (f"{x}Use S125. {said} Lowest OCI.", f"{x}Look at S125 and S075. {said} Lowest OCI.", f"Exclude S100. Use S125. {said} Lowest OCI."):
                with self.subTest(text):
                    self.assertEqual(self.ask(text).state, "AWAITING_CLARIFICATION")
        for said in ("Which is cheaper?", "Then rank them.", "Show more detail.", "Tell me more.", "Explain why.", "Keep it short.", "Not the others.", "Thank you very much.", "Put them in a table.", "Plot them for the 609 days.", "Ammonia violations must not exceed 45 days.",
                     "Exclude those with TSS violations above 10 days.", "No more than 10 days of TSS violations.", "Do not use runs with TSS violations above 10 days.",
                     "They must stay under 10 days of TSS violations.", "Mean TSS must not exceed 20 mg/L.", "Show both side by side.", "What is the OCI of each?", "Please explain it.",
                     "Keep mean TSS below 25 mg/L.", "How do they differ?", "Give me a table."):
            text = f"{x}Use S075 and S125. {said} Lowest OCI."
            with self.subTest(text):
                self.assertEqual(sorted(self.ask(text).col("request_json")["scenario_ids"]), ["S075", "S125"])
                self.assertIn(self.LIMIT, [(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]])

    def test_what_to_drop_is_turned_round_whatever_word_stands_for_the_runs(self):
        for runs in ("these", "those", "them", "both", "any of these", "runs"):
            for said, op in (("less than 10 days of TSS violations", ">="), ("more than 10 days of TSS violations", "<=")):
                for joined in ("that have", "if they have", "with"):
                    text = f"Look at S125 and S075. Drop {runs} {joined} {said}. Lowest OCI."
                    with self.subTest(text):
                        self.ask(text)
                        if self.state == "COMPLETED":
                            self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]], [("viol_days_TSS", op, 10.0)])
                        else:
                            self.assertEqual(self.state, "AWAITING_CLARIFICATION")
        self.ask("Look at S125 and S075. Drop these that have less than 10 days of TSS violations. Lowest OCI.")
        self.assertEqual((self.state, self.col("request_json")), ("AWAITING_CLARIFICATION", None))
        self.assertIn("Drop these that have less than 10 days of TSS violations", json.dumps(self.col("interpreted_json")))

    def test_other_names_beside_an_exclusion_of_names_are_kept(self):
        for text, ids in (("S075 and S100, without S125, lowest OCI", ["S075", "S100"]), ("S075, S100, not S125, lowest OCI", ["S075", "S100"]),
                          ("OCI for S075 and S100, not S125", ["S075", "S100"]), ("Why is S125 cheaper than S100? Exclude S075.", ["S100", "S125"]),
                          ("Does S125 stay under 30 days of ammonia violations? Not S075.", ["S125"]), ("Use S100. Exclude the others. Lowest OCI.", ["S100"]), ("Use S125 and S075, not the others. Lowest OCI.", ["S075", "S125"]),
                          ("Use S075 and S125. Do not use the others. Lowest OCI.", ["S075", "S125"]), ("Use S075 and S125. Ignore everything else. Lowest OCI.", ["S075", "S125"]), ("For S075 only, minimize OCI. Explain it.", ["S075"]),
                          ("Exclude S125. Use everything else. Lowest OCI.", ["S075", "S100"]), ("Exclude S125. Rank the remaining runs by OCI.", ["S075", "S100"])):
            with self.subTest(text):
                self.assertEqual((self.ask(text).state, sorted(self.col("request_json")["scenario_ids"])), ("COMPLETED", ids))

    def test_names_beside_other_ways_to_leave_runs_out(self):
        for text in ("Bin runs with ammonia violations above 30 days. Lowest OCI. S125 and S075.", "Ammonia violations above 30 days are out. Lowest OCI. S125 and S075 too.",
                     "If ammonia violations exceed 30 days drop the run. Lowest OCI. S125 and S075 too.", "S125 and S075 too. Exclude runs with ammonia violations above 30 days. Lowest OCI.",
                     "Do not use runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too.",
                     "Exclude runs with ammonia violations above 30 days and S125 and S075, lowest OCI"):
            with self.subTest(text):
                self.assertEqual(self.ask(text).state, "AWAITING_CLARIFICATION")
                i = self.col("interpreted_json")
                self.assertIsNone(i["scenario_ids"])
                self.assertEqual([c["pending"]["named"] for c in i["clarifications"] if c["pending"]["kind"] == "scenarios"], [["S075", "S125"]])
                self.assertIsNone(self.col("request_json"))

    def test_either_answer_about_the_names_keeps_the_limit(self):
        text = "Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too."
        cat = _m2.catalog()
        for chosen in (["S100"], ["S075", "S125"], ["S075"], ["S075", "S100", "S125"]):
            with self.subTest(chosen):
                self.ask(text)
                _m2.answer(self.orch, self.aid, {"form": {"scenario_ids": chosen}})
                self.assertIn(self.state, ("COMPLETED", "COMPLETED_FALLBACK"))
                req, out = self.col("request_json"), self.col("outcome_json")
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]], [self.LIMIT])
                self.assertEqual((req["objective"]["metric"], sorted(req["scenario_ids"] or cat.scenarios)), ("OCI", chosen))
                ok = [s for s in chosen if cat.value(s, req["config_id"], "viol_days_SNH").value <= 30]
                self.assertEqual((sorted(out["feasible_set"]), out["best"]), (ok, "S125" if "S125" in ok else None))

    def test_names_clearly_chosen_after_an_exclusion_are_used(self):
        first = "Exclude runs with ammonia violations above 30 days"
        for rest, ids in ((". Lowest OCI. Use only S125 and S075.", ["S075", "S125"]), (". Lowest OCI. Only compare S125 and S075.", ["S075", "S125"]),
                          (". Compare S100 and S125. Lowest OCI.", ["S100", "S125"]), (". Lowest OCI for S125 and S075.", ["S075", "S125"]),
                          (". Lowest OCI between S075, S100 and S125.", ["S075", "S100", "S125"]), (". Lowest OCI. S100 and S125 only.", ["S100", "S125"])):
            with self.subTest(first + rest):
                self.ask(first + rest)
                self.assertIn(self.state, ("COMPLETED", "COMPLETED_FALLBACK"))
                req = self.col("request_json")
                self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]], [self.LIMIT])
                self.assertEqual((sorted(req["scenario_ids"]), self.col("outcome_json")["feasible_set"], self.col("outcome_json")["best"]), (ids, ["S125"], "S125"))
        for text in ("Exclude S125. Lowest OCI. S075 and S100 only.", "Exclude S125; which is lower in OCI, S075 or S100?", "Exclude S125; S075 or S100: which has the lower OCI?"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, sorted(self.col("request_json")["scenario_ids"]), self.col("outcome_json")["best"]), ("COMPLETED", ["S075", "S100"], "S075"))

    def test_an_exclusion_that_is_taken_back_is_not_applied(self):
        for lead in ("Stop excluding", "Instead of dropping", "Rather than drop", "Cancel dropping", "Undo the rule to drop", "It was a mistake to drop",
                     "Before dropping", "What is the lowest OCI before we drop", "Lowest OCI even if we ignore", "I hate dropping", "My colleague wants to drop",
                     "Previously we would drop", "Previously, we would drop", "Should we drop"):
            for cond in ("mean ammonia above 2 mg/L", "ammonia violations above 30 days", "ammonia above 2 mg/L"):
                text = f"{lead} runs with {cond}, pick the lowest aeration energy"
                with self.subTest(text):
                    self.assertEqual(self.ask(text).state, "AWAITING_CLARIFICATION")
                    self.assertFalse([i for i in self.parts().values() if (i.get("limit") or {}).get("options")])

    def test_an_exclusion_against_a_limit(self):
        for text, part in (("Drop runs that exceed the TSS limit of 15.89 mg/L, then minimise aeration energy.", "Drop runs that exceed the TSS limit of 15.89 mg/L"),
                           ("Exclude any run above our TSS cap of 15.89 mg/L, lowest aeration energy", "Exclude any run above our TSS cap of 15.89 mg/L")):
            with self.subTest(text):
                self.ask(text).assertOpen(part)
                self.assertOffers(part, "<=", 15.89, "fw_mean_TSS", "p95_TSS")
                self.pick(part, "fw_mean_TSS")
                self.assertNotIn("S125", self.assertResult([("fw_mean_TSS", "<=", 15.89)], "AE"))
        self.ask("Drop any run where mean TSS exceeds the limit of 15.89 mg/L, lowest OCI")
        self.assertOffers("Drop any run where mean TSS exceeds the limit of 15.89 mg/L", "<=", 15.89, "fw_mean_TSS")
        self.ask("Which runs exceed the ammonia limit of 2 mg/L?")
        self.assertOffers("exceed the ammonia limit of 2 mg/L", ">", 2, "fw_mean_SNH", "p95_SNH")

    def test_leaving_out_a_scenario_by_name_is_not_an_exclusion_by_limit(self):
        self.ask("Leave out scenario S125, ammonia violations under 30 days, lowest aeration energy")
        self.assertEqual((self.state, [(c["metric"], c["operator"]) for c in self.col("request_json")["constraints"]]), ("COMPLETED", [("viol_days_SNH", "<")]))
        self.assertNotEqual(self.col("outcome_json")["best"], "S125")

    def test_violation_days(self):
        self.ask("Exclude scenarios where ammonia violations exceed 30 days, lowest OCI")
        self.assertResult([("viol_days_SNH", "<=", 30)], "OCI")


class EveryPollutantKeepsItsOwnNumber(Case):     # B, C, D, F
    def test_dissolved_oxygen_is_not_ammonia(self):
        self.ask("ammonia low and dissolved oxygen above 2 mg/L")
        self.assertOpen("ammonia low", "dissolved oxygen above 2 mg/L")
        self.assertEqual(self.read(), [])
        self.assertEqual(self.parts()["dissolved oxygen above 2 mg/L"]["limit"]["options"], [])
        self.ask("Lowest aeration energy with ammonia low and dissolved oxygen above 2 mg/L")
        self.assertOpen("with ammonia low", "dissolved oxygen above 2 mg/L")
        self.leave_out("dissolved oxygen above 2 mg/L")
        self.assertOpen("with ammonia low")
        self.leave_out("with ammonia low")
        self.assertResult([], "AE", ["with ammonia low", "dissolved oxygen above 2 mg/L"])

    def test_nitrite(self):
        self.ask("Ammonia and nitrite under 2 mg/L").assertOpen("Ammonia", "nitrite under 2 mg/L")
        self.assertOffers("Ammonia", "<", 2, "fw_mean_SNH", "p95_SNH")
        self.pick("Ammonia", "p95_SNH")
        self.assertOpen("nitrite under 2 mg/L")
        self.leave_out("nitrite under 2 mg/L")
        self.assertResult([("p95_SNH", "<", 2)], None, ["nitrite under 2 mg/L"])

    def test_nitrate(self):
        self.ask("ammonia and nitrate under 10 mg/L").assertOpen("ammonia", "nitrate under 10 mg/L")
        self.assertOffers("nitrate under 10 mg/L", "<", 10, "fw_mean_SNO")
        self.pick("ammonia", "fw_mean_SNH")
        self.assertOpen("nitrate under 10 mg/L")
        self.pick("nitrate under 10 mg/L", "fw_mean_SNO")
        self.assertResult([("fw_mean_SNH", "<", 10), ("fw_mean_SNO", "<", 10)])
        self.ask("Lowest OCI with ammonia and nitrate under 10 mg/L").assertOpen("ammonia", "nitrate under 10 mg/L")

    def test_the_percentile_belongs_to_tss(self):
        for lead, goal in (("", None), ("Lowest OCI, ", "OCI")):
            self.ask(lead + "ammonia below 2.5 mg/L and TSS under 10 mg/L at the 95th percentile")
            self.assertOpen("ammonia below 2.5 mg/L")
            self.assertEqual(self.read(), [("p95_TSS", "<", 10.0)])
            self.assertOffers("ammonia below 2.5 mg/L", "<", 2.5, "fw_mean_SNH", "p95_SNH")
            self.pick("ammonia below 2.5 mg/L", "fw_mean_SNH")
            self.assertResult([("fw_mean_SNH", "<", 2.5), ("p95_TSS", "<", 10)], goal)

    def test_a_concentration_beside_violation_days(self):
        self.ask("ammonia under 2 mg per litre and TSS violations under 10 days").assertOpen("ammonia under 2 mg per litre")
        self.assertEqual(self.read(), [("viol_days_TSS", "<", 10.0)])
        self.pick("ammonia under 2 mg per litre", "fw_mean_SNH")
        self.assertResult([("fw_mean_SNH", "<", 2), ("viol_days_TSS", "<", 10)])

    def test_a_second_mention_is_not_covered_by_the_first(self):
        self.ask("Ammonia and TSS under 20 mg/L, no ammonia violations")
        self.assertIn("no ammonia violations", self.parts())

    def test_nitrite_before_ammonia(self):
        for joined in ("nitrite, ", "NOx, ", "iron, ", "DO, ", "zinc & ", "nitrite & ", "nitrite plus ", "nitrite as well as ", "Nitrite and "):
            for stat in ("", "mean "):
                with self.subTest(joined + stat):
                    self.ask(f"{joined}{stat}ammonia under 2 mg/L, lowest OCI")
                    self.assertEqual(self.state, "AWAITING_CLARIFICATION")
                    name = joined.split()[0].strip(",")
                    self.assertIn(name, self.parts())
                    if not stat:
                        self.pick("ammonia under 2 mg/L", "fw_mean_SNH")
                    self.assertOpen(name)
                    self.leave_out(name)
                    self.assertResult([("fw_mean_SNH", "<", 2)], "OCI", [name])

    def test_one_statistic_for_both(self):
        self.ask("ammonia below 2.5 mg/L, TSS under 10 mg/L, both at the 95th percentile").assertOpen("ammonia below 2.5 mg/L")
        self.assertOffers("ammonia below 2.5 mg/L", "<", 2.5, "p95_SNH")
        self.pick("ammonia below 2.5 mg/L", "p95_SNH")
        self.assertResult([("p95_SNH", "<", 2.5), ("p95_TSS", "<", 10)])

    def test_another_place_or_mean_is_not_the_effluent_mean(self):
        for text in ("mean ammonia under 2 mg/L in the influent", "mean influent ammonia under 2 mg/L", "geometric mean ammonia under 2 mg/L",
                     "time-weighted average ammonia under 2 mg/L"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", []))
                self.assertEqual([i["limit"]["options"] for i in self.parts().values()], [[]])

    def test_two_statistics_for_one_limit_are_asked_about(self):
        self.ask("mean ammonia under 2 mg/L and TSS under 15 mg/L, each at the 95th percentile, lowest OCI").assertOpen("mean ammonia under 2 mg/L")
        self.assertOffers("mean ammonia under 2 mg/L", "<", 2, "fw_mean_SNH", "p95_SNH")

    def test_ordinary_requests_are_still_answered(self):
        for text in ("Compare aeration energy & mean ammonia", "Compare OCI/mean ammonia for S075 and S125", "Keep mean ammonia under 2 mg/L to protect the river, lowest OCI",
                     "Which scenario has the lowest mean ammonia? I need this every day for my shift.",
                     "Rank by operating cost index but drop anything with more than 100 days of ammonia violations", "Exclude runs with p95 TSS above 20.1 mg/L, lowest OCI",
                     "Exclude runs with mean TSS above 15.89 mg/L at the lowest OCI", "Under the 15 minute package configuration keep TN violations below 2 days.",
                     "What's the lowest aeration energy option that has 70 days or less of ammonia violations?",
                     "Can you suggest any scenario with ammonia violations under 30 days?", "How many scenarios have ammonia violations under 30 days?",
                     "What aeration scenario has ammonia violations under 30 days and the lowest OCI?", "Within runs with ammonia violations under 30 days, minimise OCI",
                     "Which low-energy run keeps ammonia violations under 30 days with the lowest aeration energy?",
                     "Ammonia violations under 30 days must be respected, lowest OCI", "Ammonia violations under 30 days should be guaranteed, lowest OCI",
                     "Keep ammonia violations under 30 days, results will be presented to the board, lowest OCI",
                     "We do not dose sodium or iron. Lowest OCI with ammonia violations under 30 days?", "I want to exclude runs with ammonia violations above 30 days, lowest OCI",
                     "What is the lowest OCI if we drop runs with ammonia violations above 30 days?", "Please drop runs with ammonia violations above 30 days and rank by OCI",
                     "Lowest OCI excluding runs with ammonia violations above 30 days",
                     "Exclude S125. Lowest OCI", "Exclude S125; compare S075 and S100; lowest OCI", "Compare S075, S100 and S125 by OCI",
                     "Drop runs with ammonia violations above 30 days, then compare S100 and S125, lowest OCI", "S075 and S100 only, lowest OCI", "Drop runs with ammonia violations above 30 days, then compare S075, S100 and S125"):
            with self.subTest(text):
                self.assertEqual(self.ask(text).state, "COMPLETED")

    def test_a_long_list_is_read_quickly(self):
        import time
        for words in (" and foo and bar baz", " foo", ", a b c", " and"):
            t = time.perf_counter()
            self.ask("ammonia" + words * (900 // len(words)) + " TSS under 10 mg/L")
            self.assertLess(time.perf_counter() - t, 8, words)

    def test_a_range_is_not_its_first_number(self):
        self.ask("Keep ammonia under 2 to 5 mg/L")
        self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", []))

    def test_a_statistic_stays_with_its_member_of_a_list(self):
        self.ask("Keep mean ammonia and p95 TSS under 20 mg/L").assertOpen("mean ammonia")
        self.assertEqual(self.read(), [("p95_TSS", "<", 20.0)])
        self.assertOffers("mean ammonia", "<", 20, "fw_mean_SNH")
        self.ask("Keep ammonia (mean) and TSS under 20 mg/L").assertOpen("ammonia", "TSS under 20 mg/L")
        self.assertOffers("ammonia", "<", 20, "fw_mean_SNH")


class UnitsAndQuotes(Case):     # E, G, as N
    def test_every_spelling_of_mg_per_litre_is_asked_about(self):
        for unit in ("mg/liter", "mg/litre", "mg/L", "mg per liter", "mg per litre", "milligrams per liter", "g/m^3", "g per cubic metre"):
            with self.subTest(unit):
                part = f"ammonia under 2 {unit}"
                self.ask(f"Keep {part}, lowest OCI").assertOpen(part)
                self.pick(part, "fw_mean_SNH")
                self.assertResult([("fw_mean_SNH", "<", 2)], "OCI")

    def test_quotation_marks(self):
        self.ask('Keep "ammonia under 2 mg/L", lowest OCI').assertOpen("ammonia under 2 mg/L")
        self.pick("ammonia under 2 mg/L", "p95_SNH")
        self.assertResult([("p95_SNH", "<", 2)], "OCI")

    def test_an_explicit_mean_is_a_named_statistic(self):
        self.ask("lowest mean ammonia with ammonia under 2 mg/L")
        self.assertResult([("fw_mean_SNH", "<", 2)], "fw_mean_SNH")

    def test_a_concentration_limit_never_asks_for_days(self):
        for text, goal in (("the ammonia limit of 2 mg/L", None), ("Which scenario meets the ammonia limit of 2 mg/L at the lowest OCI?", "OCI")):
            with self.subTest(text):
                self.ask(text).assertOpen("ammonia limit of 2 mg/L")
                self.assertEqual([c["field"] for c in self.col("interpreted_json")["clarifications"]], ["form"])
                self.pick("ammonia limit of 2 mg/L", "fw_mean_SNH")
                self.assertResult([("fw_mean_SNH", "<=", 2)], goal)

    def test_the_basis(self):
        self.ask("Keep ammonia under 2 mg/L as N").assertOpen("ammonia under 2 mg/L as N")
        self.assertOffers("ammonia under 2 mg/L as N", "<", 2, "fw_mean_SNH", "p95_SNH")
        self.assertIn("on that basis", self.col("interpreted_json")["clarifications"][0]["question"])
        self.pick("ammonia under 2 mg/L as N", "fw_mean_SNH")
        self.assertResult([("fw_mean_SNH", "<", 2)])

    def test_a_unit_or_basis_that_would_need_converting(self):
        for text, why in (("Keep ammonia under 2 mg/L as NH4, lowest OCI", "nothing is converted"), ("Ammonia (as NH4) below 2 mg/L, lowest OCI", "nothing is converted"), ("Keep ammonia under 2000 ug/L, lowest OCI", "nothing is converted"),
                          ("Keep ammonia under 2 ppm, lowest OCI", "nothing is converted")):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", []))
                q = self.col("interpreted_json")["clarifications"][0]["question"]
                self.assertIn(why, q)
                self.assertIn("Leave this part out, or ask a new question", q)
                part = next(iter(self.parts()))
                with self.assertRaises(ValueError):
                    _m2.answer(self.orch, self.aid, {"form": {"clauses": {"q1": {"action": "limit", "constraint": {
                        "metric": "fw_mean_SNH", "operator": "<", "value": 2}}}}})
                self.leave_out(part)
                self.assertResult([], "OCI", [part])


class Periods(Case):     # H
    def test_a_shorter_period_is_never_the_whole_period_mean(self):
        for p in ("hourly average", "daily average", "weekly average", "rolling average", "24-hour average", "7-day rolling average",
                  "daily maximum", "average daily", "monthly average"):
            for text in (f"Keep {p} ammonia under 2 mg/L, lowest OCI", f"Rank by {p} ammonia", f"Keep ammonia under 2 mg/L as a {p}, lowest OCI"):
                with self.subTest(text):
                    if text.endswith("average daily, lowest OCI"):
                        continue        # not English
                    self.ask(text).assertDeclined()
        for text in ("ammonia under 2 mg/L averaged daily, lowest OCI", "Keep ammonia under 2 mg/L on any given day, lowest OCI"):
            with self.subTest(text):
                self.ask(text)
                self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", []))
                self.assertEqual([i["limit"]["options"] for i in self.parts().values()], [[]])

    def test_a_period_named_away_from_the_limit(self):
        for text, said in (("mean ammonia under 2 mg/L, assessed daily", "daily"), ("mean ammonia under 2 mg/L; daily average", "daily average"),
                           ("mean ammonia under 2 mg/L (rolling)", "rolling"), ("mean ammonia under 2 mg/L. That is a daily average.", "daily average"),
                           ("On a daily basis, mean ammonia under 2 mg/L", "On a daily basis"), ("Each day, keep mean ammonia under 2 mg/L", "Each day"),
                           ("Every hour the mean ammonia must be under 2 mg/L", "Every hour"), ("For any 24 hour period, mean ammonia under 2 mg/L", "For any 24 hour period"),
                           ("mean ammonia under 2 mg/L at all times", "at all times"), ("mean ammonia under 2 mg/L day by day", "day by day"), ("95th percentile ammonia under 5 mg/L, on hourly averages", "on hourly averages")):
            with self.subTest(text):
                self.ask(text).assertOpen(said)
                self.assertEqual(self.parts()[said]["limit"]["options"], [])
                self.leave_out(said)
                self.assertEqual([c["text"] for c in self.col("request_json")["clauses"]][:1], [said])
                self.assertIn("Partial answer", self.store.get(self.aid)["final_report_md"])
        for text, said in (("Which has the lowest mean ammonia, on a daily basis?", "on a daily basis"), ("Which has the lowest mean ammonia per week?", "per week")):
            with self.subTest(text):
                self.ask(text).assertOpen(said)

    def test_no_catalog_metric_matches_them(self):
        self.assertFalse([m for m in METRICS if any(w in m for w in ("hour", "daily", "week", "roll", "month"))])

    def test_the_whole_period_mean_and_energy_per_day_still_run(self):
        self.ask("Keep average ammonia under 5 mg/L, lowest OCI").assertResult([("fw_mean_SNH", "<", 5)], "OCI")
        self.ask("Keep mean ammonia under 5 mg/L with the lowest daily aeration energy").assertResult([("fw_mean_SNH", "<", 5)], "AE")
        self.ask("Lowest daily aeration energy in kWh/d").assertResult([], "AE")


class Malformed(unittest.TestCase):
    def test_a_bad_answer_is_a_400_and_changes_nothing(self):
        srv = Server()
        try:
            _, made, _ = srv.req("POST", "/api/analyses", {"text": "Keep ammonia under 2 mg/L, lowest OCI", "review_before_run": False})
            aid = made["id"]
            srv.wait(aid, {"AWAITING_CLARIFICATION"})
            lim = {"metric": "fw_mean_SNH", "operator": "<", "value": 2}
            for form in ({"clauses": {"q1": {"action": "limit", "constraints": {"a": 1}}}}, {"clauses": {"q1": {"action": "limit", "constraints": "x"}}},
                         {"clauses": {"q1": {"action": "limit", "constraints": [None]}}}, {"clauses": {"q1": {"action": "limit"}}},
                         {"clauses": {"q1": {"action": "limit", "constraints": [lim, lim]}}}, {"clauses": {"q1": "exclude"}},
                         {"clauses": {"q1": {"action": ["limit"]}}}, {"clauses": {"q1": {"action": "limit", "constraint": {**lim, "metric": ["x"]}}}},
                         {"clauses": {"q1": {"action": "limit", "constraint": {**lim, "operator": {}}}}}, {"clauses": {"q1": {"action": "goal", "metric": {}}}},
                         {"clauses": {"q1": {"action": "limit", "constraint": {**lim, "value": "2"}}}}, {"clauses": {"q1": {"action": "limit", "constraint": {**lim, "value": 10 ** 400}}}}, {"constraints": [{**lim, "value": 10 ** 400}]}, {"clauses": []}, {"clauses": [1]},
                         {"constraints": {"a": 1}}, {"constraints": "x"}, {"constraints": [1]}, {"objective": {"a": 1}}, {"objective": ["OCI"]},
                         {"scenario_ids": 5}, {"scenario_ids": [{}]}, {"scenario_ids": "S075"}, {"config_id": {}}, {"config_id": 3},
                         {"priority_order": 7}, {"priority_order": [{}]}, "x", [], None, 5):
                with self.subTest(form=form):
                    code, body, _ = srv.req("POST", f"/api/analyses/{aid}/clarify", {"answers": {"form": form}})
                    self.assertEqual((code, body.get("error")), (400, "VALIDATION_FAILED"), body)
                    self.assertEqual(srv.req("GET", f"/api/analyses/{aid}")[1]["state"], "AWAITING_CLARIFICATION")
            for bad in ([], "x", 5, True):
                with self.subTest(body=bad):
                    self.assertEqual(srv.req("POST", f"/api/analyses/{aid}/clarify", bad)[0], 400)
            code, _, _ = srv.req("POST", f"/api/analyses/{aid}/clarify", {"answers": {"form": {"clauses": {"q1": {"action": "limit", "constraint": lim}}}}})
            self.assertEqual(code, 202)
            srv.wait(aid, {"COMPLETED", "COMPLETED_FALLBACK"})
        finally:
            srv.close()


class Scripted(MockProvider):
    """An offline stand-in for a model: returns a fixed reading. No network, no provider."""
    name, model = "scripted", "scripted-reader"

    def __init__(self, reading, adapted=True):
        self.reading, self.adapted = reading, adapted

    def generate_structured(self, stage, system, messages, json_schema=None, timeout_s=30, temperature=0):
        if stage == "interpret":
            return {"raw_text": json.dumps(self.reading), "input_tokens": 1, "output_tokens": 1}
        return super().generate_structured(stage, system, messages, json_schema, timeout_s, temperature)

    def adapt(self, stage, obj, payload):
        return adapt_interpretation(obj, payload["text"], "scripted") if stage == "interpret" and not self.adapted else obj


class AModelsReading(Case):
    TEXT = "Keep ammonia, total nitrogen and TSS under 20 mg/L"

    def proposal(self, metrics, spans, op="<", value="20"):
        return {"constraints": [{"metric": m, "operator": op, "value_text": value, "unit_text": "mg/L", "source_span": s} for m, s in zip(metrics, spans)],
                "objective": {"metric": NONE, "direction": "minimize", "source_span": ""}, "scenarios": {"ids": [], "source_span": ""},
                "configuration": {"config_id": "unspecified", "source_span": ""}, "priority_order": [], "comparison_requested": False,
                "ambiguous": [], "unsupported": [], "missing": [], "unparsed": []}

    def test_all_three_pollutants_survive(self):
        whole = "ammonia, total nitrogen and TSS under 20 mg/L"
        for spans in ((whole,) * 3, (whole, "total nitrogen and TSS under 20 mg/L", "TSS under 20 mg/L")):
            for prefix in ("fw_mean_", "p95_", "viol_days_"):
                reading = {**empty_interpretation(), "constraints": [
                    {"metric": prefix + c, "operator": "<", "value": 20.0, "unit": "mg/L", "source_span": s, "origin": "text"}
                    for c, s in zip(("SNH", "Ntot", "TSS"), spans)]}
                with self.subTest(spans=spans, prefix=prefix):
                    self.ask(self.TEXT, provider=Scripted(reading)).assertOpen("ammonia", "total nitrogen", "TSS under 20 mg/L")
                    self.assertEqual(self.read(), [])
                    self.pick("ammonia", "fw_mean_SNH")
                    self.assertOpen("total nitrogen", "TSS under 20 mg/L")
                    self.pick("total nitrogen", "p95_Ntot")
                    self.assertOpen("TSS under 20 mg/L")
                    self.pick("TSS under 20 mg/L", "fw_mean_TSS")
                    self.assertResult([("fw_mean_SNH", "<", 20), ("p95_Ntot", "<", 20), ("fw_mean_TSS", "<", 20)])

    def test_through_the_adapter(self):
        whole = "ammonia, total nitrogen and TSS under 20 mg/L"
        out = adapt_interpretation(self.proposal(("fw_mean_SNH", "fw_mean_Ntot", "fw_mean_TSS"), (whole,) * 3), self.TEXT)
        self.assertEqual(out["constraints"], [])
        self.assertEqual([c["source_span"] for c in out["clarifications"]], ["ammonia", "total nitrogen", "TSS under 20 mg/L"])
        self.ask(self.TEXT, provider=Scripted(self.proposal(("fw_mean_SNH", "fw_mean_Ntot", "fw_mean_TSS"), (whole,) * 3), adapted=False))
        self.assertOpen("ammonia", "total nitrogen", "TSS under 20 mg/L")
        rep = validate(_m2.catalog(), out, self.TEXT)
        self.assertEqual((rep.status, rep.request, len(rep.interp["clause_ledger"])), ("needs_clarification", None, 3))

    def test_a_reading_may_not_decide_what_later_names_mean(self):
        text = "Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too."
        for ids in (["S125", "S075"], ["S100"], None):
            reading = {**empty_interpretation(), "scenario_ids": ids, "constraints": [
                {"metric": "viol_days_SNH", "operator": "<=", "value": 30.0, "unit": "days", "source_span": "ammonia violations above 30 days", "origin": "text"}],
                "objective": {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI", "origin": "text"}}
            with self.subTest(ids):
                self.ask(text, provider=Scripted(reading))
                self.assertEqual((self.state, self.read()), ("AWAITING_CLARIFICATION", [("viol_days_SNH", "<=", 30.0)]))
                i = self.col("interpreted_json")
                self.assertNotEqual(sorted(i["scenario_ids"] or ()), ["S075", "S125"])
                self.assertIn("scenarios", [c["pending"]["kind"] for c in i["clarifications"]])
                _m2.answer(self.orch, self.aid, {"form": {"scenario_ids": ["S100"]}})
                self.assertEqual((self.state, self.col("request_json")["scenario_ids"], self.col("outcome_json")["feasible_set"],
                                  [(c["metric"], c["operator"], c["value"]) for c in self.col("request_json")["constraints"]]),
                                 ("COMPLETED", ["S100"], [], [("viol_days_SNH", "<=", 30.0)]))

    def test_a_wrong_reading_is_never_applied(self):
        for text, metric, op, value, span in (
                ("Drop any run where TSS exceeds 15.89 mg/L", "fw_mean_TSS", ">", 15.89, "TSS exceeds 15.89 mg/L"),
                ("ammonia low and dissolved oxygen above 2 mg/L", "fw_mean_SNH", ">", 2.0, "ammonia low and dissolved oxygen above 2 mg/L"),
                ("Ammonia and nitrite under 2 mg/L", "fw_mean_SNH", "<", 2.0, "Ammonia and nitrite under 2 mg/L"),
                ("ammonia and nitrate under 10 mg/L", "fw_mean_SNH", "<", 10.0, "ammonia and nitrate under 10 mg/L"),
                ("ammonia below 2.5 mg/L and TSS under 10 mg/L at the 95th percentile", "p95_SNH", "<", 2.5, "ammonia below 2.5 mg/L"),
                ("Keep ammonia under 2 mg/L as NH4", "fw_mean_SNH", "<", 2.0, "ammonia under 2 mg/L"),
                ("Keep ammonia under 2 mg/L averaged daily", "fw_mean_SNH", "<", 2.0, "ammonia under 2 mg/L"),
                ("Keep mean ammonia under 5 mg/L", "fw_mean_SNH", ">", 5.0, "mean ammonia under 5 mg/L"),
                ("Keep mean ammonia under 5 mg/L", "fw_mean_TSS", "<", 5.0, "mean ammonia under 5 mg/L")):
            reading = {**empty_interpretation(), "constraints": [{"metric": metric, "operator": op, "value": value, "unit": "mg/L",
                                                                 "source_span": span, "origin": "text"}]}
            with self.subTest(text, metric=metric):
                self.ask(text, provider=Scripted(reading))
                self.assertEqual(self.state, "AWAITING_CLARIFICATION")
                self.assertNotIn((metric, op, value), self.read())


class JudgeTour(Case):
    def test_the_six_scenarios_keep_their_behaviour(self):
        q = tour_questions()
        self.ask(q[0]).assertResult([("viol_days_SNH", "<", 30)], "AE")
        self.assertEqual(self.col("outcome_json")["best"], "S125")
        self.ask(q[1]).assertOpen("cap the return sludge pumping at 400 m3/d")
        self.leave_out("cap the return sludge pumping at 400 m3/d")
        self.assertResult([("viol_days_SNH", "<", 35)], "AE", ["cap the return sludge pumping at 400 m3/d"])
        self.ask(q[2]).assertResult([("viol_days_SNH", "<", 30)], "AE")
        self.ask(q[3]).assertDeclined("1.10x aeration")
        self.ask(q[4]).assertOpen("ammonia under the 2 mg/L permit limit")
        self.assertEqual([c["field"] for c in self.col("interpreted_json")["clarifications"]], ["energy_metric", "form"])
        self.ask(q[5]).assertDeclined("phosphorus")


if __name__ == "__main__":
    unittest.main()
