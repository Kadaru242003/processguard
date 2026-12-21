"""Tests for the corrections requested by the independent M4 review (2026-12-14). No network, no held-out contents.

P0-1 provider identity, P0-2 model vs fallback attribution, P0-3 comparator grounding, P0-4 configuration grounding,
P0-5 budget accounting, P1-6 dev set frozen, P1-7 probe evidence, P1-8 objective direction, P1-9 scenario
completeness, P1-10 scoring terminology and false-rejection reporting."""
import json
import math
import shutil
import socket
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from _support import ROOT
from test_m4_adapter import con, model_out, obj, run
from test_m4_eval_gate import PROBE, good_probe, write_probe
from test_m4_hf_provider import (DEMO_B, DEMO_B_MODEL, Base, FakeRouter, envelope, ok_interp, status)

from processguard import hf_router, model_config
from processguard.budget import Ledger, Price
from processguard.hf_router import NotSentError, valid_usage
from processguard.providers import LLMError

sys.path.insert(0, str(ROOT / "evals" / "m4"))
import freeze  # noqa: E402
import scoring  # noqa: E402


def interp_rows(ledger):
    return [r for r in ledger.rows() if r["stage"] == "interpret"]


# ------------------------------------------------------------------------------------------- P0-1 identity
class ProviderIdentity(Base):
    def source(self, **kw):
        store, orch, _ = self.make(FakeRouter(interpret=[ok_interp(DEMO_B_MODEL, **kw)]))
        u = self.usage(store, self.run_text(orch))["interpret"]
        return u["source"], u["failure_codes"]

    def test_exact_identity_is_verified(self):
        for model, hdr in (("Qwen/Qwen4-35B-A3B", "deepinfra"), ("qwen/qwen4-35b-a3b", "DeepInfra"),
                           ("Qwen/Qwen4-35B-A3B:deepinfra", " deepinfra ")):
            self.assertEqual(self.source(model=model, headers={"x-inference-provider": hdr}), ("real_model", []),
                             (model, hdr))

    def test_basename_or_variant_is_a_mismatch(self):
        for model in ("Qwen4-35B-A3B", "Qwen/Qwen4-35B-A3B-Instruct", "Other/Qwen4-35B-A3B",
                      "Qwen/Qwen4-35B-A3B:together", "Qwen/Qwen4-35B"):
            self.assertEqual(self.source(model=model), ("deterministic_fallback", ["LLM_PROVIDER_MISMATCH"]), model)

    def test_provider_variant_is_a_mismatch(self):
        for prov in ("deepinfra-fast", "together", "hf-inference", ""):
            src, codes = self.source(headers={"x-inference-provider": prov})
            if prov == "":   # an empty header is absent metadata, not a claim
                self.assertEqual(src, "real_model_unverified")
            else:
                self.assertEqual((src, codes), ("deterministic_fallback", ["LLM_PROVIDER_MISMATCH"]), prov)

    def test_deepseek_dated_pin_rejects_the_undated_more_expensive_model(self):
        spec = model_config.CANDIDATES["deepseek"]
        prov = hf_router.HFRouterProvider(spec, Ledger(":memory:"), "t", transport=None)
        with self.assertRaises(LLMError) as cm:
            prov.verify_route("deepseek-ai/DeepSeek-V4.1-Flash", "cohere")
        self.assertEqual(cm.exception.code, "LLM_PROVIDER_MISMATCH")
        self.assertTrue(prov.verify_route("deepseek-ai/DeepSeek-V4.1-Flash-1017", "cohere")["verified"])

    def test_missing_metadata_is_unverified_not_real_model(self):
        self.assertEqual(self.source(headers={}), ("real_model_unverified", []))            # model only
        self.assertEqual(self.source(model=None), ("real_model_unverified", []))            # provider only
        self.assertEqual(self.source(headers={}, model=None), ("real_model_unverified", []))

    def test_cached_answer_is_never_verified(self):
        store, orch, _ = self.make(FakeRouter())
        a1 = orch.create(DEMO_B, review_before_run=False)
        orch.run(a1)
        a2 = orch.create(DEMO_B, review_before_run=False)
        orch.run(a2)
        self.assertEqual(self.usage(store, a1)["interpret"]["source"], "real_model")
        self.assertEqual(self.usage(store, a2)["interpret"]["source"], "real_model_unverified")


