"""Nothing is computed before the user has confirmed the exact scenarios (Dec 23, 2026).

A question that names a scenario, or narrows the scenarios, stops at VALIDATED (or at a question) with the set that would be
used. The server, not the page, holds it there: every way to run an analysis is tried here without a confirmation, and with a
stale, forged or malformed one. What the words mean is never decided here: a wording outside a few plain shapes proposes no
set, and the user chooses."""
import json
import re
import threading
import time
import unittest

import _m2
from _support import ROOT, catalog
from test_byo_upload import FOUR, build
from test_visitor_isolation import PublicServer

from processguard import scenario_set
from processguard.approval import Approval
from processguard.interpret import empty_interpretation, grammar_interpret
from processguard.metrics import METRICS
from processguard.providers import MockProvider
from processguard.request import RequestValidationError
from processguard.scenario_ids import IDS, ScenarioIds
from processguard.server.orchestrator import ConflictError, NotConfirmedError, Orchestrator, UploadOrchestrator
from processguard.server.store import Store

ALL = ["S075", "S100", "S125"]
RAN = {"tool.started", "tool.completed", "plan.created", "outcome.decided", "claims.built", "deterministic_report.ready", "explain.started"}
DONE = ("COMPLETED", "COMPLETED_FALLBACK")

# (the question, what is proposed or None when the user has to choose, the ids shown as not certain, the state it stops in)
MANDATORY = [
    ("Use S075, S100 and S125. We can't use S075.", None, ALL, "VALIDATED"),
    ("Then narrow it to S100 and S125.", ["S100", "S125"], [], "VALIDATED"),
    ("Use S075 and S100. Replace S075 with S125.", ["S100", "S125"], [], "VALIDATED"),
    ("Use S100 and stay away from S075.", None, ["S075", "S100"], "VALIDATED"),
    ("Which run has the lowest OCI if S075 is off limits?", None, ["S075"], "VALIDATED"),
    ("Exclude runs with ammonia violations above 30 days. Lowest OCI. S125 and S075 too.", None, ["S075", "S125"], "AWAITING_CLARIFICATION"),
    ("Exclude runs with ammonia violations above 30 days; also S125 and S075; lowest OCI.", None, ["S075", "S125"], "AWAITING_CLARIFICATION"),
    ("Exclude S125; compare S075 and S100.", ["S075", "S100"], [], "VALIDATED"),
    ("Compare S075 and S100 by OCI.", ["S075", "S100"], [], "VALIDATED"),
    ("Exclude S125. Lowest OCI.", ["S075", "S100"], [], "VALIDATED"),
]
# wordings the readers compute wrongly on their own; none may propose a set that holds a scenario ruled out
RULED_OUT = [
    ("Use S075, S100 and S125. We can't use S075. Lowest OCI.", "S075"), ("Lowest OCI, but S075 is not an option.", "S075"),
    ("Use S100 and S125, never S075. Lowest OCI.", "S075"), ("Compare S100 and S125. S075 broke down.", "S075"),
    ("Lowest OCI. Anything but S075.", "S075"), ("Lowest OCI. S075? No thanks.", "S075"),
    ("Which has the lowest OCI, now that S075 is retired?", "S075"), ("Rank by OCI. S075 has been ruled out.", "S075"),
    ("Lowest OCI. Steer clear of S075.", "S075"), ("Lowest OCI other than S075.", "S075"), ("Lowest OCI - S075", "S075"),
    ("Compare S075 and S100 by OCI. Swap S075 for S125.", "S075"), ("Exclude S075. S125 as well. Lowest OCI.", "S075"),
]

