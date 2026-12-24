"""Ask ProcessGuard about your own simulation results in-process (no server, nothing stored, no file written).

The command-line front end is tools/byo.py: python3 tools/byo.py FILE "QUESTION" [--scenarios ID,ID] [--bundle OUT.json] [--json]

FILE is one dataset in the documented format (docs/IMPORT_FORMAT.md). It is parsed strictly, validated and hashed exactly
as the public demo does; the answer is decided in code from its values. The model stage uses the configured provider:
the offline mock by default, or the pinned Hugging Face model with PG_LLM_MODE=hf (its calls reserve against the
separate upload caps, run tag 'upload:cli'). Simulation only: nothing here is plant data or advice for a real plant.
"""
from __future__ import annotations

import copy
import json
import os
import sys

from . import upload
from .approval import TERMINAL as BY_TERMINAL
from .approval import Approval
from .server.orchestrator import UploadOrchestrator
from .server.store import Store


def ask(raw: bytes, text: str, provider=None, ds_id: str = "ds_cli", scenarios=None, confirm=None) -> dict:
    """Run one question over one dataset in memory and return the summary, report and bundle.

    A question that names or narrows scenarios stops at VALIDATED with `scenario_scope`, the set to confirm, and nothing
    is computed. `scenarios` proposes a set for this question; it confirms nothing. `confirm(scope)` shows the set to the
    person at the terminal and returns True for exactly this set, a list of ids to be shown instead, or None to stop.
    Without it the question stays waiting."""
    norm, sha = upload.load(raw)
    cat, info, ids = upload.build_catalog(norm, ds_id, sha)
    store = Store(":memory:")
    store.x("ALTER TABLE analyses ADD COLUMN dataset_id TEXT")   # the public schema's column, on a local store
    if provider is None:
        from .server.api import provider_from_env
        provider, note = provider_from_env(os.environ)
        if note:
            print(f"note: {note}", file=sys.stderr)
    provider = copy.copy(provider)
    if hasattr(provider, "run_tag"):
        provider.run_tag = "upload:cli"
    orch = UploadOrchestrator(store, cat, provider, None, info, ids, norm, approves=BY_TERMINAL)
    # a chosen set is part of the request, so it holds also for a question that names no scenario
    form = {"scenario_ids": orch.chosen(list(scenarios))} if scenarios is not None else None
    aid = orch.create(text, form, False)
    state = orch.run(aid)
    scope = orch.scope(aid)
    reading = (scope or {}).get("reading")
    while scope is not None and confirm is not None:
        said = confirm(scope)
        if said is True:
            state = orch.confirm(aid, None, scope["included"], Approval(BY_TERMINAL, aid, scope["token"]))
            scope = None
        elif said:
            scope = orch.select_scenarios(aid, said, scope["token"])
            reading = scope["reading"]
        else:
            break
    a = store.get(aid)
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    req = json.loads(a["request_json"]) if a["request_json"] else None
    ver = json.loads(a["verification_json"]) if a["verification_json"] else None
    return {"analysis_id": aid, "state": state,
            "scenario_scope": {k: v for k, v in scope.items() if k != "token"} if scope else None, "reading": reading, "dataset_sha256": sha, "limits_basis": info.limits_basis,
            "outcome": out, "request": req, "error": json.loads(a["error_json"]) if a["error_json"] else None,
            "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"]} if ver else None,
            "claims": len(store.claims(aid)), "provider": a["provider"], "model": a["model"],
            "llm_calls": [{k: c[k] for k in ("stage", "status", "error_code", "input_tokens", "output_tokens")}
                          for c in store.llm_calls(aid)],
            "final_report_md": a["final_report_md"], "bundle": orch.bundle(aid) if state not in ("FAILED", "VALIDATED") else None}