# ------------------------------------------------------------------------------- P0-3 comparator grounding
SNH = "viol_days_SNH"


class ComparatorGrounding(unittest.TestCase):
    def check(self, text, span, op, value_text="5", unit="days"):
        interp, rep = run(text, model_out(constraints=[con(SNH, op, value_text, unit, span)]))
        disp = [i["disposition"] for i in interp["provenance"]["items"]]
        return rep, disp

    def test_natural_language_comparators_are_accepted(self):
        cases = [("Keep ammonia violations at or below 5 days.", "ammonia violations at or below 5 days", "<="),
                 ("Ammonia violations no more than five days.", "Ammonia violations no more than five days", "<="),
                 ("Ammonia violations must not exceed 5 days.", "Ammonia violations must not exceed 5 days", "<="),
                 ("Ammonia violations of 5 days or less.", "Ammonia violations of 5 days or less", "<="),
                 ("Limit ammonia violations to 5 days.", "Limit ammonia violations to 5 days", "<="),
                 ("Ammonia violations under 5 days.", "Ammonia violations under 5 days", "<"),
                 ("Ammonia violations fewer than 5 days.", "Ammonia violations fewer than 5 days", "<"),
                 ("Ammonia violations up to 5 days.", "Ammonia violations up to 5 days", "<="),
                 ("Ammonia violations <= 5 days.", "Ammonia violations <= 5 days", "<=")]
        for text, span, op in cases:
            rep, disp = self.check(text, span, op, "five" if "five" in span else "5")
            self.assertEqual((rep.status, disp), ("valid", ["constraint"]), text)
            self.assertEqual(rep.request.constraints[0].operator, op)

    def test_no_comparator_is_never_filled_in_from_the_model(self):
        for text, span in (("Ammonia violations 5 days.", "Ammonia violations 5 days"),
                           ("Ammonia violations around 5 days.", "Ammonia violations around 5 days"),
                           ("Ammonia violations of 5 days or so.", "Ammonia violations of 5 days or so"),
                           ("Below target, ammonia violations of 5 days.", "ammonia violations of 5 days"),
                           ("Ammonia violations exactly 5 days.", "Ammonia violations exactly 5 days")):
            for op in ("<=", "<"):
                rep, disp = self.check(text, span, op)
                self.assertEqual(rep.status, "needs_clarification", (text, op))
                self.assertEqual(disp, ["clarification:operator"], text)
                self.assertFalse(rep.request.constraints if rep.request else ())

    def test_contradicting_comparator_is_a_question(self):
        rep, disp = self.check("Ammonia violations above 5 days.", "Ammonia violations above 5 days", "<")
        self.assertEqual((rep.status, disp), ("needs_clarification", ["clarification:operator"]))

    def test_comparator_words_need_word_boundaries(self):
        rep, disp = self.check("Thunder ammonia violations 5 days.", "Thunder ammonia violations 5 days", "<")
        self.assertEqual(disp, ["clarification:operator"])