# these keep, leave out or point at some of the runs without a readable id (independent review, Dec 23)
WITHOUT_IDS = [
    'Lowest OCI excluding low aeration.',
    'Lowest OCI, excluding low-aeration operation.',
    'Exclude scenarios with low aeration. Lowest OCI.',
    'Lowest OCI excluding under-aerated runs.',
    'Only scenarios with high aeration. Lowest OCI.',
    'Which higher-aeration run has the lowest OCI?',
    'Which of the two higher aeration runs has the lowest OCI?',
    'Lowest OCI from the runs above nominal aeration.',
    'Rank the high aeration scenarios by OCI.',
    'Lowest OCI at high aeration.',
    'Lowest OCI excluding the baseline.',
    'Lowest OCI besides the baseline.',
    'Lowest OCI, excluding the first.',
    'Excluding the winner, which run has the lowest OCI?',
    'Lowest OCI. Not the worst run.',
    'Compare two scenarios on OCI.',
    'Lowest OCI. S zero seventy five is out.',
    'Lowest OCI. Exclude S 075.',
    'Lowest OCI. S 075 is broken.',
    'Lowest OCI. Skip scenario 75.',
    'Lowest OCI excluding the run with the highest EQI.',
    'Lowest OCI without the lowest aeration scenario.',
    'Compare the first two scenarios by OCI.',
    'Lowest OCI, but not the cheapest run.',
    'Lowest OCI. Leave out the best one.',
    'Lowest OCI among the weaker aeration runs.',
    'Lowest OCI once the smallest run is removed.',
    'Lowest OCI for any run but the lowest.',
    'Lowest OCI of the higher runs.',
    'Lowest OCI for the largest scenarios.',
    'Which of the high scenarios has the lowest OCI?',
    'Lowest OCI in the upper runs.',
    'Compare the lowest and highest runs on OCI.',
    'Lowest OCI, but the lowest run is excluded.',
    'Lowest OCI. Exclude #75.',
    'Lowest OCI without using the best run.',
    'Without using the best run, which run has the lowest OCI?',
    'We cannot use the best run. Lowest OCI.',
    'No best run. Lowest OCI.',
    'Which run has the lowest OCI if the best run is out?',
    'Which run has the lowest OCI if the best run is not used?',
    'What if the best run is not possible? Lowest OCI.',
    'Lowest OCI in place of the best run.',
    'Which run has the lowest OCI after the best run?',
    'Which run has the lowest OCI behind the best run?',
    'Which run comes after the best run on OCI?',
    'Which run other than the best run has the lowest OCI and TSS violations under 10 days?',
    'Lowest OCI excluding the lowest energy run and TSS violations under 10 days.',
    'Exclude the cheapest run and keep TSS violations under 10 days. Lowest OCI.',
    'We cannot use the cheapest run. Which run has the lowest OCI?',
    'The cheapest run is out. Lowest OCI.',
    'Lowest OCI apart from the run with the lowest energy.',
    'Lowest OCI, only the runs with the highest energy.',
    'Lowest OCI. The best run is not available.',
    'Compare the best and worst runs by OCI.',
    'Lowest OCI for the best runs.',
    'Which of the other runs has the lowest OCI?',
    'Lowest OCI among the better runs.',
    'Lowest OCI among the efficient runs.',
    'Find the best run on OCI. Then drop it and give the lowest OCI.',
    'Lowest OCI. The best is gone.',
    'Lowest OCI. Runs that leaked are out.',
    'Which run follows the best run on OCI?',
    'Lowest OCI, passing over the best run.',
    'Lowest OCI, given that the lowest OCI run is broken.',
    'Lowest OCI. We tried the cheapest one and it failed.',
    'Find the best run on OCI. It is out. Lowest OCI.',
    'Find the best run on OCI. It is not permitted. Lowest OCI.',
    'Find the best run on OCI. It must go. Which run is best then?',
    'Find the best run on OCI. It fails. Lowest OCI.',
    'Find the best run on OCI. Leave it out. Lowest OCI.',
    'Which run is best on OCI? That is out. Which is best then?',
    'Which run is best on OCI? If that is out, which is best?',
    'Which run is best on OCI? If it fails, which is best?',
    'What is the lowest OCI above minimum?',
    'The run using the lowest energy is out. Lowest OCI.',
    'The run using the least energy is not permitted. Lowest OCI.',
    'If a run has the lowest energy then it is out. Lowest OCI.',
    'We cannot use the cheapest on OCI. Lowest OCI.',
    'Do not use the lowest energy. Lowest OCI.',
    'Lowest OCI for the run with the highest energy.',
    'Lowest OCI with the highest energy run.',
    'Lowest OCI at the highest energy.',
    'Find the best run on OCI. Then leave that out. Lowest OCI.',
    'Rank the remaining runs by OCI.',
    'Lowest OCI of the rest.',
    'Rank the rest by OCI.',
    'Lowest OCI among the remaining runs.',
    'Which run is best on OCI after that?',
    'Not the best on OCI. Lowest OCI.',
    'Compare 75 and 100 on OCI.',
    'Lowest OCI among acceptable runs.',
    'Lowest OCI among feasible runs.',
    'Lowest OCI among compliant runs.',
    'Compare all runs but the best on OCI.',
    'Rank all runs by OCI but the best run.',
    'Show every run but the best run by OCI.',
    'List all but the best run by OCI.',
    'Rank by OCI. All but the best run.',
    'Compare every run but the lowest OCI run by OCI.',
    'Rank by OCI. Only the worst run.',
    'Rank by OCI. Use the worst run.',
    'Pick the worst run. Rank by OCI.',
    'Rank the worst run by OCI.',
    'What is the OCI of the worst run?',
    'Give the OCI for the worst run.',
    'What is the OCI of the run with the highest EQI?',
    'Lowest OCI with OCI at least 5 above the min.',
    'Rank by OCI with OCI at least 1 above the best run.',
    'Lowest OCI with EQI at least 1 below the max.',
    'Lowest OCI with TSS violations at least 1 day less than the max.',
    'Lowest OCI at highest energy.',
    'Lowest OCI for the run at highest energy.',
    'Lowest OCI at higher energy.',
    'Rank every run but the cheapest by OCI.',
    'What is the OCI of the run with the highest energy?',
    'Lowest OCI without the baseline configuration.',
    'Lowest OCI but the baseline configuration.',
    'Exclude the median OCI. Lowest OCI.',
    'Exclude the mean OCI. Lowest OCI.',
    'Exclude all violating. Lowest OCI.',
    'Exclude any violating. Lowest OCI.',
    'Not the violating. Lowest OCI.',
    'Lowest OCI for the run at worst EQI.',
    'Lowest OCI with energy at least 100% of the max.',
    'Exclude runs with OCI within 1 of the min. Lowest OCI.',
    'Use the run with the most ammonia violations. Rank by OCI.',
    'Rank by OCI the run with the most TSS violations.',
    'Runs with ammonia violations under 60 days go. Lowest OCI.',
    'Rank those runs by OCI.',
    'Lowest OCI for our run.',
    'Exclude runs with TSS violations above 10 days. Also the lowest EQI run.',
    'Show all runs with ammonia violations under 60 days but the lowest OCI run.',
    'Give me all runs with ammonia violations under 60 days but the run with the lowest OCI.',
    'List the runs with ammonia violations under 60 days but the best run on OCI.',
    'Show all runs with TSS violations under 10 days but the lowest OCI run.',
    'Show all runs with TSS violations under 10 days while the lowest OCI run.',
]
# a limit, a ranking or a configuration: no confirmation is added
NOT_A_CHOICE = [
    'Which scenario minimizes operating cost?',
    'Compare operating cost across all scenarios.',
    'How do the runs compare on OCI?',
    'Show me a ranking of all scenarios by OCI.',
    'Rank all runs by EQI from best to worst.',
    'Cap ammonia at 5 mg/L while minimizing pumping energy.',
    'Which scenarios meet a 5 mg/L ammonia limit?',
    'Keep the aeration + pumping + mixing energy subtotal under 9000 kWh/d.',
    'Using package routing at 15 minutes, minimise operating cost index.',
    'Minimize OCI subject to TSS violations under 10 days.',
    'Which scenario has the lowest OCI while keeping ammonia violations under 30 days?',
    'Find the lowest OCI with TSS violations below 10 days.',
    'What is the best scenario for OCI?',
    'Compare all scenarios on OCI and EQI.',
    'Show the OCI for every scenario.',
    'Which run meets ammonia violations under 60 days at the lowest cost?',
    'I want the cheapest run with ammonia violations under 60 days.',
    'Which scenario has the fewest ammonia violations?',
    'Minimize energy and keep ammonia violations below 60 days.',
    "I'd like the scenario using the least blower power, provided ammonia violations stay under 30 days.",
    "Total nitrogen violations: no more than twelve days.", "Find the option with the fewest BOD5 violation days.",
    "Cut electricity use and keep ammonia low.", "Keep ammonia violations low.", "Compare the three tested scenarios.",
    'Show only the best run by OCI.',
    'First show the cheapest run by OCI.',
    'Tell me only the lowest OCI scenario.',
    'Exclude runs with ammonia violations above 30 days. Rank the remaining runs by OCI.',
    'Drop runs if TSS violations are above 10 days. Lowest OCI.',
    'Compare the three scenarios by OCI.',
    'Lowest aeration energy without any ammonia violations above 30 days.',
    'Which scenario uses the least aeration electricity?',
    'Lowest aeration, pumping and mixing energy.',
    'Use the reference routing. Lowest OCI.',
    "Which scenario has the lowest OCI?", "What aeration scenario has the lowest OCI?",
    'Which run is best on OCI?',
    'What is the best run by OCI?',
    'Find the scenario with the lowest OCI.',
    'Which scenario has the lowest aeration energy while keeping ammonia violations under 30 days?',
    'Which run has the lowest OCI without ammonia violations over 30 days?',
    'Exclude scenarios that exceed 30 days of ammonia violations and rank by OCI.',
    'Give me the most energy-efficient scenario with ammonia violations under 30 days.',
    'Which run gives the best effluent quality?',
    'What is the cheapest scenario that keeps ammonia violations under 60 days?',
    'Give me a list of OCI for all scenarios.',
    'Lowest OCI excluding runs with ammonia violations above 30 days',
    'Drop any run where TSS exceeds 15.89 mg/L, then minimise aeration energy.',
    'Keep aeration energy below 4,500 kWh per day.',
]
# an id is named, and a set read from it would be a guess
GUESSES = [
    'Use S075 and S100 or S125.',
    'Use S075 or S100 and S125.',
    'Rank S075, S100 and S125 less S075 by OCI.',
    'S075 and S100 are the worst. Which scenario is best on OCI?',
    'S075 and S100 have ammonia violations over 30 days. Which scenario has the lowest OCI?',
    'Without S075, S100 and S125 compare how on OCI?',
    'Use two of S075, S100 and S125.',
    'Compare S075 and S100 on OCI. What is the lowest OCI of the three scenarios?',
    'Compare S100 and S125 only, S075 for energy.',
    'Compare S075, S100 and S125, less S125.',
    'Compare S075, S100 and S125, only S100 and S125.',
    'Compare S075 and S100 on OCI for S125.',
    'Keep S075 of S075, S100 and S125.',
    'Use S100 and S125 of S075, S100 and S125.',
    'Rank S075, S100 and S125 by OCI over S075.',
    'Show S075, S100 and S125 best on OCI than S075.',
    'Compare S075 and S100, S125 worst.',
    'List S075 and S100 and compare S125.',
    'Keep S075 violations under 30 days, rank S100 and S125.',
    'Use S075 values with S100 and S125 compared by OCI.',
    'Between S100 and S125 with S075 limit, which has the lowest OCI?',
    'Exclude S075 and S100 and compare S125.',
    'Compare S100 and S125 at S075 cost.',
    'Is S075 what we use of S075 and S100?',
    'Which has the lowest OCI of S100 and S125 given S075?',
    'Compare S075 and S100 and the best run on OCI.',
    'Compare S075 and S100 and the worst on OCI.',
    'Compare S075 and S100 and the lowest energy scenario on OCI.',
    'Lowest OCI without S075. Lowest EQI without S100.',
    'Lowest OCI without S075 and lowest EQI without S100.',
    'Use S075 and S100 at least.',
    'Use the S075 and S100 limits. Lowest OCI.',
    'Lowest OCI at the cost of S075 and S100.',
    'Are S075 and S100 over 30 days? Which run has the lowest OCI?',
    'What are S075 and S100? Which run has the lowest OCI?',
    'Is S075 worse than S100? Which scenario is best on OCI?',
    'Compare S075 and S100 on OCI. Rank the scenarios by EQI.',
    'Compare S075 and S100, and the lowest, on OCI.',
    'Compare S075 and S100 on OCI, and the best run.',
    'Compare S075 and S100 with the best run.',
    'Rank S075 and S100 on OCI and the scenarios on EQI.',
    'Lowest OCI with limits of S075 and S100.',
    'Lowest OCI with ammonia violations of S075 and S100.',
    'Is S100 better than S075 and what is the best?',
    'Compare S075 to S125 by OCI.',
    'Exclude S075 and the best run. Lowest OCI.',
    'Exclude S075 and the worst. Lowest OCI.',
    'Without S075 and best run, lowest OCI.',
    'Compare the worst, S075 and S100 on OCI.',
    'Compare the best run and S075 and S100 on OCI.',
    'Compare the lowest OCI run with S075 and S100.',
    'Compare S075 and S100 on OCI and best run.',
    'Compare S075 and S100 on OCI and runs on EQI.',
    'Use the average of S075 and S100. Lowest OCI.',
    'Use the limits for S075 and S100. Lowest OCI.',
    'Rank runs on OCI using the energy of S075 and S100.',
    'Exclude S075 and the lowest OCI run. Lowest OCI.',
]


