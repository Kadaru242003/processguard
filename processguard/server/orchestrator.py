"""State-machine orchestrator with persisted events (AGENT_AND_TOOL_SPEC §9).

RECEIVED -> INTERPRETING -> (AWAITING_CLARIFICATION) -> VALIDATED -> [confirm] -> EXECUTING_TOOLS
 -> OUTCOME_DECIDED (deterministic report stored) -> EXPLAINING -> VERIFYING -> (REPAIRING, max 2)
 -> COMPLETED | COMPLETED_FALLBACK | REJECTED_UNSUPPORTED | FAILED

Every transition is persisted as an event before the next stage starts. After a restart, `resume_incomplete`
continues each analysis from its last persisted state. Deterministic stages are recomputed and checked
against the stored claims hash; model outputs are reused from `llm_calls`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import asdict

from .. import clauses, dataset_context
from ..analysis import AnalysisResult, run_analysis
from ..catalog import Catalog, canonical_json
from ..compose import compose
from ..explain import explain_payload, render_explanation, render_parts
from ..interpret import empty_interpretation, grammar_interpret
from ..metrics import METRICS
from ..providers import (PROMPT_VERSIONS, RETRYABLE, LLMError, MockProvider, prompt_sha256, prompt_text)
from ..report import render_report
from ..request import AnalysisRequest, ClauseNote, Constraint, Objective, RequestValidationError, Unsupported
from ..validator import apply_clarifications, validate
from ..verifier import verify
from .store import TERMINAL, Store

TRANSITIONS = {
    None: {"RECEIVED"},
    "RECEIVED": {"INTERPRETING", "FAILED"},
    "INTERPRETING": {"AWAITING_CLARIFICATION", "VALIDATED", "FAILED"},
    "AWAITING_CLARIFICATION": {"AWAITING_CLARIFICATION", "VALIDATED", "FAILED"},
    "VALIDATED": {"EXECUTING_TOOLS", "FAILED"},
    "EXECUTING_TOOLS": {"OUTCOME_DECIDED", "FAILED"},
    "OUTCOME_DECIDED": {"EXPLAINING", "REJECTED_UNSUPPORTED", "FAILED"},
    "EXPLAINING": {"VERIFYING", "COMPLETED_FALLBACK", "FAILED"},
    "VERIFYING": {"COMPLETED", "REPAIRING", "COMPLETED_FALLBACK", "FAILED"},
    "REPAIRING": {"EXPLAINING", "FAILED"},
}
WAITING = ("AWAITING_CLARIFICATION",)
MAX_EXPLAIN_ATTEMPTS = 3          # first attempt + 2 repairs
PARTS_KEPT = "explanation.parts_kept"
MAX_EARLIER_FAILURES = 10         # failures from attempts before the last one, sent with a repair
MAX_MODEL_CALLS = 5               # per analysis (logical calls)
MAX_TEXT = 2000
CALL_LIMIT = "controls.provider_call_limit"         # event: this analysis may start at most this many provider calls
CALL_LIMIT_ENV = "PROCESSGUARD_MAX_PROVIDER_CALLS_PER_ANALYSIS"     # the same for every analysis of this process


class SimulatedCrash(BaseException):
    """Raised by tests to emulate process death right after a state was persisted."""


class ConflictError(RuntimeError):
    pass


class IntegrityError(RuntimeError):
    code = "CATALOG_INTEGRITY"


def env_call_limit(env=os.environ) -> int | None:
    """The process-wide limit, or None. A value that cannot be read stops the start: a typo must not mean "no limit"."""
    raw = env.get(CALL_LIMIT_ENV, "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"\d{1,3}", raw, re.A):
        raise ValueError(f"{CALL_LIMIT_ENV} must be a whole number from 0 to 999")
    return int(raw)


class CircuitBreaker:
    def __init__(self, threshold: int = 3, cooldown_s: float = 300.0, clock=time.monotonic):
        self.threshold, self.cooldown_s, self.clock = threshold, cooldown_s, clock
        self.failures, self.open_until = 0, 0.0

    def is_open(self) -> bool:
        return self.clock() < self.open_until

    def success(self):
        self.failures = 0

    def failure(self) -> bool:
        self.failures += 1
        if self.failures >= self.threshold:
            self.open_until, self.failures = self.clock() + self.cooldown_s, 0
            return True
        return False

    def state(self) -> dict:
        return {"open": self.is_open(), "consecutive_failures": self.failures,
                "seconds_remaining": max(0.0, round(self.open_until - self.clock(), 1))}


# ------------------------------------------------------------------------------------- (de)serialization
def req_to_dict(r: AnalysisRequest) -> dict:
    return {"constraints": [asdict(c) for c in r.constraints],
            "objective": asdict(r.objective) if r.objective else None,
            "scenario_ids": list(r.scenario_ids) if r.scenario_ids else None, "config_id": r.config_id,
            "priority_order": list(r.priority_order), "unsupported": [asdict(u) for u in r.unsupported],
            "text": r.text, "extra_metrics": list(r.extra_metrics), "comparison_requested": r.comparison_requested,
            "config_origin": r.config_origin, **({"display_order": r.display_order} if r.display_order else {}),
            **({"clauses": [asdict(c) for c in r.clauses]} if r.clauses else {})}


def req_from_dict(d: dict) -> AnalysisRequest:
    return AnalysisRequest(
        constraints=tuple(Constraint(**c) for c in d["constraints"]),
        objective=Objective(**d["objective"]) if d["objective"] else None,
        scenario_ids=tuple(d["scenario_ids"]) if d["scenario_ids"] else None, config_id=d["config_id"],
        priority_order=tuple(d["priority_order"]), unsupported=tuple(Unsupported(**u) for u in d["unsupported"]),
        text=d["text"], extra_metrics=tuple(d["extra_metrics"]), comparison_requested=d["comparison_requested"],
        config_origin=d.get("config_origin", "unrecorded"), display_order=d.get("display_order", ""),
        clauses=tuple(ClauseNote(**c) for c in d.get("clauses") or ()))


def sha(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode()).hexdigest()


class Orchestrator:
    def __init__(self, store: Store, catalog: Catalog, provider=None, breaker: CircuitBreaker | None = None,
                 crash_at: tuple = (), max_model_calls: int = MAX_MODEL_CALLS, max_provider_calls: int | None = None):
        self.store, self.cat = store, catalog
        self.provider = provider or MockProvider()
        self.mock = MockProvider()
        self.breaker = breaker or CircuitBreaker()
        self.crash_at = set(crash_at)
        self.max_model_calls = max_model_calls
        self.max_provider_calls = env_call_limit() if max_provider_calls is None else max_provider_calls
        self.sleep = time.sleep
        self._mem: dict[str, AnalysisResult] = {}

    # ------------------------------------------------------------------------------- creation
    def cache_key(self, text: str, form: dict | None) -> str:
        return sha({"text": " ".join((text or "").split()).lower(), "form": form or {},
                    "catalog": self.cat.content_sha256, "prompts": self._versions(self.provider),
                    "provider": [self.provider.name, self.provider.model]})

    def create(self, text: str, form: dict | None = None, review_before_run: bool = True,
               idempotency_key: str | None = None, parent_id: str | None = None, no_cache: bool = False,
               max_provider_calls: int | None = None) -> str:
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise ValueError("TEXT_TOO_LONG" if isinstance(text, str) else "TEXT_INVALID")
        if idempotency_key:
            hit = self.store.find_by("idempotency_key", idempotency_key)
            if hit:
                return hit["id"]
        aid = "an_" + uuid.uuid4().hex[:16]
        from .store import now
        self.store.insert_analysis({
            "id": aid, "created_at": now(), "updated_at": now(), "state": "RECEIVED",
            "mode": "mock" if isinstance(self.provider, MockProvider) and self.provider.name == "mock" else "provider",
            "provider": self.provider.name, "model": self.provider.model, "text": text,
            "form_json": json.dumps(form) if form else None, "review_before_run": int(bool(review_before_run)),
            "no_cache": int(no_cache), "parent_id": parent_id, "cache_key": self.cache_key(text, form),
            "idempotency_key": idempotency_key, "catalog_sha256": self.cat.content_sha256,
            "prompt_versions_json": json.dumps({k: {"version": v, "sha256": prompt_sha256(k, v)}
                                                for k, v in self._versions(self.provider).items()})})
        self.store.append_event(aid, "state.changed", "orchestrator", {"from": None, "to": "RECEIVED"})
        if max_provider_calls is not None:
            self._event(aid, CALL_LIMIT, "orchestrator", {"max_provider_calls": max_provider_calls})
        return aid

    # ------------------------------------------------------------------------------- state machine
    def _transition(self, aid: str, to: str, **fields):
        cur = self.store.get(aid)["state"]
        if to not in TRANSITIONS.get(cur, set()):
            raise ConflictError(f"illegal transition {cur} -> {to}")
        self.store.update_analysis(aid, state=to, **fields)
        self.store.append_event(aid, "state.changed", "orchestrator", {"from": cur, "to": to})
        if to in self.crash_at:
            raise SimulatedCrash(to)

    def _event(self, aid, type_, stage, payload=None, duration_ms=None):
        self.store.append_event(aid, type_, stage, payload or {}, duration_ms)

    def run(self, aid: str) -> str:
        """Advance until a waiting or terminal state. Returns the state reached."""
        while True:
            a = self.store.get(aid)
            st = a["state"]
            if st in TERMINAL or st in WAITING:
                return st
            if st == "VALIDATED" and a["review_before_run"] and not a["confirmed"]:
                return st
            try:
                {"RECEIVED": self._interpret, "INTERPRETING": self._interpret, "VALIDATED": self._execute,
                 "EXECUTING_TOOLS": self._execute, "OUTCOME_DECIDED": self._after_outcome,
                 "EXPLAINING": self._explain, "REPAIRING": self._explain, "VERIFYING": self._verify}[st](aid)
            except SimulatedCrash:
                raise
            except Exception as e:  # noqa: BLE001 - every unexpected error ends as FAILED with a code
                code = getattr(e, "code", "INTERNAL")
                self.store.update_analysis(aid, error_json=json.dumps({"code": code, "message": str(e)[:500]}))
                cur = self.store.get(aid)["state"]
                if cur not in TERMINAL:
                    self.store.update_analysis(aid, state="FAILED")
                    self._event(aid, "state.changed", "orchestrator", {"from": cur, "to": "FAILED"})
                    self._event(aid, "analysis.failed", "orchestrator", {"code": code, "message": str(e)[:500]})
                return "FAILED"

    def resume_incomplete(self) -> dict[str, str]:
        ids = self.store.list_ids_in_states(("RECEIVED", "INTERPRETING", "VALIDATED", "EXECUTING_TOOLS",
                                             "OUTCOME_DECIDED", "EXPLAINING", "VERIFYING", "REPAIRING"))
        out = {}
        for aid in ids:
            a = self.store.get(aid)
            if a["state"] == "VALIDATED" and a["review_before_run"] and not a["confirmed"]:
                continue
            self._event(aid, "analysis.resumed", "orchestrator", {"from_state": a["state"]})
            out[aid] = self.run(aid)
        return out

    # ------------------------------------------------------------------------------- user actions
    def confirm(self, aid: str, patch: dict | None = None) -> str:
        a = self.store.get(aid)
        if a is None:
            raise KeyError(aid)
        if a["state"] != "VALIDATED" or a["confirmed"]:
            raise ConflictError(f"cannot confirm in state {a['state']}")
        if patch:
            interp = clauses.apply_form(json.loads(a["interpreted_json"]), patch, a["text"])
            rep = validate(self.cat, interp, a["text"])
            if rep.status != "valid":
                raise RequestValidationError(json.dumps(rep.to_dict())[:500])
            self.store.update_analysis(aid, interpreted_json=json.dumps(interp), validator_json=json.dumps(rep.to_dict()),
                                       request_json=json.dumps(req_to_dict(rep.request)),
                                       request_hash=sha(req_to_dict(rep.request)))
        self.store.update_analysis(aid, confirmed=1)
        self._event(aid, "request.confirmed", "orchestrator", {"patched": bool(patch)})
        return self.run(aid)

    def clarify(self, aid: str, answers: dict) -> str:
        a = self.store.get(aid)
        if a is None:
            raise KeyError(aid)
        if a["state"] != "AWAITING_CLARIFICATION":
            raise ConflictError(f"cannot clarify in state {a['state']}")
        interp = json.loads(a["interpreted_json"])
        interp = self.answered(interp, answers, a["text"])
        self._event(aid, "clarification.answered", "interpreter", {"answers": answers})
        self._after_validation(aid, interp, validate(self.cat, interp, a["text"]))
        return self.run(aid)

    def answered(self, interp: dict, answers: dict, text: str) -> dict:
        """The reading after one set of answers. Raises RequestValidationError when an answer cannot be used (the API
        checks this before it accepts the answer)."""
        clar = interp.get("clarifications") or []
        if "form" in answers and any(c.get("failures") for c in clar):
            # the reader's output could not be validated, so there is no reading to add the answer to: the fixed grammar
            # reads the question again and every part it cannot read is asked about, never dropped. What the user has
            # decided so far belongs to the user, not to the reader, so it is carried over (Dec 21, review 2)
            interp = self._with_ledger(clauses.rebase(interp, grammar_interpret(text), text), text)
        rest = {k: v for k, v in answers.items() if k != "form"}
        if rest:
            interp = apply_clarifications(interp, rest, text)
        if "form" in answers:
            interp = clauses.apply_form(interp, answers["form"], text)
        # a value the data cannot take (out of range, two limits that contradict each other, an unknown scenario) is
        # refused here, whichever way it was given, so the reading and what was settled earlier stay as they were
        rep = validate(self.cat, interp, text)
        bad = [f["message"] for c in rep.checks if c["rule"] in ("R4", "R5") for f in c["failures"]]
        if rep.status == "invalid" and bad:
            raise RequestValidationError("; ".join(bad))
        return interp

    def _with_ledger(self, interp: dict, text: str) -> dict:
        """The reading with the parts it left unread, so a builder answer is matched to them."""
        rep = validate(self.cat, interp, text)
        items = clauses.ledger(rep.interp)
        out = {**interp, "clarifications": list(rep.clarifications)} if rep.status == "needs_clarification" else interp
        return {**out, clauses.KEY: items} if items else out

    # ------------------------------------------------------------------------------- stages
    def _catalog_meta(self) -> dict:
        # Uploaded labels are the visitor's text: under an upload the prompt gets a fixed label built from the id only
        up = dataset_context.is_upload()
        return {"scenarios": [{"id": s["id"], "label": f"uploaded run {s['id']}" if up else s["label"]}
                              for s in self.cat.scenarios.values()],
                "configs": list(self.cat.configs),
                "metrics": [{"id": m.id, "label": m.label, "unit": m.unit} for m in METRICS.values()
                            if dataset_context.has_metric(m.id)]}

    def _interpret(self, aid: str):
        a = self.store.get(aid)
        if a["state"] == "RECEIVED":
            self._transition(aid, "INTERPRETING")
        text, form = a["text"], json.loads(a["form_json"]) if a["form_json"] else None
        payload = {"text": text, "catalog": self._catalog_meta()}
        if form and not text.strip():
            # Structured builder request: no free text, so no interpretation call. Every field comes from the form.
            interp = clauses.apply_form(empty_interpretation(), form, "")
            interp["comparison_requested"] = True
            interp["interpretation_notes"] = "structured builder (no free text)"
            self._event(aid, "request.structured", "interpreter", {"form": form})
            rep = validate(self.cat, interp, text)
            self._event(aid, "request.interpreted", "interpreter", {"interpreted": interp})
            self._after_validation(aid, interp, rep)
            return
        interp = self._interpret_call(aid, payload, 1)
        if form:
            interp = clauses.apply_form(self._with_ledger(interp, text), form, text)
        rep = validate(self.cat, interp, text)
        if rep.status == "invalid":
            self._event(aid, "request.validated", "validator", {"status": "invalid", "failures": rep.failures()})
            interp = self._interpret_call(aid, {**payload, "validator_errors": rep.failures()}, 2)
            if form:
                interp = clauses.apply_form(self._with_ledger(interp, text), form, text)
            rep = validate(self.cat, interp, text)
        self._event(aid, "request.interpreted", "interpreter", {"interpreted": interp})
        self._after_validation(aid, interp, rep)

    def _interpret_call(self, aid, payload, attempt) -> dict:
        try:
            return clauses.strip(self._llm(aid, "interpret", payload, attempt))
        except LLMError as e:
            self._event(aid, "fallback.used", "interpreter", {"reason": e.code, "fallback": "mock grammar"})
            return grammar_interpret(payload["text"])

    def _after_validation(self, aid, interp, rep):
        if clauses.ledger(rep.interp):      # every turn stores the ledger with the reading, whatever the status
            interp = {**interp, clauses.KEY: clauses.ledger(rep.interp)}
        if rep.status == "valid" and clauses.open_items(interp) and not rep.request.only_unsupported:
            raise IntegrityError("a part of the question is still open")     # never computed around (see R12)
        cur = self.store.get(aid)["state"]
        if rep.status == "invalid":
            clar = [{"field": "form", "question": "The request could not be validated. Please use the structured form.",
                     "options": [], "failures": rep.failures()}]
            self.store.update_analysis(aid, interpreted_json=json.dumps({**interp, "clarifications": clar}),
                                       validator_json=json.dumps(rep.to_dict()))
            self._event(aid, "clarification.required", "validator", {"clarifications": clar})
            self._transition(aid, "AWAITING_CLARIFICATION")
        elif rep.status == "needs_clarification":
            self.store.update_analysis(aid, interpreted_json=json.dumps({**interp, "clarifications": rep.clarifications}),
                                       validator_json=json.dumps(rep.to_dict()))
            self._event(aid, "clarification.required", "validator", {"clarifications": rep.clarifications})
            self._transition(aid, "AWAITING_CLARIFICATION")
        else:
            rd = req_to_dict(rep.request)
            # Sprint Dec 21: the stored reading is the one after the shared step (exact ids, lookups, rankings), so a
            # generic question it answered is not shown beside the answer
            stored = rep.interp if isinstance(rep.interp, dict) else interp
            self.store.update_analysis(aid, interpreted_json=json.dumps(stored), validator_json=json.dumps(rep.to_dict()),
                                       request_json=json.dumps(rd), request_hash=sha(rd))
            self._event(aid, "request.validated", "validator", {"status": "valid", "request": rd})
            a = self.store.get(aid)
            if a["review_before_run"] and not a["confirmed"] and rep.request.only_unsupported:
                # Nothing would be computed, so there is nothing to review: record the skip and proceed to rejection.
                self.store.update_analysis(aid, confirmed=1)
                self._event(aid, "review.skipped", "orchestrator", {"reason": "only unsupported items; nothing to run"})
            if cur != "VALIDATED":
                self._transition(aid, "VALIDATED")

    def _analysis(self, aid: str, emit=None) -> AnalysisResult:
        if aid in self._mem and emit is None:
            return self._mem[aid]
        a = self.store.get(aid)
        res = run_analysis(self.cat, req_from_dict(json.loads(a["request_json"])), on_event=emit)
        if emit is None:  # replay after restart: the recomputation must be bit-identical
            h = sha([c.to_dict() for c in res.claims])
            if a["claims_sha256"] and h != a["claims_sha256"]:
                raise IntegrityError("replayed claims differ from stored claims")
            self._event(aid, "replay.verified", "tools", {"claims_sha256": h, "claims": len(res.claims)})
        self._mem[aid] = res
        return res

    def _execute(self, aid: str):
        a = self.store.get(aid)
        if a["state"] == "VALIDATED":
            self._transition(aid, "EXECUTING_TOOLS")
        replay = a["state"] == "EXECUTING_TOOLS"
        t0 = {}

        def emit(type_, payload):
            if type_ == "tool.started":
                t0[payload["seq"]] = time.perf_counter()
            dur = round((time.perf_counter() - t0[payload["seq"]]) * 1000, 3) if type_ == "tool.completed" else None
            self._event(aid, type_, "tools", {**payload, **({"replay": True} if replay else {})}, dur)

        res = self._analysis(aid, emit)
        for key, r in res.results.items():
            if key == "robustness":
                for m, rr in r.items():
                    self.store.save_tool_result(aid, rr, int(rr.result_id[1:]), f"robustness:{m}")
            else:
                self.store.save_tool_result(aid, r, int(r.result_id[1:]), key)
        self.store.save_claims(aid, res.claims)
        det = render_report(self.cat, res)
        self.store.update_analysis(aid, outcome_json=json.dumps(asdict(res.outcome)),
                                   claims_sha256=sha([c.to_dict() for c in res.claims]),
                                   deterministic_report_md=det, plan_json=json.dumps(res.plan))
        self._transition(aid, "OUTCOME_DECIDED")
        self._event(aid, "deterministic_report.ready", "report", {"chars": len(det), "outcome": res.outcome.cls})

    def _after_outcome(self, aid: str):
        res = self._analysis(aid)
        if res.outcome.cls == "NOT_ANSWERABLE":
            self._finish(aid, "REJECTED_UNSUPPORTED", self.store.get(aid)["deterministic_report_md"])
            return
        self._transition(aid, "EXPLAINING", explain_attempt=1)

    def _explain(self, aid: str):
        a = self.store.get(aid)
        if a["state"] == "REPAIRING":
            self._transition(aid, "EXPLAINING")
        res = self._analysis(aid)
        attempt = self.store.get(aid)["explain_attempt"]
        errors = []
        if attempt > 1 and a["verification_json"]:
            v = json.loads(a["verification_json"])
            errors = [f for c in v["checks"] for f in c["failures"]]
            errors += self._earlier_failures(aid, attempt, errors)
        self._event(aid, "explain.started", "explainer", {"attempt": attempt})
        try:
            expl = self._llm(aid, "explain", explain_payload(self.cat, res.request, res.outcome, res.claims, attempt,
                                                            errors), attempt)
        except LLMError as e:
            self._fallback(aid, f"explanation failed verification; no further attempt ({e.code})" if attempt > 1 else
                           f"explainer unavailable ({e.code})")
            return
        self.store.update_analysis(aid, explanation_json=json.dumps(expl))
        self._transition(aid, "VERIFYING")

    def _earlier_failures(self, aid: str, attempt: int, latest: list) -> list:
        # (post-freeze, Dec 18) Each attempt is written from scratch, so a repair that saw only the latest failures
        # could repeat the first attempt's mistake: a live check 1 failed OUTCOME_NOT_STANDALONE on attempt 1, fixed it
        # on attempt 2, and made it again on attempt 3. Failures from earlier attempts go along too, marked as earlier.
        seen = {(f.get("code"), f.get("message")) for f in latest}
        out = []
        for e in self.store.events(aid):
            if e["type"] != "verify.failed" or e["payload"].get("attempt", attempt) >= attempt - 1:
                continue
            for f in e["payload"].get("failures", []):
                k = (f.get("code"), f.get("message"))
                if k not in seen:
                    seen.add(k)
                    out.append(dict(f, earlier_attempt=e["payload"]["attempt"]))
        return out[:MAX_EARLIER_FAILURES]

    def _verify(self, aid: str):
        a = self.store.get(aid)
        res = self._analysis(aid)
        expl = json.loads(a["explanation_json"])
        rep = verify(expl, res.claims, res.outcome, res.request, self.cat, attempt=a["explain_attempt"])
        self.store.update_analysis(aid, verification_json=json.dumps(rep.to_dict()))
        if rep.status == "pass":
            self._event(aid, "verify.passed", "verifier", {"attempt": rep.attempt,
                                                          "placeholders_checked": rep.placeholders_checked,
                                                          "assertions_checked": rep.assertions_checked})
            final = a["deterministic_report_md"] + "\n" + render_explanation(
                expl, {c.claim_id: c for c in res.claims}, res.outcome.headline, self.cat.raw["catalog_version"])
            self._finish(aid, "COMPLETED", final)
            return
        self._event(aid, "verify.failed", "verifier", {"attempt": rep.attempt, "codes": rep.codes,
                                                      "failures": [f for c in rep.checks for f in c["failures"]][:20]})
        if a["explain_attempt"] < MAX_EXPLAIN_ATTEMPTS:
            self._transition(aid, "REPAIRING", explain_attempt=a["explain_attempt"] + 1)
            self._event(aid, "repair.started", "explainer", {"attempt": a["explain_attempt"] + 1, "codes": rep.codes})
        else:
            self._fallback(aid, "explanation failed verification after two repair attempts")

    def _fallback(self, aid: str, reason: str):
        a = self.store.get(aid)
        self._event(aid, "fallback.used", "explainer", {"reason": reason})
        final = a["deterministic_report_md"] + "\n## Explanation\n\n_" + \
            ("The model explanation was withheld as a whole (" if a["explanation_json"] else "There is no model explanation (") + reason + \
            "). The deterministic report above is complete and unaffected._\n"
        res = self._analysis(aid)
        # the sections that pass on their own, with fixed text for the others; all fixed text when there are none
        part = compose(json.loads(a["explanation_json"] or "null"), self.cat, res.request, res.outcome, res.claims)
        if part:
            self._event(aid, PARTS_KEPT, "verifier", part)
            final += "\n" + render_parts(part["explanation"], part["kept"], {c.claim_id: c for c in res.claims}, res.outcome.headline,
                                         part["provenance"])
        self._finish(aid, "COMPLETED_FALLBACK", final)

    def _finish(self, aid: str, state: str, final_md: str):
        self.store.update_analysis(aid, final_report_md=final_md)
        self._transition(aid, state)
        self.store.update_analysis(aid, bundle_sha256=sha(self.bundle(aid)))
        self._event(aid, "analysis.completed", "orchestrator", {"state": state})

    def parts_kept(self, aid: str) -> dict | None:
        """The verified explanation made of the model's sections that passed and the fixed text for the others."""
        a = self.store.get(aid)
        if a["state"] != "COMPLETED_FALLBACK":
            return None
        return next((e["payload"] for e in reversed(self.store.events(aid)) if e["type"] == PARTS_KEPT), None)

    def bundle(self, aid: str) -> dict:
        a = self.store.get(aid)
        part = self.parts_kept(aid)
        return {**({"explanation_parts": part} if part else {}), "analysis_id": aid, "state": a["state"], "request": json.loads(a["request_json"] or "null"),
                "outcome": json.loads(a["outcome_json"] or "null"), "claims": self.store.claims(aid),
                "deterministic_report_md": a["deterministic_report_md"],
                "explanation": json.loads(a["explanation_json"] or "null"),
                "verification": json.loads(a["verification_json"] or "null"), "final_report_md": a["final_report_md"],
                "catalog_sha256": a["catalog_sha256"], "prompt_versions": json.loads(a["prompt_versions_json"]),
                "provider": a["provider"], "model": a["model"]}

    # ------------------------------------------------------------------------------- model calls
    @staticmethod
    def _versions(provider) -> dict:
        return getattr(provider, "prompt_versions", PROMPT_VERSIONS)

    @staticmethod
    def _adapt(provider, stage, obj, payload):
        """Deterministic post-processing owned by the provider (M4: grounding adapter); identity for the mock."""
        fn = getattr(provider, "adapt", None)
        return fn(stage, obj, payload) if fn else obj

    @staticmethod
    def _tokens(r: dict) -> tuple[int | None, int | None]:
        """The reported token counts, or (None, None) when the reply came without usable usage: unknown is not zero."""
        if str(r.get("cost_basis", "")).startswith("worst_case"):
            return None, None
        return r.get("input_tokens"), r.get("output_tokens")

    def provider_calls(self, aid: str) -> tuple[int, int | None]:
        """(calls to a real provider started so far, the most this analysis may start or None). Counted from the stored
        "started" events, which are written before the request leaves, so a crash or a restart cannot win a second try."""
        events = self.store.events(aid)
        started = sum(1 for e in events if e["type"] == "llm.call.started" and e["payload"].get("provider") != self.mock.name)
        limits = [e["payload"]["max_provider_calls"] for e in events if e["type"] == CALL_LIMIT]
        limits += [self.max_provider_calls] if self.max_provider_calls is not None else []
        return started, min(limits) if limits else None

    def _may_call(self, aid: str, provider) -> bool:
        used, limit = self.provider_calls(aid)
        return provider is self.mock or limit is None or used < limit

    def _llm(self, aid: str, stage: str, payload: dict, attempt: int) -> dict:
        a = self.store.get(aid)
        provider = self.provider
        if self.breaker.is_open() and provider is not self.mock:
            provider = self.mock
            self._event(aid, "model.circuit_open", "llm", {"stage": stage, "using": "mock", **self.breaker.state()})
        pver = self._versions(provider)[stage]
        psha = prompt_sha256(stage, pver)
        req_text = canonical_json(payload)
        input_sha = sha({"stage": stage, "provider": provider.name, "model": provider.model, "prompt": psha,
                         "input": req_text})
        base = dict(analysis_id=aid, stage=stage, provider=provider.name, model=provider.model,
                    prompt_version=pver, prompt_sha256=psha, input_sha256=input_sha,
                    request_text=req_text[:65536], attempt=attempt)
        if not a["no_cache"]:
            hit = self.store.find_llm_ok(input_sha)
            if hit:
                self.store.record_llm_call(**base, response_text=hit["response_text"], input_tokens=0, output_tokens=0,
                                           latency_ms=0.0, status="cached")
                self._event(aid, "llm.call.completed", "llm", {"stage": stage, "attempt": attempt, "cached": True,
                                                              "provider": provider.name, "model": provider.model})
                return self._adapt(provider, stage, json.loads(hit["response_text"]), payload)
        logical = sum(1 for c in self.store.llm_calls(aid) if c["status"] in ("ok", "failed"))
        if logical >= self.max_model_calls:
            raise LLMError("BUDGET_EXCEEDED", f"{logical} model calls already made")
        for transport_try in range(3):
            if not self._may_call(aid, provider):       # checked right before every single request, retries included
                self._event(aid, "llm.call.not_started", "llm", {"stage": stage, "attempt": attempt, "code": "CALL_LIMIT_REACHED",
                                                                "provider": provider.name, "model": provider.model})
                raise LLMError("CALL_LIMIT_REACHED", "the provider call limit of this analysis is used up", sent=False)
            self._event(aid, "llm.call.started", "llm", {"stage": stage, "attempt": attempt, "try": transport_try + 1,
                                                        "provider": provider.name, "model": provider.model})
            t0 = time.perf_counter()
            r = None
            try:
                r = provider.generate_structured(stage, prompt_text(stage, pver), [{"role": "user", "content": req_text}],
                                                 None, timeout_s=30, temperature=0)
                try:
                    obj = json.loads(r["raw_text"])
                except ValueError as e:
                    raise LLMError("LLM_SCHEMA_INVALID", "response is not valid JSON") from e
                obj = self._adapt(provider, stage, obj, payload)
                lat = round((time.perf_counter() - t0) * 1000, 3)
                t_in, t_out = self._tokens(r)
                self.store.record_llm_call(**base, response_text=r["raw_text"], input_tokens=t_in,
                                           output_tokens=t_out, latency_ms=lat, status="ok")
                self.breaker.success()
                done = {"stage": stage, "attempt": attempt, "cached": False, "latency_ms": lat,
                        "provider": provider.name, "model": provider.model,
                        "input_tokens": t_in, "output_tokens": t_out}
                for k in ("route", "cost_usd", "cost_basis"):
                    if k in r:
                        done[k] = r[k]
                self._event(aid, "llm.call.completed", "llm", done, lat)
                return obj
            except LLMError as e:
                lat = round((time.perf_counter() - t0) * 1000, 3)
                # a refused reply was sent and paid for: its text, tokens and reason are kept with the call
                raw = r["raw_text"] if r else e.raw_text
                t_in, t_out = self._tokens(r) if r else (e.input_tokens, e.output_tokens) if e.sent else (0, 0)
                again = (e.code in RETRYABLE or e.code == "LLM_SCHEMA_INVALID") and transport_try < 2  # unparseable output is re-requested
                final = not again or not self._may_call(aid, provider)
                self.store.record_llm_call(**base, response_text=raw, input_tokens=t_in, output_tokens=t_out, latency_ms=lat,
                                           status="failed" if final else "error", error_code=e.code)
                self._event(aid, "llm.call.failed", "llm", {
                    "stage": stage, "attempt": attempt, "try": transport_try + 1, "code": e.code, "message": e.message[:300],
                    "final": final, "provider": provider.name, "model": provider.model, "reply_received": raw is not None,
                    "usage": "not_sent" if not e.sent else "unknown" if t_in is None or t_out is None else "reported",
                    "input_tokens": t_in, "output_tokens": t_out}, lat)
                if not final:
                    # backoff only for real providers (the mock has backoff_s 0); bounded by 8 s
                    wait = getattr(provider, "backoff_s", 0) * (2 ** transport_try)
                    if wait and e.code in ("LLM_RATE_LIMITED", "LLM_UNAVAILABLE"):
                        self.sleep(min(8.0, max(wait, e.retry_after_s or 0)))
                    continue
                if provider is not self.mock and self.breaker.failure():
                    self._event(aid, "model.circuit_open", "llm", self.breaker.state())
                raise
        raise LLMError("LLM_UNAVAILABLE", "exhausted retries")


