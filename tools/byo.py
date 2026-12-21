"""Ask ProcessGuard about your own simulation results from the command line (no server, nothing stored).

    python3 tools/byo.py FILE "QUESTION" [--bundle OUT.json] [--json]

FILE is one dataset in the documented format (docs/IMPORT_FORMAT.md). It is parsed strictly, validated and hashed exactly
as the public demo does; the answer is decided in code from its values. The model stage uses the configured provider:
the offline mock by default, or the pinned Hugging Face model with PG_LLM_MODE=hf (its calls reserve against the
separate upload caps, run tag 'upload:cli'). Simulation only: nothing here is plant data or advice for a real plant.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard import upload  # noqa: E402
from processguard.byo import ask  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 tools/byo.py", description=__doc__.split("\n\n")[0])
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
    raise SystemExit(main())
