"""What this server is, and a record of what went wrong in it (audit, Dec 24, 2026). Standard library only.

One JSON object per line on standard error, only for something unexpected: a 5xx answer, a failed analysis, a job that broke off. A record
holds the time, a request id, a category, the kind of error and the place in this package it came from. It never holds the error's own
words, a question, a header, a cookie, an address, a token or a path outside the package: an error message can quote any of them.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sys
import threading
import traceback
import uuid
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
BUILD_FILE = PACKAGE / "_build.json"       # written by deploy/hf-space/stage.sh into the copy it stages, never in the repository
_COMMIT = re.compile(r"[0-9a-f]{7,40}(?:-modified)?")
_lock = threading.Lock()


def build_id(env=os.environ, file: Path = BUILD_FILE) -> str:
    """The commit this copy was made from, as recorded when it was staged (or PG_BUILD_ID); "unknown" when nobody recorded it.
    Anything that does not look like a commit id is not shown."""
    said = env.get("PG_BUILD_ID", "").strip()
    if not said:
        try:
            said = json.loads(file.read_text())["commit"]
        except (OSError, ValueError, KeyError, TypeError):
            said = ""
    return said if isinstance(said, str) and _COMMIT.fullmatch(said) else "unknown"


BUILD = build_id()


def request_id() -> str:
    return "rq_" + uuid.uuid4().hex[:16]


def _where(error: BaseException | None) -> str | None:
    """The innermost place inside this package, e.g. "server/api.py:412 do_GET"."""
    at = None
    for f in traceback.extract_tb(error.__traceback__) if error is not None else ():
        try:
            at = f"{Path(f.filename).resolve().relative_to(PACKAGE).as_posix()}:{f.lineno} {f.name}"
        except ValueError:
            pass
    return at


def route(path: str) -> str:
    """The path without ids or anything a caller made up."""
    p = re.sub(r"\b(an|ds)_[0-9a-f]{16}\b", r"\1_*", path.split("?")[0])
    return p if re.fullmatch(r"/(?:healthz|mcp|api/(?:approver|catalog|catalog/values|datasets|datasets/ds_\*|interpret/preview|metrics|sweep|version|"
                             r"analyses|analyses/an_\*(?:/(?:confirm|clarify|rerun|scenarios|claims|events|trace|sweep|bundle|report))?))?", p) else "other"


def record(category: str, error: BaseException | None = None, *, rid: str | None = None, aid: str | None = None, stream=None, **more) -> dict:
    out = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"), "level": "error", "category": category,
           "request_id": rid, "analysis_id": aid if isinstance(aid, str) and re.fullmatch(r"an_[0-9a-f]{16}", aid) else None,
           "error": type(error).__name__ if error is not None else None, "where": _where(error), "build": BUILD, **more}
    line = json.dumps({k: v for k, v in out.items() if v is not None})
    try:
        with _lock:
            print(line, file=stream or sys.stderr, flush=True)
    except (OSError, ValueError):       # nowhere to write to: the request still gets its answer
        pass
    return out
