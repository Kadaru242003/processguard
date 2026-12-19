"""Live check of strict json_schema output for each exact model:provider pair (NOT run until authorized).

  python evals/m4/probe_structured_output.py --live [--pair qwen|deepseek]

For each pair and each stage schema, one request is sent through HFRouterProvider (pinned id, budget-guarded,
one attempt, no retries). A pair counts as verified only if every response (1) is HTTP 200, (2) names no other
model or provider, (3) has content that parses as JSON, (4) passes the stage schema exactly, and (5) passes the
deterministic adapter, and (6) carries model AND provider metadata that exactly match the pin. The catalogue flag
`supports_structured_output` is not evidence. This file records EVIDENCE only (returned model, returned provider,
the full raw output and its hash); it writes no verdict booleans. freeze.py recomputes every check from that
evidence and stores this file's hash.
Worst-case reservation per request is about 0.002 USD.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "evals" / "m4"))
from freeze import PROBE_TEXT, probe_problems  # noqa: E402  (one definition of the probe text and the check)


def probe_payloads():
    from processguard.catalog import Catalog
    from processguard.server.orchestrator import Orchestrator
    from processguard.server.store import Store
    cat = Catalog.load()
    orch = Orchestrator(Store(":memory:"), cat)
    interp = {"text": PROBE_TEXT, "catalog": orch._catalog_meta()}
    aid = orch.create(PROBE_TEXT, review_before_run=False, no_cache=True)
    orch.run(aid)          # mock run, only to obtain a real claim table for the explain probe
    from processguard.explain import explain_payload
    res = orch._analysis(aid)
    expl = explain_payload(cat, res.request, res.outcome, res.claims)
    return {"interpret": interp, "explain": expl}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--pair", choices=["qwen", "deepseek"])
    ap.add_argument("--ledger", default=str(ROOT / "data" / "m4_usage_ledger.sqlite"))
    a = ap.parse_args()
    if not a.live or not os.environ.get("HF_TOKEN"):
        print("refusing: pass --live and set HF_TOKEN (paid request)")
        return 2
    from processguard import model_config
    from processguard.budget import Ledger
    from processguard.hf_router import HFRouterProvider
    from processguard.llm_contract import EXPLAIN_SCHEMA, INTERPRET_SCHEMA, check_schema, schema_sha256
    from processguard.providers import LLMError, prompt_text
    ledger = Ledger(a.ledger)
    payloads = probe_payloads()
    out = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "pairs": {}, "probe_text": PROBE_TEXT,
           "schema_sha256": {"interpret": schema_sha256(INTERPRET_SCHEMA), "explain": schema_sha256(EXPLAIN_SCHEMA)},
           "prompt_versions": dict(HFRouterProvider.prompt_versions)}
    for key in ([a.pair] if a.pair else list(model_config.CANDIDATES)):
        spec = model_config.CANDIDATES[key]
        prov = HFRouterProvider(spec, ledger, run_tag=f"probe-{key}")
        res = {}
        for stage, schema in (("interpret", INTERPRET_SCHEMA), ("explain", EXPLAIN_SCHEMA)):
            rec = {"pinned_id": spec.pinned_id}
            try:
                r = prov.generate_structured(stage, prompt_text(stage, prov.prompt_versions[stage]),
                                             [{"role": "user", "content": json.dumps(payloads[stage])}])
                rec.update(returned_model=r["route"]["returned_model"], returned_provider=r["route"]["returned_provider"],
                           router_layer=r["route"].get("router_layer"),
                           usage=[r["input_tokens"], r["output_tokens"]], cost_usd=r["cost_usd"],
                           cost_basis=r["cost_basis"], raw_text=r["raw_text"],
                           raw_sha256=hashlib.sha256(r["raw_text"].encode()).hexdigest())
                # informational only (freeze.py ignores these and recomputes them from raw_text)
                obj = json.loads(r["raw_text"])
                rec["info_schema_errors"] = check_schema(obj, schema)
            except (LLMError, ValueError) as e:
                rec["error"] = f"{type(e).__name__}: {e}"[:300]
            rec["route_debug"] = getattr(prov, "last_route_debug", None)
            prov.last_route_debug = None
            res[stage] = rec
            if getattr(prov, "halted", None):
                break
        out["pairs"][key] = res
    out["ledger"] = ledger.totals()
    dest = ROOT / "evals/m4/results" / f"probe_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(json.dumps({k: probe_problems(out, model_config.CANDIDATES[k]) for k in out["pairs"]}), "->", dest.name)
    print("route evidence:", json.dumps({k: {st: (r.get("route_debug") or {}) for st, r in v.items()}
                                          for k, v in out["pairs"].items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
