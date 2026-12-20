"""Ask ProcessGuard about your own simulation results from the command line (no server, nothing stored).

    python3 -m processguard.byo FILE "QUESTION" [--bundle OUT.json] [--json]

FILE is one dataset in the documented format (docs/IMPORT_FORMAT.md). It is parsed strictly, validated and hashed exactly
as the public demo does; the answer is decided in code from its values. The model stage uses the configured provider:
the offline mock by default, or the pinned Hugging Face model with PG_LLM_MODE=hf (its calls reserve against the
separate upload caps, run tag 'upload:cli'). Simulation only: nothing here is plant data or advice for a real plant.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys

from . import upload
from .server.orchestrator import UploadOrchestrator
from .server.store import Store


def ask(raw: bytes, text: str, provider=None, ds_id: str = "ds_cli") -> dict:
    """Run one question over one dataset in memory and return the summary, report and bundle."""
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
    orch = UploadOrchestrator(store, cat, provider, None, info, ids, norm)
    aid = orch.create(text, None, False)
    state = orch.run(aid)
    a = store.get(aid)
    out = json.loads(a["outcome_json"]) if a["outcome_json"] else None
    req = json.loads(a["request_json"]) if a["request_json"] else None
    ver = json.loads(a["verification_json"]) if a["verification_json"] else None
    return {"analysis_id": aid, "state": state, "dataset_sha256": sha, "limits_basis": info.limits_basis,
            "outcome": out, "request": req, "error": json.loads(a["error_json"]) if a["error_json"] else None,
            "verification": {"status": ver["status"], "attempt": ver["attempt"], "codes": ver["codes"]} if ver else None,
            "claims": len(store.claims(aid)), "provider": a["provider"], "model": a["model"],
            "llm_calls": [{k: c[k] for k in ("stage", "status", "error_code", "input_tokens", "output_tokens")}
                          for c in store.llm_calls(aid)],
            "final_report_md": a["final_report_md"], "bundle": orch.bundle(aid) if state != "FAILED" else None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m processguard.byo", description=__doc__.split("\n\n")[0])
    ap.add_argument("file")
    ap.add_argument("question")
    ap.add_argument("--bundle", help="write the evidence bundle (with the dataset and its hash) to this path")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of the report")
    a = ap.parse_args(argv)
    with open(a.file, "rb") as f:
        raw = f.read(upload.MAX_BYTES + 1)
    try:
        res = ask(raw, a.question)
    except upload.UploadError as e:
        print(f"file refused: {e.code}: {e.message}", file=sys.stderr)
        return 2
    if a.bundle and res["bundle"] is not None:
        with open(a.bundle, "w") as f:
            json.dump(res["bundle"], f, indent=1, sort_keys=True)
    if a.json:
        print(json.dumps({k: v for k, v in res.items() if k not in ("bundle", "final_report_md")}, indent=1))
    else:
        print(res["final_report_md"] or f"{res['state']}: {res['error']}")
    return 0 if res["state"] != "FAILED" else 1


if __name__ == "__main__":
    sys.exit(main())
