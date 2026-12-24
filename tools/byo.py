"""Ask ProcessGuard about your own simulation results from the command line (no server, nothing stored).

    python3 tools/byo.py FILE "QUESTION" [--scenarios ID,ID] [--bundle OUT.json] [--json]

FILE is one dataset in the documented format (docs/IMPORT_FORMAT.md). It is parsed strictly, validated and hashed exactly
as the public demo does; the answer is decided in code from its values. The model stage uses the configured provider:
the offline mock by default, or the pinned Hugging Face model with PG_LLM_MODE=hf (its calls reserve against the
separate upload caps, run tag 'upload:cli'). Simulation only: nothing here is plant data or advice for a real plant.

A question that names or narrows scenarios is computed only after you confirm it. At a terminal the exact scenarios and
what will be computed are shown, and you type yes. --scenarios proposes a set; it confirms nothing. Without a terminal (a
pipe, a script, a scheduled job) nothing is computed: the question is printed as waiting and the exit code is 3. There is
no option that confirms for you.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from processguard import upload  # noqa: E402
from processguard.byo import ask  # noqa: E402
from processguard.request import RequestValidationError  # noqa: E402


def ask_person(scope: dict):
    """Show the exact set and what would be computed, then wait for a typed answer. Everything goes to stderr, so the
    result on stdout stays clean."""
    every = {x.upper(): x for x in scope["available"]}
    plain = lambda s: "".join(c if c.isprintable() else " " for c in s)  # noqa: E731  no control codes from the question
    print(f"\nNothing has been computed yet. {plain(scope['text'])}\n  Included: {', '.join(scope['included']) or 'not decided'}\n"
          f"  Left out: {', '.join(scope['excluded']) or ('none' if scope['included'] else 'not decided')}\n"
          f"  Available: {', '.join(scope['available'])}\n  What will be computed: {plain(scope['reading'])}", file=sys.stderr)
    yes = f"Type yes to compute on exactly {', '.join(scope['included'])}, or other ids to change them" if scope["included"] \
        else "Type the ids to use, separated by commas"
    if sys.stdin.isatty():      # an answer typed or pasted before this was shown answers something else
        with contextlib.suppress(ImportError):
            import termios
            termios.tcflush(sys.stdin, termios.TCIFLUSH)
    print(f"{yes}. Anything else stops: ", end="", file=sys.stderr, flush=True)
    said = sys.stdin.readline().strip()
    if said.lower() == "yes" and scope["included"]:
        return True
    ids = [x for x in said.replace(",", " ").split()]
    if ids and all(x.upper() in every for x in ids):
        return [every[x.upper()] for x in ids]
    return None


def at_a_terminal() -> bool:
    """True when a person can read the question and type the answer: not in a pipe, a script or a scheduled job."""
    return sys.stdin is not None and sys.stdin.isatty() and sys.stderr.isatty()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python3 tools/byo.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("file")
    ap.add_argument("question")
    ap.add_argument("--scenarios", help="the scenarios to propose for this question, separated by commas. They are "
                    "still shown to you and computed only after you type yes at the terminal; without a terminal nothing is computed "
                    "and the exit code is 3")
    ap.add_argument("--bundle", help="write the evidence bundle (with the dataset and its hash) to this path")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead of the report")
    a = ap.parse_args(argv)
    with open(a.file, "rb") as f:
        raw = f.read(upload.MAX_BYTES + 1)
    try:
        res = ask(raw, a.question, scenarios=[s.strip() for s in a.scenarios.split(",")] if a.scenarios is not None else None,
                  confirm=ask_person if at_a_terminal() else None)
    except upload.UploadError as e:
        print(f"file refused: {e.code}: {e.message}", file=sys.stderr)
        return 2
    except RequestValidationError as e:
        print(f"not computed: {e}", file=sys.stderr)
        return 2
    if a.bundle and res["bundle"] is not None:
        with open(a.bundle, "w") as f:
            json.dump(res["bundle"], f, indent=1, sort_keys=True)
    if a.json:
        print(json.dumps({k: v for k, v in res.items() if k not in ("bundle", "final_report_md")}, indent=1))
    elif res["scenario_scope"]:
        s = res["scenario_scope"]
        print(f"Nothing has been computed yet. {s['text']}\nWhat will be computed: {s['reading']}\nAvailable: {', '.join(s['available'])}\n"
              "Not confirmed. Run this at a terminal and type yes when the scenarios are the ones you mean.")
    else:
        if res["reading"]:
            print(f"Computed as: {res['reading']}\n")
        print(res["final_report_md"] or f"{res['state']}: {res['error']}")
    return 1 if res["state"] == "FAILED" else 3 if res["scenario_scope"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
