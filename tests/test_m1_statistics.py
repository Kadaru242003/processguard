"""Milestone 1 (Dec 20, 2026): statistic semantics for effluent concentrations.

The failure mechanism: a question that named a statistic ("95th percentile", "median", "peak", "maximum") was read as
the flow-weighted mean, on the rules-only path (the grammar ignored the statistic word) and on the model path (nothing
stopped a model's fw_mean reading). These tests pin the mechanism, not any evaluation question: every phrasing here is
generated from word lists, and the data are built in the test from the built-in runs under new ids, so no frozen
evaluation question or file is used.

Rules: the 95th percentile of SNH, Ntot or TSS uses p95_<c> when the data holds it; any other statistic, or a p95 the
data does not hold, is declined by name, its disclosure says it was not calculated, and no other statistic is used in
its place. A LIMIT that cannot be applied declines the whole request; the same holds on every interpretation path.
"""
import copy
import itertools
import json
import unittest
from pathlib import Path

import _m2  # noqa: F401
from _m2 import confirm_as_read  # noqa: E402
from _support import catalog

from processguard import dataset_context, upload
from processguard.interpret import grammar_interpret
from processguard.providers import MockProvider
from processguard.server.orchestrator import Orchestrator, UploadOrchestrator
from processguard.server.store import Store
from processguard.statistics import find_mentions
from processguard.validator import validate

ROOT = Path(__file__).resolve().parents[1]
BUILTIN = json.loads((ROOT / "evidence" / "source" / "strategy_robustness_results.json").read_text())["cells"]

COMPONENT_WORDS = {"SNH": ["ammonia", "ammonium", "NH4", "SNH"], "Ntot": ["total nitrogen", "Ntot", "TN"],
                   "TSS": ["suspended solids", "TSS"], "COD": ["COD"], "SNO": ["nitrate"]}
# statistic phrasings: (template with {c}, statistic id). {c} is the component words.
PHRASINGS = [
    ("the 95th percentile of effluent {c}", "p95"), ("95th-percentile {c}", "p95"), ("p95 {c}", "p95"),
    ("{c} p95", "p95"), ("{c} (95th percentile)", "p95"), ("median {c}", "median"),
    ("median effluent {c}", "median"), ("peak {c}", "peak"), ("maximum effluent {c}", "maximum"),
    ("max {c}", "maximum"), ("minimum {c}", "minimum"), ("90th percentile {c}", "percentile"),
    ("the 99th percentile of {c}", "percentile"),
]
UNITS = ["g/m3", "mg/L"]
P95 = ("SNH", "Ntot", "TSS")


def upload_doc(with_p95: bool, prefix="T") -> bytes:
    """An upload built from the three built-in runs (reference routing, 1- and 15-minute) under new ids."""
    ids = [(f"{prefix}075", "S075"), (f"{prefix}100", "S100"), (f"{prefix}125", "S125")]
    unit = {"EQI": "kg PU/d", "OCI": "dimensionless", "AE": "kWh/d", "PE": "kWh/d", "ME": "kWh/d",
            "viol_days_SNH": "d", "viol_days_Ntot": "d", "fw_mean_SNH": "g/m3", "fw_mean_Ntot": "g/m3",
            "fw_mean_TSS": "g/m3", "fw_mean_COD": "g/m3"}
    if with_p95:
        unit.update({"p95_SNH": "g/m3", "p95_Ntot": "g/m3", "p95_TSS": "g/m3"})
    a = BUILTIN["S100/A"]
    return json.dumps({
        "format": "processguard-runs/1", "protocol": "BSM2", "simulator": "test file built from the built-in runs",
        "evaluation_window_d": {"start_d": a["window_start"], "span_d": a["window_span_d"]},
        "effluent_limits_g_m3": {"SNH": 4.0, "Ntot": 18.0},
        "units": unit,
        "scenarios": [{"id": i, "label": f"test {src}"} for i, src in ids],
        "configs": [{"key": "A", "timestep_min": 1}, {"key": "B", "timestep_min": 15}],
        "values": {f"{i}/{k}": {m: BUILTIN[f"{src}/{k}"][m] for m in unit} for i, src in ids for k in "AB"},
    }).encode()


