"""REST + SSE API v1 (DATA_AND_API_CONTRACTS §4), Python standard library only.

Run locally (binds 127.0.0.1 only; no public deployment in M2):
    PG_DATA_DIR=./data python3.11 -m processguard.server.api --port 8000
"""
from __future__ import annotations

import argparse
import html
import contextlib
import copy
import io
import sys
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .. import approval, dataset_context
from ..clauses import MAX_LIMITS
from .. import sweep as SWEEP
from .. import tools as T
from ..catalog import Catalog
from ..explain import parts_note, tokenize_explanation
from ..providers import PROMPT_VERSIONS, FaultInjectingProvider, MockProvider, prompt_sha256
from ..request import RequestValidationError
from ..interpret import grammar_interpret
from ..validator import validate
from . import oplog
from .orchestrator import CircuitBreaker, ConflictError, Orchestrator, req_to_dict, sha
from .ratelimit import RateLimiter, retry_after_header
from .visitor import (EXAMPLE_SCENARIOS, PUBLIC_EXAMPLES, PublicDemo, csrf_ok, forwarded_proto, public_demo_from_env,
                      scoped_idempotency_key, session_token, token_hash)
from .store import APP_VERSION, TERMINAL, Store

MAX_BODY = 64 * 1024
WEB_DIST = Path(os.environ.get("PG_WEB_DIST", Path(__file__).resolve().parents[2] / "web" / "dist"))
STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                ".png": "image/png", ".ico": "image/x-icon", ".json": "application/json", ".woff2": "font/woff2",
                ".txt": "text/plain", ".map": "application/json"}
TEST_LABEL = "TEST: fault injection"



def render_usd(v: float) -> str:
    """The cost of one answer in US dollars, as the analysis page shows it. Sub-cent amounts keep four decimals so a real
    model call never reads as free (moved from the web app on Dec 21; same output)."""
    if v == 0:
        return "$0.00"
    if v < 0.0001:
        return "under $0.0001"
    return f"${v:.4f}" if v < 0.01 else f"${v:.2f}"

class DatasetGone(LookupError):
    """The uploaded dataset an analysis ran on has been deleted (24 hours after upload)."""


class Busy(RuntimeError):
    pass


class BadRequest(ValueError):
    """A request whose framing or address cannot be used. `status` is the answer."""
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class _Place:
    """One place in the queue, taken before anything is stored (App.reserved)."""
    used = False


def hf_provider_from_env(env=os.environ):
    """M4: PG_LLM_MODE=hf selects the one pinned Hugging Face model. Anything missing -> mock, with the reason.
    Only the presence of HF_TOKEN is checked here; its value is read by the client at call time and never logged."""
    from .. import model_config
    if not model_config.SELECTED:
        return MockProvider(), "huggingface requested, but no model is selected yet (M4 benchmark pending); mock in use"
    if not env.get("HF_TOKEN"):
        return MockProvider(), "huggingface requested, but HF_TOKEN is not set; mock in use"
    from ..budget import DEFAULT_LEDGER, DEPLOYMENT_CAP_ENV, Ledger, parse_deployment_cap
    # Phase 1: fail closed. Paid inference needs an explicit, valid per-deployment cap; otherwise no paid call is
    # possible and the mock is served with the reason (the value itself is never echoed when it is long).
    raw_cap = env.get(DEPLOYMENT_CAP_ENV)
    if raw_cap is None or not raw_cap.strip():
        return MockProvider(), f"huggingface requested, but {DEPLOYMENT_CAP_ENV} is not set; paid calls disabled, mock in use"
    try:
        cap = parse_deployment_cap(raw_cap)
    except ValueError as e:
        return MockProvider(), f"huggingface requested, but {e}; paid calls disabled, mock in use"
    from ..hf_router import HFRouterProvider   # the only network client; imported only in this mode
    # Dec 19: uploaded-data questions reserve against their own caps as well (defaults 1.00 USD in total and 0.05 USD
    # per visitor per 24 hours), so visitors' uploads cannot use up the demo budget
    up_total = parse_deployment_cap(env.get("PG_UPLOAD_CAP_USD") or "1.00")
    up_daily = parse_deployment_cap(env.get("PG_UPLOAD_VISITOR_DAILY_USD") or "0.05")
    ledger = Ledger(env.get("PG_LEDGER_PATH") or DEFAULT_LEDGER, deployment_cap_usd=cap, upload_cap_usd=up_total,
                    upload_visitor_daily_usd=up_daily)
    return HFRouterProvider(model_config.CANDIDATES[model_config.SELECTED], ledger, run_tag="app"), None


def provider_from_env(env=os.environ):
    """PG_FAULT_INJECTION is honoured only when PG_ENV=test (D-26). Example: 'explain:contradiction,ok'.
    PG_LLM_MODE=hf (M4) selects the Hugging Face Router provider; the default stays the offline mock."""
    spec = env.get("PG_FAULT_INJECTION")
    if not spec:
        if env.get("PG_LLM_MODE", "mock") == "hf":
            return hf_provider_from_env(env)
        return MockProvider(), None
    if env.get("PG_ENV") != "test":
        return MockProvider(), "ignored: PG_FAULT_INJECTION requires PG_ENV=test"
    sched = {}
    for part in spec.split(";"):
        stage, _, modes = part.partition(":")
        if not modes:
            stage, modes = "explain", stage
        sched[stage.strip()] = [m.strip() for m in modes.split(",") if m.strip()]
    return FaultInjectingProvider(sched), TEST_LABEL