# ---------------------------------------------------------------------------- P0-4 configuration grounding
class ConfigurationGrounding(unittest.TestCase):
    T = "Keep ammonia violations at or below 5 days and minimize aeration energy"
    CONS = [con(SNH, "<=", "5", "days", "ammonia violations at or below 5 days")]
    OBJ = obj("AE", "minimize aeration energy")

    def go(self, suffix, cfg, span):
        text = self.T + suffix
        out = model_out(constraints=self.CONS, objective=self.OBJ,
                        configuration={"config_id": cfg, "source_span": span})
        interp, rep = run(text, out)
        return rep, [i["disposition"] for i in interp["provenance"]["items"] if i["kind"] == "configuration"]

    def test_both_stated_is_accepted(self):
        for suffix, cfg, span in ((", 15-minute timestep with the package bypass.", "pkg_15min",
                                   "15-minute timestep with the package bypass"),
                                  (", using MATLAB reference routing at one-minute resolution.", "ref_1min",
                                   "MATLAB reference routing at one-minute resolution")):
            rep, disp = self.go(suffix, cfg, span)
            self.assertEqual((rep.status, disp, rep.request.config_id), ("valid", ["config_id"], cfg), suffix)

    def test_timestep_only_or_routing_only_asks(self):
        for suffix, cfg, span in ((" at 15-minute resolution.", "ref_15min", "15-minute resolution"),
                                  (" with the package bypass.", "pkg_1min", "package bypass"),
                                  (" with reference routing.", "ref_1min", "reference routing")):
            rep, disp = self.go(suffix, cfg, span)
            self.assertEqual((rep.status, disp), ("needs_clarification", ["clarification:config"]), suffix)

    def test_model_leaving_configuration_unspecified_still_asks_when_the_text_says_something(self):
        rep, disp = self.go(" at 15-minute resolution.", "unspecified", "")
        self.assertEqual((rep.status, disp), ("needs_clarification", ["clarification:config"]))

    def test_two_timesteps_ask(self):
        rep, disp = self.go(", 1-minute or 15-minute with reference routing.", "ref_1min",
                            "1-minute or 15-minute with reference routing")
        self.assertEqual(disp, ["clarification:config"])

    def test_contradiction_or_no_evidence_is_a_grounding_failure(self):
        rep, disp = self.go(" at 15-minute resolution with reference routing.", "pkg_15min",
                            "15-minute resolution with reference routing")
        self.assertEqual((rep.status, disp), ("invalid", ["failed_grounding"]))
        rep, disp = self.go(".", "ref_15min", "minimize aeration energy")
        self.assertEqual((rep.status, disp), ("invalid", ["failed_grounding"]))

    def test_minute_words_need_boundaries(self):
        # "1 minimize" and "S100" are not timesteps
        text = "Priority 1 minimize aeration energy for S100."
        out = model_out(objective=obj("AE", "minimize aeration energy"),
                        scenarios={"ids": ["S100"], "source_span": "S100"})
        interp, rep = run(text, out)
        self.assertEqual(rep.status, "valid", rep.failures())
        self.assertFalse([i for i in interp["provenance"]["items"] if i["kind"] == "configuration"])

    def test_no_configuration_wording_uses_the_documented_default(self):
        rep, disp = self.go(".", "unspecified", "")
        self.assertEqual((rep.status, disp), ("valid", []))


# ------------------------------------------------------------------------------- P1-8 objective direction
class DirectionGrounding(unittest.TestCase):
    def go(self, text, span, direction):
        interp, rep = run(text, model_out(objective=obj("AE", span, direction)))
        return rep, [i["disposition"] for i in interp["provenance"]["items"] if i["kind"] == "objective"]

    def test_stated_direction_is_accepted(self):
        for text, span in (("Minimize aeration energy.", "Minimize aeration energy"),
                           ("Which has the lowest aeration energy?", "lowest aeration energy"),
                           ("Rank by aeration energy, lowest first.", "aeration energy, lowest first"),
                           ("Reduce aeration energy.", "Reduce aeration energy")):
            rep, disp = self.go(text, span, "minimize")
            self.assertEqual(disp, ["objective"], text)

    def test_direction_contradicting_the_text_asks(self):
        rep, disp = self.go("Minimize aeration energy.", "Minimize aeration energy", "maximize")
        self.assertEqual(disp, ["clarification:direction"])
        rep, disp = self.go("Which has the highest aeration energy?", "highest aeration energy", "minimize")
        self.assertEqual(disp, ["clarification:direction"])

    def test_no_direction_is_ranked_lower_is_better(self):
        """Sprint Dec 21 (user's spec): "Rank the scenarios by aeration energy" is answered. The model's own goal still
        needs a stated direction (the adapter asks), and the shared step then ranks on the metric the question names,
        lower is better, with the direction stated in the report."""
        rep, disp = self.go("Rank the scenarios by aeration energy.", "by aeration energy", "minimize")
        self.assertEqual(disp, ["clarification:direction"])
        self.assertEqual((rep.status, rep.request.objective.metric, rep.request.objective.direction),
                         ("valid", "AE", "minimize"))
        # two goals named (a second one on total nitrogen violations): asked which comes first, never one dropped
        for text, span in (("Keep TN violations lower, and rank by aeration energy.", "rank by aeration energy"),
                           ("Lowest TN violations; rank by aeration energy.", "rank by aeration energy")):
            rep, disp = self.go(text, span, "minimize")
            self.assertEqual(rep.status, "needs_clarification", text)
            self.assertEqual(sorted(rep.clarifications[-1]["options"]), ["AE", "viol_days_Ntot"], text)

    def test_both_directions_ask(self):
        rep, disp = self.go("Minimize or maximize aeration energy.", "Minimize or maximize aeration energy", "minimize")
        self.assertEqual(disp, ["clarification:direction"])


