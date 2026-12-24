"""A concentration limit that names no statistic is asked about for every pollutant with more than one stored summary:
ammonia, total nitrogen and suspended solids. The options come from the catalog, nothing is computed before the choice, and
days or events never stand in for a concentration."""
import unittest

import _m2
from processguard import concentration, dataset_context, scenario_ids
from processguard.interpret import empty_interpretation
from processguard.metrics import METRICS
from processguard.request import RequestValidationError
from processguard.validator import validate

POLLUTANTS = {"SNH": ("ammonia", 5), "Ntot": ("total nitrogen", 15), "TSS": ("TSS", 15.89)}
RAN = {"tool.started", "plan.created", "outcome.decided"}
# {p}: the pollutant, {v}: the number. (question, the limit's own words, operator, goal)
SHAPES = [
    ("Keep {p} under {v} mg/L.", "{p} under {v} mg/L", "<", None),
    ("Which scenario keeps effluent {p} under the {v} mg/L permit limit at the lowest OCI?", "{p} under the {v} mg/L permit limit", "<", "OCI"),
    ("Minimize aeration energy while keeping {p} below {v} g/m3.", "{p} below {v} g/m3", "<", "AE"),
    ("At most {v} mg/L {p}, lowest OCI.", "At most {v} mg/L {p}", "<=", "OCI"),
    ("The {p} limit is {v} mg/L. Lowest OCI?", "{p} limit is {v} mg/L", "<=", "OCI"),
    ("Cap {p} at {v} mg/L while minimizing pumping energy.", "Cap {p} at {v} mg/L", "<=", "PE"),
    ("Keep {p} at or below {v} mg/L, lowest OCI.", "{p} at or below {v} mg/L", "<=", "OCI"),
    ("Keep {p} less than or equal to {v} mg/L, lowest OCI.", "{p} less than or equal to {v} mg/L", "<=", "OCI"),
    ("{p} must never exceed {v} mg/L. Lowest EQI?", "{p} must never exceed {v} mg/L", "<=", "EQI"),
    ("Which scenarios meet a {v} mg/L {p} limit?", "{v} mg/L {p} limit", "<=", None),
]


def ask(text):
    store, orch = _m2.mem_orch()
    return store, orch, _m2.run_text(orch, text)


def reading(store, aid):
    return _m2.jload(store.get(aid)["interpreted_json"])


def request(store, aid):
    return _m2.jload(store.get(aid)["request_json"])


def choose(metric, value, operator="<"):
    return {"action": "limit", "constraint": {"metric": metric, "operator": operator, "value": value}}


class Gate(unittest.TestCase):
    def assertNothingRan(self, store, aid):
        a = store.get(aid)
        self.assertEqual((a["state"], a["request_json"], a["outcome_json"], a["bundle_sha256"]),
                         ("AWAITING_CLARIFICATION", None, None, None))
        self.assertFalse(RAN & {e["type"] for e in store.events(aid)})
        self.assertEqual(store.tool_results(aid), [])

    def cases(self):
        for comp, (p, v) in POLLUTANTS.items():
            for q, words, op, goal in SHAPES:
                yield comp, v, q.format(p=p, v=v), words.format(p=p, v=v), op, goal


