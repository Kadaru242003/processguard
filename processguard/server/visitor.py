"""Public demo mode: anonymous visitor sessions, ownership, HTTPS and CSRF rules. Standard library only.

Off unless PG_PUBLIC_DEMO=1. Local development and the M3 container never enter this mode, and nothing here changes
their behaviour.

In public mode:
- A visitor gets a session only when it first starts an analysis: a 256-bit random token from `secrets`, sent once
  in the cookie `__Host-pg_session` (HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age). The server stores only
  SHA-256(token), in visitor_sessions (with an expiry) and as analyses.owner_hash.
- Every analysis operation is checked server-side: a visitor reads only its own analyses and the server-seeded
  public examples, and changes only its own. Anything else is answered exactly like a missing analysis (404).
- Public examples are read-only: confirm and clarify are refused (403 READ_ONLY); rerun creates a new analysis that
  belongs to the visitor.
- Every request except /healthz must have arrived over HTTPS, as reported by the trusted reverse proxy
  (X-Forwarded-Proto). State-changing requests (POST) must carry an Origin header exactly equal to
  PG_PUBLIC_ORIGIN, and a Sec-Fetch-Site header, if present, must be "same-origin". SameSite is not relied on alone.

Configuration (validated at startup; any problem stops the server, i.e. fails closed):
  PG_PUBLIC_DEMO        "1" to enable (default "0")
  PG_PUBLIC_ORIGIN      required: the exact public origin, e.g. https://demo.example.org (https only, no path)
  PG_TRUSTED_PROXY_HOPS required >= 1 (TLS terminates at the proxy; see ratelimit.py)
  PG_RATE_LIMIT         must not be "off"
  PG_SESSION_TTL_HOURS  default 720 (30 days), 1 to 2160
  PG_PUBLIC_EXAMPLES    "on" to seed the read-only examples A, B, C and D07 at startup (default "off")
Fault injection (a test-only provider) is refused in public mode.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass

COOKIE = "__Host-pg_session"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")          # secrets.token_urlsafe(32): 32 bytes = 256 bits
_ORIGIN = re.compile(r"https://[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*(:[0-9]{1,5})?")

# Read-only examples (the storyboard's demos A, B, C and the D07 bounded comparison). Seeded with the deterministic
# mock, so they never spend and are labelled as such.
PUBLIC_EXAMPLES = (
    "Keep ammonia violations under 10 days and total nitrogen violations under 5 days while minimizing aeration electricity.",
    "Keep ammonia violations at or below 5 days and minimize aeration electricity.",
    "Set KLa to 100 in reactors 3 and 4 and tell me if it's safe for my plant.",
    "Among S100 and S125, which has lower OCI?",
)
# The scenarios the authors of the examples mean, for each example that waits for them to be confirmed. An example whose
# question reads as any other set stays unanswered.
EXAMPLE_SCENARIOS = {"Among S100 and S125, which has lower OCI?": ("S100", "S125")}


@dataclass(frozen=True)
class PublicDemo:
    origin: str
    ttl_s: int
    examples: bool

    def new_token(self) -> tuple[str, str]:
        """(token for the cookie, SHA-256 hex stored server-side)."""
        tok = secrets.token_urlsafe(32)
        return tok, token_hash(tok)

    def set_cookie(self, token: str) -> str:
        return f"{COOKIE}={token}; Max-Age={self.ttl_s}; Path=/; Secure; HttpOnly; SameSite=Lax"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def session_token(cookie_header: str | None) -> str | None:
    """The session token from the Cookie header, if it is well formed. Anything malformed is ignored."""
    if not cookie_header:
        return None
    for part in cookie_header.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and _TOKEN.fullmatch(value):
            return value
    return None


def scoped_idempotency_key(owner_hash: str, key: str) -> str:
    """Idempotency keys are unique in the schema; in public mode each visitor gets its own key space."""
    return "pv1:" + hashlib.sha256(f"{owner_hash}:{key}".encode()).hexdigest()


def forwarded_proto(header: str | None, hops: int) -> str | None:
    if not header:
        return None
    chain = [p.strip().lower() for p in header.split(",") if p.strip()]
    return chain[-hops] if hops >= 1 and len(chain) >= hops else None   # too short: not from our proxy, fail closed


def csrf_ok(cfg: PublicDemo, origin: str | None, sec_fetch_site: str | None) -> bool:
    if origin is None or origin != cfg.origin:
        return False
    return sec_fetch_site is None or sec_fetch_site == "same-origin"


def _int(raw: str, name: str, lo: int, hi: int) -> int:
    if not re.fullmatch(r"[0-9]{1,5}", (raw or "").strip()) or not lo <= int(raw) <= hi:
        raise ValueError(f"{name} must be an integer from {lo} to {hi}")
    return int(raw)


def public_demo_from_env(env, rate_limiter, test_label: str | None) -> PublicDemo | None:
    """None outside public mode. In public mode, every missing or unsafe setting raises ValueError."""
    mode = env.get("PG_PUBLIC_DEMO", "0").strip()
    if mode not in ("0", "1"):
        raise ValueError("PG_PUBLIC_DEMO must be '0' or '1'")
    if mode == "0":
        return None
    origin = env.get("PG_PUBLIC_ORIGIN", "").strip()
    if not _ORIGIN.fullmatch(origin) or (origin.rsplit(":", 1)[-1].isdigit() and not 0 < int(origin.rsplit(":", 1)[-1]) < 65536):
        raise ValueError("public demo mode requires PG_PUBLIC_ORIGIN, an https origin such as https://demo.example.org "
                         "(lower case, no path)")
    if rate_limiter is None:
        raise ValueError("public demo mode requires rate limiting (PG_RATE_LIMIT must not be 'off')")
    if rate_limiter.hops < 1:
        raise ValueError("public demo mode requires PG_TRUSTED_PROXY_HOPS >= 1 (HTTPS terminates at the reverse proxy)")
    if test_label:
        raise ValueError("public demo mode refuses the test fault-injection provider")
    ttl_h = _int(env.get("PG_SESSION_TTL_HOURS", "720"), "PG_SESSION_TTL_HOURS", 1, 2160)
    ex = env.get("PG_PUBLIC_EXAMPLES", "off").strip().lower()
    if ex not in ("on", "off"):
        raise ValueError("PG_PUBLIC_EXAMPLES must be 'on' or 'off'")
    return PublicDemo(origin=origin, ttl_s=ttl_h * 3600, examples=ex == "on")