def run_upload(raw, text):
    norm, sha = upload.load(raw)
    cat, info, ids = upload.build_catalog(norm, "ds_m1test0000001", sha)
    store = Store(":memory:")
    store.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")
    orch = UploadOrchestrator(store, cat, MockProvider(), None, info, ids, norm, approves=_m2.simulated_user.KIND)
    aid = orch.create(text, None, False)
    orch.run(aid)
    confirm_as_read(orch, aid)
    a = store.get(aid)
    return a, (json.loads(a["request_json"]) if a["request_json"] else None), \
        (json.loads(a["outcome_json"]) if a["outcome_json"] else None)


def run_builtin(text):
    store = Store(":memory:")
    orch = Orchestrator(store, catalog(), MockProvider(), approves=_m2.simulated_user.KIND)
    aid = orch.create(text, None, False)
    orch.run(aid)
    confirm_as_read(orch, aid)
    a = store.get(aid)
    return a, (json.loads(a["request_json"]) if a["request_json"] else None), \
        (json.loads(a["outcome_json"]) if a["outcome_json"] else None)


def validate_on_upload(raw, interp, text):
    norm, sha = upload.load(raw)
    cat, info, ids = upload.build_catalog(norm, "ds_m1test0000002", sha)
    with dataset_context.use(info, ids):
        return validate(cat, interp, text)


def model_reading(text, span, metric, op="<", value=None):
    """A reading as a model could return it: one limit on `metric`, quoting `span`."""
    return {"constraints": [{"metric": metric, "operator": op, "value": value, "source_span": span, "origin": "text"}],
            "objective": None, "scenario_ids": None, "config_id": None, "priority_order": [], "clarifications": [],
            "unsupported": [], "comparison_requested": False}


# ======================================================================= the rules-only reader (mechanism RC1)
class RulesReaderNeverUsesTheMeanForAnotherStatistic(unittest.TestCase):
    def test_every_phrasing_component_and_unit(self):
        n = 0
        for (tpl, stat), (comp, words), unit in itertools.product(PHRASINGS, COMPONENT_WORDS.items(), UNITS):
            for w in words:
                text = f"Keep {tpl.format(c=w)} below 5 {unit}."
                r = grammar_interpret(text)
                metrics = [c["metric"] for c in r["constraints"]]
                with self.subTest(text=text):
                    self.assertFalse([m for m in metrics if m.startswith("fw_mean_")], f"mean used: {metrics}")
                    if stat == "p95" and comp in P95:
                        self.assertEqual(metrics, [f"p95_{comp}"])
                    else:
                        self.assertEqual(metrics, [], "a statistic that is not stored was applied")
                        self.assertTrue(any(u["code"] == "OUT_OF_DOMAIN" for u in r["unsupported"]))
                n += 1
        self.assertGreaterEqual(n, 13 * 5 * 2)

    def test_statistic_after_the_limit(self):
        r = grammar_interpret("Keep effluent ammonia below 5 g/m3 at the 95th percentile.")
        self.assertEqual([c["metric"] for c in r["constraints"]], ["p95_SNH"])
        r = grammar_interpret("Keep effluent ammonia below 5 g/m3 at the median.")
        self.assertEqual(r["constraints"], [])

    def test_ranking_on_a_statistic(self):
        self.assertEqual(grammar_interpret("Rank the scenarios by 95th percentile SNH.")["objective"]["metric"], "p95_SNH")
        r = grammar_interpret("Which scenario has the lowest peak ammonia?")
        self.assertIsNone(r["objective"])
        self.assertEqual(r["clarifications"], [], "asking which quantity to rank would invite the mean")
        self.assertTrue(any("peak" in u["source_span"] for u in r["unsupported"]))

    def test_controls_keep_their_reading(self):
        r = grammar_interpret("Keep effluent ammonia below 5 g/m3.")     # no statistic named: asked, never the mean
        self.assertEqual((r["constraints"], [c["pending"]["kind"] for c in r["clarifications"]]), ([], ["concentration"]))
        self.assertEqual([c["metric"] for c in grammar_interpret("Keep the mean effluent ammonia below 2 g/m3.")["constraints"]],
                         ["fw_mean_SNH"])
        r = grammar_interpret("Keep ammonia violations to a maximum of 5 days.")
        self.assertEqual([(c["metric"], c["value"]) for c in r["constraints"]], [("viol_days_SNH", 5.0)])
        for text in ("Keep ammonia violations under 95 days.", "max ammonia violation days 5",
                     "Compare P85 and P105 on ammonia violation days.", "Use the 15-min results, ammonia below 2 g/m3."):
            self.assertEqual(find_mentions(text), [], text)


