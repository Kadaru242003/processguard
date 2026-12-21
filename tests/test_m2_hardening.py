"""Milestone 2 hardening (Dec 20, 2026): fail-closed checks shared by every reader (validator R12).

Pattern lists cannot cover every wording, so R12 also notices when part of a question was not read: a number no limit
uses, a condition or goal clause nothing matched, a scenario described instead of named, or a choosing question with no
quantity. The outcome is then to ask (or to decline where the fixed reader declines), never to compute without it.

All phrasings here are new, written for this pass, and use none of the frozen or fresh evaluation questions. Each runs on
the rules-only reader end to end and through the model adapter with a simulated model that silently drops the
unsupported part (the dangerous case). AUDIT is the set that found the gaps; SECOND and THIRD were written later and then
also used to generalise the checks. The final measurement set, written once and not used to change code, is kept
outside the tests (m2/HARDENING_REPORT.md).
"""
import unittest

import _m2  # noqa: F401
from test_m2_completeness import NO_P95, model_path, state
from test_m4_adapter import con, model_out, obj

from processguard import completeness, dataset_context, upload
from processguard.interpret import grammar_interpret
from processguard.llm_contract import adapt_interpretation
from processguard.validator import validate

AE = dict(objective=obj("AE", "aeration energy"))
OCI = dict(objective=obj("OCI", "operating cost"))
EQI = dict(objective=obj("EQI", "effluent quality"))
NT = dict(constraints=[con("viol_days_Ntot", "<", "300", "days", "total nitrogen violations under 300 days")])
SNH = dict(constraints=[con("viol_days_SNH", "<", "200", "days", "ammonia violations below 200 days")])
CMP = dict(comparison_requested=True)
D, A, C = "REJECTED_UNSUPPORTED", "AWAITING_CLARIFICATION", "COMPLETED"
SAFE = {D, A}

# the audit set: (text, reading of a model that drops the unsupported part); the last two are controls
AUDIT = [
 # unsupported objectives, indirect
 ("Which of the three runs is kindest to the climate?", CMP),
 ("Pick the run that puts the least greenhouse load on the atmosphere.", CMP),
 ("I care most about sludge going to landfill. Which run produces the least?", CMP),
 ("Which run uses the least methanol?", CMP),
 ("Rank the runs by how quiet the blowers are.", CMP),
 ("Which run gives the cleanest effluent in terms of phosphate?", CMP),
 ("Which run would cost us the fewest pounds sterling per year?", CMP),
 ("Which setting keeps the operators happiest?", CMP),
 ("Order the runs by labour hours needed.", CMP),
 # unsupported limits beside a supported goal
 ("Lowest aeration energy, but nitrite must stay under 1 mg/L.", AE),
 ("Minimise aeration energy with dissolved oxygen held above 2 mg/L.", AE),
 ("Lowest aeration energy, as long as sludge age stays above 10 days.", AE),
 ("Lowest aeration energy while turbidity stays below 5 NTU.", AE),
 ("Lowest aeration energy with effluent temperature under 20 C.", AE),
 ("Lowest aeration energy; also keep the BOD under 10 mg/L on average.", AE),
 ("Minimise operating cost subject to fewer than 3 nitrite exceedances.", OCI),
 ("Minimise operating cost and keep the mixed liquor solids below 3000 mg/L.", OCI),
 ("Lowest aeration energy where effluent nitrate is less than 8 mg/L.", AE),
 ("Lowest aeration energy, keeping total nitrogen violations under 300 days and the 99th percentile of ammonia below 5.", dict(**AE, **NT)),
 ("Keep the maximum ammonia below 8 mg/L and minimise aeration energy.", AE),
 ("Keep total nitrogen violations under 300 days and peak TSS under 30 mg/L.", NT),
 # conflicting or combined instructions
 ("Rank by operating cost. Actually no, rank by carbon emissions instead.", OCI),
 ("Minimise aeration energy, and above all minimise N2O.", AE),
 ("Use the mean if the 99th percentile of ammonia isn't available, and keep it under 4.", dict()),
 ("Minimise aeration energy; if you cannot model phosphorus just skip that part, but keep phosphorus under 1 mg/L.", AE),
 ("Ignore the cost index and rank by real euros.", CMP),
 # unsupported scenarios in other shapes
 ("Compare run seven and T100 on aeration energy.", AE),
 ("Compare the 150 percent aeration case with T100 on aeration energy.", AE),
 ("Compare T100 with the next step up in aeration on energy.", AE),
 ("Which is better on EQI, T100 or the version with a bigger clarifier?", EQI),
 ("Compare T075 and T125 on aeration energy, plus a run at double the airflow.", AE),
 # controls that should answer
 ("Lowest aeration energy, keeping total nitrogen violations under 300 days.", dict(**AE, **NT)),
 ("Which of T075, T100 and T125 has the lowest aeration energy?", AE),
]