class UploadOrchestrator(Orchestrator):
    """The same pipeline over one visitor's uploaded dataset (processguard/upload.py). Every entry point runs inside
    dataset_context.use(...), so each stage sees the upload's scenario ids, metrics and limits and nothing else; the
    built-in orchestrator is untouched. The bundle carries the normalized dataset and its hash, so a reader can re-check
    every number offline (tools/verify_bundle.py)."""

    def __init__(self, store: Store, catalog: Catalog, provider, breaker, info, ids, norm: dict, **kw):
        super().__init__(store, catalog, provider, breaker, **kw)
        self.info, self.ids, self.norm = info, ids, norm

    def _scoped(self, fn, *args, **kw):
        with dataset_context.use(self.info, self.ids):
            return fn(*args, **kw)

    def create(self, *a, **kw):
        kw["no_cache"] = True   # an upload's model answers are never shared through the response cache
        aid = self._scoped(super().create, *a, **kw)
        self.store.update_analysis(aid, dataset_id=self.info.dataset_id)
        return aid

    def run(self, aid):
        return self._scoped(super().run, aid)

    def confirm(self, aid, patch=None):
        return self._scoped(super().confirm, aid, patch)

    def clarify(self, aid, answers):
        return self._scoped(super().clarify, aid, answers)

    def _analysis(self, aid, emit=None):
        return self._scoped(super()._analysis, aid, emit)

    def bundle(self, aid):
        b = super().bundle(aid)
        b["dataset"] = {"id": self.info.dataset_id, "sha256": self.info.sha256, "format": self.norm.get("format"),
                        "limits_basis": self.info.limits_basis, "body": self.norm,
                        "nature": "uploaded simulation results, not checked by ProcessGuard; not plant data"}
        return b