# ======================================================================= the shared validator (mechanism RC2)
class ValidatorGuardsEveryReader(unittest.TestCase):
    """A model reading that uses the mean for a named statistic is caught by rule R11, whatever produced it."""

    TEXT = "Which runs keep the 95th percentile of effluent ammonia below 5 g/m3?"
    SPAN = "effluent ammonia below 5"

    def test_builtin_data_holds_p95_so_the_reading_is_corrected(self):
        rep = validate(catalog(), model_reading(self.TEXT, self.SPAN, "fw_mean_SNH", value=5), self.TEXT)
        self.assertEqual(rep.status, "valid")
        self.assertEqual([c.metric for c in rep.request.constraints], ["p95_SNH"])
        r11 = next(c for c in rep.checks if c["rule"] == "R11")
        self.assertEqual([f["code"] for f in r11["failures"]], ["STATISTIC_CORRECTED"])

    def test_upload_without_p95_declines_the_whole_request(self):
        text = "Keep total nitrogen violations under 30 days and the 95th percentile of effluent ammonia below 5 g/m3."
        interp = model_reading(text, "effluent ammonia below 5", "fw_mean_SNH", value=5)
        interp["constraints"].insert(0, {"metric": "viol_days_Ntot", "operator": "<", "value": 30,
                                         "source_span": "total nitrogen violations under 30", "origin": "text"})
        rep = validate_on_upload(upload_doc(False), interp, text)
        self.assertEqual(rep.status, "valid")
        self.assertTrue(rep.request.only_unsupported, "the other limit must not run alone")
        self.assertEqual(rep.request.constraints, ())
        codes = [f["code"] for c in rep.checks if c["rule"] == "R11" for f in c["failures"]]
        self.assertIn("LIMIT_NOT_APPLICABLE", codes)

    def test_upload_with_p95_uses_it(self):
        rep = validate_on_upload(upload_doc(True), model_reading(self.TEXT, self.SPAN, "fw_mean_SNH", value=5), self.TEXT)
        self.assertEqual([c.metric for c in rep.request.constraints], ["p95_SNH"])

    def test_a_statistic_never_stored_is_declined_even_if_the_model_used_the_mean(self):
        text = "Keep median effluent ammonia below 5 g/m3."
        rep = validate(catalog(), model_reading(text, "effluent ammonia below 5", "fw_mean_SNH", value=5), text)
        self.assertTrue(rep.request.only_unsupported)
        self.assertTrue(any("median" in u.source_span for u in rep.request.unsupported))

    def test_a_dropped_statistic_limit_is_never_silent(self):
        text = "Keep the 95th percentile of effluent ammonia below 5 g/m3 and minimise aeration energy."
        empty = {"constraints": [], "objective": {"metric": "AE", "direction": "minimize",
                                                  "source_span": "minimise aeration energy", "origin": "text"},
                 "scenario_ids": None, "config_id": None, "priority_order": [], "clarifications": [],
                 "unsupported": [], "comparison_requested": False}
        rep = validate(catalog(), copy.deepcopy(empty), text)       # built-in: p95 exists -> ask, never run without it
        self.assertEqual(rep.status, "needs_clarification")
        rep = validate_on_upload(upload_doc(False), copy.deepcopy(empty), text)   # no p95 -> decline everything
        self.assertTrue(rep.request.only_unsupported)

    def test_an_unrelated_component_is_not_touched(self):
        text = "Keep total nitrogen violations under 30 days and the 95th percentile of effluent ammonia below 5 g/m3."
        interp = model_reading(text, "total nitrogen violations under 30", "viol_days_Ntot", value=30)
        interp["constraints"].append({"metric": "p95_SNH", "operator": "<", "value": 5,
                                      "source_span": "95th percentile of effluent ammonia below 5", "origin": "text"})
        rep = validate(catalog(), interp, text)
        self.assertEqual(sorted(c.metric for c in rep.request.constraints), ["p95_SNH", "viol_days_Ntot"])