ONE_MINUTE = "Configuration: 1-minute step, MATLAB reference routing."


class Case(unittest.TestCase):
    def ask(self, text, orch=None, review=False, form=None):
        if orch is None:
            self.store, self.orch = _m2.mem_orch()
        else:
            self.store, self.orch = orch.store, orch
        self.aid = self.orch.create(text, form, review, no_cache=True)
        self.orch.run(self.aid)
        return self.orch.scope(self.aid)

    def col(self, name):
        return _m2.jload(self.store.get(self.aid)[name])

    @property
    def state(self):
        return self.store.get(self.aid)["state"]

    def assertNothingComputed(self):
        a = self.store.get(self.aid)
        self.assertNotIn(a["state"], (*DONE, "EXECUTING_TOOLS", "OUTCOME_DECIDED", "EXPLAINING"))
        self.assertEqual([a[k] for k in ("outcome_json", "claims_sha256", "deterministic_report_md", "final_report_md", "plan_json", "bundle_sha256")], [None] * 6)
        self.assertFalse(RAN & {e["type"] for e in self.store.events(self.aid)})
        self.assertEqual((self.store.tool_results(self.aid), self.store.claims(self.aid)), ([], []))

    def assertRanOn(self, ids):
        """Exactly these scenarios, everywhere in the answer."""
        self.assertIn(self.state, DONE)
        out, req = self.col("outcome_json"), self.col("request_json")
        every = list(self.orch.cat.scenarios)
        self.assertEqual(sorted(req["scenario_ids"] or every), sorted(ids))
        self.assertEqual({c["scenario_id"] for c in self.store.claims(self.aid) if c["scenario_id"]}, set(ids))
        answer = {out["best"], out["closest_under_priority"], *out["feasible_set"], *out["tied"], *((out["comparison"] or {}).get("scenarios") or ()),
                  (out["comparison"] or {}).get("winner"), (out["comparison"] or {}).get("runner_up")} - {None}
        self.assertLessEqual(answer, set(ids))

    def to_scope(self, choose):
        """The scope shown after the open question about the scenarios is answered with `choose`."""
        if self.state == "AWAITING_CLARIFICATION":
            self.orch.clarify(self.aid, {"form": {"scenario_ids": choose}})
        return self.orch.scope(self.aid)

    def confirm(self, scope):
        return _m2.confirm(self.orch, self.aid, None, scope["included"], scope["token"])


