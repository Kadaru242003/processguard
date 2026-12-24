"""OFFLINE EVALUATION ONLY: a simulated user who confirms the scenarios a test case says are meant.

A question that names or narrows scenarios is computed only after a person has confirmed the exact set. An evaluation has no
person, so it states in advance, from the test case and never from what ProcessGuard proposes, which set its author means:

  - the reader read one of the intended sets: the simulated user picks it if none was proposed, and confirms it;
  - another set was proposed, although nothing was unclear: the simulated user refuses, as it would be shown a wrong set;
  - the reader read another set, or the case intends no answer: the simulated user refuses, nothing is computed, and the case
    is scored as it stands, so a wrong set is never repaired or hidden.

Every decision is recorded. Its approvals are of the kind KIND, which only an orchestrator built with `approves=KIND` accepts.
The web server is built for `web`, the command line for `terminal`, and the MCP endpoint has no kind at all, so nothing here
can release an analysis there. This folder is not part of the deployed image (.dockerignore).
"""
from __future__ import annotations

import contextlib
import json

KIND = "simulated, offline evaluation only"


def intended_sets(accept, every) -> list[list[str]]:
    """The sets the accepted answers of a test case are about. An accepted answer that names none means every scenario."""
    return [list(x.get("scenario_ids") or every) for x in accept if x.get("state") == "COMPLETED"]


def reader_set(orch, aid: str) -> list[str]:
    return list(json.loads(orch.store.get(aid)["request_json"])["scenario_ids"] or orch.cat.scenarios)


def decide(orch, aid: str, intended: list) -> dict | None:
    """One decision about a waiting analysis; None when nothing waits for one. `intended`: the acceptable sets."""
    if not hasattr(orch, "scope"):          # an older version of the code, before this step existed
        return None
    from processguard.approval import Approval
    scope = orch.scope(aid)
    if scope is None:
        return None
    read = reader_set(orch, aid)
    said = {"proposed": scope["included"], "status": scope["status"], "read": read}
    if sorted(read) not in [sorted(x) for x in intended]:
        return {**said, "decision": "refused"}
    if scope["included"] and sorted(scope["included"]) != sorted(read):
        return {**said, "decision": "refused", "wrong_proposal": True}
    if not scope["included"]:
        scope = orch.select_scenarios(aid, read, scope["token"])
        said["chosen"] = True
    orch.confirm(aid, None, scope["included"], Approval(KIND, aid, scope["token"]))
    return {**said, "decision": "confirmed"}


def tally(decisions) -> dict:
    """What the simulated user did in one run, for the result file."""
    ds = {k: d for k, d in dict(decisions).items() if d}
    return {"note": "simulated user, offline evaluation only", "asked": len(ds),
            "confirmed_as_proposed": sum(d["decision"] == "confirmed" and not d.get("chosen") for d in ds.values()),
            "chosen_then_confirmed": sum(d["decision"] == "confirmed" and bool(d.get("chosen")) for d in ds.values()),
            "refused": sorted(k for k, d in ds.items() if d["decision"] == "refused"),
            "wrong_proposal": sorted(k for k, d in ds.items() if d.get("wrong_proposal"))}


@contextlib.contextmanager
def answering(intended: list, log: list):
    """For the frozen runners (evals/byo/run_challenge.py, evals/byo2/run_fresh.py), whose files are pinned by hash and stay
    as they were run: while this is open, the upload orchestrator they build is one this simulated user answers."""
    from processguard.server import orchestrator as module
    real = module.UploadOrchestrator
    if not hasattr(real, "scope"):
        yield
        return

    class Answered(real):
        def __init__(self, *a, **kw):
            super().__init__(*a, **{**kw, "approves": KIND})

        def run(self, aid):
            state = super().run(aid)
            if state == "VALIDATED":
                log.append(decide(self, aid, intended))
                state = self.store.get(aid)["state"]
            return state
    module.UploadOrchestrator = Answered
    try:
        yield
    finally:
        module.UploadOrchestrator = real
