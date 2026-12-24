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
import sqlite3
import os
import re
import time
import threading
import uuid
import weakref
from dataclasses import asdict

from .. import bindings, clauses, concentration, dataset_context, scenario_set
from ..analysis import AnalysisResult, run_analysis
from ..approval import Approval
from ..catalog import Catalog, canonical_json
from ..compose import compose
from ..explain import explain_payload, render_explanation, render_parts
from ..interpret import empty_interpretation, grammar_interpret, hold_scenarios
from ..metrics import METRICS
from ..providers import (PROMPT_VERSIONS, RETRYABLE, LLMError, MockProvider, prompt_sha256, prompt_text)
from ..report import render_report
from ..scenario_ids import ScenarioIds
from ..request import AnalysisRequest, ClauseNote, Constraint, Objective, RequestValidationError, Unsupported
from ..validator import apply_clarifications, validate
from ..verifier import verify
from . import oplog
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
PROPOSED = "scenarios.proposed"   # event: the scenario set shown to the user, to be confirmed before anything runs
CONFIRMED = "request.confirmed"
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


class NotApprovedError(ConflictError):
    """A confirmation that did not come from the one place this orchestrator accepts it from. Nothing is computed."""


class NotConfirmedError(RuntimeError):
    """Something tried to compute an answer on a scenario set the user has not confirmed. Nothing is computed."""
    code = "SCENARIOS_NOT_CONFIRMED"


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
                 crash_at: tuple = (), max_model_calls: int = MAX_MODEL_CALLS, max_provider_calls: int | None = None,
                 approves: str | None = None):
        self.approves = approves        # the one kind of approval it accepts (processguard/approval.py); None: it can only ask
        self.store, self.cat = store, catalog
        self.provider = provider or MockProvider()
        self.mock = MockProvider()
        self.breaker = breaker or CircuitBreaker()
        self.crash_at = set(crash_at)
        self.max_model_calls = max_model_calls
        self.max_provider_calls = env_call_limit() if max_provider_calls is None else max_provider_calls
        self.sleep = time.sleep
        self._mem: dict[str, AnalysisResult] = {}
        self._guard, self._running = threading.Lock(), weakref.WeakValueDictionary()     # one lock per analysis being run
        self._ids = ScenarioIds(catalog.scenarios)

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
        row = {
            "id": aid, "created_at": now(), "updated_at": now(), "state": "RECEIVED",
            "mode": "mock" if isinstance(self.provider, MockProvider) and self.provider.name == "mock" else "provider",
            "provider": self.provider.name, "model": self.provider.model, "text": text,
            "form_json": json.dumps(form) if form else None, "review_before_run": int(bool(review_before_run)),
            "no_cache": int(no_cache), "parent_id": parent_id, "cache_key": self.cache_key(text, form),
            "idempotency_key": idempotency_key, "catalog_sha256": self.cat.content_sha256,
            "prompt_versions_json": json.dumps({k: {"version": v, "sha256": prompt_sha256(k, v)}
                                                for k, v in self._versions(self.provider).items()})}
        try:
            self.store.insert_analysis(row)
        except sqlite3.IntegrityError:      # the same key arrived twice at once: both callers get the one analysis
            hit = self.store.find_by("idempotency_key", idempotency_key) if idempotency_key else None
            if hit is None:
                raise
            return hit["id"]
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
        """Advance until a waiting or terminal state. Returns the state reached. One thread at a time per analysis: a
        confirmation that arrives while the answer before it is still finishing continues after it, not beside it."""
        with self._guard:
            lock = self._running.get(aid) or threading.RLock()
            self._running[aid] = lock
        with lock:
            return self._advance(aid)

    def _advance(self, aid: str) -> str:
        while True:
            a = self.store.get(aid)
            st = a["state"]
            if st in TERMINAL or st in WAITING:
                return st
            if st == "VALIDATED" and self._waits(a):
                return st
            try:
                {"RECEIVED": self._interpret, "INTERPRETING": self._interpret, "VALIDATED": self._execute,
                 "EXECUTING_TOOLS": self._execute, "OUTCOME_DECIDED": self._after_outcome,
                 "EXPLAINING": self._explain, "REPAIRING": self._explain, "VERIFYING": self._verify}[st](aid)
            except SimulatedCrash:
                raise
            except Exception as e:  # noqa: BLE001 - every unexpected error ends as FAILED with a code
                code = getattr(e, "code", "INTERNAL")
                message = str(e)[:500]
                if not hasattr(e, "code") and not isinstance(e, RequestValidationError):      # not one of this program's own errors: its words may quote a path or the question
                    rid = oplog.request_id()
                    oplog.record("analysis", e, rid=rid, aid=aid, state=st)
                    message = f"something went wrong on the server; reference {rid}"
                self.store.update_analysis(aid, error_json=json.dumps({"code": code, "message": message}))
                cur = self.store.get(aid)["state"]
                if cur not in TERMINAL:
                    self.store.update_analysis(aid, state="FAILED")
                    self._event(aid, "state.changed", "orchestrator", {"from": cur, "to": "FAILED"})
                    self._event(aid, "analysis.failed", "orchestrator", {"code": code, "message": message})
                return "FAILED"

    def resume_incomplete(self) -> dict[str, str]:
        ids = self.store.list_ids_in_states(("RECEIVED", "INTERPRETING", "VALIDATED", "EXECUTING_TOOLS",
                                             "OUTCOME_DECIDED", "EXPLAINING", "VERIFYING", "REPAIRING"))
        out = {}
        for aid in ids:
            a = self.store.get(aid)
            if a["state"] == "VALIDATED" and self._waits(a):
                continue
            self._event(aid, "analysis.resumed", "orchestrator", {"from_state": a["state"]})
            out[aid] = self.run(aid)
        return out

    # ------------------------------------------------------------------------------- user actions
    uploaded = False        # True when the scenarios are a visitor's own results: no routing is claimed for them

    def _waits(self, a: dict) -> bool:
        """True while a validated request waits for the user: for the review, or for its scenario set to be confirmed."""
        if self.scope_open(a):
            return True
        if not a["review_before_run"]:
            return False
        if not a["confirmed"]:
            return True
        rd = json.loads(a["request_json"])
        return not req_from_dict(rd).only_unsupported and not self._confirmed_as(a, rd)     # changed after it was confirmed

    def _request_and_scope(self, a: dict) -> tuple[dict, dict | None]:
        """The stored request, and the scenario set to confirm for it. None: the request neither names nor narrows
        scenarios, or nothing in it can be computed. Always worked out from what is stored, never from a client."""
        rd = json.loads(a["request_json"])
        interp = json.loads(a["interpreted_json"] or "null") or {}
        if req_from_dict(rd).only_unsupported or not scenario_set.needed(a["text"], interp, self._ids):
            return rd, None
        scope = scenario_set.propose(a["text"], interp, self._ids)
        return rd, {**scope, "reading": scenario_set.reading(rd, self.uploaded, scope["included"]), "token": self._token(a["id"], rd, scope["included"])}

    def preview_scope(self, text: str, interp: dict, request) -> dict | None:
        """What will be asked about the scenarios, for the live preview. It confirms nothing and has no token."""
        if request is None or request.only_unsupported or not scenario_set.needed(text, interp, self._ids):
            return None
        scope = scenario_set.propose(text, interp, self._ids)
        return {**scope, "reading": scenario_set.reading(req_to_dict(request), self.uploaded, scope["included"])}

    def _token(self, aid: str, rd: dict, included: list) -> str:
        return scenario_set.token(aid, self.cat.content_sha256, rd, included)

    def scope_open(self, a: dict) -> bool:
        """True when the stored request needs a confirmed scenario set and the one it would run on is not confirmed."""
        if not a["request_json"]:
            return False
        rd, scope = self._request_and_scope(a)
        if scope is None:
            return False
        runs = list(rd["scenario_ids"] or self.cat.scenarios)
        return not (a["confirmed"] and set(self._last_confirmation(a).get("scenario_ids") or ()) == set(runs) and self._confirmed_as(a, rd))

    def _last_confirmation(self, a: dict) -> dict:
        return next((e["payload"] for e in reversed(self.store.events(a["id"])) if e["type"] == CONFIRMED), None) or {}

    def _confirmed_as(self, a: dict, rd: dict) -> bool:
        """True when the last confirmation is of the kind accepted here and was given for exactly the request `rd`."""
        said = self._last_confirmation(a)
        return bool(self.approves) and said.get("by") == self.approves \
            and said.get("token") == self._token(a["id"], rd, list(rd["scenario_ids"] or self.cat.scenarios))

    def chosen(self, value) -> list[str]:
        """A set of scenarios sent by a client: known ids only, each once, in catalogue order."""
        if not isinstance(value, list) or not value or len(value) > MAX_TEXT or not all(isinstance(x, str) for x in value):
            raise RequestValidationError("scenario_ids must be a list with at least one scenario id")
        bad = sorted({x for x in value if x not in self.cat.scenarios})
        if bad:
            raise RequestValidationError(f"not a scenario of this data: {', '.join(x[:40] for x in bad[:5])}")
        return [s for s in self.cat.scenarios if s in value]

    def _open_scope(self, aid: str, token) -> tuple[dict, dict, dict]:
        """(analysis, request, scope) while a scenario set waits to be confirmed and `token` belongs to what is shown now."""
        a = self.store.get(aid)
        if a is None:
            raise KeyError(aid)
        if a["state"] != "VALIDATED" or a["confirmed"]:
            raise ConflictError(f"cannot confirm in state {a['state']}")
        rd, scope = self._request_and_scope(a)
        if scope is None:
            raise ConflictError("this analysis has no scenario set to confirm")
        if not isinstance(token, str) or not token:
            raise RequestValidationError("the scenarios have to be confirmed: scenario_ids and token are required")
        if token != scope["token"]:
            raise ConflictError("the request or its scenarios changed since this was shown; confirm the current scenarios")
        return a, rd, scope

    def _patched(self, a: dict, patch: dict) -> tuple[dict, object]:
        interp = clauses.apply_form(json.loads(a["interpreted_json"]), patch, a["text"])
        rep = validate(self.cat, interp, a["text"])
        if rep.status != "valid":
            raise RequestValidationError(json.dumps(rep.to_dict())[:500])
        return rep.interp, rep       # the reading as it will be computed, like _after_validation

    def check_patch(self, aid: str, patch: dict) -> None:
        """Raises RequestValidationError when a change sent with a confirmation cannot be used."""
        self._patched(self.store.get(aid), patch)

    def _store_patched(self, aid: str, interp: dict, rep) -> None:
        rd = req_to_dict(rep.request)
        self.store.update_analysis(aid, interpreted_json=json.dumps(interp), validator_json=json.dumps(rep.to_dict()),
                                   request_json=json.dumps(rd), request_hash=sha(rd))

    def _propose(self, aid: str) -> dict | None:
        """Record the scenario set the stored request needs confirmed, if any. Nothing runs before that."""
        scope = self._request_and_scope(self.store.get(aid))[1]
        if scope is not None:
            self._event(aid, PROPOSED, "validator", {k: v for k, v in scope.items() if k != "token"})
        return scope

    def scope(self, aid: str) -> dict | None:
        """The scenario set waiting to be confirmed, worked out from the stored request; None when none is."""
        a = self.store.get(aid)
        if a is None or a["state"] != "VALIDATED" or a["confirmed"]:
            return None
        return self._request_and_scope(a)[1]

    def select_scenarios(self, aid: str, scenario_ids, token) -> dict:
        """The user changes the set. Nothing runs: the new set is shown again and needs its own confirmation."""
        with self.store.exclusive():
            a, _, _ = self._open_scope(aid, token)
            interp, rep = self._patched(a, {"scenario_ids": self.chosen(scenario_ids)})
            self._store_patched(aid, interp, rep)
            return self._propose(aid)

    def check_confirmation(self, aid: str, scenario_ids, token) -> tuple[dict, dict, list]:
        """Raises unless this is the confirmation of exactly the set shown for the request as it is now."""
        a, rd, scope = self._open_scope(aid, token)
        ids = self.chosen(scenario_ids)
        if not scope["included"]:
            raise ConflictError("it is not certain which scenarios to use; choose them first")
        if ids != scope["included"]:
            raise ConflictError("these are not the scenarios that were shown; choose them first, then confirm")
        return a, rd, ids

    def pending_token(self, aid: str) -> str | None:
        """The digest of what waits for the user now: the analysis, the catalogue, the whole request and its scenarios."""
        a = self.store.get(aid)
        if a is None or a["state"] != "VALIDATED" or a["confirmed"]:
            return None
        rd, scope = self._request_and_scope(a)
        return scope["token"] if scope else self._token(aid, rd, list(rd["scenario_ids"] or self.cat.scenarios))

    def _approved(self, aid: str, approval) -> str:
        """The digest an approval was given for. Raises unless it is of the kind accepted here, for this analysis, as it is now."""
        if self.approves is None or not isinstance(approval, Approval) or approval.kind != self.approves or approval.analysis_id != aid:
            raise NotApprovedError("only the user can confirm this, where ProcessGuard shows it to them; nothing was computed")
        if approval.token != self.pending_token(aid):
            raise ConflictError("the request or its scenarios changed since this was shown; confirm the current scenarios")
        return approval.token

    def confirm(self, aid: str, patch: dict | None = None, scenario_ids=None, approval: Approval | None = None) -> str:
        with self.store.exclusive():
            a = self.store.get(aid)
            if a is None:
                raise KeyError(aid)
            if a["state"] != "VALIDATED" or a["confirmed"]:
                raise ConflictError(f"cannot confirm in state {a['state']}")
            said, digest = {"by": self.approves}, self._approved(aid, approval)
            if patch:
                if scenario_ids is not None:
                    raise RequestValidationError("send a change and a confirmation separately")
                interp, rep = self._patched(a, patch)
                self._store_patched(aid, interp, rep)
                if self._propose(aid) is not None:      # a changed request: its scenarios need a confirmation of their own
                    return "VALIDATED"
            elif self._request_and_scope(a)[1] is not None:
                a, rd, ids = self.check_confirmation(aid, scenario_ids, digest)
                if set(rd["scenario_ids"] or self.cat.scenarios) != set(ids):
                    # the reader and the set shown differ: the request takes the set the user has just confirmed
                    interp, rep = self._patched(a, {"scenario_ids": ids})
                    self._store_patched(aid, interp, rep)
                    rd = json.loads(self.store.get(aid)["request_json"])
                if set(rd["scenario_ids"] or self.cat.scenarios) != set(ids):
                    raise NotConfirmedError("the request does not hold the confirmed scenarios")
                said["scenario_ids"] = ids
            rd = json.loads(self.store.get(aid)["request_json"])
            said["token"] = self._token(aid, rd, list(rd["scenario_ids"] or self.cat.scenarios))
            self._event(aid, CONFIRMED, "orchestrator", {"patched": bool(patch), **said})
            self.store.update_analysis(aid, confirmed=1)
        return self.run(aid)

    def clarify(self, aid: str, answers: dict) -> str:
        a = self.store.get(aid)
        if a is None:
            raise KeyError(aid)
        if a["state"] != "AWAITING_CLARIFICATION":
            raise ConflictError(f"cannot clarify in state {a['state']}")
        interp = json.loads(a["interpreted_json"])
        interp = self.answered(interp, answers, a["text"])
        rep = validate(self.cat, interp, a["text"])
        with self.store.exclusive():        # another answer may have been stored, and even confirmed, while this one was read
            now = self.store.get(aid)
            if (now["state"], now["interpreted_json"]) != (a["state"], a["interpreted_json"]):
                raise ConflictError("another answer was stored first; answer what is asked now")
            self._event(aid, "clarification.answered", "interpreter", {"answers": answers})
            self._after_validation(aid, interp, rep)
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
            text = payload["text"]
            return hold_scenarios(bindings.hold(concentration.hold(clauses.strip(self._llm(aid, "interpret", payload, attempt)), text), text), text)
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
            self._propose(aid)
            if cur != "VALIDATED":
                self._transition(aid, "VALIDATED")

    def _analysis(self, aid: str, emit=None) -> AnalysisResult:
        if aid in self._mem and emit is None:
            return self._mem[aid]
        a = self.store.get(aid)
        # the one place an answer is computed. A finished analysis is only computed again to show it
        if a["state"] not in TERMINAL and self._waits(a):
            raise NotConfirmedError("this request has not been confirmed, so nothing was computed")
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
        # The report is stored first. Then the final state and the bundle's hash become visible in one write, so whoever sees a
        # finished analysis can fetch its bundle, and a crash cannot leave one that is finished but has no hash.
        self.store.update_analysis(aid, final_report_md=final_md)
        self._transition(aid, state, bundle_sha256=sha(self.bundle(aid, state)))
        self._event(aid, "analysis.completed", "orchestrator", {"state": state})

    def parts_kept(self, aid: str, state: str | None = None) -> dict | None:
        """The verified explanation made of the model's sections that passed and the fixed text for the others."""
        if (state or self.store.get(aid)["state"]) != "COMPLETED_FALLBACK":
            return None
        return next((e["payload"] for e in reversed(self.store.events(aid)) if e["type"] == PARTS_KEPT), None)

    def bundle(self, aid: str, state: str | None = None) -> dict:
        """The evidence bundle. `state`: the final state it is about to be stored with (see _finish)."""
        a = self.store.get(aid)
        state = state or a["state"]
        part = self.parts_kept(aid, state)
        return {**({"explanation_parts": part} if part else {}), "analysis_id": aid, "state": state, "request": json.loads(a["request_json"] or "null"),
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
    uploaded = True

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

    def confirm(self, aid, patch=None, scenario_ids=None, approval=None):
        return self._scoped(super().confirm, aid, patch, scenario_ids, approval)

    def check_confirmation(self, aid, scenario_ids, token):
        return self._scoped(super().check_confirmation, aid, scenario_ids, token)

    def check_patch(self, aid, patch):
        return self._scoped(super().check_patch, aid, patch)

    def select_scenarios(self, aid, scenario_ids, token):
        return self._scoped(super().select_scenarios, aid, scenario_ids, token)

    def clarify(self, aid, answers):
        return self._scoped(super().clarify, aid, answers)

    def _analysis(self, aid, emit=None):
        return self._scoped(super()._analysis, aid, emit)

    def bundle(self, aid, state=None):
        b = super().bundle(aid, state)
        b["dataset"] = {"id": self.info.dataset_id, "sha256": self.info.sha256, "format": self.norm.get("format"),
                        "limits_basis": self.info.limits_basis, "body": self.norm,
                        "nature": "uploaded simulation results, not checked by ProcessGuard; not plant data"}
        return b