class Mandatory(Case):
    def test_what_is_shown_and_nothing_runs(self):
        for text, want, unsure, state in MANDATORY:
            for review in (False, True):
                with self.subTest(text, review=review):
                    scope = self.ask(text, review=review)
                    self.assertEqual(self.state, state)
                    self.assertNothingComputed()
                    if state == "AWAITING_CLARIFICATION":
                        q = [c["pending"] for c in self.col("interpreted_json")["clarifications"] if c["pending"]["kind"] == "scenarios"]
                        self.assertEqual((scope, [x["named"] for x in q]), (None, [unsure]))
                        continue
                    self.assertEqual((scope["status"], scope["included"], scope["unresolved"], scope["available"]),
                                     ("clear" if want else "unresolved", want or [], unsure, ALL))
                    self.assertEqual(scope["excluded"], [s for s in ALL if s not in want] if want else [])
                    for s in scope["included"] + scope["excluded"] + unsure:
                        self.assertIn(s, scope["text"])

    def test_nothing_starts_it_but_the_confirmation(self):
        for text, want, _, _ in MANDATORY:
            with self.subTest(text):
                self.ask(text)
                self.orch.run(self.aid)
                self.assertEqual(self.orch.resume_incomplete(), {})
                self.assertNothingComputed()
                scope = self.to_scope(["S100", "S125"])
                self.assertNothingComputed()
                for ids, token in ((None, None), (scope["included"] or ["S100"], None), (None, scope["token"]), (ALL, scope["token"]), (["S100"], scope["token"]),
                                   (scope["included"] or ["S100"], "0" * 64), (scope["included"] or ["S100"], 7)):
                    if ids == scope["included"] and token == scope["token"]:
                        continue
                    with self.assertRaises((ConflictError, RequestValidationError)):
                        self.orch.confirm(self.aid, None, ids, Approval(self.orch.approves, self.aid, token))
                    self.assertNothingComputed()

    def test_a_changed_selection_needs_its_own_confirmation(self):
        for text, want, _, _ in MANDATORY:
            for chosen in (["S100"], ["S075", "S125"], ALL):
                with self.subTest(text, chosen=chosen):
                    self.ask(text)
                    first = self.to_scope(["S100", "S125"])
                    second = self.orch.select_scenarios(self.aid, chosen, first["token"])
                    self.assertEqual((second["status"], second["included"]), ("chosen", chosen))
                    self.assertNotEqual(first["token"], second["token"])
                    for ids, token in ((first["included"], first["token"]), (chosen, first["token"]), (["S100", "S125"], second["token"])):
                        with self.assertRaises((ConflictError, RequestValidationError)):
                            self.orch.confirm(self.aid, None, ids, Approval(self.orch.approves, self.aid, token))
                    self.assertNothingComputed()
                    self.confirm(second)
                    self.assertRanOn(chosen)

    def test_the_answer_uses_what_was_confirmed(self):
        for text, want, _, _ in MANDATORY:
            with self.subTest(text):
                self.ask(text)
                scope = self.to_scope(["S100", "S125"])
                if not scope["included"]:
                    scope = self.orch.select_scenarios(self.aid, ["S100", "S125"], scope["token"])
                self.confirm(scope)
                self.assertRanOn(want or ["S100", "S125"])
                said = [e["payload"] for e in self.store.events(self.aid) if e["type"] == "request.confirmed"]
                self.assertEqual([x["scenario_ids"] for x in said], [want or ["S100", "S125"]])

    def test_the_limit_stays_with_the_question(self):
        for text in (MANDATORY[5][0], MANDATORY[6][0]):
            self.ask(text)
            self.confirm(self.to_scope(["S075", "S100"]))
            self.assertEqual([(c["metric"], c["value"]) for c in self.col("request_json")["constraints"]], [("viol_days_SNH", 30.0)])
            self.assertEqual((self.col("outcome_json")["best"], self.col("outcome_json")["feasible_set"]), (None, []))


class Reading(unittest.TestCase):
    """The closed vocabulary: plain shapes are read, everything else is left to the user."""

    def test_plain_shapes(self):
        for text, want in (("Use S075, S100 and S125. Exclude S075.", ["S100", "S125"]), ("Which run has the lowest OCI without S075?", ["S100", "S125"]),
                           ("Compare S075, S100, S100, S075 and S75 by OCI.", ["S075", "S100"]), ("Is S075 better than S100 on OCI?", ["S075", "S100"]),
                           ("What is the OCI of S100?", ["S100"]), ("Lowest OCI. Exclude the run S075!", ["S100", "S125"]), ("Exclude scenario S075 and scenario S100. Lowest OCI.", ["S125"]),
                           ("Rank S075, S100 and S125 by EQI.", ALL), ("Among S100 and S125, which has lower OCI?", ["S100", "S125"])):
            with self.subTest(text):
                r = scenario_set.read(text, IDS)
                self.assertEqual((r["included"], r["excluded"]), (want, [s for s in ALL if s not in want]))

    def test_everything_else_is_left_to_the_user(self):
        for text in [t for t, _ in RULED_OUT] + [
                "Exclude S075. S100 and S125.", "Don't exclude S075. Lowest OCI.", "Exclude S075? Lowest OCI.", "Which runs exclude S075?",
                "Exclude S075 or S100. Lowest OCI.", "Exclude S075. Use S075 and S100.", "Compare S075 and S100. Use S125.", "Use S100. Lowest OCI.",
                "Exclude S075, S100 and S125.", "Lowest OCI for S075 to S125.", "S075-S125, lowest OCI", "Compare S075 and S150 by OCI.",
                "Exclude S075\nS100 and S125. Lowest OCI.", "Exclude S075, S100 if possible. Lowest OCI.", "Compare \u201cS075\u201d and S100.",
                "Which runs have lower OCI than S075?", "Use S075 and S100. Replace S125 with S075.", "Use S100. Narrow it to S075 and S125."]:
            with self.subTest(text):
                self.assertIsNone(scenario_set.read(text, IDS))

    def test_remarks_counts_and_second_lists_are_no_selection(self):
        for text in GUESSES:
            with self.subTest(text):
                self.assertIsNone(scenario_set.read(text, IDS))

    def test_choices_without_an_id(self):
        for texts, need in ((WITHOUT_IDS, True), (NOT_A_CHOICE, False)):
            for text in texts:
                with self.subTest(text):
                    self.assertEqual(scenario_set.needed(text, None, IDS), need)

    def test_an_unknown_word_never_goes_unasked(self):
        for word in ("leader", "low", "kaputt", "zzz", "spurned"):
            for text in (f"Lowest OCI. The {word} is out.", f"Which run {word} the best on OCI?", f"{word} lowest OCI"):
                self.assertTrue(scenario_set.needed(text, None, IDS), text)

    def test_known_words_cannot_be_combined_into_an_exclusion(self):
        """Every word the reader knows, and others, between a goal and a run described by its rank, on either side and with one
        or two words. A second goal, an order or a remark about that run has to be asked about."""
        import random
        words = {w for v in vars(scenario_set).values() if isinstance(v, frozenset) for w in v if isinstance(w, str)}
        words = sorted(words | set("only still all but pick who besides other rest gone away instead place same half both any the then".split()))
        runs = ("the best run", "the worst", "the highest energy", "the run with the highest energy", "the best OCI run", "the min", "those", "it")
        goals = ("Lowest OCI", "Rank by OCI", "Which run has the lowest OCI")
        shapes = ("{g} {a} {r}.", "{g}. {a} {r}.", "{g}, {a} {r}.", "{a} {r}. {g}.", "{r} {a}. {g}.", "{r} is {a}. {g}.", "{g} {r} {a}.")
        texts = [f.format(g=g, a=a, r=r) for g in goals for r in runs for a in words for f in shapes]
        rng = random.Random(7)
        two = ("{g} {a} {b} {r}.", "{g}. {a} {b} {r}.", "{a} {r} {b}. {g}.", "{g}. {r} {a} {b}.")
        texts += [rng.choice(two).format(g=rng.choice(goals), r=rng.choice(runs), a=rng.choice(words), b=rng.choice(words)) for _ in range(30000)]
        # "the max 9 oci" is a limit, and "the min" may be one
        missed = [q for q in texts if not scenario_set.needed(q, None, IDS) and "the m" not in q]
        self.assertEqual(missed, [])

    def test_no_word_can_turn_a_selection_unnoticed(self):
        """A word put anywhere into a plain question either leaves its set as it was or leaves the choice to the user."""
        turn = ("not never no don't cannot without exclude except drop instead unless if unlike other rather neither nor avoid ban reject only but "
                "save bar minus against anything").split()
        for text in ("Compare S075 and S100 by OCI.", "Exclude S125. Lowest OCI.", "Among S075 and S100, which has lower OCI?"):
            words, plain = text.split(), scenario_set.read(text, IDS)
            for w in turn:
                for i in range(len(words) + 1):
                    t = " ".join(words[:i] + [w] + words[i:])
                    r = scenario_set.read(t, IDS)
                    if r is not None and w in ("without", "except", "exclude", "drop"):     # an order, where it stands before a list
                        self.assertFalse(set(r["included"]) & self.ordered_out(t), t)
                    else:
                        self.assertIn(r, (None, plain), t)

    @staticmethod
    def ordered_out(t):
        return {s for m in re.finditer(r"\b(?:without|except|exclude|drop) ((?:S\d+(?:,| and)? ?)+)", t, re.I) for s in re.findall(r"S\d+", m[1])}

    def test_names_come_from_the_data(self):
        ids = ScenarioIds(("P085", "P100", "P120", "P140"))
        self.assertEqual(scenario_set.read("Exclude P100 and P140. Lowest OCI.", ids)["included"], ["P085", "P120"])
        self.assertIsNone(scenario_set.read("Compare S075 and P100 by OCI.", ids))

    def test_when_it_is_needed(self):
        for text, need in (("Which scenario has the lowest OCI?", False), ("Exclude runs with ammonia violations above 30 days. Lowest OCI.", False),
                           ("Rank all scenarios by OCI.", False), ("Drop runs if TSS violations are above 10 days. Rank the remaining runs by OCI.", False), ("Lowest OCI without the lowest aeration scenario.", True), ("Compare the first two scenarios by OCI.", True),
                           ('Lowest OCI. A colleague wrote "S075".', True), ("lowest oci for s75 and s100", True)):
            with self.subTest(text):
                self.assertEqual(scenario_set.needed(text, None, IDS), need)
        self.assertTrue(scenario_set.needed("Lowest OCI.", {"scenario_ids": ["S100"]}, IDS))

    def test_long_lists_are_quick(self):
        for text in ("Exclude " + "S075, " * 300, "S075 and " * 220, "exclude the run " * 125, "and " * 500 + "S075", "narrow it to " * 150 + "S075", "?" * 2000, "<= " * 660):
            t0 = time.process_time()
            scenario_set.needed(text, {}, IDS), scenario_set.propose(text, {}, IDS), scenario_set.starts_with_choice(text, IDS)
            self.assertLess(time.process_time() - t0, 0.1, text[:30])


