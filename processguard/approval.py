"""Who may release a waiting analysis.

An analysis that waits for the user is computed only with an `Approval`. Each orchestrator accepts approvals of the one kind
it was built for, and of no kind by default:

  web       the web app: a signed-in browser session, checked by the server (server/api.py)
  terminal  tools/byo.py: a person typed the answer at a terminal
  author    the fixed public examples, with the scenarios written next to them in the code (server/visitor.py)

The MCP endpoint has no kind, so nothing it receives can become one. Offline evaluations have a kind of their own, defined in
evals/simulated_user.py. That folder is not part of the deployed image, and the server accepts only `web`.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
from dataclasses import dataclass

WEB, TERMINAL, AUTHOR = "web", "terminal", "author"

# Local mode only; the public demo has its visitor session (server/visitor.py). A header and not a cookie: a browser sends the
# cookies of 127.0.0.1 to every port of it, so any other local web server would receive a cookie and could confirm with it.
HEADER = "X-PG-Approver"
KEY_ENV = "PG_APPROVAL_KEY"
_VALUE = re.compile(r"[A-Za-z0-9_-]{43}")
_KEY = re.compile(r"[A-Za-z0-9_-]{16,128}")
MAX_SESSIONS = 1000


@dataclass(frozen=True)
class Approval:
    """One decision about one analysis. `token` is the digest of exactly what was shown (orchestrator.pending_token)."""
    kind: str
    analysis_id: str
    token: str


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class WebApprovals:
    """Sign-in and confirmation tokens of one running server. Everything here is in memory: a restart signs local browsers
    out and makes every token shown before it worthless."""

    def __init__(self, key: str | None = None):
        if key is not None and not _KEY.fullmatch(key):
            raise ValueError(f"{KEY_ENV} must be 16 to 128 letters, digits, '-' or '_'")
        self.key = key or secrets.token_urlsafe(18)
        self._secret = secrets.token_bytes(32)
        self._sessions: dict[str, bool] = {}
        self._lock = threading.Lock()

    def sign_in(self, key) -> str | None:
        """The value of a new session for the right code, else None."""
        if not isinstance(key, str) or not hmac.compare_digest(key.encode(), self.key.encode()):
            return None
        value = secrets.token_urlsafe(32)
        with self._lock:
            while len(self._sessions) >= MAX_SESSIONS:
                self._sessions.pop(next(iter(self._sessions)))
            self._sessions[_hash(value)] = True
        return value

    def session(self, value: str | None) -> str | None:
        """The session of a signed-in local browser tab, from the header it sends, or None."""
        return _hash(value) if value and _VALUE.fullmatch(value) and _hash(value) in self._sessions else None

    def token(self, session: str, aid: str, digest: str) -> str:
        """What a browser session has to send back to confirm: worthless in another session, for another analysis, and after
        the request, the catalogue or the scenarios changed, because the digest covers those."""
        return hmac.new(self._secret, "\n".join((session, aid, digest)).encode(), hashlib.sha256).hexdigest()

    def approve(self, session: str, aid: str, digest: str, token) -> Approval | None:
        if not isinstance(token, str) or not hmac.compare_digest(token.encode(), self.token(session, aid, digest).encode()):
            return None
        return Approval(WEB, aid, digest)


def same_site(origin: str | None, host: str | None, sec_fetch_site: str | None) -> bool:
    """Local mode: the request comes from a page of this server. A request without an Origin is refused."""
    return bool(origin and host) and origin in (f"http://{host}", f"https://{host}") and sec_fetch_site in (None, "same-origin")