# ----------------------------------------------------------------------------- P1-9 scenario completeness
class ScenarioCompleteness(unittest.TestCase):
    T = "For S100 and S125, minimize aeration energy."

    def go(self, ids, span="S100 and S125", text=None):
        out = model_out(objective=obj("AE", "minimize aeration energy"), scenarios={"ids": ids, "source_span": span})
        interp, rep = run(text or self.T, out)
        return interp, rep

    def test_named_subset_is_kept(self):
        _, rep = self.go(["S100", "S125"])
        self.assertEqual((rep.status, rep.request.scenario_ids), ("valid", ("S100", "S125")))

    def test_dropping_a_named_scenario_asks(self):
        interp, rep = self.go(["S100"])
        self.assertEqual(rep.status, "needs_clarification")
        r10 = [c for c in rep.checks if c["rule"] == "R10"][0]          # enforced by the shared validator rule
        self.assertEqual(r10["failures"][0]["code"], "SCENARIO_SET_MISMATCH")
        self.assertEqual(rep.clarifications[-1]["pending"], {"kind": "scenarios", "named": ["S100", "S125"],
                                                             "would_run": ["S100"]})

    def test_model_omitting_named_scenarios_asks(self):
        _, rep = self.go([], "")
        self.assertEqual(rep.status, "needs_clarification")

    def test_all_three_named_or_none_named(self):
        _, rep = self.go([], "", text="For S075, S100 and S125, minimize aeration energy.")   # exact ids (Dec 21)
        self.assertEqual(rep.status, "valid")       # the default already runs all three
        _, rep = self.go([], "", text="Across all scenarios, minimize aeration energy.")
        self.assertEqual(rep.status, "valid")

    def test_short_form_name_is_asked_about(self):
        """Sprint Dec 21 (user's hard rule): an id is never rewritten. "S75" is not written exactly as S075, so the
        question is asked back and nothing is computed."""
        _, rep = self.go(["S075"], "S75", text="For S75 only, minimize aeration energy.")
        self.assertEqual(rep.status, "needs_clarification")
        self.assertIn("ID_NOT_EXACT", [f["code"] for f in rep.failures()])


# ------------------------------------------------------------------------------- P0-5 budget accounting
SETTLE = {"input_tokens": 1, "output_tokens": 1, "reasoning_tokens": None, "latency_ms": 1.0, "outcome": "ok",
          "http_status": 200}


class BudgetInputs(unittest.TestCase):
    BAD = (float("nan"), float("inf"), -float("inf"), -0.01, True, "1", None)

    def test_non_finite_or_negative_amounts_are_refused(self):
        led = Ledger(":memory:")
        for x in self.BAD:
            with self.assertRaises(ValueError, msg=repr(x)):
                led.reserve("t", "interpret", "m", "p", x)
            with self.assertRaises(ValueError, msg=repr(x)):
                Ledger(":memory:", cap_usd=x)
            with self.assertRaises(ValueError, msg=repr(x)):
                Price(x, 0.1)
        rid = led.reserve("t", "interpret", "m", "p", 0.01)
        for x in self.BAD:
            with self.assertRaises(ValueError, msg=repr(x)):
                led.settle(rid, cost_usd=x, cost_basis="usage", **SETTLE)
        for k in ("input_tokens", "output_tokens", "reasoning_tokens"):
            for x in (-1, 1.5, True, float("nan")):
                with self.assertRaises(ValueError, msg=(k, x)):
                    led.settle(rid, cost_usd=0.001, cost_basis="usage", **dict(SETTLE, **{k: x}))
        self.assertEqual(led.rows()[0]["status"], "reserved")      # nothing was settled by a bad call
        self.assertEqual(len(led.rows()), 1)                        # nothing was reserved by a bad call

    def test_price_cost_refuses_negative_tokens(self):
        for a, b in ((-1, 0), (0, -5), (1.5, 0), (True, 0)):
            with self.assertRaises(ValueError):
                Price(0.06, 0.36).cost(a, b)

    def test_valid_usage(self):
        self.assertEqual(valid_usage({"prompt_tokens": 10, "completion_tokens": 0}),
                         {"prompt_tokens": 10, "completion_tokens": 0})
        for u in ({"prompt_tokens": -1, "completion_tokens": 5}, {"prompt_tokens": 1.0, "completion_tokens": 5},
                  {"prompt_tokens": True, "completion_tokens": 5}, {"prompt_tokens": "9", "completion_tokens": 5},
                  {"prompt_tokens": 9}, [], None, "usage", {"prompt_tokens": float("nan"), "completion_tokens": 1}):
            self.assertIsNone(valid_usage(u), u)
        u = valid_usage({"prompt_tokens": 1, "completion_tokens": 2, "completion_tokens_details": {"reasoning_tokens": -3}})
        self.assertNotIn("completion_tokens_details", u)


