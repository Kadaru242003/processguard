"""Shared helpers for M2 tests (in-memory or temp-dir stores; nothing is written outside a TemporaryDirectory)."""
from __future__ import annotations

import json
import sys

from _support import ROOT, catalog  # noqa: F401

sys.path.insert(0, str(ROOT / "evals"))

from processguard.server.orchestrator import Orchestrator  # noqa: E402
from processguard.server.store import Store  # noqa: E402


def mem_orch(**kw):
    store = Store(":memory:")
    return store, Orchestrator(store, catalog(), **kw)


def run_text(orch, text, **kw):
    aid = orch.create(text, review_before_run=False, no_cache=True, **kw)
    orch.run(aid)
    return aid


def states(store, aid):
    return [e["payload"]["to"] for e in store.events(aid) if e["type"] == "state.changed"]


def jload(s):
    return json.loads(s) if s else None
