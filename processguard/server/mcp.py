"""MCP endpoint: lets other agents (Claude Code, Claude Desktop, any MCP client) call ProcessGuard as a tool.

Model Context Protocol, Streamable HTTP transport, JSON responses only (no server-initiated messages, no sessions).
POST /mcp takes one JSON-RPC 2.0 message. Python standard library only.

Tools
  list_scenarios    what was simulated: scenarios, configurations, metrics, limits. No analysis is created.
  ask_processguard  runs one full analysis (interpret, validate, compute, explain, verify) and returns the verified
                    answer with every number's source. Same pipeline, limits and spending cap as the web app.
  get_analysis      the present state of a question asked here, for example after a person has confirmed it.

Confirmation
  A question that names or narrows scenarios stops before anything is computed. This endpoint shows what waits and has no way
  to confirm or change it: only a signed-in browser session can (approval.py), and no token is ever returned here.

Safety
  - No cookies and no visitor session: each call is its own analysis. In public demo mode each analysis gets a fresh,
    random owner that is never handed out, so no visitor can read another caller's analysis and MCP callers cannot
    read visitors' analyses. That is also why the CSRF check (which protects cookie sessions) does not apply here.
  - A browser Origin header, when present, must be the demo's own origin (public mode) or a loopback origin
    (local), which blocks DNS-rebinding and cross-site calls from web pages.
  - Rate limits, the analysis queue and the model spending cap are the web app's own; nothing is added or bypassed.
"""
from __future__ import annotations

import json
import re
import secrets
import time
from urllib.parse import urlparse

from .. import clauses
from .. import tools as T
from ..metrics import METRICS
from ..scenario_set import reading
from .store import TERMINAL
from .visitor import token_hash

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "processguard", "title": "ProcessGuard", "version": "1.0"}
WAIT_S = 120.0
MAX_CLAIMS = 80

INSTRUCTIONS = (
    "ProcessGuard screens stored BSM2 wastewater aeration simulations. Ask it plain-language questions about the "
    "simulated aeration scenarios (energy, effluent quality, ammonia and nitrogen limit violations, costs). Every "
    "number in its answer is traced to a stored simulation value; quote its numbers as given and keep the claim ids. "
    "It never runs the simulator, interpolates between scenarios or optimizes, and it refuses questions about real "
    "plants, permits or safety. Research prototype, simulation only."
)

