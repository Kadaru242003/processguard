"""M4 usage ledger and budget guard for paid model calls (Hugging Face Router).

Every paid call is reserved at its worst-case cost BEFORE the request is sent, and settled with the actual token
usage afterwards. The guard refuses a reservation that would push committed spend (settled + open reservations)
past the spendable limit, which is the authorized cap minus a safety buffer. The cap can never be raised above
HARD_CAP_USD by configuration.

The ledger is a small SQLite file. Each reserve/settle runs in a BEGIN IMMEDIATE transaction, so concurrent
threads and processes serialize on the database write lock and cannot jointly overspend.
"""
from __future__ import annotations

import math
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

HARD_CAP_USD = 10.0          # user authorization for all of M4 (awarded credits only)
SAFETY_BUFFER_USD = 1.0      # never spent
DEFAULT_LEDGER = Path(os.environ.get("PG_DATA_DIR", "data")) / "m4_usage_ledger.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at REAL NOT NULL,
  settled_at REAL,
  run_tag TEXT NOT NULL,
  stage TEXT NOT NULL,
  model TEXT NOT NULL,
  provider TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('reserved','settled','released')),
  reserved_usd REAL NOT NULL,
  input_tokens INTEGER,
  output_tokens INTEGER,
  reasoning_tokens INTEGER,
  cost_usd REAL,
  cost_basis TEXT,
  latency_ms REAL,
  outcome TEXT,
  http_status INTEGER,
  returned_model TEXT,
  returned_provider TEXT
);
"""


class BudgetExceeded(Exception):
    pass


def _money(x, name: str) -> float:
    """A finite, nonnegative amount of USD. NaN, infinity, negatives, booleans and non-numbers are refused."""
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
        raise ValueError(f"{name} must be a finite nonnegative number, got {x!r}")
    return float(x)


def _count(x, name: str) -> int | None:
    if x is None:
        return None
    if isinstance(x, bool) or not isinstance(x, int) or x < 0:
        raise ValueError(f"{name} must be a nonnegative integer, got {x!r}")
    return x


@dataclass(frozen=True)
class Price:
    input_per_m: float
    output_per_m: float

    def __post_init__(self):
        _money(self.input_per_m, "input price")
        _money(self.output_per_m, "output price")

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        _count(input_tokens, "input_tokens")
        _count(output_tokens, "output_tokens")
        return input_tokens * self.input_per_m / 1e6 + output_tokens * self.output_per_m / 1e6


class Ledger:
    def __init__(self, path: str | Path = DEFAULT_LEDGER, cap_usd: float = HARD_CAP_USD,
                 buffer_usd: float = SAFETY_BUFFER_USD):
        self.path = str(path)
        if self.path != ":memory:" and not Path(self.path).parent.is_dir():
            raise FileNotFoundError(f"ledger directory does not exist: {Path(self.path).parent}")
        self.cap = min(_money(cap_usd, "cap_usd"), HARD_CAP_USD)                # can lower the cap, never raise it
        self.buffer = max(_money(buffer_usd, "buffer_usd"), SAFETY_BUFFER_USD)  # can widen the buffer, never shrink it
        self.limit = round(self.cap - self.buffer, 6)
        self._lock = threading.Lock()                           # in-process; the SQLite lock covers processes
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        if self._mem is not None:
            return self._mem
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def _committed(self, c) -> float:
        row = c.execute("SELECT COALESCE(SUM(CASE WHEN status='settled' THEN cost_usd "
                        "WHEN status='reserved' THEN reserved_usd ELSE 0 END), 0) FROM usage").fetchone()
        return float(row[0])

    def reserve(self, run_tag: str, stage: str, model: str, provider: str, worst_case_usd: float) -> int:
        worst_case_usd = _money(worst_case_usd, "worst_case_usd")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                committed = self._committed(c)
                if committed + worst_case_usd > self.limit + 1e-12:
                    c.execute("ROLLBACK")
                    raise BudgetExceeded(f"reservation {worst_case_usd:.6f} USD would exceed the spendable limit "
                                         f"{self.limit:.2f} USD (committed {committed:.6f} USD)")
                cur = c.execute("INSERT INTO usage (created_at, run_tag, stage, model, provider, status, reserved_usd)"
                                " VALUES (?,?,?,?,?,'reserved',?)",
                                (time.time(), run_tag, stage, model, provider, worst_case_usd))
                c.execute("COMMIT")
                return int(cur.lastrowid)
            finally:
                if self._mem is None:
                    c.close()

    def settle(self, rid: int, *, input_tokens: int | None, output_tokens: int | None, reasoning_tokens: int | None,
               cost_usd: float, cost_basis: str, latency_ms: float, outcome: str, http_status: int | None,
               returned_model: str | None = None, returned_provider: str | None = None):
        cost_usd = _money(cost_usd, "cost_usd")
        input_tokens, output_tokens = _count(input_tokens, "input_tokens"), _count(output_tokens, "output_tokens")
        reasoning_tokens = _count(reasoning_tokens, "reasoning_tokens")
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                c.execute("UPDATE usage SET status='settled', settled_at=?, input_tokens=?, output_tokens=?, "
                          "reasoning_tokens=?, cost_usd=?, cost_basis=?, latency_ms=?, outcome=?, http_status=?, "
                          "returned_model=?, returned_provider=? WHERE id=? AND status='reserved'",
                          (time.time(), input_tokens, output_tokens, reasoning_tokens, cost_usd, cost_basis,
                           latency_ms, outcome, http_status, returned_model, returned_provider, rid))
                c.execute("COMMIT")
            finally:
                if self._mem is None:
                    c.close()

    def totals(self) -> dict:
        c = self._conn()
        try:
            committed = self._committed(c)
            rows = c.execute("SELECT model, provider, stage, COUNT(*), COALESCE(SUM(input_tokens),0), "
                             "COALESCE(SUM(output_tokens),0), COALESCE(SUM(reasoning_tokens),0), "
                             "COALESCE(SUM(cost_usd),0) FROM usage WHERE status='settled' "
                             "GROUP BY model, provider, stage ORDER BY model, stage").fetchall()
            open_res = c.execute("SELECT COUNT(*) FROM usage WHERE status='reserved'").fetchone()[0]
        finally:
            if self._mem is None:
                c.close()
        return {"cap_usd": self.cap, "buffer_usd": self.buffer, "spendable_limit_usd": self.limit,
                "committed_usd": round(committed, 6), "remaining_usd": round(self.limit - committed, 6),
                "open_reservations": open_res,
                "by_model_stage": [{"model": r[0], "provider": r[1], "stage": r[2], "calls": r[3],
                                    "input_tokens": r[4], "output_tokens": r[5], "reasoning_tokens": r[6],
                                    "cost_usd": round(r[7], 6)} for r in rows]}

    def rows(self) -> list[dict]:
        c = self._conn()
        try:
            cur = c.execute("SELECT * FROM usage ORDER BY id")
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
        finally:
            if self._mem is None:
                c.close()