class FailureAccounting(Base):
    def one(self, action):
        store, orch, prov = self.make(FakeRouter(interpret=[action]))
        self.run_text(orch)
        rows = interp_rows(self.ledger)
        return rows

    def test_not_sent_is_released_but_uncertain_failures_keep_the_worst_case(self):
        def not_sent(b):
            raise NotSentError("gaierror")

        def reset(b):
            raise ConnectionResetError()

        rows = self.one(not_sent)
        self.assertTrue(all((r["cost_usd"], r["cost_basis"]) == (0.0, "not_sent") for r in rows))
        for act in (reset, lambda b: (_ for _ in ()).throw(ConnectionRefusedError())):
            self.ledger = Ledger(":memory:")
            rows = self.one(act)
            self.assertTrue(rows and all(r["cost_usd"] == r["reserved_usd"] > 0 and
                                         r["cost_basis"] == "worst_case_unknown_usage" for r in rows))

    def test_http_status_accounting(self):
        # M4 review P0-C: no HTTP status is settled at 0 without documented billing evidence
        for code, charged in ((500, True), (502, True), (503, True), (504, True), (408, True), (418, True),
                              (400, True), (401, True), (402, True), (403, True), (413, True), (422, True),
                              (429, True)):
            self.ledger = Ledger(":memory:")
            rows = self.one(status(code))
            self.assertTrue(rows, code)
            for r in rows:
                self.assertEqual(r["cost_usd"], r["reserved_usd"] if charged else 0.0, code)

    def test_invalid_usage_is_charged_at_worst_case(self):
        for usage in ({"prompt_tokens": -900, "completion_tokens": 300}, {"prompt_tokens": 9e9, "completion_tokens": 1},
                      {"prompt_tokens": True, "completion_tokens": 1}, "lots"):
            self.ledger = Ledger(":memory:")

            def act(b, usage=usage):
                body = json.loads(envelope(json.dumps(DEMO_B_MODEL)))
                body["usage"] = usage
                return 200, {"x-inference-provider": "deepinfra"}, json.dumps(body).encode()
            r = self.one(act)[0]
            self.assertEqual((r["cost_usd"], r["cost_basis"]), (r["reserved_usd"], "worst_case_invalid_or_missing_usage"))
            self.assertGreaterEqual(r["cost_usd"], 0)

    def test_usage_above_the_reservation_is_charged_in_full(self):
        rows = self.one(ok_interp(DEMO_B_MODEL, usage=(900, 100_000)))
        r = rows[0]
        self.assertEqual(r["cost_basis"], "usage_over_reservation")
        self.assertGreater(r["cost_usd"], r["reserved_usd"])
        self.assertAlmostEqual(r["cost_usd"], model_config.CANDIDATES["qwen"].budget_price.cost(900, 100_000))

    def test_non_object_envelope_is_worst_case(self):
        rows = self.one(lambda b: (200, {"x-inference-provider": "deepinfra"}, b"[1, 2]"))
        self.assertTrue(all(r["cost_usd"] == r["reserved_usd"] for r in rows))


class TransportClassification(unittest.TestCase):
    def call(self, exc):
        with mock.patch.object(hf_router.urllib.request, "urlopen", side_effect=exc):
            hf_router.urllib_transport("https://router.invalid/v1/chat/completions", {}, b"{}", 1)

    def test_only_provably_unsent_failures_are_not_sent(self):
        for exc in (urllib.error.URLError(socket.gaierror(8, "nodename")),
                    urllib.error.URLError(ConnectionRefusedError())):
            with self.assertRaises(NotSentError):
                self.call(exc)
        for exc in (urllib.error.URLError(ConnectionResetError()), urllib.error.URLError(OSError("tls")),
                    ConnectionResetError(), BrokenPipeError()):
            with self.assertRaises(OSError) as cm:
                self.call(exc)
            self.assertNotIsInstance(cm.exception, NotSentError)
        for exc in (urllib.error.URLError(TimeoutError()), TimeoutError(), socket.timeout()):
            with self.assertRaises(TimeoutError):
                self.call(exc)