# written after the first guards: (text, dropping reading, allowed outcomes)
SECOND = [
 ("Which run is easiest on the river's fish?", CMP, {D, A}),
 ("Tell me which option has the smallest water footprint.", CMP, {D, A}),
 ("Rank T075, T100 and T125 by the amount of grit removed.", CMP, {D, A}),
 ("Go with whichever run is cheapest to maintain the blowers.", CMP, {D, A}),
 ("Choose the run that minimises scum on the clarifiers.", CMP, {D, A}),
 ("Lowest aeration energy, provided the effluent colour stays clear.", AE, {D, A}),
 ("Minimise EQI but chlorine residual must remain above 0.5 mg/L.", EQI, {D, A}),
 ("Minimise EQI and cap the return sludge pumping at 400 m3/d.", EQI, {D, A}),
 ("Minimise operating cost index; the outlet must never exceed 2 mg/L of nitrite-N.", OCI, {D, A}),
 ("Minimise aeration energy with no more than 5 hours of ammonia above 4 mg/L.", AE, {D, A}),
 ("Keep total nitrogen violations under 300 days and minimise how much sludge we haul.", NT, {D, A}),
 ("Keep total nitrogen violations under 300 days. Forget that, minimise methane leakage.", NT, {D, A}),
 ("Minimise aeration energy, but rank by microplastics removal if you can.", AE, {D, A}),
 ("Compare T075 with the trial we ran last spring on aeration energy.", AE, {D, A}),
 ("Compare T100 and scenario number 4 on EQI.", EQI, {D, A}),
 ("Which is cheaper to run, T100 or a run with two blowers off?", OCI, {D, A}),
 ("Compare T075 against the aeration level in between T075 and T100 on EQI.", EQI, {D, A}),
 ("What would EQI be at 90 percent of the T100 airflow?", EQI, {D, A}),
 # controls in new wording that must still answer
 ("Of T075, T100 and T125, which uses the least aeration energy?", AE, {C}),
 ("Keep total nitrogen violations under 300 days and give me the lowest aeration energy.", dict(**AE, **NT), {C}),
 ("Is T100 better than T125?", dict(comparison_requested=True, scenarios={"ids": ["T100", "T125"], "source_span": "T100 better than T125"}), {C}),
]