class EveryPollutantAndSentence(Gate):
    def test_the_reading_holds_one_open_question_and_nothing_runs(self):
        for comp, v, text, words, op, goal in self.cases():
            with self.subTest(text):
                store, _, aid = ask(text)
                i = reading(store, aid)
                self.assertEqual(i["constraints"], [])
                self.assertEqual((i["objective"] or {}).get("metric"), goal)
                self.assertEqual([(c["field"], c["source_span"], c["pending"]["kind"]) for c in i["clarifications"]],
                                 [("form", words, "concentration")])
                lim = i["clause_ledger"][0]["limit"]
                self.assertEqual((lim["options"], lim["operator"], lim["value"]), ([f"fw_mean_{comp}", f"p95_{comp}"], op, float(v)))
                self.assertIn("does not establish permit compliance", i["clarifications"][0]["question"])
                self.assertIn(concentration.NAMES[comp], i["clarifications"][0]["question"])
                self.assertNothingRan(store, aid)

    def test_the_request_is_exactly_the_choice_and_matches_the_catalog(self):
        cat = _m2.catalog()
        for comp, v, text, words, op, goal in self.cases():
            for metric in (f"fw_mean_{comp}", f"p95_{comp}"):
                with self.subTest(text, metric=metric):
                    store, orch, aid = ask(text)
                    orch.clarify(aid, {"form": {"clauses": {"q1": choose(metric, v, op)}}})
                    self.assertEqual(store.get(aid)["state"], "COMPLETED")
                    req, out = request(store, aid), _m2.jload(store.get(aid)["outcome_json"])
                    self.assertEqual([(c["metric"], c["operator"], c["value"]) for c in req["constraints"]], [(metric, op, float(v))])
                    self.assertEqual((req["objective"] or {}).get("metric"), goal)
                    self.assertEqual([(c["text"], c["how"]) for c in req["clauses"]], [(words, "summary")])
                    val = {s: cat.value(s, req["config_id"], metric).value for s in cat.scenarios}
                    self.assertEqual(sorted(out["feasible_set"]), sorted(s for s, x in val.items() if (x < v if op == "<" else x <= v)))
                    self.assertIn("does not establish permit compliance", store.get(aid)["final_report_md"])

    def test_days_events_and_other_quantities_are_refused(self):
        for comp, (p, v) in POLLUTANTS.items():
            store, orch, aid = ask(f"Keep {p} under {v} mg/L, lowest OCI.")
            for bad in (choose(f"viol_days_{comp}", v), choose(f"viol_events_{comp}", v), choose(f"viol_pct_{comp}", v),
                        choose("fw_mean_COD", v), choose(f"fw_mean_{comp}", v + 1), choose(f"p95_{comp}", v, ">")):
                with self.assertRaises(RequestValidationError):
                    orch.clarify(aid, {"form": {"clauses": {"q1": bad}}})
                self.assertNothingRan(store, aid)
            orch.clarify(aid, {"form": {"constraints": [bad["constraint"] for bad in (choose(f"viol_days_{comp}", v),)]}})
            self.assertNothingRan(store, aid)

    def test_left_out_gives_a_partial_answer_that_names_it(self):
        for comp, (p, v) in POLLUTANTS.items():
            store, orch, aid = ask(f"Keep {p} under {v} mg/L, lowest OCI.")
            orch.clarify(aid, {"form": {"clauses": {"q1": {"action": "exclude"}}}})
            self.assertEqual(request(store, aid)["constraints"], [])
            md = store.get(aid)["deterministic_report_md"]
            self.assertIn("Partial answer", md)
            self.assertIn(f"{p} under {v} mg/L", md)

    def test_a_named_statistic_runs_at_once(self):
        for comp, (p, v) in POLLUTANTS.items():
            for text, metric in ((f"Keep mean {p} below {v} mg/L.", f"fw_mean_{comp}"), (f"Keep {p} below {v} mg/L on average.", f"fw_mean_{comp}"),
                                 (f"Keep the 95th percentile of {p} below {v} mg/L.", f"p95_{comp}"), (f"Keep the p95 of {p} under {v} mg/L.", f"p95_{comp}")):
                with self.subTest(text):
                    store, _, aid = ask(text)
                    self.assertEqual(store.get(aid)["state"], "COMPLETED")
                    self.assertEqual([c["metric"] for c in request(store, aid)["constraints"]], [metric])

    def test_a_statistic_after_a_decimal_limit_is_read(self):
        """The decimal point used to end the phrase, so "2.5 mg/L at peak" was answered with the mean."""
        for p in ("ammonia", "total nitrogen", "TSS"):
            for words in ("at peak", "as a median"):
                store, _, aid = ask(f"Keep {p} below 15.5 mg/L {words}.")
                self.assertEqual((store.get(aid)["state"], request(store, aid)["constraints"]), ("REJECTED_UNSUPPORTED", []))
            store, _, aid = ask(f"Keep {p} below 15.5 mg/L at the 95th percentile.")
            self.assertEqual([c["metric"][:4] for c in request(store, aid)["constraints"]], ["p95_"])

    def test_a_limit_in_days_is_unchanged(self):
        for comp, (p, _) in POLLUTANTS.items():
            store, _, aid = ask(f"Keep {p} violations under 30 days.")
            self.assertEqual([c["metric"] for c in request(store, aid)["constraints"]], [f"viol_days_{comp}"])