class App:
    public: PublicDemo | None = None   # public demo mode off unless __init__ is given a PublicDemo
    limiter: RateLimiter | None = None

    def __init__(self, store: Store, catalog: Catalog, provider=None, test_label: str | None = None,
                 max_workers: int = 4, max_queue: int = 20, breaker: CircuitBreaker | None = None,
                 rate_limiter: RateLimiter | None = None, public: PublicDemo | None = None, approval_key: str | None = None):
        self.store, self.cat = store, catalog
        self.approvals = approval.WebApprovals(approval_key)
        # Public demo mode (visitor.py): ownership, HTTPS and CSRF. None = local behaviour, unchanged.
        if public is not None and (not store.public_demo or rate_limiter is None):
            raise ValueError("public demo mode needs a public-demo store and a rate limiter")
        if public is None and store.public_demo:
            raise ValueError("a public-demo store must be served in public demo mode")
        self.public = public
        # Phase 1: per-client rate limiting, separate from the global queue below. None = not limited (direct
        # construction in tests); the server entry point main() builds it from the environment, on by default.
        self.limiter = rate_limiter
        self.orch = Orchestrator(store, catalog, provider, breaker, approves=approval.WEB)
        self.test_label = test_label if test_label == TEST_LABEL else None
        self.provider_note = test_label
        self.pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="analysis")
        self.capacity = max_workers + max_queue
        self.pending = 0
        self._lock = threading.Lock()
        self.started = time.time()
        self._byo: dict = {}           # dataset id -> UploadOrchestrator (public mode; bounded, rebuilt on demand)
        if store.public_demo:
            self.store.dataset_expire(self.DATASETS_TOTAL)
            self._fail_unfinished_uploads()
        self.resumed = self.orch.resume_incomplete()  # restart recovery
        if public is not None and public.examples:
            self.seed_public_examples()

    # ------------------------------------------------------------------ bring your own runs (Dec 19)
    DATASETS_PER_VISITOR = 3
    DATASETS_TOTAL = 200
    DATASET_TTL_S = 24 * 3600   # an uploaded dataset is deleted after 24 hours (sooner if the session ends first)

    def _fail_unfinished_uploads(self):
        """Analyses of uploaded data are not resumed after a restart (the built-in orchestrator must never run them):
        each one still in progress ends FAILED with code RESTARTED; the visitor can ask again."""
        for (aid,) in self.store.q("SELECT id FROM analyses WHERE dataset_id IS NOT NULL"):
            cur = self.store.get(aid)["state"]
            if cur in TERMINAL:
                continue
            self.store.update_analysis(aid, state="FAILED", error_json=json.dumps(
                {"code": "RESTARTED", "message": "the demo restarted while this question was running; please ask again"}))
            self.store.append_event(aid, "state.changed", "orchestrator", {"from": cur, "to": "FAILED"})

    def upload_dataset(self, raw: bytes, owner: str, client: str) -> dict:
        """Validate, hash and store one visitor's dataset. Raises upload.UploadError (code, message) on any problem."""
        from .. import upload
        norm, digest = upload.load(raw)
        self.store.dataset_expire(self.DATASETS_TOTAL - 1)
        if len(self.store.dataset_list(owner)) >= self.DATASETS_PER_VISITOR:
            raise upload.UploadError("TOO_MANY_DATASETS", f"at most {self.DATASETS_PER_VISITOR} uploaded datasets per "
                                     "visitor at a time; each is deleted 24 hours after upload")
        ds_id = "ds_" + uuid.uuid4().hex[:16]
        self.store.dataset_insert(ds_id, owner, hashlib.sha256(client.encode()).hexdigest(), digest,
                                  json.dumps(norm, sort_keys=True, separators=(",", ":")),
                                  min(self.DATASET_TTL_S, self.public.ttl_s))
        return self.dataset_summary(ds_id)

    def dataset_summary(self, ds_id: str) -> dict | None:
        row = self.store.dataset_get(ds_id)
        if row is None:
            return None
        norm = json.loads(row["body"])
        return {"id": ds_id, "sha256": row["sha256"], "created_at": row["created_at"], "size_bytes": row["size_bytes"],
                "format": norm["format"], "scenarios": norm["scenarios"],
                "configs": [c["key"] for c in norm["configs"]], "metrics": sorted(norm["units"]),
                "limits_basis": norm["limits_basis"], "effluent_limits_g_m3": norm["effluent_limits_g_m3"],
                "simulation_only": True, "expires_at": row["expires_at"],
                "notice": "Your uploaded simulation results, not checked by ProcessGuard. Simulation only, not plant "
                          "data; not for operating a real plant."}

    def dataset_owned(self, ds_id, owner) -> bool:
        row = self.store.dataset_get(ds_id) if isinstance(ds_id, str) else None
        return row is not None and owner is not None and row["owner_hash"] == owner

    def orch_for_dataset(self, ds_id: str):
        """The UploadOrchestrator for one stored dataset, built on first use. Its provider is a copy of the demo's
        with run_tag 'upload:<client hash>', so its model calls count against the separate upload caps."""
        hit = self._byo.get(ds_id)
        if hit is not None:
            return hit
        from .. import upload
        from .orchestrator import UploadOrchestrator
        row = self.store.dataset_get(ds_id)
        if row is None:
            raise DatasetGone(ds_id)
        norm = json.loads(row["body"])
        cat, info, ids = upload.build_catalog(norm, ds_id, row["sha256"])
        provider = copy.copy(self.orch.provider)
        if hasattr(provider, "run_tag"):
            provider.run_tag = "upload:" + row["client_hash"][:16]
        orch = UploadOrchestrator(self.store, cat, provider, self.orch.breaker, info, ids, norm, approves=approval.WEB)
        with self._lock:
            if len(self._byo) >= 64:
                self._byo.pop(next(iter(self._byo)))
            self._byo[ds_id] = orch
        return orch

    def orch_for(self, a: dict):
        """The orchestrator that owns an analysis: the built-in one, or the one for its uploaded dataset."""
        ds = a.get("dataset_id")
        return self.orch if not ds else self.orch_for_dataset(ds)

    # ------------------------------------------------------------------ public demo ownership
    def readable(self, a: dict, owner: str | None) -> bool:
        if self.public is None:
            return True
        return a.get("public_example") == 1 or (owner is not None and a.get("owner_hash") == owner)

    def writable(self, a: dict, owner: str | None) -> bool:
        if self.public is None:
            return True
        return owner is not None and a.get("owner_hash") == owner and a.get("public_example") != 1

    def seed_public_examples(self) -> list[str]:
        """Create the read-only examples once, with the deterministic mock (no spend), and mark them public."""
        orch = Orchestrator(self.store, self.cat, MockProvider(), approves=approval.AUTHOR)
        out = []
        for text in PUBLIC_EXAMPLES:
            if self.store.q("SELECT 1 FROM analyses WHERE public_example=1 AND text=?", (text,)):
                continue
            aid = orch.create(text, None, False, None, None, no_cache=True)
            orch.run(aid)
            scope = orch.scope(aid)
            if scope is not None and tuple(scope["included"]) == EXAMPLE_SCENARIOS.get(text):
                orch.confirm(aid, None, scope["included"], approval.Approval(approval.AUTHOR, aid, scope["token"]))
            self.store.mark_public_example(aid)
            out.append(aid)
        return out

    def claim_start(self, aid: str) -> bool:
        """True once per analysis: a replayed request with the same idempotency key, arriving before the first run has
        left RECEIVED, must not start a second run of the same analysis (Dec 21: two runs raced to VALIDATED)."""
        with self._lock:
            started = self.__dict__.setdefault("_started", set())
            if aid in started:
                return False
            if len(started) > 100_000:
                started.clear()
            started.add(aid)
            return True

    @contextlib.contextmanager
    def reserved(self):
        """A place in the queue for a new analysis. It is taken BEFORE the analysis is stored: a request that is refused as busy leaves
        nothing behind that a restart would run (Dec 24, audit). Given back when it was not used."""
        with self._lock:
            if self.pending >= self.capacity:
                raise Busy()
            self.pending += 1
        place = _Place()
        try:
            yield place
        finally:
            if not place.used:
                with self._lock:
                    self.pending -= 1

    def submit(self, fn, *args, place: _Place | None = None):
        with self._lock:
            if place is not None and not place.used:
                place.used = True       # its count is now this job's
            elif self.pending >= self.capacity:
                raise Busy()
            else:
                self.pending += 1
            jobs = self.__dict__.setdefault("_jobs", {})
            aid = next((x for x in args if isinstance(x, str) and x.startswith("an_")), None)
            jobs[aid] = jobs.get(aid, 0) + 1

        def over():
            with self._lock:
                self.pending -= 1
                jobs[aid] -= 1
                if not jobs[aid]:
                    del jobs[aid]

        def run():
            try:
                fn(*args)
            except Exception as e:  # noqa: BLE001 - nobody reads the future, so it would be lost
                oplog.record("job", e, aid=aid)
                raise
            finally:
                over()
        try:
            return self.pool.submit(run)
        except BaseException:
            over()
            raise

    HISTORY_KEEP, HISTORY_EVERY = 5_000, 100

    def trim_history(self) -> int:
        """Public demo only: the store keeps the newest analyses, not every one ever asked. A local store is never trimmed: it is the
        user's own record. The first call and then every hundredth looks."""
        if self.public is None:
            return 0
        with self._lock:
            self._created = getattr(self, "_created", -1) + 1
            if self._created % self.HISTORY_EVERY:
                return 0
            busy = set(self.__dict__.get("_jobs", {}))
        try:
            return self.store.trim_analyses(self.HISTORY_KEEP, busy)
        except Exception as e:  # noqa: BLE001 - housekeeping: the question it follows is stored and running
            oplog.record("trim", e)
            return 0

    def working(self, aid: str) -> bool:
        """True while a job for this analysis is queued or running, also before it has written anything."""
        with self._lock:
            return aid in self.__dict__.get("_jobs", {})

    def model_usage(self, aid: str) -> dict:
        """M4: which source produced each stage's output, from the event order. The last producer wins:
        'real_model' (identity verified), 'real_model_unverified' (response lacked identity metadata), 'mock', or
        'deterministic_fallback' (grammar interpreter; withheld explanation). A stage answered by the mock or by a
        fallback is never labelled as the real model. A cached real-model answer carries no fresh route evidence and
        is therefore labelled 'real_model_unverified'."""
        calls = self.store.llm_calls(aid)
        actor = {"interpret": "interpreter", "explain": "explainer"}
        out = {}
        for stage in ("interpret", "explain"):
            last, reason = None, None
            for e in self.store.events(aid):
                pl = e["payload"]
                if e["type"] == "llm.call.completed" and pl.get("stage") == stage:
                    if pl.get("provider") in ("mock", "fault_injection"):
                        src = "mock"
                    elif (pl.get("route") or {}).get("verified") is True:
                        src = "real_model"            # exact model AND provider identity confirmed by the response
                    else:
                        src = "real_model_unverified"  # kept for diagnostics, never counted as a verified result
                    last = (src, pl.get("provider"), pl.get("model"))
                elif e["type"] == "fallback.used" and e["stage"] == actor[stage]:
                    last, reason = ("deterministic_fallback", None, None), pl.get("reason")
            sc = [c for c in calls if c["stage"] == stage]
            out[stage] = {"source": last[0] if last else "not_called", "provider": last[1] if last else None,
                          "model": last[2] if last else None, "fallback_reason": reason,
                          "providers_called": sorted({c["provider"] for c in sc}),
                          "calls_ok": len([c for c in sc if c["status"] in ("ok", "cached")]),
                          "calls_failed": len([c for c in sc if c["status"] == "failed"]),
                          "attempt_errors": len([c for c in sc if c["status"] == "error"]),
                          "failure_codes": sorted({c["error_code"] for c in sc if c.get("error_code")})}
        return out

    def usage(self, aid: str) -> dict:
        """Provider calls, tokens, latency and cost for one analysis, from the recorded calls.

        Every request that was started counts, also the ones whose reply was refused (Dec 22: three refused replies were
        shown as "$0.00"). `cost_usd` is the estimate for the calls whose token count the provider reported, at the pinned
        model's catalogue price; the other calls are counted in `cost_unknown_calls` and never taken as free. Mock and
        fallback work makes no provider call. This is an estimate, not the provider's bill."""
        from .. import model_config
        local = ("mock", "fault_injection")
        calls = [c for c in self.store.llm_calls(aid) if c["status"] in ("ok", "failed", "error") and c["provider"] not in local]
        events = [e for e in self.store.events(aid) if e["payload"].get("provider") not in local]
        started = [e for e in events if e["type"] == "llm.call.started"]
        told = [e["payload"].get("usage") for e in events if e["type"] == "llm.call.failed"]
        refused = [c for c in calls if c["status"] != "ok"]
        # a refused call of an earlier version has no usage note: its zeros mean "not recorded"
        note = {c["id"]: (told[i] if i < len(told) else None) or "unknown" for i, c in enumerate(refused)}
        cost, unknown, unsent, t_in, t_out = 0.0, 0, 0, 0, 0
        for c in calls:
            if note.get(c["id"]) == "not_sent":
                unsent += 1
                continue
            spec = next((s for s in model_config.CANDIDATES.values() if c["model"] in (s.model, s.pinned_id)), None)
            if note.get(c["id"]) == "unknown" or c["input_tokens"] is None or c["output_tokens"] is None:
                unknown += 1
                continue
            t_in, t_out = t_in + int(c["input_tokens"]), t_out + int(c["output_tokens"])
            if spec is None:
                unknown += 1        # tokens known, price not
            else:
                cost += spec.catalogue_price.cost(int(c["input_tokens"]), int(c["output_tokens"]))
        interrupted = max(0, len(started) - len(calls))     # sent, then the process stopped: nothing is known
        unknown += interrupted
        known = len(calls) + interrupted - unsent - unknown
        answered = [c for c in refused if c["error_code"] in ("LLM_SCHEMA_INVALID", "LLM_PROVIDER_MISMATCH")]
        rendered = render_usd(cost) if not unknown else \
            (f"at least {render_usd(cost)}; " if known else "") + f"unverified for {unknown} call{'s' if unknown > 1 else ''}"
        return {"model_calls": len(calls) + interrupted, "accepted_calls": len(calls) - len(refused),
                "rejected_calls": len(answered), "failed_calls": len(refused) - len(answered) + interrupted, "unsent_calls": unsent,
                "retries": sum(1 for e in started if (e["payload"].get("try") or 1) > 1),
                "repeat_attempts": len({(c["stage"], c["attempt"]) for c in calls if c["attempt"] > 1}),
                "cached_replies": sum(1 for c in self.store.llm_calls(aid) if c["status"] == "cached" and c["provider"] not in local),
                "explanations_refused_by_verifier": sum(1 for e in self.store.events(aid) if e["type"] == "verify.failed"),
                "max_provider_calls": min((e["payload"]["max_provider_calls"] for e in events
                                           if e["type"] == "controls.provider_call_limit"), default=None),
                "input_tokens": t_in, "output_tokens": t_out,
                "model_latency_ms": round(sum(float(c["latency_ms"] or 0) for c in calls), 1),
                "cost_usd": round(cost, 6), "cost_known": unknown == 0, "cost_unknown_calls": unknown,
                # Dec 21: shown as given; the web app formats no number itself (its "Source rules" test)
                "rendered_cost": rendered,
                "rendered_tokens": f"{t_in + t_out:,}" + (f" reported, {unknown} call{'s' if unknown > 1 else ''} without a count" if unknown else "")}

    def waits_for_user(self, a: dict) -> bool:
        if a["state"] != "VALIDATED" or a["confirmed"]:
            return False
        try:
            return bool(a["review_before_run"]) or self.orch_for(a).scope(a["id"]) is not None
        except DatasetGone:
            return True         # nothing can run any more

    def waiting_scope(self, a: dict) -> dict | None:
        """The scenario set this analysis waits for, if it does."""
        if a["state"] != "VALIDATED" or a["confirmed"]:
            return None
        try:
            return self.orch_for(a).scope(a["id"])
        except DatasetGone:
            return None

    def pending_token(self, aid: str) -> str | None:
        """The digest of what waits for the user (see Orchestrator.pending_token), or None."""
        a = self.store.get(aid)
        try:
            return self.orch_for(a).pending_token(aid) if a is not None else None
        except DatasetGone:
            return None

    def summary(self, aid: str, session: str | None = None) -> dict | None:
        """`session`: the browser session that asks. Only it gets a token to confirm with, and the token works only there."""
        a = self.store.get(aid)
        if a is None:
            return None
        interp = json.loads(a["interpreted_json"]) if a["interpreted_json"] else None
        ver = json.loads(a["verification_json"]) if a["verification_json"] else None
        scope, digest = self.waiting_scope(a), self.pending_token(aid) if session else None
        token = self.approvals.token(session, aid, digest) if digest else None
        if scope is not None:
            scope = {**scope, "token": token}
        return {"id": aid, "created_at": a["created_at"], "state": a["state"], "mode": a["mode"],
                "provider": a["provider"], "model": a["model"], "cached": False, "parent_analysis_id": a["parent_id"],
                "review_before_run": bool(a["review_before_run"]), "confirmed": bool(a["confirmed"]),
                "confirm_token": token,      # None: this caller cannot confirm, or nothing waits
                "sign_in_required": self.public is None and session is None and self.waits_for_user(a),
                "scenario_scope": scope,     # the scenario set to confirm before anything runs, while one is waiting
                "interpreted": interp, "clarifications": (interp or {}).get("clarifications", []),
                "validator": json.loads(a["validator_json"]) if a["validator_json"] else None,
                "request": json.loads(a["request_json"]) if a["request_json"] else None,
                "outcome": json.loads(a["outcome_json"]) if a["outcome_json"] else None,
                "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"],
                                 "checks": [{"rule": c["rule"], "status": c["status"], "failures": len(c["failures"])}
                                            for c in ver["checks"]],
                                 "placeholders_checked": ver.get("placeholders_checked"),
                                 "assertions_checked": ver.get("assertions_checked")} if ver else None,
                "text": a["text"], "form": json.loads(a["form_json"]) if a["form_json"] else None,
                "updated_at": a["updated_at"], "explain_attempt": a["explain_attempt"],
                "error": json.loads(a["error_json"]) if a["error_json"] else None,
                "catalog_sha256": a["catalog_sha256"], "bundle_sha256": a["bundle_sha256"],
                "prompt_versions": json.loads(a["prompt_versions_json"]),
                "model_usage": self.model_usage(aid), "usage": self.usage(aid),
                "events_url": f"/api/analyses/{aid}/events", "test_label": self.test_label,
                **({"public_example": a.get("public_example") == 1} if self.public is not None else {}),
                **({"dataset": {"id": a["dataset_id"], "sha256": a["catalog_sha256"], "uploaded": True,
                                "simulation_only": True}} if a.get("dataset_id") else {})}


