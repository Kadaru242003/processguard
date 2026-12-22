"""M4: the single real model provider, Hugging Face Inference Providers through the Router (OpenAI-compatible).

Imported only when PG_LLM_MODE=hf. This is the only module in the package that opens a network connection.

One call of `generate_structured` is one physical HTTP attempt. Retries, backoff and the circuit breaker stay in
the orchestrator's `_llm` layer, so every attempt passes through here and gets its own budget reservation.

Per attempt:
1. Refuse if the provider is halted (credits exhausted), the token is absent, or the input is too large.
2. Reserve the worst-case cost (input bytes as an upper bound on input tokens, plus max_tokens) in the ledger.
   If that would cross the spendable limit, the request is not sent.
3. POST with an explicit timeout, the provider-pinned model id ("model:provider"), temperature 0, bounded
   max_tokens and a strict json_schema response_format.
4. Settle the ledger with the returned token usage (or the worst case when usage is unknown, e.g. a timeout).
5. Check the returned model and provider metadata against the pin; a mismatch is an error, never accepted.
The token is read from the environment at call time and is never logged, stored or returned.
"""
from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import re
import urllib.request

from .budget import BudgetExceeded, Ledger
from .llm_contract import (EXPLAIN_SCHEMA, INTERPRET_SCHEMA, ContractError, adapt_interpretation,  # noqa: F401
                           explain_schema, interpret_schema,
                           explanation_from_model)
from .model_config import (MAX_INPUT_CHARS, MAX_OUTPUT_TOKENS, REQUEST_TEXT_MAX_CHARS, ModelSpec,
                           returned_model_matches, returned_provider_matches)
from .providers import LLMError

ROUTER_URL = "https://router.huggingface.co/v1/chat/completions"
PROMPT_VERSIONS = {"interpret": "interpret.m4.v1", "explain": "explain.m4.v2"}
SCHEMAS = {"interpret": ("ProcessGuardInterpretation", INTERPRET_SCHEMA),
           "explain": ("ProcessGuardExplanation", EXPLAIN_SCHEMA)}
PROVIDER_HEADERS = ("x-inference-provider", "x-hf-inference-provider")
# Since Nov 16, 2026 the Hugging Face router sends language-model calls through OpenRouter, and the provider header
# names that routing layer ("openrouter"), not the host that served the call. The ":provider" suffix still pins the
# host. For such responses the serving host is read from the JSON body's "provider" field (OpenRouter's own field);
# when the body names none, the provider stays unconfirmed (never counted as verified), and any other host is a
# hard mismatch, exactly as before.
ROUTER_LAYERS = frozenset({"openrouter"})
_SAFE_HEADER = re.compile(r"^x-(?!.*(auth|cookie|token|key|secret|session|signature))[a-z0-9-]{1,60}$")


def serving_provider(headers: dict, resp) -> tuple[str | None, str | None]:
    """(serving provider as reported, routing layer or None). See ROUTER_LAYERS."""
    hdr = next((headers[h] for h in PROVIDER_HEADERS if headers.get(h)), None)
    if isinstance(hdr, str) and hdr.strip().lower() in ROUTER_LAYERS:
        bp = resp.get("provider") if isinstance(resp, dict) else None
        return (bp if isinstance(bp, str) and bp.strip() else None), hdr.strip().lower()
    return hdr, None


def route_debug(headers: dict, resp) -> dict:
    """Non-secret identity evidence for diagnostics: x- header values (no auth, cookie, token, key or session
    headers), the body's top-level keys and its model/provider fields, each cut to 80 characters."""
    hs = {k.lower(): str(v)[:80] for k, v in (headers or {}).items() if _SAFE_HEADER.match(k.lower())}
    body = resp if isinstance(resp, dict) else {}
    return {"headers": hs, "body_keys": sorted(body)[:30], "body_model": str(body.get("model"))[:80],
            "body_provider": str(body.get("provider"))[:80]}
