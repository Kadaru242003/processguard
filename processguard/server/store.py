"""SQLite persistence: WAL mode, forward-only migrations, persistence-mode detection.

Exactly one process writes the file (DATA_AND_API_CONTRACTS §5.2). Writes are serialized with a lock.
This is the only module in the application that writes files, and it writes only inside PG_DATA_DIR.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
# Public demo mode only (PG_PUBLIC_DEMO=1): visitor ownership. Never applied to a local or M3 database.
PUBLIC_MIGRATIONS = Path(__file__).resolve().parent / "migrations_public"
APP_VERSION = "0.2.0-m2"
TERMINAL = ("COMPLETED", "COMPLETED_FALLBACK", "REJECTED_UNSUPPORTED", "FAILED")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class StorageError(RuntimeError):
    code = "STORAGE_UNAVAILABLE"


class Store:
    def __init__(self, data_dir: str | os.PathLike | None = None, mount_check=os.path.ismount,
                 public_demo: bool = False):
        """`data_dir=None` -> PG_DATA_DIR; ':memory:' -> in-memory database (always ephemeral).
        `public_demo=True` also applies the visitor-ownership migrations. A database that already holds them refuses
        to open without public_demo, so visitor data can never be served by a server without ownership checks."""
        data_dir = data_dir if data_dir is not None else os.environ.get("PG_DATA_DIR")
        if not data_dir:
            raise StorageError("PG_DATA_DIR is not set")
        self.memory = str(data_dir) == ":memory:"
        self.data_dir = None if self.memory else Path(data_dir)
        if self.data_dir:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = ":memory:" if self.memory else str(self.data_dir / "processguard.db")
        self._lock = threading.RLock()
        try:
            self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=10)
        except sqlite3.Error as e:
            raise StorageError(str(e)) from e
        self.conn.row_factory = sqlite3.Row
        self.journal_mode = self.conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.public_demo = bool(public_demo)
        self.applied_now = self.migrate()
        if self.public_demo:
            self.applied_now += self.migrate(PUBLIC_MIGRATIONS)
        else:
            public_versions = {f.stem for f in PUBLIC_MIGRATIONS.glob("*.sql")}
            if public_versions & set(self.schema_versions()):
                self.conn.close()
                raise StorageError("this database holds public-demo visitor data; it opens only with PG_PUBLIC_DEMO=1")
        self.persistence = self._detect_persistence(mount_check)

    # ----------------------------------------------------------------------------- migrations
    def migrate(self, folder: Path = MIGRATIONS) -> list[str]:
        applied = []
        with self._lock:
            self.conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            done = {r[0] for r in self.conn.execute("SELECT version FROM schema_migrations")}
            for f in sorted(folder.glob("*.sql")):
                v = f.stem
                if v in done:
                    continue
                try:
                    self.conn.execute("BEGIN IMMEDIATE")
                    sql = "\n".join(ln for ln in f.read_text().splitlines() if not ln.strip().startswith("--"))
                    for stmt in sql.split(";"):
                        if stmt.strip():
                            self.conn.execute(stmt)
                    self.conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (v, now()))
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise
                applied.append(v)
        return applied

    def schema_versions(self) -> list[str]:
        return [r[0] for r in self.q("SELECT version FROM schema_migrations ORDER BY version")]

    # ----------------------------------------------------------------------------- persistence mode
    def _detect_persistence(self, mount_check) -> dict:
        reasons = []
        if self.memory:
            return {"mode": "ephemeral", "reasons": ["in-memory database"], "data_dir": None, "boots": 1}
        marker = self.data_dir / ".instance_marker"
        prior = int(self.meta_get("boot_count", "0"))
        if prior > 0 and not marker.exists():
            reasons.append("instance marker missing after a recorded prior boot (filesystem was reset)")
        if not mount_check(str(self.data_dir)):
            reasons.append("PG_DATA_DIR is not a mount point")
        boots = prior + 1
        info = {"first_boot": now(), "image_version": APP_VERSION}
        if marker.exists():
            try:
                info = json.loads(marker.read_text())
            except ValueError:
                reasons.append("instance marker unreadable")
        info["boots"] = boots
        info["last_boot"] = now()
        marker.write_text(json.dumps(info))
        self.meta_set("boot_count", str(boots))
        return {"mode": "ephemeral" if reasons else "durable", "reasons": reasons, "data_dir": str(self.data_dir),
                "boots": boots}

    def meta_get(self, key, default=None):
        r = self.q("SELECT value FROM meta WHERE key=?", (key,))
        return r[0][0] if r else default

    def meta_set(self, key, value):
        self.x("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, value))

    # ----------------------------------------------------------------------------- primitives
    def q(self, sql, args=()):
        with self._lock:
            return self.conn.execute(sql, args).fetchall()

    def x(self, sql, args=()):
        with self._lock:
            self.conn.execute(sql, args)

    def exclusive(self):
        """Hold this while a decision is read and written, so two requests cannot both act on the same one."""
        return self._lock

    def close(self):
        with self._lock:
            self.conn.close()

    # ----------------------------------------------------------------------------- analyses
    def insert_analysis(self, row: dict):
        cols = ", ".join(row)
        self.x(f"INSERT INTO analyses ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    def update_analysis(self, aid: str, **fields):
        fields["updated_at"] = now()
        sets = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE analyses SET {sets} WHERE id=?", (*fields.values(), aid))

    def get(self, aid: str) -> dict | None:
        r = self.q("SELECT * FROM analyses WHERE id=?", (aid,))
        return dict(r[0]) if r else None

    def find_by(self, column: str, value) -> dict | None:
        assert column in ("idempotency_key", "cache_key")
        r = self.q(f"SELECT * FROM analyses WHERE {column}=? ORDER BY created_at LIMIT 1", (value,))
        return dict(r[0]) if r else None

    def list_ids_in_states(self, states) -> list[str]:
        return [r[0] for r in self.q(f"SELECT id FROM analyses WHERE state IN ({','.join('?' * len(states))}) "
                                     "ORDER BY created_at", tuple(states))]

    def count_by_state(self) -> dict:
        return {r[0]: r[1] for r in self.q("SELECT state, COUNT(*) FROM analyses GROUP BY state")}

    # ----------------------------------------------------------------------------- events
    def append_event(self, aid: str, type_: str, stage: str | None, payload: dict, duration_ms=None) -> int:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                seq = self.conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM events WHERE analysis_id=?",
                                        (aid,)).fetchone()[0]
                self.conn.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
                                  (aid, seq, now(), type_, stage, json.dumps(payload, default=str), duration_ms))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return seq

    def events(self, aid: str, after_seq: int = 0) -> list[dict]:
        return [{"seq": r["seq"], "ts": r["ts"], "type": r["type"], "stage": r["stage"],
                 "payload": json.loads(r["payload_json"] or "{}"), "duration_ms": r["duration_ms"]}
                for r in self.q("SELECT * FROM events WHERE analysis_id=? AND seq>? ORDER BY seq", (aid, after_seq))]

    # ----------------------------------------------------------------------------- tool results, claims
    def save_tool_result(self, aid, res, seq, key):
        self.x("INSERT OR REPLACE INTO tool_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
               (aid, res.result_id, seq, key, res.tool, json.dumps(res.args, default=str),
                json.dumps(res.output, default=str), res.duration_ms, res.status))

    def tool_results(self, aid) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM tool_results WHERE analysis_id=? ORDER BY seq", (aid,))]

    def save_claims(self, aid, claims):
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute("DELETE FROM claims WHERE analysis_id=?", (aid,))
                self.conn.executemany("INSERT INTO claims VALUES (?, ?, ?)",
                                      [(aid, c.claim_id, json.dumps(c.to_dict(), default=str)) for c in claims])
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def claims(self, aid) -> list[dict]:
        rows = self.q("SELECT claim_json FROM claims WHERE analysis_id=?", (aid,))
        out = [json.loads(r[0]) for r in rows]
        return sorted(out, key=lambda c: int(c["claim_id"][1:]))

    # ----------------------------------------------------------------------------- model calls
    def record_llm_call(self, **row):
        row.setdefault("ts", now())
        cols = ", ".join(row)
        self.x(f"INSERT INTO llm_calls ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))

    def find_llm_ok(self, input_sha256: str) -> dict | None:
        r = self.q("SELECT * FROM llm_calls WHERE input_sha256=? AND status='ok' ORDER BY id LIMIT 1", (input_sha256,))
        return dict(r[0]) if r else None

    def llm_calls(self, aid) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM llm_calls WHERE analysis_id=? ORDER BY id", (aid,))]

    # ----------------------------------------------------------------------------- visitor ownership (public mode)
    def session_create(self, token_hash: str, ttl_s: float) -> None:
        import time as _t
        with self._lock:
            self.conn.execute("DELETE FROM visitor_sessions WHERE expires_at <= ?", (_t.time(),))
            self.conn.execute("INSERT INTO visitor_sessions (token_hash, created_at, expires_at) VALUES (?, ?, ?)",
                              (token_hash, now(), _t.time() + ttl_s))

    def session_valid(self, token_hash: str) -> bool:
        import time as _t
        return bool(self.q("SELECT 1 FROM visitor_sessions WHERE token_hash=? AND expires_at > ?",
                           (token_hash, _t.time())))

    def claim_owner(self, aid: str, owner_hash: str) -> None:
        """Set the owner of a just-created analysis. Never changes an owned row or a public example."""
        self.x("UPDATE analyses SET owner_hash=? WHERE id=? AND owner_hash IS NULL AND public_example=0",
               (owner_hash, aid))

    def recent_owned(self, owner_hash: str, n: int) -> list[str]:
        return [r[0] for r in self.q("SELECT id FROM analyses WHERE owner_hash=? AND public_example=0 "
                                     "ORDER BY created_at DESC, rowid DESC LIMIT ?", (owner_hash, n))]

    def public_examples(self) -> list[str]:
        return [r[0] for r in self.q("SELECT id FROM analyses WHERE public_example=1 ORDER BY created_at, rowid")]

    # ----------------------------------------------------------------------------- uploaded datasets (Dec 19)
    def dataset_insert(self, ds_id: str, owner_hash: str, client_hash: str, sha256: str, body: str,
                       ttl_s: float) -> None:
        import time
        self.x("INSERT INTO datasets (id, owner_hash, client_hash, sha256, created_at, expires_at, size_bytes, body) "
               "VALUES (?,?,?,?,?,?,?,?)", (ds_id, owner_hash, client_hash, sha256, now(), time.time() + ttl_s,
                                            len(body), body))

    def dataset_get(self, ds_id: str) -> dict | None:
        import time
        r = self.q("SELECT * FROM datasets WHERE id=? AND expires_at>?", (ds_id, time.time()))
        return dict(r[0]) if r else None

    def dataset_list(self, owner_hash: str) -> list[dict]:
        import time
        return [dict(r) for r in self.q("SELECT id, sha256, created_at, size_bytes FROM datasets WHERE owner_hash=? "
                                        "AND expires_at>? ORDER BY created_at", (owner_hash, time.time()))]

    def dataset_expire(self, keep_total: int) -> int:
        """Delete expired datasets, then the oldest beyond `keep_total`. Returns how many were deleted."""
        import time
        with self._lock:
            n = self.conn.execute("DELETE FROM datasets WHERE expires_at<=?", (time.time(),)).rowcount
            extra = self.conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] - keep_total
            if extra > 0:
                n += self.conn.execute("DELETE FROM datasets WHERE id IN (SELECT id FROM datasets ORDER BY created_at, "
                                       "rowid LIMIT ?)", (extra,)).rowcount
        return n

    def trim_analyses(self, keep: int, busy=()) -> int:
        """Delete the oldest analyses beyond `keep` with everything recorded for them. Never a public example, one in `busy`, or one
        that is still being computed. Returns how many were deleted."""
        with self.exclusive():
            extra = self.conn.execute("SELECT COUNT(*) FROM analyses WHERE public_example=0").fetchone()[0] - keep
            if extra <= 0:
                return 0
            done = tuple(TERMINAL) + ("AWAITING_CLARIFICATION", "VALIDATED")
            old = [r[0] for r in self.conn.execute(f"SELECT id FROM analyses WHERE public_example=0 AND state IN ({','.join('?' * len(done))}) "
                                                   "ORDER BY created_at, rowid LIMIT ?", (*done, extra)) if r[0] not in busy]
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                for aid in old:
                    for table in ("events", "tool_results", "claims", "llm_calls"):
                        self.conn.execute(f"DELETE FROM {table} WHERE analysis_id=?", (aid,))
                    self.conn.execute("UPDATE analyses SET parent_id=NULL WHERE parent_id=?", (aid,))
                    self.conn.execute("DELETE FROM analyses WHERE id=?", (aid,))
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")
        return len(old)

    def mark_public_example(self, aid: str) -> None:
        self.x("UPDATE analyses SET public_example=1, owner_hash=NULL WHERE id=?", (aid,))