# A request has this long to arrive: a caller that sends nothing, or a byte now and then, must not hold a thread (Dec 24, audit)
READ_IDLE_S, READ_TOTAL_S, WRITE_TIMEOUT_S = 20.0, 60.0, 30.0
MAX_CONNECTIONS = 256       # at once, event streams included; each has a thread


class _Pieces(io.BufferedIOBase):
    """Writes to a connection in small pieces. The time limit is for each piece: sendall counts it for everything it is given, which cut off
    a slow line in the middle of a large file."""
    PIECE = 16_384

    def __init__(self, sock):
        self._sock = sock

    def writable(self):
        return True

    def write(self, data) -> int:
        with memoryview(data) as view:
            for i in range(0, view.nbytes, self.PIECE):
                self._sock.sendall(view[i:i + self.PIECE])
            return view.nbytes

    def fileno(self):
        return self._sock.fileno()


class _Timed(io.RawIOBase):
    """Reads from a connection, at most `idle` seconds for the next bytes and `total` seconds for all of them."""
    def __init__(self, sock, idle: float, total: float):
        super().__init__()
        self._conn, self._idle, self._end = sock, idle, time.monotonic() + total

    def readable(self):
        return True

    def readinto(self, b):
        left = self._end - time.monotonic()
        if left <= 0:
            raise TimeoutError("the request took too long to arrive")
        before = self._conn.gettimeout()
        self._conn.settimeout(min(self._idle, left))
        try:
            return self._conn.recv_into(b)
        finally:
            self._conn.settimeout(before)