MESSAGE_OVERHEAD_TOKENS = 64


class NotSentError(OSError):
    """The request provably never reached the server: name resolution failed or the connection was refused."""


def urllib_transport(url: str, headers: dict, body: bytes, timeout_s: float):
    """Returns (status, headers_lowercase, body_bytes).

    Raises NotSentError only when the failure happened before any byte could reach the server (DNS failure,
    connection refused). Every other failure (timeout, reset, TLS or protocol error) is raised as is and treated
    as "the request may have been processed"."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b""
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.gaierror, ConnectionRefusedError)):
            raise NotSentError(type(e.reason).__name__) from None
        if isinstance(e.reason, (TimeoutError, socket.timeout)):
            raise TimeoutError() from None
        raise OSError(type(e.reason).__name__) from None


def valid_usage(u) -> dict | None:
    """Usage block with nonnegative integer token counts (bools refused), else None (charged at worst case)."""
    if not isinstance(u, dict):
        return None
    keys = ("prompt_tokens", "completion_tokens")
    if not all(isinstance(u.get(k), int) and not isinstance(u.get(k), bool) and u[k] >= 0 for k in keys):
        return None
    out = {k: u[k] for k in keys}
    rt = (u.get("completion_tokens_details") or {}).get("reasoning_tokens") if isinstance(
        u.get("completion_tokens_details"), dict) else None
    if isinstance(rt, int) and not isinstance(rt, bool) and rt >= 0:
        out["completion_tokens_details"] = {"reasoning_tokens": rt}
    return out


class HFRouterProvider:
    name = "huggingface"
    prompt_versions = PROMPT_VERSIONS
    backoff_s = 1.0              # used by the orchestrator between its own retries

    def __init__(self, spec: ModelSpec, ledger: Ledger, run_tag: str = "app", transport=urllib_transport,
                 token_env: str = "HF_TOKEN", clock=time.perf_counter):
        self.spec, self.ledger, self.run_tag = spec, ledger, run_tag
        self.transport, self.token_env, self.clock = transport, token_env, clock
        self.model = spec.pinned_id
        self.halted: str | None = None
        self.last_route_debug: dict | None = None

    # ------------------------------------------------------------------ message building (minimum information)
    def user_message(self, stage: str, payload: dict) -> str:
        if stage == "interpret":
            text = payload["text"]
            if len(text) > REQUEST_TEXT_MAX_CHARS:
                raise LLMError("LLM_INPUT_TOO_LARGE", f"request text over {REQUEST_TEXT_MAX_CHARS} characters", sent=False)
            cat = payload["catalog"]
            msg = {"request_text": text,
                   "metrics": [{"id": m["id"], "label": m["label"], "unit": m["unit"]} for m in cat["metrics"]],
                   "scenarios": [s["id"] for s in cat["scenarios"]], "configurations": cat["configs"],
                   "validator_errors": payload.get("validator_errors", [])}
        elif stage == "explain":
            msg = {k: payload[k] for k in ("outcome", "request", "claims", "verifier_errors")}
        else:
            raise LLMError("LLM_SCHEMA_INVALID", f"unknown stage {stage}", sent=False)
        out = json.dumps(msg, sort_keys=True, ensure_ascii=False)
        if len(out) > MAX_INPUT_CHARS:
            raise LLMError("LLM_INPUT_TOO_LARGE", f"stage input over {MAX_INPUT_CHARS} characters", sent=False)
        return out

    def request_body(self, stage: str, system: str, user: str) -> dict:
        name, schema = SCHEMAS[stage]
        schema = {"interpret": interpret_schema, "explain": explain_schema}[stage]()  # per dataset (Dec 19)
        return {"model": self.spec.pinned_id, "stream": False, "temperature": 0, "seed": 0,
                "max_tokens": MAX_OUTPUT_TOKENS[stage], "reasoning_effort": "none",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema",
                                    "json_schema": {"name": name, "strict": True, "schema": schema}}}

    def worst_case_usd(self, body_bytes: bytes, stage: str) -> float:
        # A token is never shorter than one byte of UTF-8, so the byte length bounds the input token count.
        return self.spec.budget_price.cost(len(body_bytes) + MESSAGE_OVERHEAD_TOKENS, MAX_OUTPUT_TOKENS[stage])

    # ------------------------------------------------------------------ one physical attempt
    def generate_structured(self, stage, system, messages, json_schema=None, timeout_s=30, temperature=0) -> dict:
        if self.halted:
            raise LLMError("LLM_CREDITS_EXHAUSTED", self.halted, sent=False)
        token = os.environ.get(self.token_env, "")
        if not token:
            raise LLMError("LLM_AUTH_MISSING", f"{self.token_env} is not set", sent=False)
        payload = json.loads(messages[-1]["content"])
        body = json.dumps(self.request_body(stage, system, self.user_message(stage, payload))).encode()
        try:
            rid = self.ledger.reserve(self.run_tag, stage, self.spec.model, self.spec.provider,
                                      self.worst_case_usd(body, stage))
        except BudgetExceeded as e:
            raise LLMError("BUDGET_EXCEEDED", str(e), sent=False) from None
        reserved = self.worst_case_usd(body, stage)
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"}
        t0 = self.clock()

        def settle(outcome, cost, basis, status=None, usage=None, rmodel=None, rprov=None):
            u = usage or {}
            self.ledger.settle(rid, input_tokens=u.get("prompt_tokens"), output_tokens=u.get("completion_tokens"),
                               reasoning_tokens=(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                               cost_usd=cost, cost_basis=basis, latency_ms=round((self.clock() - t0) * 1000, 1),
                               outcome=outcome, http_status=status, returned_model=rmodel, returned_provider=rprov)

        try:
            status, rh, raw = self.transport(ROUTER_URL, headers, body, timeout_s)
        except TimeoutError:
            settle("timeout", reserved, "worst_case_unknown_usage")   # the provider may have billed: assume it did
            raise LLMError("LLM_TIMEOUT", f"no response within {timeout_s} s") from None
        except NotSentError as e:
            settle("not_sent", 0.0, "not_sent")                      # reliable evidence: nothing reached the server
            raise LLMError("LLM_UNAVAILABLE", f"not sent: {e}", sent=False) from None
        except OSError as e:
            settle("transport_error", reserved, "worst_case_unknown_usage")   # possibly processed: charge worst case
            raise LLMError("LLM_UNAVAILABLE", type(e).__name__) from None
        finally:
            del headers, token

        if status != 200:
            # No HTTP status is treated as free: the Router's billing for 4xx (including 429) has not been confirmed
            # by documented evidence, so every received error response keeps its worst-case reservation (M4 review
            # P0-C). Only a request that provably never left (NotSentError) is settled at 0.
            settle(f"http_{status}", reserved, "worst_case_http_status", status)
            ra = rh.get("retry-after")
            ra_s = float(ra) if ra and ra.replace(".", "", 1).isdigit() else None
            if status == 429:
                raise LLMError("LLM_RATE_LIMITED", "HTTP 429", ra_s)
            if status == 402:
                self.halted = "HTTP 402 from the router: credit balance exhausted or not applied; paid calls halted"
                raise LLMError("LLM_CREDITS_EXHAUSTED", self.halted)
            if status in (401, 403):
                raise LLMError("LLM_AUTH", f"HTTP {status}")
            if status >= 500:
                raise LLMError("LLM_UNAVAILABLE", f"HTTP {status}", ra_s)
            raise LLMError("LLM_BAD_REQUEST", f"HTTP {status}: {raw[:200].decode('utf-8', 'replace')}")

        try:
            resp = json.loads(raw)
            if not isinstance(resp, dict):
                raise ValueError("envelope is not an object")
        except ValueError:
            settle("malformed_envelope", reserved, "worst_case_no_usage", status)
            raise LLMError("LLM_SCHEMA_INVALID", "response envelope is not JSON") from None
        usage = valid_usage(resp.get("usage"))
        rmodel = resp.get("model") if isinstance(resp, dict) and isinstance(resp.get("model"), str) else None
        rprov, layer = serving_provider(rh, resp)
        self.last_route_debug = route_debug(rh, resp)
        if usage:
            cost = self.spec.budget_price.cost(usage["prompt_tokens"], usage["completion_tokens"])
            # The reported usage is charged even if it exceeds the reservation (the provider ignored max_tokens or
            # the byte bound): that spend is real. The basis records it, and later reservations see the higher total.
            basis = "usage" if cost <= reserved else "usage_over_reservation"
        else:
            cost, basis = reserved, "worst_case_invalid_or_missing_usage"
        settle("ok", cost, basis, status, usage, rmodel, rprov)

        content = None
        try:
            try:
                choice = resp["choices"][0]
                content = choice["message"]["content"]
            except (KeyError, IndexError, TypeError):
                choice = None
            route = self.verify_route(rmodel, rprov, layer)
            if choice is None:
                raise LLMError("LLM_SCHEMA_INVALID", "no message content")
            if choice.get("finish_reason") == "length":
                raise LLMError("LLM_SCHEMA_INVALID", "output truncated at max_tokens")
            if not isinstance(content, str) or not content.strip():
                raise LLMError("LLM_SCHEMA_INVALID", "empty message content")
        except LLMError as e:       # refused, but answered and charged: the record keeps the reply and its usage
            e.raw_text = content if isinstance(content, str) else None
            e.input_tokens, e.output_tokens = (usage or {}).get("prompt_tokens"), (usage or {}).get("completion_tokens")
            raise
        return {"raw_text": content, "input_tokens": (usage or {}).get("prompt_tokens", 0),
                "output_tokens": (usage or {}).get("completion_tokens", 0), "cost_usd": cost, "cost_basis": basis,
                "route": route}

    def verify_route(self, returned_model: str | None, returned_provider: str | None,
                     router_layer: str | None = None) -> dict:
        """Exact identity check. A named model or provider that differs from the pin is a hard failure.
        Only an exact match of BOTH counts as verified: the model must equal the pinned model id or the pinned
        "model:provider" id (model_config.returned_model_matches: ASCII only, case and surrounding whitespace
        ignored; OpenRouter's exact slug for this model counts only when router_layer is "openrouter"), and the
        serving provider must equal
        the pinned provider. Absent metadata is not an error but leaves the response unverified: it is kept for
        diagnostics and labelled 'real_model_unverified', never counted as a verified model result."""
        prov_ok = model_ok = False
        if returned_provider is not None:
            if not returned_provider_matches(self.spec, returned_provider):
                raise LLMError("LLM_PROVIDER_MISMATCH", f"router answered from provider {returned_provider!r}")
            prov_ok = True
        if returned_model is not None:
            if not returned_model_matches(self.spec, returned_model, router_layer):
                raise LLMError("LLM_PROVIDER_MISMATCH", f"router answered with model {returned_model!r}")
            model_ok = True
        return {"pinned": self.spec.pinned_id, "returned_model": returned_model, "returned_provider": returned_provider,
                "model_verified": model_ok, "provider_verified": prov_ok, "verified": model_ok and prov_ok,
                "router_layer": router_layer}

    # ------------------------------------------------------------------ deterministic post-processing
    def adapt(self, stage: str, obj, payload: dict):
        try:
            if stage == "interpret":
                return adapt_interpretation(obj, payload["text"], f"huggingface {self.spec.pinned_id}")
            return explanation_from_model(obj)
        except ContractError as e:
            raise LLMError("LLM_SCHEMA_INVALID", str(e)[:300]) from None