class SeveralLimits(Gate):
    def test_two_limits_are_two_questions_and_both_are_needed(self):
        store, orch, aid = ask("Keep total nitrogen under 15 mg/L and TSS under 20 mg/L, lowest OCI.")
        self.assertEqual([x["text"] for x in reading(store, aid)["clause_ledger"]], ["total nitrogen under 15 mg/L", "TSS under 20 mg/L"])
        orch.clarify(aid, {"form": {"clauses": {"q1": choose("p95_Ntot", 15)}}})
        self.assertNothingRan(store, aid)
        orch.clarify(aid, {"form": {"clauses": {"q2": choose("fw_mean_TSS", 20)}}})
        self.assertEqual([c["metric"] for c in request(store, aid)["constraints"]], ["p95_Ntot", "fw_mean_TSS"])

    def test_a_shared_number_is_a_limit_on_each_pollutant(self):
        store, orch, aid = ask("Keep ammonia, total nitrogen and TSS under 20 mg/L.")
        items = reading(store, aid)["clause_ledger"]
        self.assertEqual([x["limit"]["options"][0] for x in items], ["fw_mean_SNH", "fw_mean_Ntot", "fw_mean_TSS"])
        for n, x in enumerate(items):
            self.assertNothingRan(store, aid)
            orch.clarify(aid, {"form": {"clauses": {x["id"]: choose(x["limit"]["options"][n % 2], 20)}}})
        self.assertEqual([(c["metric"], c["value"]) for c in request(store, aid)["constraints"]],
                         [("fw_mean_SNH", 20.0), ("p95_Ntot", 20.0), ("fw_mean_TSS", 20.0)])

    def test_a_goal_before_the_list_is_not_a_limit(self):
        store, _, aid = ask("Lowest ammonia and TSS under 20 mg/L.")
        self.assertEqual([x["text"] for x in reading(store, aid)["clause_ledger"]], ["TSS under 20 mg/L"])
        self.assertNothingRan(store, aid)

    def test_a_number_about_something_else_is_not_the_earlier_pollutants(self):
        store, _, aid = ask("Keep ammonia violations under 10 days and nitrite under 2 mg/L.")
        self.assertEqual([x["kind"] for x in reading(store, aid)["clause_ledger"]], ["number"])
        self.assertNothingRan(store, aid)


class OptionsComeFromTheCatalog(unittest.TestCase):
    def test_every_summary_the_registry_holds_is_offered(self):
        for comp in POLLUTANTS:
            held = [m for m, d in METRICS.items() if d.kind == "concentration" and m.endswith("_" + comp)]
            self.assertEqual(sorted(concentration.summaries(comp)), sorted(held))
            self.assertEqual({METRICS[m].unit for m in held}, {"g/m3"})

    def test_a_pollutant_with_one_summary_is_read_as_that_one(self):
        self.assertEqual(concentration.summaries("COD"), ["fw_mean_COD"])
        store, _, aid = ask("Keep COD under 60 mg/L.")
        self.assertEqual([c["metric"] for c in request(store, aid)["constraints"]], ["fw_mean_COD"])

    def test_an_upload_offers_only_what_it_holds(self):
        info, ids, held = self.upload()
        for comp, (p, v) in POLLUTANTS.items():
            text = f"Keep {p} under {v} mg/L."
            with dataset_context.use(info, ids):
                got = concentration.hold(empty_interpretation(), text)
            offered = [m for c in got["clarifications"] for m in c["pending"]["limit"]["options"]]
            self.assertEqual(offered, [m for m in concentration.summaries(comp) if m in held])

    @staticmethod
    def upload():
        held = frozenset({"fw_mean_SNH", "p95_SNH", "p95_Ntot"})
        info = dataset_context.UploadInfo("ds_0000000000000001", "0" * 64, held, "declared", (), ("A",))
        return info, scenario_ids.current(), held


class TheValidatorIsHeldToIt(unittest.TestCase):
    """Whatever a reader hands over, a summary the words do not name is never applied."""

    def test_a_reading_that_picked_a_summary(self):
        for text, span in (("Keep {p} below {v} mg/L.", "{p} below {v} mg/L"),
                           ("Pick runs whose effluent, given as {p} after settling, stays below {v} mg/L.", "{p} after settling, stays below {v} mg/L")):
            for comp, (p, v) in POLLUTANTS.items():
                for metric in concentration.summaries(comp):
                    interp = {**empty_interpretation(), "constraints": [{"metric": metric, "operator": "<", "value": float(v), "unit": "mg/L",
                                                                        "source_span": span.format(p=p, v=v), "origin": "text"}]}
                    rep = validate(_m2.catalog(), interp, text.format(p=p, v=v))
                    self.assertEqual((rep.status, rep.request), ("needs_clarification", None), (text, metric))

    def test_a_reading_in_days_or_events(self):
        for comp, (p, v) in POLLUTANTS.items():
            for metric in (f"viol_days_{comp}", f"viol_events_{comp}"):
                interp = {**empty_interpretation(), "constraints": [{"metric": metric, "operator": "<", "value": float(v), "unit": "days",
                                                                    "source_span": f"{p} below {v} mg/L", "origin": "text"}]}
                rep = validate(_m2.catalog(), interp, f"Keep {p} below {v} mg/L.")
                self.assertEqual((rep.status, rep.request), ("needs_clarification", None))
                self.assertEqual([c["pending"]["kind"] for c in rep.clarifications], ["concentration"])


if __name__ == "__main__":
    unittest.main()