def _no_constant(name: str):
    raise ValueError(f"{name} is not JSON")


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ProcessGuard/" + APP_VERSION

        def log_message(self, fmt, *args):  # quiet; the event log is the audit trail, oplog.py records what goes wrong
            pass

        # ---------------------------------------------------------------- reading a request (Dec 24, audit)
        def setup(self):
            super().setup()
            self.rid = oplog.request_id()
            self.connection.settimeout(WRITE_TIMEOUT_S)
            self.wfile = _Pieces(self.connection)
            self.rfile.close()
            self.rfile = io.BufferedReader(_Timed(self.connection, READ_IDLE_S, READ_TOTAL_S))

        def _length(self) -> int:
            """The size of the body. Refused when it is missing its size, says two sizes or says something that is not one."""
            if self.headers.get("Transfer-Encoding"):
                raise BadRequest(411, "send the body with a Content-Length")
            said = {v.strip() for v in self.headers.get_all("Content-Length") or ["0"]}
            n = said.pop()
            if said or not re.fullmatch(r"[0-9]{1,12}", n):
                raise BadRequest(400, "bad Content-Length")
            return int(n)

        def _read(self, n: int) -> bytes:
            raw = self.rfile.read(n) if n else b""
            if len(raw) != n:
                raise BadRequest(400, "the body is shorter than its Content-Length")
            return raw

        def _forwarded(self, name: str) -> str | None:
            """Every line of a forwarded header, in order: a proxy may add its own line after one the caller sent."""
            return ", ".join(self.headers.get_all(name) or ()) or None

        def _failed(self, e: BaseException, category: str = "http"):
            """An unexpected error: recorded with a request id, and answered with that id instead of the error's own words."""
            if isinstance(e, (ConnectionError, TimeoutError)):      # the caller went away or stopped reading; there is no one to answer
                self.close_connection = True
                return None
            found = re.search(r"an_[0-9a-f]{16}", self.path)
            oplog.record(category, e, rid=self.rid, aid=found.group(0) if found else None, status=500, method=self.command, route=oplog.route(self.path))
            return self._err(500, "INTERNAL", f"something went wrong on the server; reference {self.rid}")

        # ---------------------------------------------------------------- helpers
        def _send(self, code: int, body, ctype="application/json", headers=None):
            data = body if isinstance(body, bytes) else (
                json.dumps(body, default=str).encode() if ctype == "application/json" else body.encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Request-ID", self.rid)
            if app.test_label:
                self.send_header("X-ProcessGuard-Test", "fault-injection")
            if app.public is not None and "Cache-Control" not in (headers or {}):
                self.send_header("Cache-Control", "no-store")   # visitor data must not sit in shared caches
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _err(self, code, error, message=""):
            self._send(code, {"error": error, "message": message})

        # ---------------------------------------------------------------- public demo: HTTPS, CSRF, sessions
        def _insecure(self, p: str) -> bool:
            """True (and 403 sent) when public mode is on and the request did not arrive over HTTPS."""
            if app.public is None or p == "/healthz":
                return False
            if forwarded_proto(self._forwarded("X-Forwarded-Proto"), app.limiter.hops) == "https":
                return False
            self._err(403, "HTTPS_REQUIRED", "this demo is served over HTTPS only")
            return True

        def _owner(self) -> str | None:
            """The visitor's owner hash from a valid, unexpired session cookie; None otherwise (public mode only)."""
            if app.public is None:
                return None
            tok = session_token(self.headers.get("Cookie"))
            if tok is None:
                return None
            h = token_hash(tok)
            return h if app.store.session_valid(h) else None

        def _approver(self) -> str | None:
            """The browser session that may confirm: the visitor's own in the public demo, a signed-in one locally."""
            return self._owner() if app.public is not None else app.approvals.session(self.headers.get(approval.HEADER))

        def _ensure_owner(self) -> tuple[str, dict]:
            """An owner for a new analysis: the current session, or a new one (with the Set-Cookie header)."""
            owner = self._owner()
            if owner is not None:
                return owner, {}
            tok, h = app.public.new_token()
            app.store.session_create(h, app.public.ttl_s)
            return h, {"Set-Cookie": app.public.set_cookie(tok)}

        def end_headers(self):
            # No other page may show this one in a frame: hidden there, it could be given a person's click on Confirm. The
            # public demo may be shown by the site that hosts it; its session cookie is not sent in a cross-site frame.
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'" if app.public is None
                             else "frame-ancestors 'self' https://huggingface.co")
            # Dec 24 (audit): answers are what their type says, never guessed; other sites learn the origin, not the address of an
            # analysis; the page asks for no device. X-Frame-Options is left out on purpose: it cannot name the host and would shut it out
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
            super().end_headers()

        def _from_own_page(self) -> bool:
            return approval.same_site(self.headers.get("Origin"), self.headers.get("Host"), self.headers.get("Sec-Fetch-Site"))

        def _client(self) -> str:
            return app.limiter.client_id(self.client_address[0], self._forwarded("X-Forwarded-For"))

        def _rate_limited(self, cls: str) -> bool:
            """Phase 1: True (and a 429 RATE_LIMITED with Retry-After already sent) when this client is over its
            limit for this class of request. Distinct from the queue's 429 BUDGET_EXCEEDED."""
            if app.limiter is None:
                return False
            wait = app.limiter.check(self._client(), cls)
            if wait is None:
                return False
            self._send(429, {"error": "RATE_LIMITED", "message": f"too many {cls} requests from this client; "
                             f"retry in {retry_after_header(wait)} s"}, headers={"Retry-After": retry_after_header(wait)})
            return True

        def _body(self):
            n = self._length()
            if n > MAX_BODY:
                raise OverflowError()
            return json.loads(self._read(n) or b"{}", parse_constant=_no_constant)

        @staticmethod
        def _number(raw: str, kind, name: str):
            try:
                v = kind(raw)
            except (ValueError, OverflowError):
                raise BadRequest(400, f"{name} must be a number") from None
            if v != v or v in (float("inf"), float("-inf")):        # "nan" would never reach the end of the stream
                raise BadRequest(400, f"{name} must be a number")
            return v

        def _static(self, path: str):
            """Serve the built frontend (web/dist). Unknown routes fall back to index.html (single-page app)."""
            root = WEB_DIST.resolve()
            if not (root / "index.html").exists():
                return self._err(404, "NOT_FOUND", "frontend not built (run: cd web && npm run build)")
            f = (root / path.lstrip("/")).resolve()
            if root not in f.parents and f != root:
                return self._err(404, "NOT_FOUND", path)
            if not f.is_file():
                # Only the app's own routes fall back to the SPA; anything else stays a real 404.
                if not re.fullmatch(r"/|/history|/tour|/upload|/a/an_[0-9a-f]{16}", path.split("?")[0]):
                    return self._err(404, "NOT_FOUND", path)
                f = root / "index.html"
            ctype = STATIC_TYPES.get(f.suffix, "application/octet-stream")
            cache = "no-cache" if f.name == "index.html" else "public, max-age=31536000, immutable"
            return self._send(200, f.read_bytes(), ctype, {"Cache-Control": cache})

        # ---------------------------------------------------------------- GET
        def do_GET(self):
            u = urlparse(self.path)
            qs = parse_qs(u.query)
            p = u.path.rstrip("/") or "/"
            if self._insecure(p):
                return
            if p == "/mcp":
                return self._send(405, {"error": "METHOD_NOT_ALLOWED", "message": "MCP: POST one JSON-RPC message"},
                                  headers={"Allow": "POST"})
            if not (p.startswith("/api") or p == "/healthz"):
                return self._static(u.path)
            if p != "/healthz" and self._rate_limited("read"):
                return
            try:
                if p == "/healthz":
                    br = app.orch.breaker.state()
                    return self._send(200, {
                        "status": "ok", "build": oplog.BUILD, "catalog": {"content_sha256": app.cat.content_sha256, "verified": True,
                                                    "version": app.cat.raw["catalog_version"]},
                        "model_mode": "mock" if br["open"] or app.orch.provider.name == "mock" else "provider",
                        "provider": app.orch.provider.name, "circuit_breaker": br,
                        # M5: the configured model id, so the UI never has to assume one (no token, no network)
                        "model": getattr(app.orch.provider, "model", None),
                        "persistence": app.store.persistence, "schema_versions": app.store.schema_versions(),
                        "journal_mode": app.store.journal_mode, "test_label": app.test_label,
                        "provider_note": app.provider_note, "rate_limit": app.limiter is not None,
                        "public_demo": app.public is not None})
                if p == "/api/version":
                    return self._send(200, {"app_version": APP_VERSION, "build": oplog.BUILD, "catalog_version": app.cat.raw["catalog_version"],
                                            "catalog_content_sha256": app.cat.content_sha256,
                                            "prompt_versions": {k: {"version": v, "sha256": prompt_sha256(k)}
                                                                for k, v in PROMPT_VERSIONS.items()},
                                            "schema_versions": app.store.schema_versions()})
                if p == "/api/metrics":
                    calls = app.store.q("SELECT stage, status, COUNT(*) FROM llm_calls GROUP BY stage, status")
                    return self._send(200, {"analyses_by_state": app.store.count_by_state(), "pending": app.pending,
                                            "capacity": app.capacity,
                                            "llm_calls": [{"stage": a, "status": b, "count": c} for a, b, c in calls],
                                            "uptime_s": round(time.time() - app.started, 1)})
                if p == "/api/catalog":
                    out = T.list_supported_scenarios(app.cat).output
                    return self._send(200, {**out, "content_sha256": app.cat.content_sha256,
                                            "limitations": app.cat.limitations,
                                            "evaluation_window": app.cat.evaluation_window})
                if p == "/api/catalog/values":
                    cid = (qs.get("config_id") or ["ref_1min"])[0]
                    if cid not in app.cat.configs:
                        return self._err(400, "VALIDATION_FAILED", f"unknown config_id {cid}")
                    vals = {}
                    for s in app.cat.scenarios:
                        vals[s] = {}
                        for m in T.METRICS:
                            cv = app.cat.value(s, cid, m)
                            vals[s][m] = {"value": cv.value, "json_paths": list(cv.json_paths)}
                    return self._send(200, {"config_id": cid, "values": vals,
                                            "provenance": {s: app.cat.provenance(s, cid) for s in app.cat.scenarios}})
                if p == "/api/sweep":   # read-only: the pipeline never reads the sweep (processguard/sweep.py)
                    return self._send(200, SWEEP.load())
                if p == "/api/datasets":   # your own uploaded datasets (public demo only)
                    if app.public is None:
                        return self._err(404, "NOT_FOUND", p)
                    owner = self._owner()
                    app.store.dataset_expire(app.DATASETS_TOTAL)
                    rows = app.store.dataset_list(owner) if owner else []
                    return self._send(200, {"datasets": [app.dataset_summary(r["id"]) for r in rows]})
                m = re.fullmatch(r"/api/datasets/(ds_[0-9a-f]{16})", p)
                if m:
                    if app.public is None or not app.dataset_owned(m.group(1), self._owner()):
                        return self._err(404, "NOT_FOUND", p)   # not yours: identical to a missing dataset
                    return self._send(200, app.dataset_summary(m.group(1)))
                if p == "/api/analyses":
                    ids = [i for i in (qs.get("ids") or [""])[0].split(",") if i][:100]
                    if not ids and qs.get("recent"):
                        n = max(1, min(100, self._number((qs.get("recent") or ["20"])[0] or "20", int, "recent")))
                        if app.public is None:
                            ids = [r[0] for r in app.store.q("SELECT id FROM analyses ORDER BY created_at DESC, rowid DESC LIMIT ?", (n,))]
                        else:   # only this visitor's analyses, then the read-only public examples
                            owner = self._owner()
                            ids = (app.store.recent_owned(owner, n) if owner else []) + app.store.public_examples()
                    if app.public is not None:
                        owner = self._owner()
                        ids = [i for i in ids if (r := app.store.get(i)) is not None and app.readable(r, owner)]
                    return self._send(200, {"analyses": [s for s in (app.summary(i) for i in ids) if s]})
                m = re.fullmatch(r"/api/analyses/(an_[0-9a-f]{16})(?:/(events|claims|trace|report|bundle|sweep))?", p)
                if not m:
                    return self._err(404, "NOT_FOUND", p)
                aid, sub = m.group(1), m.group(2)
                a = app.store.get(aid)
                if a is None or not app.readable(a, self._owner()):   # not yours: identical to a missing analysis
                    return self._err(404, "NOT_FOUND", aid)
                if sub is None:
                    may = app.public is None or app.writable(a, self._owner())
                    return self._send(200, app.summary(aid, self._approver() if may else None))
                if sub == "claims":
                    return self._send(200, {"analysis_id": aid, "claims": app.store.claims(aid)})
                if sub == "trace":
                    calls = app.store.llm_calls(aid)
                    for c in calls:
                        for k in ("request_text", "response_text"):
                            if c[k] and len(c[k]) > 65536:
                                c[k] = c[k][:65536] + "…[truncated]"
                    return self._send(200, {"analysis_id": aid, "events": app.store.events(aid),
                                            "tool_results": app.store.tool_results(aid), "llm_calls": calls,
                                            "test_label": app.test_label})
                if sub in ("report", "bundle", "sweep") and a["state"] not in TERMINAL:
                    return self._err(409, "NOT_READY", f"analysis is {a['state']}")
                if sub == "report":
                    fmt = (qs.get("format") or ["md"])[0]
                    md = a["final_report_md"]
                    if app.test_label:
                        md = f"> {TEST_LABEL}\n\n" + md
                    if fmt == "md":
                        return self._send(200, md, "text/markdown")
                    if fmt == "html":
                        return self._send(200, "<!DOCTYPE html><html><head><meta charset='utf-8'><title>ProcessGuard "
                                          f"report</title></head><body><pre>{html.escape(md)}</pre></body></html>",
                                          "text/html")
                    if fmt == "json":
                        tokens = None
                        if a["state"] == "COMPLETED" and a["explanation_json"]:
                            res = app.orch_for(a)._analysis(aid)
                            tokens = tokenize_explanation(json.loads(a["explanation_json"]),
                                                          {c.claim_id: c for c in res.claims}, res.outcome.headline)
                        part = app.orch_for(a).parts_kept(aid)
                        if part:
                            res = app.orch_for(a)._analysis(aid)
                            part = {"kept": part["kept"], "provenance": part.get("provenance"),
                                    "note": parts_note(part["provenance"]) if part.get("provenance") else None,
                                    "sections": tokenize_explanation(
                                part["explanation"], {c.claim_id: c for c in res.claims}, res.outcome.headline)}
                        return self._send(200, {**app.summary(aid), "claims": app.store.claims(aid),
                                                "explanation": json.loads(a["explanation_json"] or "null"),
                                                "explanation_tokens": tokens, "explanation_parts": part,
                                                "deterministic_report_md": a["deterministic_report_md"],
                                                "final_report_md": md})
                    return self._err(400, "VALIDATION_FAILED", "format must be md, html or json")
                if sub == "sweep" and a.get("dataset_id"):
                    return self._err(409, "NOT_AVAILABLE", "the 21-level sweep covers the built-in runs only")
                if sub == "sweep" and set((json.loads(a["request_json"] or "null") or {}).get("scenario_ids")
                                          or app.cat.scenarios) != set(app.cat.scenarios):
                    # the sweep ranks every level, also those of the runs this answer leaves out
                    return self._send(200, {"analysis_id": aid, "status": "nothing_to_screen", "message":
                        "This answer covers only the scenarios you confirmed, so the 21-level sweep is not screened for it."})
                if sub == "sweep":   # this analysis's limits and goal screened against the 21-level sweep, in code
                    req = json.loads(a["request_json"] or "null") or {}
                    return self._send(200, {"analysis_id": aid, **SWEEP.screen_file(
                        app.cat, req, json.loads(a["outcome_json"] or "null"))})
                if sub == "bundle":
                    if a["state"] == "FAILED":      # it never had one; any other state without a matching hash is an error
                        return self._err(409, "NOT_AVAILABLE", "this analysis failed, so it has no evidence bundle")
                    b = app.orch_for(a).bundle(aid)
                    h = sha(b)
                    if h != a["bundle_sha256"]:
                        return self._err(500, "INTERNAL", "bundle hash mismatch")
                    return self._send(200, b, headers={"X-Bundle-SHA256": h})
                if sub == "events":
                    last = self._number(self.headers.get("Last-Event-ID") or (qs.get("after") or ["0"])[0], int, "after")
                    if not 0 <= last < 2 ** 53:
                        raise BadRequest(400, "after must be the number of an event")
                    tmo = self._number((qs.get("timeout") or ["60"])[0], float, "timeout")
                    if app.limiter is None:
                        return self._sse(aid, last, tmo)
                    client = self._client()
                    if not app.limiter.open_stream(client):
                        return self._send(429, {"error": "RATE_LIMITED", "message": "too many open event streams "
                                                "from this client; close one and retry"}, headers={"Retry-After": "5"})
                    try:
                        return self._sse(aid, last, tmo)
                    finally:
                        app.limiter.close_stream(client)
            except DatasetGone:   # an uploaded dataset that was deleted (24 hours after upload)
                return self._err(410, "DATASET_EXPIRED", "the uploaded file for this analysis was deleted 24 hours "
                                                        "after upload; the answer above is kept")
            except BadRequest as e:
                return self._err(e.status, "VALIDATION_FAILED", str(e))
            except Exception as e:  # noqa: BLE001
                return self._failed(e)

        def _sse(self, aid, last, timeout_s):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            deadline, keep = time.time() + min(timeout_s, 300), time.time()
            while True:
                # asked before the state is read: an accepted answer is still queued when the page reconnects, and the state
                # then says "waiting for you" (Dec 22)
                working = app.working(aid)
                evs = app.store.events(aid, last)
                for e in evs:
                    self.wfile.write(f"id: {e['seq']}\nevent: {e['type']}\ndata: {json.dumps(e, default=str)}\n\n".encode())
                    last = e["seq"]
                self.wfile.flush()
                a = app.store.get(aid)
                idle = a["state"] in TERMINAL or a["state"] == "AWAITING_CLARIFICATION" or \
                    app.waits_for_user(a)
                if idle and not working and not app.store.events(aid, last):
                    self.wfile.write(f"event: stream.end\ndata: {json.dumps({'state': a['state']})}\n\n".encode())
                    self.wfile.flush()
                    return
                if time.time() > deadline:
                    return
                if time.time() - keep > 15:
                    self.wfile.write(b": keep-alive\n\n")
                    keep = time.time()
                time.sleep(0.05)

        # ---------------------------------------------------------------- POST
        def do_POST(self):
            p = urlparse(self.path).path.rstrip("/")
            if self._insecure(p):
                return
            if p == "/api/datasets":
                return self._upload()
            try:
                body = self._body()
            except OverflowError:
                return self._err(413, "VALIDATION_FAILED", "body too large")
            except BadRequest as e:
                return self._err(e.status, "VALIDATION_FAILED", str(e))
            except TimeoutError:
                self.close_connection = True
                return self._err(408, "TIMEOUT", "the request did not arrive in time")
            except (ValueError, RecursionError):
                return self._err(400, "VALIDATION_FAILED", "body is not valid JSON")
            if p == "/mcp":
                return self._mcp(body)
            if app.public is not None and not csrf_ok(app.public, self.headers.get("Origin"),
                                                      self.headers.get("Sec-Fetch-Site")):
                return self._err(403, "CSRF_REJECTED", "cross-origin or origin-less request refused")
            # Phase 1: preview is cheap and deterministic; every other API POST starts or resumes an analysis.
            if p.startswith("/api") and self._rate_limited("preview" if p == "/api/interpret/preview" else "work"):
                return
            try:
                if p == "/api/interpret/preview":
                    # Live "what I understood" preview: deterministic grammar + validator only. Nothing is stored,
                    # no tool runs, no model call. The confirmed run re-interprets through the orchestrator.
                    text = body.get("text") if isinstance(body, dict) else None
                    if not isinstance(text, str):
                        return self._err(400, "VALIDATION_FAILED", "text (string) is required")
                    if len(text) > 2000:
                        return self._err(413, "VALIDATION_FAILED", "text exceeds 2000 characters")
                    ds = body.get("dataset_id")
                    if ds is not None and (app.public is None or not app.dataset_owned(ds, self._owner())):
                        return self._err(404, "NOT_FOUND", "dataset not found")
                    orch = app.orch_for({"dataset_id": ds})
                    scope = (dataset_context.use(orch.info, orch.ids) if ds else contextlib.nullcontext())
                    with scope:
                        interp = grammar_interpret(text)
                        rep = validate(orch.cat, interp, text)
                        out = {"interpreted": interp, "validator": rep.to_dict(),
                               "request": req_to_dict(rep.request) if rep.request else None, "grammar": "mock grammar v2",
                               "scenario_scope": orch.preview_scope(text, interp, rep.request)}
                    return self._send(200, out)
                if p == "/api/analyses":
                    if not isinstance(body, dict) or not isinstance(body.get("text", None), str):
                        return self._err(400, "VALIDATION_FAILED", "text (string) is required")
                    if len(body["text"]) > 2000:
                        return self._err(413, "VALIDATION_FAILED", "text exceeds 2000 characters")
                    idem, parent, cookie = self.headers.get("Idempotency-Key"), body.get("parent_analysis_id"), {}
                    ds = body.get("dataset_id")
                    if ds is not None and app.public is None:
                        return self._err(404, "NOT_FOUND", "uploaded datasets are available in the public demo only")
                    if app.public is not None:
                        owner, cookie = self._ensure_owner()
                        if ds is not None and not app.dataset_owned(ds, owner):
                            return self._err(404, "NOT_FOUND", "dataset not found")
                        idem = scoped_idempotency_key(owner, f"{idem}:{ds}" if ds else idem) if idem else None
                        pa = app.store.get(parent) if isinstance(parent, str) else None
                        parent = parent if pa is not None and app.readable(pa, owner) and \
                            pa.get("dataset_id") == ds else None
                    if isinstance(body.get("form"), dict) and isinstance(body["form"].get("constraints"), list) \
                            and len(body["form"]["constraints"]) > MAX_LIMITS:
                        return self._err(400, "VALIDATION_FAILED", f"at most {MAX_LIMITS} limits in one request")
                    cap = body.get("max_provider_calls")    # for controlled tests: it can only lower what is allowed
                    if cap is not None and (type(cap) is not int or not 0 <= cap <= 99):
                        return self._err(400, "VALIDATION_FAILED", "max_provider_calls must be a whole number from 0 to 99")
                    orch = app.orch_for({"dataset_id": ds})
                    # a repeated request (same idempotency key) needs no place: it is answered with the analysis it already has
                    known = app.store.find_by("idempotency_key", idem) if idem else None
                    with contextlib.nullcontext() if known else app.reserved() as place:
                        aid = orch.create(body["text"], body.get("form"), bool(body.get("review_before_run", True)),
                                          idem, parent, max_provider_calls=cap)
                        if app.public is not None:
                            app.store.claim_owner(aid, owner)
                            if not app.writable(app.store.get(aid), owner):   # defensive: never hand out another's id
                                return self._err(409, "CONFLICT", "idempotency key already used")
                        if place is not None and app.store.get(aid)["state"] == "RECEIVED" and app.claim_start(aid):
                            app.submit(orch.run, aid, place=place)
                    app.trim_history()
                    return self._send(202, {"id": aid, "state": app.store.get(aid)["state"],
                                            "events_url": f"/api/analyses/{aid}/events"}, headers=cookie)
                if p == "/api/approver":    # local sign-in with the code printed where the server was started
                    if app.public is not None:
                        return self._err(404, "NOT_FOUND", p)
                    if not self._from_own_page():
                        return self._err(403, "CSRF_REJECTED", "sign in from the ProcessGuard page")
                    value = app.approvals.sign_in(body.get("key") if isinstance(body, dict) else None)
                    if value is None:
                        return self._err(403, "WRONG_KEY", "this is not the code printed where ProcessGuard was started")
                    return self._send(200, {"signed_in": True, "session": value}, headers={"Cache-Control": "no-store"})
                m = re.fullmatch(r"/api/analyses/(an_[0-9a-f]{16})/(confirm|clarify|rerun|scenarios)", p)
                if not m:
                    return self._err(404, "NOT_FOUND", p)
                aid, action = m.groups()
                a = app.store.get(aid)
                owner = self._owner()
                if a is None or not app.readable(a, owner):           # not yours: identical to a missing analysis
                    return self._err(404, "NOT_FOUND", aid)
                if action == "rerun":   # a rerun is a NEW analysis owned by the requester (public examples too)
                    cookie = {}
                    if app.public is not None:
                        owner, cookie = self._ensure_owner()
                    if a.get("dataset_id") and not app.dataset_owned(a["dataset_id"], owner):
                        return self._err(410, "DATASET_EXPIRED", "the uploaded dataset for this analysis is gone")
                    orch = app.orch_for(a)
                    with app.reserved() as place:
                        new = orch.create(a["text"], json.loads(a["form_json"]) if a["form_json"] else None,
                                          bool(a["review_before_run"]), None, aid, no_cache=True,
                                          max_provider_calls=app.orch.provider_calls(aid)[1])
                        if app.public is not None:
                            app.store.claim_owner(new, owner)
                        app.submit(orch.run, new, place=place)
                    app.trim_history()
                    return self._send(202, {"id": new, "state": "RECEIVED", "parent_analysis_id": aid,
                                            "events_url": f"/api/analyses/{new}/events"}, headers=cookie)
                if not app.writable(a, owner):    # readable but not writable: a public example
                    return self._err(403, "READ_ONLY", "public examples are read-only; rerun creates your own copy")
                if action in ("confirm", "clarify", "scenarios") and not isinstance(body, dict):
                    return self._err(400, "VALIDATION_FAILED", "body must be a JSON object")
                if action in ("confirm", "scenarios"):
                    # who decides is the browser session, never a field of the request; the MCP endpoint has none
                    session = self._approver()
                    if app.public is None and not self._from_own_page():
                        return self._err(403, "CSRF_REJECTED", "confirm on the ProcessGuard page")
                    if session is None:
                        return self._err(401, "SIGN_IN_REQUIRED", "only a person signed in on the ProcessGuard page can confirm")
                    if a["state"] != "VALIDATED" or a["confirmed"]:
                        return self._err(409, "CONFLICT", f"cannot confirm in state {a['state']}")
                    orch, digest = app.orch_for(a), app.pending_token(aid)
                    if not isinstance(body.get("token"), str) or not body["token"]:
                        return self._err(400, "VALIDATION_FAILED", "the token shown with the request is required")
                    ok = app.approvals.approve(session, aid, digest, body["token"]) if digest else None
                    if ok is None:
                        return self._err(409, "CONFLICT", "this is not the confirmation of what is shown now; nothing was computed")
                if action == "confirm":
                    patch, ids = body.get("patch"), body.get("scenario_ids")
                    if patch:
                        if not isinstance(patch, dict) or ids is not None:
                            return self._err(400, "VALIDATION_FAILED", "patch must be an object, sent without a set of scenarios")
                        orch.check_patch(aid, patch)
                    elif orch.scope(aid) is not None:       # checked here to answer at once, and again when it is stored
                        orch.check_confirmation(aid, ids, digest)
                    app.submit(self._safe, orch.confirm, aid, patch, ids, ok)
                    return self._send(202, {"id": aid, "state": "VALIDATED", "confirmed": not patch})
                if action == "scenarios":       # another set of scenarios: shown again, never run from here
                    scope = orch.select_scenarios(aid, body.get("scenario_ids"), digest)
                    scope = {**scope, "token": app.approvals.token(session, aid, scope["token"])}
                    return self._send(200, {"id": aid, "state": "VALIDATED", "confirmed": False, "scenario_scope": scope})
                if action == "clarify":
                    if a["state"] != "AWAITING_CLARIFICATION":
                        return self._err(409, "CONFLICT", f"cannot clarify in state {a['state']}")
                    answers = body.get("answers")
                    if not isinstance(answers, dict):
                        return self._err(400, "VALIDATION_FAILED", "answers (object) is required")
                    orch = app.orch_for(a)
                    scope = dataset_context.use(orch.info, orch.ids) if a.get("dataset_id") else contextlib.nullcontext()
                    try:
                        interp = json.loads(a["interpreted_json"])
                        with scope:
                            orch.answered(interp, answers, a["text"])  # validate answers synchronously
                    except RequestValidationError as e:
                        return self._err(400, "VALIDATION_FAILED", str(e))
                    app.submit(self._safe, orch.clarify, aid, answers)
                    return self._send(202, {"id": aid, "state": "AWAITING_CLARIFICATION", "answered": True})
            except Busy:
                return self._err(429, "BUDGET_EXCEEDED", "too many analyses in progress; retry later")
            except DatasetGone:
                return self._err(410, "DATASET_EXPIRED", "the uploaded file was deleted 24 hours after upload; "
                                                        "upload it again to ask more")
            except ConflictError as e:
                return self._err(409, "CONFLICT", str(e))
            except ValueError as e:
                return self._err(413 if "TOO_LONG" in str(e) else 400, "VALIDATION_FAILED", str(e))
            except Exception as e:  # noqa: BLE001
                return self._failed(e)

        def _upload(self):
            """POST /api/datasets: the raw body is one dataset in the documented format (docs/IMPORT_FORMAT.md). It is
            parsed strictly, validated, normalized and hashed before anything is stored; nothing from it reaches a
            model prompt. Public demo only, same-origin only, rate limited as work."""
            from .. import upload
            if app.public is None:
                return self._err(404, "NOT_FOUND", "/api/datasets")
            if not csrf_ok(app.public, self.headers.get("Origin"), self.headers.get("Sec-Fetch-Site")):
                return self._err(403, "CSRF_REJECTED", "cross-origin or origin-less request refused")
            if self._rate_limited("work"):
                return
            try:
                n = self._length()
            except BadRequest as e:
                return self._err(e.status, "VALIDATION_FAILED", str(e))
            if n <= 0:
                return self._send(422, {"error": "UPLOAD_REJECTED", "code": "EMPTY", "message": "the file is empty"})
            if n > upload.MAX_BYTES:
                return self._send(413, {"error": "UPLOAD_REJECTED", "code": "TOO_LARGE",
                                        "message": f"the file is larger than {upload.MAX_BYTES // 1024} KB"})
            try:
                raw = self._read(n)
            except BadRequest as e:
                return self._err(e.status, "VALIDATION_FAILED", str(e))
            except TimeoutError:
                self.close_connection = True
                return self._err(408, "TIMEOUT", "the file did not arrive in time")
            owner, cookie = self._ensure_owner()
            try:
                out = app.upload_dataset(raw, owner, self._client())
            except upload.UploadError as e:
                return self._send(422, {"error": "UPLOAD_REJECTED", "code": e.code, "message": e.message},
                                  headers=cookie)
            except Exception as e:  # noqa: BLE001
                return self._failed(e, "upload")
            return self._send(201, out, headers=cookie)

        def _mcp(self, body):
            """Model Context Protocol (mcp.py). No cookies are read or set, so CSRF does not apply; a browser Origin
            must still be this deployment's own. Rate limited like any other work request."""
            from . import mcp
            if not mcp.origin_allowed(app, self.headers.get("Origin")):
                return self._err(403, "ORIGIN_REJECTED", "MCP requests from this origin are refused")
            asks = isinstance(body, dict) and body.get("method") == "tools/call" and \
                isinstance(body.get("params"), dict) and body["params"].get("name") == "ask_processguard"
            if self._rate_limited("work" if asks else "read"):   # only an analysis counts as work
                return
            try:
                code, out = mcp.handle(app, body)
            except Exception as e:  # noqa: BLE001
                oplog.record("mcp", e, rid=self.rid, method="POST", route="/mcp")
                return self._send(200, mcp._rpc_error(body.get("id") if isinstance(body, dict) else None, -32603,
                                                      f"internal error; reference {self.rid}"))
            if out is None:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self._send(code, out)

        @staticmethod
        def _safe(fn, *args):
            try:
                fn(*args)
            except (ConflictError, RequestValidationError):
                pass

    return Handler