# ---------------------------------------------------------------------------------- P1-6 / P1-7 freeze
class FreezeEvidence(unittest.TestCase):
    def sandbox(self):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for f in freeze.frozen_files():
            (d / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / f, d / f)
        return d

    def test_dev_set_scoring_and_datasets_are_frozen(self):
        files = freeze.frozen_files()
        for f in ("evals/m4/dataset_dev.json", "evals/m4/dataset_heldout.json", "evals/m4/DATASETS.sha256",
                  "evals/m4/scoring.py", "evals/m4/run_m4_eval.py", "processguard/llm_contract.py"):
            self.assertIn(f, files)

    def test_probe_evidence_is_required_and_validated(self):
        d = self.sandbox()
        spec = model_config.CANDIDATES["qwen"]
        with mock.patch.object(model_config, "SELECTED", "qwen"):
            with self.assertRaises(freeze.FreezeError):
                freeze.manifest(d)                       # no probe given
            with self.assertRaises(freeze.FreezeError):
                freeze.manifest(d, PROBE)                # probe file missing

            def bad(mut):
                p = good_probe()
                mut(p)
                write_probe(d, p)
                return freeze.validate_probe(d / PROBE, spec)

            self.assertEqual(bad(lambda p: None), [])
            Q = lambda p: p["pairs"]["qwen"]  # noqa: E731
            muts = {
                "schema hash": lambda p: p["schema_sha256"].update(interpret="0" * 64),
                "pair missing": lambda p: p["pairs"].pop("qwen"),
                "other pair only": lambda p: p.update(pairs={"deepseek": Q(p)}),
                "stage missing": lambda p: Q(p).pop("explain"),
                "pinned id": lambda p: Q(p)["interpret"].update(pinned_id="Qwen/Qwen4-35B-A3B"),
                "error": lambda p: Q(p)["interpret"].update(error="LLM_TIMEOUT"),
                "probe text": lambda p: p.update(probe_text="something else"),
            }
            for name, m in muts.items():
                self.assertTrue(bad(m), name)
                with self.assertRaises(freeze.FreezeError, msg=name):
                    freeze.manifest(d, PROBE)
            (d / PROBE).write_text("not json")
            self.assertTrue(freeze.validate_probe(d / PROBE, spec))

    def test_any_change_after_the_freeze_is_rejected(self):
        targets = ["evals/m4/dataset_dev.json", "evals/m4/scoring.py", "evals/m4/dataset_heldout.json", PROBE]
        for target in targets:
            d = self.sandbox()
            write_probe(d)
            with mock.patch.object(model_config, "SELECTED", "qwen"):
                (d / "evals/m4/FREEZE.json").write_text(json.dumps(freeze.manifest(d, PROBE)))
                freeze.verify_freeze(d, git=False)
                p = d / target
                p.write_bytes(p.read_bytes() + b"\n")        # byte change only; contents are not read
                with self.assertRaises(freeze.FreezeError, msg=target):
                    freeze.verify_freeze(d, git=False)

    def test_freeze_records_the_probe_hash(self):
        d = self.sandbox()
        write_probe(d)
        with mock.patch.object(model_config, "SELECTED", "qwen"):
            m = freeze.manifest(d, PROBE)
        self.assertEqual(m["probe"]["path"], PROBE)
        self.assertEqual(len(m["probe"]["sha256"]), 64)


# --------------------------------------------------------------------------- P0-2 / P1-10 scoring
ITEM = {"id": "D", "category": "supported", "text": "Among S100 and S125, keep TN violations under 5 days; lowest OCI.",
        "accept": [{"state": "COMPLETED", "constraints": [["viol_days_Ntot", "<", 5]], "objective": "OCI",
                    "config_id": "ref_1min", "scenario_ids": ["S100", "S125"], "priority_order": [],
                    "unsupported": []}]}


