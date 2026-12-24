"""Replay the ten scenarios of the live smoke test of Dec 22, 2026 through the current code, offline.

    python3.11 tools/replay_live.py [--json OUT]

The replies in tests/fixtures/live_2026_12_22/replies.json are what DeepSeek-V4.1-Flash answered once, on the deployed
revision ae986f6. They are handed to the current code in the recorded order. Nothing is sent to any model: this is a
regression check on known replies, not a new model run and not an unseen evaluation. A corrected version would send the
model other repair notes, so what a live model would answer to them is unknown.

The three refused replies of Q2 were not stored by the app that received them. They are replayed as "refused, content
unknown". Replies that were cache hits in the live test (T2, and the explanations of T3) are marked as such.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools"), str(ROOT / "evals")]

from processguard.catalog import Catalog  # noqa: E402
from processguard.llm_contract import ContractError, adapt_interpretation, explanation_from_model  # noqa: E402
from processguard.providers import LLMError  # noqa: E402
from processguard.server.orchestrator import Orchestrator  # noqa: E402
from processguard.server.store import Store  # noqa: E402

import simulated_user  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "live_2026_12_22" / "replies.json"
FORM = {"constraints": [{"metric": "viol_days_SNH", "operator": "<", "value": 35}], "objective": "AE", "config_id": "ref_1min"}
#: the two answers given in the live test to the question Q4 raised
ANSWERS = {"Q4": [{"form": FORM}, {"form": {**FORM, "clauses": {"q1": {"action": "exclude"}}}}]}


class RecordedReplies:
    """A provider that hands out recorded replies, one per call, and fails when there is none left."""
    name, model, backoff_s = "recorded_reply", "deepseek-ai/DeepSeek-V4.1-Flash-1017:cohere", 0

    def __init__(self, calls: list[dict]):
        self.left = {s: [c for c in calls if c["stage"] == s] for s in ("interpret", "explain")}
        self.used = []

    def generate_structured(self, stage, system, messages, schema=None, timeout_s=30, temperature=0) -> dict:
        if not self.left[stage]:
            raise LLMError("LLM_BAD_REQUEST", "no recorded reply for this call", sent=False)
        c = self.left[stage].pop(0)
        self.used.append(c)
        if c["response_text"] is None:
            raise LLMError(c["error_code"], "refused in the live test; the reply was not stored")
        return {"raw_text": c["response_text"], "input_tokens": c["input_tokens"], "output_tokens": c["output_tokens"]}

    def adapt(self, stage, obj, payload):
        try:
            return adapt_interpretation(obj, payload["text"], "recorded reply") if stage == "interpret" else explanation_from_model(obj)
        except ContractError as e:
            raise LLMError("LLM_SCHEMA_INVALID", str(e)[:300]) from None


def replay(key: str, scenario: dict, catalog=None, **kw) -> dict:
    """Run one recorded scenario to its end: {orchestrator, id, provider, state, asked}."""
    provider = RecordedReplies(scenario["calls"])
    orch = Orchestrator(Store(":memory:"), catalog or Catalog.load(), provider, approves=simulated_user.KIND, **kw)
    aid = orch.create(scenario["question"], None, False, no_cache=True)
    orch.run(aid)
    # none of the ten questions leaves a scenario out: every scenario is meant, and the simulated user refuses any other set
    simulated_user.decide(orch, aid, [list(orch.cat.scenarios)])
    state, asked = orch.store.get(aid)["state"], []
    for answer in ANSWERS.get(key, []):
        if state == "AWAITING_CLARIFICATION":
            asked += [c["question"] for c in json.loads(orch.store.get(aid)["interpreted_json"])["clarifications"]]
            orch.clarify(aid, answer)
            simulated_user.decide(orch, aid, [list(orch.cat.scenarios)])
            state = orch.store.get(aid)["state"]
    if state == "AWAITING_CLARIFICATION":
        asked += [c["question"] for c in json.loads(orch.store.get(aid)["interpreted_json"])["clarifications"]]
    return {"orchestrator": orch, "id": aid, "provider": provider, "state": state, "asked": asked}


def describe(key: str, scenario: dict, catalog=None) -> dict:
    r = replay(key, scenario, catalog)
    orch, aid = r["orchestrator"], r["id"]
    events, a = orch.store.events(aid), orch.store.get(aid)
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    part = orch.parts_kept(aid)
    return {"scenario": key, "question": scenario["question"], "live_state": scenario["state"], "live_headline": scenario["headline"],
            "live_calls": sum(1 for c in scenario["calls"] if c["status"] != "cached"),
            "live_cache_hits": sum(1 for c in scenario["calls"] if c["status"] == "cached"),
            "replies_not_stored": sum(1 for c in scenario["calls"] if c["response_text"] is None),
            "replayed_state": r["state"], "replayed_headline": out["headline"] if out else None, "asked": r["asked"],
            "explanation_attempts": [{"attempt": e["payload"]["attempt"], "codes": e["payload"].get("codes", [])}
                                     for e in events if e["type"] in ("verify.failed", "verify.passed")],
            "sections": part["provenance"] if part else None, "report": a["final_report_md"]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", help="write the full result to this file")
    a = ap.parse_args(argv)
    cat, data = Catalog.load(), json.loads(FIXTURE.read_text())
    rows = [describe(k, s, cat) for k, s in data["scenarios"].items()]
    print("Recorded replies of Dec 22, 2026, replayed offline. No model was called.\n")
    for r in rows:
        p = r["sections"]
        print(f"{r['scenario']}  live {r['live_state']} -> now {r['replayed_state']}"
              f"  ({r['live_calls']} live call(s), {r['live_cache_hits']} cache hit(s), {r['replies_not_stored']} not stored)")
        print(f"    {r['replayed_headline'] or '; '.join(r['asked'])[:200]}")
        if p:
            print(f"    model sections {p['generated']}: {p['verified']} verified, {p['rejected']} rejected; shown {p['shown']}: "
                  f"{p['shown_as_written']} model, {p['fixed_text']} fixed text")
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
