"""Per-client rate limiting for the public API (Phase 1 deployment hardening). Standard library only.

Independent of the global work queue in api.App (pending/capacity): a request refused here never reaches the queue
and never changes its counters, and a request admitted here can still be refused by the queue (Busy).

Classes of requests (api.py decides which class a request belongs to):
  work     POST /api/analyses and /api/analyses/<id>/{confirm,clarify,rerun}: they start or resume an analysis,
           which is the only path to a (possibly paid) model call
  preview  POST /api/interpret/preview: deterministic grammar and validator, no storage, no model
  read     GET /api/... (summaries, claims, trace, report, bundle, catalog, metrics, version)
  sse      concurrent open event streams (GET /api/analyses/<id>/events); each holds a server thread for up to 300 s
/healthz and the static frontend are not limited.

Each class has one or more sliding windows "N/S" (at most N requests in any S seconds). State is in memory, per
process: it resets when the server restarts. The server is a single process (ThreadingHTTPServer), so one limiter
sees every request. The number of tracked clients is bounded (least recently seen are forgotten first).

Configuration (environment, validated at startup; an invalid value stops the server instead of silently weakening it):
  PG_RATE_LIMIT                 "on" (default) or "off"
  PG_RATE_LIMIT_WORK            default "30/60,300/3600"
  PG_RATE_LIMIT_PREVIEW         default "120/60"
  PG_RATE_LIMIT_READ            default "600/60"
  PG_RATE_LIMIT_SSE_CONCURRENT  default "8"
  PG_TRUSTED_PROXY_HOPS         default "0": the client is the TCP peer address. Set it to the number of reverse
                                proxies you control in front of the app (e.g. 1) so the client is taken from that
                                position, counted from the right, in X-Forwarded-For. Never trust the header otherwise:
                                it is client-controlled and would let anyone pick their own rate-limit identity.
"""
from __future__ import annotations

import math
import re
import threading
import time
from collections import OrderedDict, deque

DEFAULTS = {"work": "30/60,300/3600", "preview": "120/60", "read": "600/60"}
DEFAULT_SSE_CONCURRENT = 8
MAX_CLIENTS = 10_000
_WINDOW = re.compile(r"([0-9]{1,6})/([0-9]{1,6})")


def parse_windows(raw: str, name: str) -> tuple[tuple[int, int], ...]:
    """'30/60,300/3600' -> ((30, 60), (300, 3600)). Every N and S must be a positive integer."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{name} must look like '30/60' or '30/60,300/3600'")
    out = []
    for part in raw.split(","):
        m = _WINDOW.fullmatch(part.strip())
        if not m or int(m.group(1)) < 1 or int(m.group(2)) < 1:
            raise ValueError(f"{name} must look like '30/60' or '30/60,300/3600', got {raw[:40]!r}")
        out.append((int(m.group(1)), int(m.group(2))))
    return tuple(out)


def _positive_int(raw: str, name: str, lo: int, hi: int) -> int:
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,4}", raw.strip()) or not lo <= int(raw) <= hi:
        raise ValueError(f"{name} must be an integer from {lo} to {hi}, got {str(raw)[:20]!r}")
    return int(raw)


class RateLimiter:
    def __init__(self, rules: dict[str, tuple[tuple[int, int], ...]], sse_concurrent: int = DEFAULT_SSE_CONCURRENT,
                 trusted_proxy_hops: int = 0, max_clients: int = MAX_CLIENTS, clock=time.monotonic):
        self.rules, self.sse_concurrent, self.hops = dict(rules), sse_concurrent, trusted_proxy_hops
        self.max_clients, self.clock = max_clients, clock
        self._hits: OrderedDict[tuple[str, str], deque] = OrderedDict()
        self._streams: dict[str, int] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, env) -> "RateLimiter | None":
        """None when PG_RATE_LIMIT=off. Raises ValueError on any invalid setting."""
        mode = env.get("PG_RATE_LIMIT", "on").strip().lower()
        if mode not in ("on", "off"):
            raise ValueError(f"PG_RATE_LIMIT must be 'on' or 'off', got {mode[:20]!r}")
        if mode == "off":
            return None
        rules = {k: parse_windows(env.get(f"PG_RATE_LIMIT_{k.upper()}", v), f"PG_RATE_LIMIT_{k.upper()}")
                 for k, v in DEFAULTS.items()}
        sse = _positive_int(env.get("PG_RATE_LIMIT_SSE_CONCURRENT", str(DEFAULT_SSE_CONCURRENT)),
                            "PG_RATE_LIMIT_SSE_CONCURRENT", 1, 1000)
        hops = _positive_int(env.get("PG_TRUSTED_PROXY_HOPS", "0"), "PG_TRUSTED_PROXY_HOPS", 0, 5)
        return cls(rules, sse, hops)

    def client_id(self, peer: str, forwarded_for: str | None) -> str:
        """The TCP peer, unless trusted proxies are configured: then the address the outermost trusted proxy saw."""
        if self.hops and forwarded_for:
            chain = [p.strip() for p in forwarded_for.split(",") if p.strip()]
            if len(chain) >= self.hops:
                return chain[-self.hops][:64]
        return peer

    def check(self, client: str, cls: str) -> float | None:
        """Record and admit the request (None), or refuse it and return the seconds until it would be admitted.
        A refused request is not recorded, so retrying after Retry-After succeeds."""
        windows = self.rules.get(cls)
        if not windows:
            return None
        now = self.clock()
        longest = max(s for _, s in windows)
        with self._lock:
            key = (client, cls)
            q = self._hits.get(key)
            if q is None:
                q = self._hits[key] = deque()
                while len(self._hits) > self.max_clients:
                    self._hits.popitem(last=False)
            else:
                self._hits.move_to_end(key)
            while q and q[0] <= now - longest:
                q.popleft()
            wait = 0.0
            for n, s in windows:
                inside = [t for t in q if t > now - s] if s < longest else list(q)
                if len(inside) >= n:
                    wait = max(wait, inside[-n] + s - now)
            if wait > 0:
                return wait
            q.append(now)
            return None

    def open_stream(self, client: str) -> bool:
        with self._lock:
            if self._streams.get(client, 0) >= self.sse_concurrent:
                return False
            self._streams[client] = self._streams.get(client, 0) + 1
            return True

    def close_stream(self, client: str):
        with self._lock:
            n = self._streams.get(client, 0) - 1
            if n > 0:
                self._streams[client] = n
            else:
                self._streams.pop(client, None)


def retry_after_header(wait_s: float) -> str:
    return str(max(1, math.ceil(wait_s)))