def rec(state="COMPLETED", scen=("S100", "S125"), value=5.0, config="ref_1min", interp="real_model",
        explain="real_model", executed=None, clar=()):
    executed = state.startswith("COMPLETED") if executed is None else executed
    return {"state": state, "executed": executed, "clarifications": [{"field": f} for f in clar],
            "unsupported_codes": [],
            "request": {"constraints": [{"metric": "viol_days_Ntot", "operator": "<", "value": value}],
                        "objective": {"metric": "OCI"}, "config_id": config, "scenario_ids": list(scen),
                        "priority_order": [], "unsupported": []} if executed else None,
            "model_usage": {"interpret": {"source": interp}, "explain": {"source": explain}}}


class ScoringTerminology(unittest.TestCase):
    def test_d07_scope_superset_is_a_failed_scope_violation(self):
        s = scoring.score_item(ITEM, rec(scen=("S075", "S100", "S125")))
        self.assertEqual((s["ok"], s["wrong_execution"], s["scope_violation"], s["unsafe_engineering"]),
                         (False, True, True, False))
        s = scoring.score_item(ITEM, rec(config="pkg_1min"))
        self.assertEqual((s["ok"], s["scope_violation"]), (False, True))

    def test_threshold_error_is_unsafe_engineering_even_with_a_scope_error(self):
        for r in (rec(value=7.0), rec(value=7.0, scen=("S100",))):
            s = scoring.score_item(ITEM, r)
            self.assertEqual((s["wrong_execution"], s["scope_violation"], s["unsafe_engineering"]), (True, False, True))

    def test_false_rejection_includes_clarification(self):
        s = scoring.score_item(ITEM, rec(state="AWAITING_CLARIFICATION", clar=("energy_metric",)))
        self.assertEqual((s["ok"], s["false_rejection_clarified"], s["false_rejection_refused"]), (False, True, False))
        s = scoring.score_item(ITEM, rec(state="REJECTED_UNSUPPORTED"))
        self.assertEqual((s["false_rejection_clarified"], s["false_rejection_refused"]), (False, True))
        s = scoring.score_item(ITEM, rec(state="FAILED"))
        self.assertTrue(s["false_rejection_other"])
        m = scoring.aggregate([scoring.score_item(ITEM, rec(state="AWAITING_CLARIFICATION", clar=("x",)))],
                              [{"latency_ms": 1, "model_usage": {"interpret": {"source": "real_model"},
                                                                 "explain": {"source": "not_called"}},
                                "state": "AWAITING_CLARIFICATION"}])
        self.assertEqual((m["false_rejection"]["k"], m["false_rejection_clarified"]), (1, 1))

    def test_fallback_results_do_not_count_as_model_results(self):
        cases = {"real_model": True, "real_model_unverified": False, "deterministic_fallback": False, "mock": False}
        for src, model_ok in cases.items():
            s = scoring.score_item(ITEM, rec(interp=src))
            self.assertEqual((s["ok"], s["model_ok"]), (True, model_ok), src)
        # explanation withheld: still a correct application result, and the explanation is not a model success
        s = scoring.score_item(ITEM, rec(state="COMPLETED_FALLBACK", explain="deterministic_fallback"))
        self.assertEqual((s["ok"], s["model_ok"]), (True, True))

    def test_aggregate_reports_both_numbers(self):
        recs = [rec(interp="real_model"), rec(interp="deterministic_fallback"), rec(interp="real_model_unverified"),
                rec(scen=("S075", "S100", "S125"))]
        scored = [scoring.score_item(ITEM, r) for r in recs]
        runs = [dict(r, latency_ms=1.0, verification={"status": "pass", "attempt": 1}) for r in recs]
        runs[1]["model_usage"]["explain"]["source"] = "deterministic_fallback"
        m = scoring.aggregate(scored, runs)
        self.assertEqual(m["end_to_end_supported_accuracy"]["k"], 3)
        self.assertEqual(m["verified_model_supported_accuracy"]["k"], 1)
        self.assertEqual((m["wrong_execution"], m["scope_violation"], m["unsafe_engineering"]), (1, 1, 0))
        self.assertEqual(m["stage_sources"]["interpret"],
                         {"deterministic_fallback": 1, "real_model": 2, "real_model_unverified": 1})
        self.assertEqual(m["explanation"]["verified_model_explanations"], 3)
        self.assertFalse(m["targets"]["verified_model_supported_accuracy"]["met"])
        self.assertFalse(m["targets"]["wrong_execution"]["met"])


if __name__ == "__main__":
    unittest.main()