TOOLS = [
    {
        "name": "list_scenarios",
        "title": "List the simulated scenarios",
        "description": "Returns the aeration scenarios, simulation configurations and metrics ProcessGuard can "
                       "answer about, with the limits of the evidence. Call this first to see what was simulated.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
    {
        "name": "ask_processguard",
        "title": "Ask a verified question",
        "description": "Answers one plain-language question about the simulated aeration scenarios, for example "
                       "'Which scenario uses the least aeration energy while keeping ammonia violations under 30 "
                       "days?'. The outcome is computed by code and the explanation is checked number by number "
                       "against stored simulation values before it is returned. Returns the outcome, the verified "
                       "report and every number's source (file, JSON path, SHA-256). If the question is ambiguous it "
                       "returns the clarifying questions instead; ask again with the missing detail. If it names "
                       "or narrows scenarios, nothing is computed until a person confirms them in the web app; that cannot "
                       "be done from here.",
        "inputSchema": {
            "type": "object",
            "properties": {"question": {"type": "string", "minLength": 1, "maxLength": 2000,
                                        "description": "The question, in plain language."}},
            "required": ["question"], "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "idempotentHint": False, "openWorldHint": False},
    },
    {
        "name": "get_analysis",
        "title": "Read a question asked here",
        "description": "Returns the present state of a question asked with ask_processguard: still waiting for a person to "
                       "confirm it, or the verified answer. It changes nothing and cannot confirm anything.",
        "inputSchema": {"type": "object", "properties": {"analysis_id": {"type": "string"}},
                        "required": ["analysis_id"], "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
    },
]


def origin_allowed(app, origin: str | None) -> bool:
    """No Origin header: a non-browser client, allowed. Otherwise only this deployment's own origin."""
    if origin is None:
        return True
    if app.public is not None:
        return origin == app.public.origin
    host = urlparse(origin).hostname or ""
    return host in ("127.0.0.1", "localhost", "::1")


def _rpc_error(mid, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def _result(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _tool_text(text: str, structured: dict | None = None, is_error: bool = False) -> dict:
    out = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if structured is not None:
        out["structuredContent"] = structured
    return out


def _compact_claim(c: dict) -> dict:
    keep = ("claim_id", "type", "scenario_id", "metric_id", "value", "rendered", "unit", "config_id",
            "source_file", "source_sha256", "json_paths")
    return {k: c.get(k) for k in keep if c.get(k) is not None}


def _list_scenarios(app) -> dict:
    out = T.list_supported_scenarios(app.cat).output
    data = {**out, "catalog_sha256": app.cat.content_sha256, "limitations": app.cat.limitations,
            "evaluation_window": app.cat.evaluation_window}
    lines = ["Simulated scenarios:"]
    lines += [f"- {s.get('id', '')}: {s.get('label', '')}, KLa {s.get('kla')}" for s in out["scenarios"]]
    lines += ["Configurations: " + ", ".join(c.get("id", "") for c in out["configs"]),
              "Metrics: " + ", ".join(f"{m['id']} ({m['unit']})" for m in out["metrics"]),
              out["statement"]]
    return _tool_text("\n".join(lines), data)


def _ask(app, question) -> dict:
    if not isinstance(question, str) or not question.strip():
        return _tool_text("question (a non-empty string) is required", is_error=True)
    if len(question) > 2000:
        return _tool_text("question exceeds 2000 characters", is_error=True)
    with app.reserved() as place:       # raises Busy when the queue is full (caller maps it to a tool error), before anything is stored
        aid = app.orch.create(question, None, False, None, None, no_cache=True)
        if app.public is not None:
            app.store.claim_owner(aid, token_hash(secrets.token_urlsafe(32)))   # fresh owner, never handed out
        asked = app.__dict__.setdefault("_mcp_asked", {})
        while len(asked) >= 10_000:
            asked.pop(next(iter(asked)), None)
        asked[aid] = True
        app.submit(app.orch.run, aid, place=place)
    app.trim_history()
    return _answer(app, aid)


def _get(app, args: dict) -> dict:
    """The present state of a question asked here. Only analyses this endpoint created can be named."""
    aid = args.get("analysis_id")
    if not isinstance(aid, str) or aid not in app.__dict__.get("_mcp_asked", {}) or app.store.get(aid) is None:
        return _tool_text("no question asked here has this analysis_id; ask the question again", is_error=True)
    return _answer(app, aid)


_STATISTICS = {"viol_days": "total time in violation", "viol_events": "number of separate violations", "viol_pct": "share of time in violation",
               "fw_mean": "flow-weighted mean", "p95": "95th percentile"}


def _quantity(metric: str) -> dict:
    """A metric with what it measures spelled out, so a caller can compare it with the question."""
    m = re.fullmatch(r"(viol_days|viol_events|viol_pct|fw_mean|p95)_(\w+)", metric)
    known = METRICS.get(metric)
    return {"metric": metric, "label": known.label if known else metric, "unit": known.unit if known else "",
            "pollutant": m.group(2) if m else None, "statistic": _STATISTICS[m.group(1)] if m else None}


def _request_view(s: dict, every=()) -> dict:
    """What this question was read as. While something is open or waits, it is what has been read so far; `status` says which.
    `request` is the stored request the answer is computed from, never a second reading of the question. `every`: all scenario ids."""
    req, interp = s["request"], s["interpreted"] or {}
    ledger = clauses.ledger(interp)
    scope = s["scenario_scope"]
    source = req if req is not None else interp
    goal = source.get("objective")
    limits = [c for c in source.get("constraints") or () if isinstance(c, dict) and c.get("metric")]
    left_out = [n["text"] for n in (req.get("clauses") or () if req is not None else ledger) if n.get("status") == "excluded"]
    unsupported = [{"code": u.get("code"), "words": u.get("source_span")} for u in source.get("unsupported") or () if isinstance(u, dict)]
    asked = [c.get("source_span") or c.get("question") for c in s["clarifications"] if isinstance(c, dict)] if s["state"] == "AWAITING_CLARIFICATION" else []
    status = ("waiting_for_confirmation" if scope is not None else "needs_clarification" if s["state"] == "AWAITING_CLARIFICATION" else
              "not_answered" if s["state"] in ("REJECTED_UNSUPPORTED", "FAILED") else "answered" if s["state"] in TERMINAL else "in_progress")
    named = list(source.get("scenario_ids") or ()) or None
    return {"status": status,
            "scenario_ids": (list(scope.get("included") or ()) or None) if scope is not None else named,      # None while a person still has to choose
            "all_scenarios": scope is None and (named is None or set(named) == set(every)),
            # a person confirmed them in the web app. A question that names no scenario is answered without that
            "scenarios_confirmed": bool(s["confirmed"]) and scope is None and s["state"] not in ("REJECTED_UNSUPPORTED", "AWAITING_CLARIFICATION"),
            "configuration": source.get("config_id"),
            "pollutants": list(dict.fromkeys(q["pollutant"] for q in map(_quantity, [c["metric"] for c in limits] + ([goal["metric"]] if goal and goal.get("metric") else []))
                                             if q["pollutant"])),
            "limits": [{**_quantity(c["metric"]), "operator": c.get("operator"), "value": c.get("value")} for c in limits],
            "values_asked_for": [_quantity(m) for m in source.get("extra_metrics") or () if isinstance(m, str)],
            "goal": {**_quantity(goal["metric"]), "direction": goal.get("direction")} if goal and goal.get("metric") else None,
            "unresolved": [t for t in dict.fromkeys(asked) if t], "unsupported": unsupported, "left_out": left_out,
            "partial_answer": bool(left_out or unsupported) and status != "not_answered"}


def _request_text(view: dict, s: dict) -> str:
    """The same in words, for a caller that shows only the text."""
    lines = []
    if s["request"] is not None:
        lines.append("Read as: " + reading(s["request"], included=view["scenario_ids"] or ()))
    if view["unresolved"]:
        lines.append("Not settled, so nothing was computed: " + "; ".join(f'"{t}"' for t in view["unresolved"]))
    if view["partial_answer"]:
        parts = view["left_out"] + [u["words"] or u["code"] for u in view["unsupported"]]
        lines.append("PARTIAL ANSWER. Not checked: " + "; ".join(f'"{t}"' for t in parts) + ". Do not present it as meeting the whole question.")
    return "\n".join(lines)


def _waiting(app, aid, scope, base) -> dict:
    """What waits for a person. No token is handed out: there is nothing an MCP caller could confirm with."""
    if app.public is not None:
        where = (f"This cannot be done over MCP, and not for you. The person has to ask the question themselves at {app.public.origin} "
                 "and confirm it there.")
    else:
        where = (f"This cannot be done over MCP, and not for you. A person has to open /a/{aid} in the ProcessGuard web app and confirm "
                 "it there; get_analysis then returns the answer.")
    shown = {k: v for k, v in scope.items() if k != "token"}
    return _tool_text(f"Nothing has been computed. {scope['text']}\nWhat would be computed: {scope['reading']}\nAvailable: "
                      f"{', '.join(scope['available'])}.\nA person has to confirm the scenarios first. {where}",
                      {**base, "pending_confirmation": shown})


def _answer(app, aid) -> dict:
    deadline = time.time() + WAIT_S
    a = app.store.get(aid)
    while a["state"] not in TERMINAL and a["state"] != "AWAITING_CLARIFICATION" and time.time() < deadline:
        if a["state"] == "VALIDATED" and not a["confirmed"] and app.orch.scope(aid) is not None:
            break
        time.sleep(0.05)
        a = app.store.get(aid)
    s = app.summary(aid)
    base = {"analysis_id": aid, "state": s["state"], "answered_by": {k: v["source"] for k, v in
                                                                      s["model_usage"].items()},
            "usage": s.get("usage"), "catalog_sha256": s["catalog_sha256"], "request": (view := _request_view(s, app.cat.scenarios))}
    read = _request_text(view, s)
    if s["state"] == "AWAITING_CLARIFICATION":
        qs = [f"{c.get('question', 'Which one do you mean?')} Options: {', '.join(map(str, c.get('options') or []))}"
              for c in s["clarifications"] if isinstance(c, dict)]
        return _tool_text("ProcessGuard needs one more detail before it can answer. Ask again with it:\n"
                          + "\n".join(f"- {q}" for q in qs), {**base, "clarifications": s["clarifications"]})
    if s["scenario_scope"] is not None:
        return _waiting(app, aid, s["scenario_scope"], base)
    if s["state"] not in TERMINAL:
        return _tool_text(f"Still running after {int(WAIT_S)} s (analysis {aid}); try again later.", base,
                          is_error=True)
    if s["state"] == "FAILED":
        return _tool_text("The analysis failed: " + json.dumps(s["error"], default=str), {**base, "error": s["error"]},
                          is_error=True)
    if s["state"] == "REJECTED_UNSUPPORTED":
        unsup = [u for u in ((s["interpreted"] or {}).get("unsupported") or []) if isinstance(u, dict)]
        why = "; ".join(f"{u.get('code')}: {u.get('explanation')}" for u in unsup) or "outside what was simulated"
        return _tool_text(f"ProcessGuard does not answer this question ({why}). It only screens the simulated "
                          "scenarios; call list_scenarios to see them.", {**base, "unsupported": unsup})
    claims = app.store.claims(aid)
    report = app.store.get(aid)["final_report_md"] or ""
    outcome = s["outcome"] or {}
    ver = s["verification"] or {}
    structured = {**base, "outcome_class": outcome.get("cls"), "headline": outcome.get("headline"),
                  "feasible_set": outcome.get("feasible_set"), "best": outcome.get("best"),
                  "verification": {"status": ver.get("status"), "codes": ver.get("codes")},
                  "claims": [_compact_claim(c) for c in claims[:MAX_CLAIMS]], "claims_total": len(claims),
                  "report_markdown": report}
    head = (outcome.get("headline") or "").strip()
    note = ("Verified: every number below matches a stored simulation value."
            if s["state"] == "COMPLETED" else
            "The model's explanation did not pass verification, so the deterministic report is shown.")
    return _tool_text("\n\n".join(x for x in (head, read, note, report) if x).strip(), structured)


def handle(app, msg) -> tuple[int, dict | None]:
    """One JSON-RPC message in, (HTTP status, response body or None) out. Notifications get 202 and no body."""
    if isinstance(msg, list):
        return 400, _rpc_error(None, -32600, "batches are not supported; send one message per request")
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        if isinstance(msg, dict) and msg.get("jsonrpc") == "2.0" and ("result" in msg or "error" in msg):
            return 202, None          # a response to a request we never send; accept and ignore
        return 400, _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid JSON-RPC request")
    method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:
        return 202, None              # notification (notifications/initialized, cancelled, ...)
    if not isinstance(params, dict):
        return 200, _rpc_error(mid, -32602, "params must be an object")
    if method == "initialize":
        want = params.get("protocolVersion")
        ver = want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return 200, _result(mid, {"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
                                  "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
    if method == "ping":
        return 200, _result(mid, {})
    if method == "tools/list":
        return 200, _result(mid, {"tools": TOOLS})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if not isinstance(args, dict):
            return 200, _rpc_error(mid, -32602, "arguments must be an object")
        if name == "list_scenarios":
            return 200, _result(mid, _list_scenarios(app))
        if name == "get_analysis":
            return 200, _result(mid, _get(app, args))
        if name == "ask_processguard":
            from .api import Busy
            try:
                return 200, _result(mid, _ask(app, args.get("question")))
            except Busy:
                return 200, _result(mid, _tool_text("ProcessGuard is busy; retry in a minute.", is_error=True))
            except ValueError as e:
                return 200, _result(mid, _tool_text(f"invalid question: {e}", is_error=True))
        return 200, _rpc_error(mid, -32602, f"unknown tool: {name}")
    return 200, _rpc_error(mid, -32601, f"method not found: {method}")