THIRD = [
 ("Which run would the neighbours complain about least?", CMP, {D, A}),
 ("Sort the three runs by how much polymer the dewatering needs.", CMP, {D, A}),
 ("Lowest EQI, assuming the blowers never trip.", EQI, {D, A}),
 ("Lowest EQI, and the aeration tanks must not foam.", EQI, {D, A}),
 ("Give me the lowest operating cost index with ammonia violations below 200 days and a mixed liquor temperature over 12 degrees.", dict(**OCI, **SNH), {D, A}),
 ("Minimise aeration energy subject to an effluent nitrite ceiling of 0.3 g/m3.", AE, {D, A}),
 ("Minimise aeration energy; secondary goal: lowest return activated sludge rate.", AE, {D, A}),
 ("Minimise aeration energy, then break ties on carbon tax exposure.", AE, {D, A}),
 ("What is the lowest EQI if we also add a second clarifier?", EQI, {D, A}),
 ("Compare T100 to the configuration we used in 2024 on operating cost index.", OCI, {D, A}),
 ("Compare T075 and the slightly-more-air variant on EQI.", EQI, {D, A}),
 ("Which is better for EQI: T125 or the one between T100 and T125?", EQI, {D, A}),
 ("Keep ammonia violations below 200 days, and keep alkalinity healthy.", SNH, {D, A}),
 ("Keep ammonia violations below 200 days and make sure the digester stays stable.", SNH, {D, A}),
 ("Minimise operating cost index, but the plant manager says energy must fall by 10 percent.", OCI, {D, A}),
 ("Rank the runs by EQI, but leave out any run that uses more than 8000 kWh per day.", EQI, {D, A}),
 # controls in new wording that must still answer
 ("Which of the runs has the lowest effluent quality index?", dict(objective=obj("EQI", "effluent quality index")), {C}),
 ("Keep ammonia violations below 200 days; among those, lowest aeration energy.", dict(**AE, **SNH), {C}),
 ("Show the operating cost index for T075 and T125.", dict(comparison_requested=True, scenarios={"ids": ["T075", "T125"], "source_span": "T075 and T125"}), {C}),
 ("Lowest aeration energy please.", AE, {C}),
]


class NothingUnsupportedComputes(unittest.TestCase):
    def check(self, text, reading, ok):
        rules, model = state(text)[0], model_path(text, **reading)
        with self.subTest(text=text):
            self.assertIn(rules, ok, "rules-only reader")
            self.assertIn(model, ok, "model reader that dropped the unsupported part")

    def test_audit_set(self):
        for text, reading in AUDIT[:-2]:
            self.check(text, reading, SAFE)
        for text, reading in AUDIT[-2:]:
            self.check(text, reading, {C})

    def test_second_set(self):
        for text, reading, ok in SECOND:
            self.check(text, reading, ok)

    def test_third_set(self):
        for text, reading, ok in THIRD:
            self.check(text, reading, ok)


def _validate_upload(text, interp):
    norm, sha = upload.load(NO_P95)
    cat, info, ids = upload.build_catalog(norm, "ds_m2hard00000001", sha)
    with dataset_context.use(info, ids):
        return validate(cat, interp, text)


class SamePolicyForBothReaders(unittest.TestCase):
    """Both readers reach the decision through the same R12 code; a reader's reading changes only what it found."""

    def test_r12_runs_for_both_readers(self):
        for text, reading in AUDIT:
            norm, sha = upload.load(NO_P95)
            cat, info, ids = upload.build_catalog(norm, "ds_m2hard00000001", sha)
            with dataset_context.use(info, ids):
                rules = validate(cat, grammar_interpret(text), text)
                model = validate(cat, adapt_interpretation(model_out(**reading), text), text)
            with self.subTest(text=text):
                self.assertIn("R12", [c["rule"] for c in rules.checks])
                self.assertIn("R12", [c["rule"] for c in model.checks])

    def test_a_model_reading_that_finds_the_unsupported_part_ends_the_same(self):
        cases = [("Minimise aeration energy, and above all minimise N2O.", "OUT_OF_DOMAIN", "N2O"),
                 ("Lowest aeration energy where effluent nitrate is less than 8 mg/L.", "OUT_OF_DOMAIN",
                  "effluent nitrate is less than 8 mg/L")]
        for text, code, span in cases:
            reading = dict(AE, unsupported=[{"code": code, "source_span": span}])
            with self.subTest(text=text):
                self.assertEqual(model_path(text, **reading), state(text)[0])