# ======================================================================= end to end, with provenance
class EndToEnd(unittest.TestCase):
    def test_builtin_percentile_screen_uses_the_stored_p95(self):
        a, req, out = run_builtin("Which scenarios keep the 95th percentile of effluent ammonia below 5 g/m3?")
        self.assertEqual([c["metric"] for c in req["constraints"]], ["p95_SNH"])
        cat = catalog()
        want = sorted(s for s in cat.scenarios if cat.value(s, "ref_1min", "p95_SNH").value < 5)
        self.assertEqual(sorted(out["feasible_set"]), want)
        self.assertIn(a["state"], ("COMPLETED", "COMPLETED_FALLBACK"))

    def test_upload_without_p95_is_declined_and_says_so(self):
        a, req, out = run_upload(upload_doc(False), "Do any runs keep the 95th percentile of effluent ammonia below 5 g/m3?")
        self.assertEqual(a["state"], "REJECTED_UNSUPPORTED")
        report = a["final_report_md"]
        self.assertIn("not in this data. It was not calculated", report)
        self.assertIn("no other statistic (such as the mean) was used in its place", report)
        self.assertNotIn("## Constraint screening", report)

    def test_upload_with_p95_answers_from_the_file(self):
        raw = upload_doc(True)
        a, req, out = run_upload(raw, "Do any runs keep the 95th percentile of effluent ammonia below 5 g/m3?")
        self.assertEqual([c["metric"] for c in req["constraints"]], ["p95_SNH"])
        vals = json.loads(raw)["values"]
        self.assertEqual(sorted(out["feasible_set"]), sorted(s.split("/")[0] for s, v in vals.items()
                                                             if s.endswith("/A") and v["p95_SNH"] < 5))

    def test_mixed_limits_decline_together(self):
        a, req, out = run_upload(upload_doc(False), "Keep total nitrogen violations under 30 days and the median "
                                                    "effluent ammonia below 3 g/m3, with the least aeration energy.")
        self.assertEqual(a["state"], "REJECTED_UNSUPPORTED")
        self.assertIn("Nothing was screened", a["final_report_md"])

    def test_a_plain_ammonia_concentration_limit_is_asked_about(self):
        a, req, out = run_builtin("Keep effluent ammonia below 5 g/m3.")
        self.assertEqual((a["state"], req, out), ("AWAITING_CLARIFICATION", None, None))

    def test_a_named_mean_says_the_mean_was_used(self):
        a, req, out = run_builtin("Keep mean effluent ammonia below 5 g/m3.")
        self.assertEqual([c["metric"] for c in req["constraints"]], ["fw_mean_SNH"])
        self.assertIn("use its flow-weighted mean over the evaluation window, because the question named no other "
                      "statistic", a["final_report_md"])


if __name__ == "__main__":
    unittest.main()