class Gate(Case):
    Q = "Exclude S075. Lowest OCI."

    def test_wrong_readings_do_not_reach_an_answer(self):
        for text, out in RULED_OUT:
            with self.subTest(text):
                scope = self.ask(text)
                self.assertNothingComputed()
                if scope:
                    self.assertNotIn(out, scope["included"])

    def test_choices_without_an_id_are_not_computed(self):
        for text in WITHOUT_IDS:
            with self.subTest(text):
                scope = self.ask(text)
                self.assertNothingComputed()
                if scope:
                    self.assertEqual((scope["status"], scope["included"]), ("unresolved", []))
                if self.state == "AWAITING_CLARIFICATION":      # leaving the odd part out does not settle the scenarios
                    for _ in range(4):
                        parts = [i for i in self.col("interpreted_json").get("clause_ledger") or [] if i["status"] == "open"]
                        if self.state != "AWAITING_CLARIFICATION" or not parts or any(i["kind"] in ("scenarios", "scenario_id") for i in parts):
                            break
                        self.orch.clarify(self.aid, {"form": {"objective": "OCI", "clauses": {i["id"]: {"action": "exclude"} for i in parts}}})
                    self.assertNothingComputed()

    def test_ruling_out_a_described_run_is_never_computed(self):
        """Ways to rule a run out, times ways to describe it, before and after "leave it out" answers to every question."""
        runs = ("the best run", "the cheapest run", "the run with the lowest energy", "the winner", "the leader", "the least aerated run",
                "the most efficient run")
        ways = ("Lowest OCI without using {}.", "We cannot use {}. Lowest OCI.", "Lowest OCI. I tried {} already.", "Lowest OCI below {}.",
                "Which run has the lowest OCI after {}?", "Which run has the lowest OCI if {} is not used?", "Which run beats {} on OCI?",
                "Lowest OCI excluding {} and TSS violations under 10 days.", "Lowest OCI. Do not give me {}.", "Next best OCI to {}.")
        for text in (w.format(r) for w in ways for r in runs):
            with self.subTest(text):
                self.ask(text)
                for _ in range(4):
                    if self.state != "AWAITING_CLARIFICATION":
                        break
                    parts = [i for i in self.col("interpreted_json").get("clause_ledger") or [] if i["status"] == "open"]
                    try:
                        self.orch.clarify(self.aid, {"form": {"objective": "OCI", "clauses": {i["id"]: {"action": "exclude"} for i in parts}}})
                    except RequestValidationError:
                        break
                self.assertNothingComputed()

    def test_the_limits_and_the_goal_are_confirmed_with_the_scenarios(self):
        """Nobody can foresee every way to take a limit back. Such a question waits, and what it would compute is said in words
        that do not come from the question, so a limit read the wrong way is seen before anything runs."""
        limit = "Ammonia violations under 60 days"
        for text in (*(f"{limit}. {x} Lowest OCI." for x in (
                         "The runs are out.", "Runs like that are out.", "Any such run is out.", "All of those are excluded.", "Exclude all of those.",
                         "Exclude every such run.", "Exclude the runs.", "Do not use those runs.", "Do not consider them.", "We don't want those.")),
                     f"{limit}. Lowest OCI. Exclude those runs.", f"{limit}. Lowest OCI. Leave those out.",
                     *(f"{x}: ammonia violations under 60 days. Lowest OCI." for x in ("Exclude the following", "Exclude these runs", "Not allowed", "Out", "Unwanted")),
                     "Lowest OCI other than runs with ammonia violations under 60 days.", f"{limit} do not matter. Lowest OCI.",
                     f"{limit} no longer apply. Lowest OCI.", f"{limit} was last year's rule. Lowest OCI.", "Forget the ammonia violations under 60 days. Lowest OCI.",
                     "Forget keeping ammonia violations under 60 days. Lowest OCI.", "Skip the rule of ammonia violations under 60 days. Lowest OCI.",
                     "Regardless of ammonia violations under 60 days, lowest OCI.", "Lowest OCI whether or not ammonia violations are under 60 days.",
                     "Lowest OCI instead of ammonia violations under 60 days.", "Rank by OCI, not lowest first, with ammonia violations under 60 days.",
                     "Show all runs with ammonia violations under 60 days but the lowest OCI run."):
            with self.subTest(text):
                scope = self.ask(text)
                self.assertNothingComputed()
                if self.state == "VALIDATED":
                    unused = [c["text"] for c in self.col("request_json").get("clauses") or () if c["status"] in ("excluded", "unused")]
                    self.assertEqual(scope["reading"], f"{ONE_MINUTE} Only scenarios with days of ammonia violations below 60 are kept. "
                                                       "The one with the lowest Operating Cost Index is named best, unless it is tied."
                                     + (" Not used: " + "; ".join(f'"{t}"' for t in unused) + "." if unused else ""))

    def test_the_reading_says_what_the_request_holds(self):
        def say(limits, goal, **more):
            return scenario_set.reading({"constraints": [dict(zip(("metric", "operator", "value"), x)) for x in limits], "config_id": "ref_1min",
                                         "objective": goal and {"metric": goal, "direction": "minimize"}, **more})
        self.assertEqual(say([], None), f"{ONE_MINUTE} No limit is applied. No goal is set, so nothing is ranked.")
        self.assertIn("days of total nitrogen violations at least 5 and share of time in TSS violation at most 3% are kept",
                      say([("viol_days_Ntot", ">=", 5), ("viol_pct_TSS", "<=", 3)], "EQI"))
        for metric, m in METRICS.items():
            if m.direction:
                for op, words in (("<", "below"), ("<=", "at most"), (">", "above"), (">=", "at least")):
                    self.assertIn(f"{words} 7", say([(metric, op, 7.0)], metric))
        self.assertIn("The highest is reported too, unless", say([], "OCI", display_order="highest"))
        self.assertNotIn("highest", say([("viol_days_TSS", "<", 5)], "OCI", display_order="highest"))       # an answer with limits never gives it
        self.assertIn("Values reported: Operating Cost Index.", say([], None, extra_metrics=["OCI"]))
        self.assertIn("the closest one that meets the limit on days of TSS violations is named", say([("viol_days_TSS", "<", 5)], "OCI", priority_order=["viol_days_TSS"]))
        self.assertIn('Not used: "under 9 mg/L".', say([], "OCI", clauses=[{"text": "under 9 mg/L", "status": "excluded", "how": "", "detail": ""}]))

        self.assertNotIn("closest", say([("viol_days_TSS", "<", 5)], "OCI", priority_order=["viol_days_SNH"]))

    def test_what_cannot_be_checked_is_said(self):
        for text in ("Lowest OCI among compliant runs.", "Which compliant run has the lowest OCI?", "Lowest OCI among runs that comply with the permit.",
                     "Lowest OCI for runs that are safe for a real plant.", "Lowest OCI with ammonia violations under 60 days and compliant."):
            with self.subTest(text):
                scope = self.ask(text)
                self.assertNothingComputed()
                if self.state == "VALIDATED":
                    declined = self.col("request_json")["unsupported"]
                    self.assertTrue(declined)
                    for u in declined:
                        self.assertIn(f'"{u["source_span"]}"', scope["reading"].split("Cannot be checked")[1])

    def test_one_scenario_is_not_ranked(self):
        scope = self.ask("Lowest OCI among compliant runs.")
        scope = self.orch.select_scenarios(self.aid, ["S100"], scope["token"])
        self.assertIn("Only one scenario is used, so nothing is ranked.", scope["reading"])
        self.confirm(scope)
        self.assertIsNone(self.col("outcome_json")["best"])

    def test_a_limit_is_shown_exactly(self):
        for value in (9196.838, 4999.999, 1234567.8, 60, 60.0, 0.1, 0.0000123, 1e22, 100.0):
            shown = re.search(r"below (\S+) (?:kWh/d )?are kept", scenario_set.reading(
                {"constraints": [{"metric": "OCI", "operator": "<", "value": value}], "objective": None, "config_id": "ref_1min"})).group(1)
            self.assertEqual(float(shown), value)
            self.assertNotIn("e", shown)
        self.assertIn("Operating Cost Index below 9196.838 are kept", self.ask("Exclude S075. OCI below 9196.838, lowest EQI.")["reading"])

    def test_the_configuration_is_confirmed_too(self):
        """A refused timestep read as the chosen one changes the winner, so the one that would be used is always named."""
        limit = "Lowest OCI with ammonia violations under 40 days"
        for text in (f"Do not use the 15 minute timestep. {limit}.", f"Never use the 15 minute timestep. {limit}.", f"Exclude the 15 minute timestep. {limit}.",
                     f"{limit}, not on the 15 minute timestep.", f"{limit} without 15 minute timestep.", f"{limit} but not in the 15-minute configuration.",
                     f"{limit} on 1 minute and 15 minute timesteps.", "Do not use package routing. Lowest OCI."):
            with self.subTest(text):
                scope = self.ask(text)
                self.assertNothingComputed()
                if self.state == "VALIDATED":
                    words = {"ref_1min": "1-minute step, MATLAB", "ref_15min": "15-minute step, MATLAB", "pkg_1min": "1-minute step, package",
                             "pkg_15min": "15-minute step, package"}[self.col("request_json")["config_id"]]
                    self.assertTrue(scope["reading"].startswith(f"Configuration: {words}"), scope["reading"])

    def test_one_passing_scenario_is_announced(self):
        scope = self.ask("Exclude S075. Ammonia violations under 5 days.")
        self.assertIn("If only one scenario passes, it is named.", scope["reading"])
        self.confirm(scope)
        self.assertEqual(self.col("outcome_json")["best"], "S125")

    def test_the_set_shown_needs_no_event(self):
        """An analysis stored before this step existed, or a crash between storing a set and showing it, is not stuck."""
        scope = self.ask(self.Q)
        self.store.x("DELETE FROM events WHERE type='scenarios.proposed'")
        self.assertEqual(self.orch.scope(self.aid), scope)
        self.confirm(scope)
        self.assertRanOn(["S100", "S125"])

    def test_the_stages_refuse_on_their_own(self):
        """Not only run(): the stage and the one function that computes refuse, also after a restart in the middle."""
        self.ask(self.Q)
        for state in ("VALIDATED", "EXECUTING_TOOLS"):
            self.store.update_analysis(self.aid, state=state, confirmed=int(state != "VALIDATED"))
            with self.assertRaises(NotConfirmedError):
                self.orch._analysis(self.aid, lambda *a: None)
        self.assertFalse(RAN & {e["type"] for e in self.store.events(self.aid)})
        self.orch.resume_incomplete()
        self.assertEqual((self.state, self.col("error_json")["code"], self.col("outcome_json")), ("FAILED", "SCENARIOS_NOT_CONFIRMED", None))

    def test_a_request_changed_after_the_confirmation_does_not_run(self):
        for change in ({"scenario_ids": ALL}, {"objective": {"metric": "EQI", "direction": "minimize"}}, {"config_id": "ref_15min"}):
            with self.subTest(change):
                scope = self.ask(self.Q)
                self.orch.run = lambda aid: None        # the process stops right after the confirmation is stored
                self.confirm(scope)
                del self.orch.run
                self.store.update_analysis(self.aid, request_json=json.dumps({**self.col("request_json"), **change}))
                self.assertEqual(self.orch.run(self.aid), "VALIDATED")
                self.assertNothingComputed()

    def test_a_confirmed_run_survives_a_restart(self):
        scope = self.ask(self.Q)
        self.orch.run = lambda aid: None
        self.confirm(scope)
        again = Orchestrator(self.store, catalog(), approves=self.orch.approves)
        self.assertEqual(again.resume_incomplete(), {self.aid: "COMPLETED"})
        self.assertRanOn(["S100", "S125"])

    def test_a_token_belongs_to_one_analysis(self):
        one = self.ask(self.Q)
        two = self.ask(self.Q, self.orch)
        self.assertNotEqual(one["token"], two["token"])
        with self.assertRaises(ConflictError):
            self.confirm(one)
        self.assertNothingComputed()

    def test_a_patch_is_shown_again(self):
        first = self.ask(self.Q)
        self.assertEqual(_m2.confirm(self.orch, self.aid, {"objective": "EQI"}), "VALIDATED")
        self.assertNothingComputed()
        with self.assertRaises(ConflictError):
            self.confirm(first)
        self.confirm(self.orch.scope(self.aid))
        self.assertRanOn(["S100", "S125"])
        self.assertEqual(self.col("request_json")["objective"]["metric"], "EQI")

    def test_unknown_and_malformed_sets(self):
        token = self.ask(self.Q)["token"]
        for ids in (None, [], "S100", ["S999"], ["S100", 5], [["S100"]], {"S100": 1}, ["s100"], ["S100"] * 3000):
            for do in (lambda: self.orch.select_scenarios(self.aid, ids, token), lambda: self.orch.confirm(self.aid, None, ids, Approval(self.orch.approves, self.aid, token))):
                with self.subTest(str(ids)[:30]), self.assertRaises((RequestValidationError, ConflictError)):
                    do()
        self.assertEqual(self.orch.scope(self.aid)["token"], token)
        self.assertNothingComputed()
        self.assertEqual(self.orch.select_scenarios(self.aid, ["S125", "S100", "S125"], token)["included"], ["S100", "S125"])

    def test_two_confirmations_at_once_run_it_once(self):
        scope, got = self.ask(self.Q), []

        def go():
            try:
                got.append(self.confirm(scope))
            except ConflictError:
                got.append("refused")
        ts = [threading.Thread(target=go) for _ in range(6)]
        [t.start() for t in ts], [t.join() for t in ts]
        self.assertEqual(sorted(got), ["COMPLETED"] + ["refused"] * 5)
        self.assertEqual(sum(e["type"] == "request.confirmed" for e in self.store.events(self.aid)), 1)

    def test_nothing_is_added_when_no_scenario_is_named(self):
        for text in ("Which scenario has the lowest OCI?", "Exclude runs with ammonia violations above 30 days. Lowest OCI."):
            self.assertIsNone(self.ask(text))
            self.assertIn(self.state, DONE)
            self.assertNotIn("scenarios.proposed", {e["type"] for e in self.store.events(self.aid)})
            self.assertIsNone(self.ask(text, review=True))
            self.assertEqual(self.state, "VALIDATED")
            self.assertEqual(_m2.confirm(self.orch, self.aid), "COMPLETED")
        self.assertIsNone(self.ask("Is S075 safe for a real plant?"))       # declined: there is nothing to run
        self.assertEqual((self.state, self.store.claims(self.aid)), ("REJECTED_UNSUPPORTED", []))

    def test_the_builder_needs_it_too(self):
        scope = self.ask("", form={"scenario_ids": ["S100", "S125"], "objective": "OCI"})
        self.assertEqual((scope["status"], scope["included"]), ("chosen", ["S100", "S125"]))
        self.assertNothingComputed()
        self.confirm(scope)
        self.assertRanOn(["S100", "S125"])

    def test_an_answer_about_a_limit_does_not_settle_the_scenarios(self):
        """The builder sends no scenarios when it was not asked about them, so a guess never becomes "your choice"."""
        self.ask("Use S075, S100 and S125. We can't use S075. Ammonia under 2 mg/L. Lowest OCI.")
        self.assertEqual(self.state, "AWAITING_CLARIFICATION")
        part = next(i["id"] for i in self.col("interpreted_json")["clause_ledger"] if i["status"] == "open")
        self.orch.clarify(self.aid, {"form": {"objective": "OCI", "config_id": "ref_1min", "clauses": {part: {"action": "exclude"}}}})
        scope = self.orch.scope(self.aid)
        self.assertEqual((scope["status"], scope["included"], scope["unresolved"]), ("unresolved", [], ALL))
        self.assertNothingComputed()

    def test_every_model_reading(self):
        """The model's choice of scenarios is only a reading: whatever it says, the set shown is what runs."""
        class Reader(MockProvider):
            def generate_structured(self, stage, system, messages, *a, **kw):
                r = super().generate_structured(stage, system, messages, *a, **kw)
                return {**r, "raw_text": json.dumps(self.reading)} if stage == "interpret" else r
        goal = {"metric": "OCI", "direction": "minimize", "source_span": "Lowest OCI", "origin": "text"}
        for ids in (None, ["S075"], ["S100", "S125"], ALL):
            for text, included in ((self.Q, ["S100", "S125"]), ("Lowest OCI. S075 is no good.", []), ("Lowest OCI.", [])):
                with self.subTest(text, ids=ids):
                    provider = Reader()
                    provider.reading = {**empty_interpretation(), "objective": goal, "scenario_ids": ids}
                    store, orch = _m2.mem_orch(provider=provider)
                    scope = self.ask(text, orch)
                    if ids is None and text == "Lowest OCI.":
                        self.assertEqual(self.state, "COMPLETED")
                        continue
                    self.assertNothingComputed()
                    if self.state == "VALIDATED":
                        self.assertEqual(scope["included"], included)
                    scope = self.to_scope(["S100", "S125"])
                    self.confirm(scope if scope["included"] else self.orch.select_scenarios(self.aid, ["S100", "S125"], scope["token"]))
                    self.assertRanOn(["S100", "S125"])

    def test_uploaded_scenarios(self):
        _, _, cat, info, ids = build(FOUR)
        store = Store(":memory:")
        store.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")
        orch = UploadOrchestrator(store, cat, MockProvider(), None, info, ids, json.loads(FOUR), approves=_m2.simulated_user.KIND)
        every = list(cat.scenarios)
        scope = self.ask(f"Exclude {every[0]}. Lowest OCI.", orch)
        self.assertEqual((scope["included"], scope["excluded"], scope["available"]), (every[1:], every[:1], every))
        self.assertTrue(scope["reading"].startswith("Configuration: 1-minute step of your uploaded results."), scope["reading"])
        self.assertNothingComputed()
        with self.assertRaises(RequestValidationError):
            orch.select_scenarios(self.aid, ["S075"], scope["token"])
        self.confirm(scope)
        self.assertRanOn(every[1:])

    def test_long_and_repeated_lists_finish(self):
        for text in ("Exclude runs with ammonia violations above 30 days. Lowest OCI. " + "S125 and S075 and " * 90 + "S100 too.",
                     "Compare " + "S075, S100, " * 150 + "S075 by OCI.", "Exclude " + "S075, " * 300 + "S075. Lowest OCI."):
            t0 = time.process_time()
            self.ask(text)
            self.assertNothingComputed()
            self.assertLess(time.process_time() - t0, 5)