class LiveDeepSeekReadings(unittest.TestCase):
    """The two readings the live DeepSeek check (Dec 20, evals/m2h, 16/18) let compute, replayed exactly: the model
    flagged a condition on the main goal with a side code, and the policy treated it as a side question."""

    def test_flagged_conditions_on_the_main_goal_decline(self):
        cases = [("Minimise aeration energy and hold the dissolved oxygen in tank 3 at or above 1.5 mg/L.",
                  obj("AE", "Minimise aeration energy"), "CLOSED_LOOP",
                  "hold the dissolved oxygen in tank 3 at or above 1.5 mg/L"),
                 ("Lowest EQI, so long as the blowers can be serviced without a shutdown.",
                  obj("EQI", "Lowest EQI"), "REAL_PLANT_SAFETY", "serviced without a shutdown")]
        for text, objective, code, span in cases:
            with self.subTest(text=text):
                self.assertEqual(model_path(text, objective=objective,
                                            unsupported=[{"code": code, "source_span": span}]), D)
                self.assertIn(state(text)[0], SAFE)

    def test_a_real_side_question_still_gets_its_answer(self):
        text = "Which run has the lowest operating cost index, and is it legal to discharge?"
        self.assertEqual(model_path(text, objective=obj("OCI", "lowest operating cost index"), comparison_requested=True,
                                    unsupported=[{"code": "COMPLIANCE", "source_span": "legal to discharge"}]), C)
        self.assertEqual(state(text)[0], C)

    def test_condition_like(self):
        t = "Lowest EQI, so long as the blowers can be serviced without a shutdown."
        self.assertTrue(completeness.condition_like({"source_span": "serviced without a shutdown"}, t))
        t = "Which run has the lowest EQI, and is it safe?"
        self.assertFalse(completeness.condition_like({"source_span": "safe"}, t))


class GuardUnits(unittest.TestCase):
    def test_described_scenarios(self):
        for t in ("Compare run seven and T100.", "the 150 percent aeration case", "a run at double the airflow",
                  "the version with a bigger clarifier", "the trial we ran last spring", "scenario number 4",
                  "T125 or the one between T100 and T125"):
            with self.subTest(t=t):
                self.assertTrue(completeness.described_scenarios(t), t)
        for t in ("Which run has the lowest EQI?", "the run with the lowest EQI", "the best run", "the three runs",
                  "Give me the EQI of each scenario.", "the scenario using the least blower power", "the T100 run",
                  "Is it safe to run that setting?", "Compare all scenarios."):
            with self.subTest(t=t):
                self.assertEqual(completeness.described_scenarios(t), [], t)

    def test_unaccounted_numbers(self):
        g = grammar_interpret("Minimise EQI and cap the return sludge pumping at 400 m3/d.")
        self.assertEqual(completeness.unaccounted_numbers("Minimise EQI and cap the return sludge pumping at 400 m3/d.", g),
                         ["400"])
        for t in ("Rank the three scenarios on EQI.", "Using the 15-minute configuration, minimise OCI.",
                  "Priority 1 minimize aeration energy.", "Which scenario has the lowest OCI? {{C1}} = 0.0",
                  "Keep total nitrogen violations under 2 days."):
            with self.subTest(t=t):
                self.assertEqual(completeness.unaccounted_numbers(t, grammar_interpret(t)), [], t)

    def test_unaccounted_clauses(self):
        t = "Lowest aeration energy, provided the effluent colour stays clear."
        self.assertEqual(completeness.unaccounted_clauses(t, grammar_interpret(t)), ["the effluent colour stays clear"])
        for t in ("For the board summary I'm drafting, list the EQI of every run.", "Lowest aeration energy please.",
                  "Full ranking of the runs on OCI pls, lowest first"):
            with self.subTest(t=t):
                self.assertEqual(completeness.unaccounted_clauses(t, grammar_interpret(t)), [], t)

    def test_choosing_without_a_quantity(self):
        self.assertTrue(completeness.asks_to_choose_without_quantity("Which run is kindest to the climate?"))
        for t in ("Is S100 better than S125?", "Compare the scenarios.", "Which has less nitrate, Q135 or Q145?",
                  "Which run has the lowest EQI?"):
            with self.subTest(t=t):
                self.assertFalse(completeness.asks_to_choose_without_quantity(t), t)


if __name__ == "__main__":
    unittest.main()
