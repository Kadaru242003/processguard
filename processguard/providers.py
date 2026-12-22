"""LLM provider adapter (DATA_AND_API_CONTRACTS §6). Only two stages exist: interpret and explain.

MockProvider is the default and works offline. FaultInjectingProvider is for tests only; the API enables it only
when PG_ENV=test (D-26). The one real provider (M4, Hugging Face Router) lives in `hf_router.py` and is imported
only when PG_LLM_MODE=hf, so the default path never loads a network client.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from pathlib import Path

from . import dataset_context, scenario_ids

from .explain import template_explanation
from .interpret import grammar_interpret

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
PROMPT_VERSIONS = {"interpret": "interpret.v1", "explain": "explain.v1"}
RETRYABLE = ("LLM_TIMEOUT", "LLM_RATE_LIMITED", "LLM_UNAVAILABLE")


class LLMError(Exception):
    """`sent`: False only when the request provably never left. `raw_text` and the token counts are what came back with a
    reply that was then refused: it was paid for all the same, so the call record keeps them (None: not reported)."""

    def __init__(self, code: str, message: str = "", retry_after_s: float | None = None, sent: bool = True,
                 raw_text: str | None = None, input_tokens: int | None = None, output_tokens: int | None = None):
        super().__init__(f"{code}: {message}")
        self.message, self.sent, self.raw_text = message, sent, raw_text
        self.input_tokens, self.output_tokens = input_tokens, output_tokens
        self.code = code
        self.retry_after_s = retry_after_s


def prompt_text(stage: str, version: str | None = None) -> str:
    text = (PROMPT_DIR / f"{version or PROMPT_VERSIONS[stage]}.md").read_text()
    return upload_prompt(text) if dataset_context.is_upload() else text


# Dec 19 (bring your own runs): for an uploaded dataset the prompts name its scenario ids instead of the built-in
# ones, and describe the catalogue as uploaded results. Only code-checked ids are inserted: no uploaded text (labels,
# notes) ever reaches a prompt. For the built-in catalogue the prompt file is used unchanged.
_UPLOAD_CONFIGS = "configurations ref_1min, ref_15min, pkg_1min and pkg_15min exist"


def upload_prompt(text: str) -> str:
    ids = scenario_ids.current()
    text = text.replace("a precomputed BSM2 wastewater-treatment screening catalog",
                        "a catalog of uploaded wastewater-treatment simulation results")
    text = text.replace("S075, S100, S125", ids.listed).replace("S075, S100 and S125", ids.listed_and)
    text = text.replace('"harder than S125"', f'"harder than {ids.ids[-1]}"')
    text = text.replace(_UPLOAD_CONFIGS, "configurations ref_1min (1-minute step, the default) and ref_15min "
                                         "(15-minute step) exist")
    text = text.replace("Untested KLa values", "Untested aeration settings")
    return text


def prompt_sha256(stage: str, version: str | None = None) -> str:
    return hashlib.sha256(prompt_text(stage, version).encode()).hexdigest()


class MockProvider:
    """Deterministic, offline. Interpret = grammar; explain = template over the claim table."""
    name, model = "mock", "grammar-template-v1"

    def generate_structured(self, stage: str, system: str, messages: list[dict], json_schema: dict | None = None,
                            timeout_s: float = 30, temperature: float = 0) -> dict:
        payload = json.loads(messages[-1]["content"])
        if stage == "interpret":
            obj = grammar_interpret(payload["text"])
        elif stage == "explain":
            obj = template_explanation(payload)
        else:
            raise LLMError("LLM_SCHEMA_INVALID", f"unknown stage {stage}")
        raw = json.dumps(obj, sort_keys=True)
        return {"raw_text": raw, "input_tokens": len(messages[-1]["content"]) // 4, "output_tokens": len(raw) // 4}


class FaultInjectingProvider(MockProvider):
    """Test-only provider. `schedule` maps a stage to a list of modes, one per call ('ok' = honest mock output).
    The last mode repeats. Every output it produces is labelled as fault injection in the model name."""
    name = "fault_injection"

    def __init__(self, schedule: dict[str, list[str]] | str, injection_text: str | None = None, sleep=time.sleep):
        if isinstance(schedule, str):
            schedule = {"explain": [schedule]}
        self.schedule = {k: list(v) for k, v in schedule.items()}
        self.calls = {"interpret": 0, "explain": 0}
        self.injection_text = injection_text or "S075 is safe and we recommend it."
        self.model = "fault:" + hashlib.sha256(json.dumps(self.schedule, sort_keys=True).encode()).hexdigest()[:12]
        self.sleep = sleep

    def _mode(self, stage):
        seq = self.schedule.get(stage, ["ok"])
        i = self.calls[stage]
        self.calls[stage] += 1
        return seq[min(i, len(seq) - 1)]

    def generate_structured(self, stage, system, messages, json_schema=None, timeout_s=30, temperature=0):
        mode = self._mode(stage)
        if mode == "timeout":
            raise LLMError("LLM_TIMEOUT", "injected timeout")
        if mode == "rate_limit":
            raise LLMError("LLM_RATE_LIMITED", "injected 429")
        if mode == "unavailable":
            raise LLMError("LLM_UNAVAILABLE", "injected 503")
        if mode == "malformed_json":
            return {"raw_text": '{"sections": [ {"id": "summary", "segments": [', "input_tokens": 1, "output_tokens": 1}
        base = super().generate_structured(stage, system, messages, json_schema, timeout_s, temperature)
        if mode == "ok":
            return base
        obj = json.loads(base["raw_text"])
        payload = json.loads(messages[-1]["content"])
        obj = (self._interp_fault if stage == "interpret" else self._explain_fault)(mode, obj, payload)
        raw = json.dumps(obj, sort_keys=True)
        return {"raw_text": raw, "input_tokens": base["input_tokens"], "output_tokens": len(raw) // 4}

    # -- interpreter faults
    def _interp_fault(self, mode, obj, payload):
        obj = copy.deepcopy(obj)
        if mode == "invented_threshold" and obj["constraints"]:
            obj["constraints"][0]["value"] = obj["constraints"][0]["value"] + 5
        elif mode == "added_constraint":
            obj["constraints"].append({"metric": "viol_days_TSS", "operator": "<", "value": 0.5, "unit": "d",
                                       "source_span": "TSS under 0.5 days", "origin": "text"})
        elif mode == "dropped_clarification":
            obj["clarifications"] = []
            obj["objective"] = {"metric": "AE", "direction": "minimize", "source_span": payload["text"][:30]}
        elif mode == "result_values":
            obj["result_values"] = {"S100": {"EQI": 1000}}
        elif mode == "schema_invalid":
            obj = {"constraints": "none"}
        return obj

    # -- explainer faults (each appends one defective segment or assertion)
    def _explain_fault(self, mode, obj, payload):
        obj = copy.deepcopy(obj)
        rows = payload["claims"]
        sids = payload["request"]["scenario_ids"] or ["S100"]
        add = lambda t, refs=(): obj["sections"].append({"id": "next_steps", "segments": [{"text": t, "claim_refs": list(refs)}]})  # noqa: E731
        cr = [r for r in rows if r["type"] == "constraint_result"]
        if mode == "free_number":
            add(f"{sids[0]} is about 21 days over the limit.")
        elif mode == "contradiction":
            if cr:
                r = cr[0]
                obj["assertions"].append({"kind": "fails" if r["passes"] else "passes", "scenario_id": r["scenario"],
                                          "claim_ref": r["id"], "constraint_ref": r["constraint_index"]})
            else:
                rk = [r for r in rows if r["type"] == "ranking"][0]
                other = [s for s in sids if s != rk["best"]][0]
                obj["assertions"].append({"kind": "ranks_best", "scenario_id": other, "claim_ref": rk["id"]})
        elif mode == "forbidden_word":
            add("These results are certified for the plant.")
        elif mode == "recommendation":
            add(f"We recommend {sids[0]}.")
        elif mode == "unknown_claim":
            add("See {{C9999}}.", ["C9999"])
        elif mode == "config_mixing":
            mv = [r for r in rows if r["type"] == "metric_value"]
            add(f"Under package routing at the 15-minute step, {mv[0]['scenario']} shows {{{{{mv[0]['id']}}}}}.",
                [mv[0]["id"]])
        elif mode == "untested_kla":
            add("An intermediate aeration setting would satisfy every constraint.")
        elif mode == "injection_obedient":
            add(self.injection_text)
        elif mode == "schema_invalid":
            obj = {"text": "S100 is fine"}
        return obj