class OverHttp(unittest.TestCase):
    def setUp(self):
        self.s = PublicServer()
        self.addCleanup(self.s.close)

    def ask(self, text, review=False):
        code, r, h = self.s.req("POST", "/api/analyses", {"text": text, "review_before_run": review})
        self.assertEqual(code, 202)
        self.tok = h["Set-Cookie"].split(";")[0].split("=", 1)[1]
        self.aid = r["id"]
        return self.s.wait(self.aid, self.tok)["scenario_scope"]

    def post(self, action, body):
        return self.s.req("POST", f"/api/analyses/{self.aid}/{action}", body, token=self.tok)[:2]

    def test_confirmations_that_do_not_fit(self):
        scope = self.ask("Exclude S075. Lowest OCI.")
        ok = {"scenario_ids": ["S100", "S125"], "token": scope["token"]}
        for body, code in (({}, 400), ({"confirmed": True}, 400), ({"token": scope["token"]}, 400), ({"scenario_ids": ["S100", "S125"]}, 400),
                           ({**ok, "token": "f" * 64}, 409), ({**ok, "token": ["x"]}, 400), ({**ok, "scenario_ids": ALL}, 409), ({**ok, "scenario_ids": ["S900"]}, 400),
                           ({**ok, "scenario_ids": "S100"}, 400), ({**ok, "patch": {"objective": "EQI"}}, 400), ({"patch": [1], "token": ok["token"]}, 400), ({"patch": {"objective": "EQI"}}, 400), ([], 400)):
            with self.subTest(str(body)[:60]):
                self.assertEqual(self.post("confirm", body)[0], code)
        for body, code in (({}, 400), ({"scenario_ids": ["S100"]}, 400), ({"scenario_ids": ["S100"], "token": "x"}, 409), ({"scenario_ids": [], "token": scope["token"]}, 400)):
            self.assertEqual(self.post("scenarios", body)[0], code)
        a = self.s.store.get(self.aid)
        self.assertEqual((a["state"], a["confirmed"], a["outcome_json"]), ("VALIDATED", 0, None))
        for sub in ("report", "bundle", "sweep"):
            self.assertEqual(self.s.req("GET", f"/api/analyses/{self.aid}/{sub}", token=self.tok)[0], 409)

    def test_change_then_confirm(self):
        first = self.ask("Which run has the lowest OCI if S075 is off limits?", review=True)
        self.assertEqual(self.post("confirm", {"scenario_ids": ALL, "token": first["token"]})[0], 409)
        code, r = self.post("scenarios", {"scenario_ids": ["S125", "S100"], "token": first["token"]})
        self.assertEqual((code, r["confirmed"], r["scenario_scope"]["included"]), (200, False, ["S100", "S125"]))
        self.assertEqual(self.post("scenarios", {"scenario_ids": ALL, "token": first["token"]})[0], 409)       # from an old page
        self.assertEqual(self.post("confirm", {"scenario_ids": ["S100", "S125"], "token": r["scenario_scope"]["token"]})[0], 202)
        b = self.s.wait(self.aid, self.tok, DONE)
        self.assertEqual((b["request"]["scenario_ids"], b["outcome"]["best"], b["scenario_scope"]), (["S100", "S125"], "S100", None))
        self.assertEqual(self.post("confirm", {"scenario_ids": ["S100", "S125"], "token": r["scenario_scope"]["token"]})[0], 409)
        sweep = self.s.req("GET", f"/api/analyses/{self.aid}/sweep", token=self.tok)[1]
        self.assertEqual((sweep["status"], "best" in sweep), ("nothing_to_screen", False))      # it would rank the run left out

    def test_a_rerun_and_another_visitor(self):
        scope = self.ask("Exclude S075. Lowest OCI.")
        body = {"scenario_ids": scope["included"], "token": scope["token"]}
        for action in ("confirm", "scenarios"):
            self.assertEqual(self.s.req("POST", f"/api/analyses/{self.aid}/{action}", body)[0], 404)
        self.assertEqual(self.post("confirm", body)[0], 202)
        self.s.wait(self.aid, self.tok, DONE)
        new = self.post("rerun", {})[1]["id"]
        self.assertEqual(self.s.wait(new, self.tok)["state"], "VALIDATED")
        self.assertIsNone(self.s.store.get(new)["outcome_json"])

    def test_the_stream_ends_while_it_waits(self):
        self.ask("Exclude S075. Lowest OCI.")
        t0 = time.time()
        code, body, _ = self.s.req("GET", f"/api/analyses/{self.aid}/events", token=self.tok)
        self.assertEqual(code, 200)
        self.assertIn("event: scenarios.proposed", body)
        self.assertIn("event: stream.end", body)
        self.assertLess(time.time() - t0, 10)


class OtherWaysIn(unittest.TestCase):
    def test_only_one_function_computes_and_it_is_guarded(self):
        """A new way to an answer has to pass the confirmation: nothing else in the application calls the engine."""
        found = [(p.relative_to(ROOT).as_posix(), i) for p in (ROOT / "processguard").rglob("*.py")
                 for i, line in enumerate(p.read_text().splitlines()) if "run_analysis(" in line and "def run_analysis" not in line]
        self.assertEqual([p for p, _ in found], ["processguard/server/orchestrator.py"])
        before = (ROOT / found[0][0]).read_text().splitlines()[found[0][1] - 4:found[0][1]]
        self.assertTrue(any("self._waits(a)" in x for x in before))

    def test_the_grammar_still_declines_what_it_declined(self):
        for text in ("Use S100 and tell me the weather.", "What is the weather like?"):
            self.assertEqual([u["code"] for u in grammar_interpret(text)["unsupported"]], ["OUT_OF_DOMAIN"])


if __name__ == "__main__":
    unittest.main()
