"""Shared helpers for M2 tests (in-memory or temp-dir stores; nothing is written outside a TemporaryDirectory)."""
from __future__ import annotations

import json
import sys
import urllib.request

from _support import ROOT, catalog  # noqa: F401

sys.path.insert(0, str(ROOT / "evals"))

from processguard.server.orchestrator import Orchestrator  # noqa: E402
from processguard.server.store import Store  # noqa: E402
from processguard.approval import Approval  # noqa: E402
import simulated_user  # noqa: E402


def confirm(orch, aid, patch=None, scenario_ids=None, token=None):
    """The test in the place of the user: confirms what is shown now, or what `token` was given for."""
    return orch.confirm(aid, patch, scenario_ids, Approval(orch.approves, aid, token or orch.pending_token(aid) or ""))


def confirm_as_read(orch, aid) -> str:
    """For tests of the reading and the answer: the scenarios are confirmed as they were read."""
    if orch.scope(aid) is not None:
        simulated_user.decide(orch, aid, [simulated_user.reader_set(orch, aid)])
    return orch.store.get(aid)["state"]


def sign_in(base: str, key: str) -> dict:
    """The headers of a browser signed in to a local server, on its own page."""
    r = urllib.request.Request(base + "/api/approver", data=json.dumps({"key": key}).encode(), method="POST",
                               headers={"Content-Type": "application/json", "Origin": base})
    with urllib.request.urlopen(r, timeout=20) as resp:
        if resp.headers["Set-Cookie"]:     # a cookie would go to every port of this computer
            raise AssertionError("a cookie was set")
        return {"Origin": base, "X-PG-Approver": json.loads(resp.read())["session"]}


def mem_orch(**kw):
    store = Store(":memory:")
    return store, Orchestrator(store, catalog(), **{"approves": simulated_user.KIND, **kw})


def run_text(orch, text, **kw):
    aid = orch.create(text, review_before_run=False, no_cache=True, **kw)
    orch.run(aid)
    confirm_as_read(orch, aid)
    return aid


def answer(orch, aid, answers):
    """Answer a question, then confirm the scenarios as read, like run_text."""
    orch.clarify(aid, answers)
    return confirm_as_read(orch, aid)


def states(store, aid):
    return [e["payload"]["to"] for e in store.events(aid) if e["type"] == "state.changed"]


def jload(s):
    return json.loads(s) if s else None