class _Server(ThreadingHTTPServer):
    # Listen backlog. Python's default of 5 lets macOS reset a burst of new connections (Linux queues them); the
    # kernel caps the value at its own limit (somaxconn).
    request_queue_size = 64

    def __init__(self, *a, **kw):
        self._places = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*a, **kw)

    def process_request(self, request, client_address):
        if not self._places.acquire(blocking=False):
            self.shutdown_request(request)      # over the limit: closed at once, no thread is started
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._places.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._places.release()

    def handle_error(self, request, client_address):
        """The default prints the whole traceback with the caller's address."""
        e = sys.exc_info()[1]
        if not isinstance(e, (ConnectionError, TimeoutError)):
            oplog.record("connection", e)


def serve(app: App, host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    srv = _Server((host, port), make_handler(app))
    srv.daemon_threads = True
    return srv


CONTAINER_MARKERS = ("/.dockerenv", "/run/.containerenv")   # Docker, Podman


def in_container(env=os.environ) -> bool:
    """True inside a Docker or Podman container, or a Hugging Face Space (its runtime sets SPACE_ID and creates no
    marker file). Used only to decide whether PG_BIND_HOST may leave loopback."""
    return any(Path(m).exists() for m in CONTAINER_MARKERS) or bool(env.get("SPACE_ID", "").strip())


def bind_host() -> str:
    """Loopback by default. PG_BIND_HOST is honoured only inside a container, where the container network is private
    and docker-compose publishes the port on the host's 127.0.0.1 only (or, on a Hugging Face Space, the Space's own
    HTTPS proxy is the only way in)."""
    want = os.environ.get("PG_BIND_HOST", "127.0.0.1")
    if want != "127.0.0.1" and not in_container():
        print(f"PG_BIND_HOST={want!r} ignored outside a container; binding 127.0.0.1", flush=True)
        return "127.0.0.1"
    return want


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    provider, label = provider_from_env()
    limiter = RateLimiter.from_env(os.environ)   # Phase 1: on by default; an invalid setting stops the server
    public = public_demo_from_env(os.environ, limiter, label)   # None unless PG_PUBLIC_DEMO=1; fails closed
    app = App(Store(public_demo=public is not None), Catalog.load(), provider, label, rate_limiter=limiter,
              public=public, approval_key=os.environ.get(approval.KEY_ENV) or None)
    host = bind_host()
    srv = serve(app, host, a.port)
    print(f"ProcessGuard API on http://{host}:{a.port} persistence={app.store.persistence['mode']}"
          + f" rate_limit={'on' if limiter else 'off'}"
          + (f" public_demo={public.origin}" if public else "") + (f" [{label}]" if label else ""), flush=True)
    if public is None:
        print(f"To confirm analyses, open http://127.0.0.1:{a.port}/#approve={app.approvals.key}\n"
              f"or enter this code on the page when it asks: {app.approvals.key}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
