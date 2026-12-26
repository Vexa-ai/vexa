"""A browser session and a check as records: their statuses, lifetimes, tokens and passwords."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import string
from datetime import datetime, timezone
from typing import Optional

#: A sign-in session: starting -> ready -> saved | failed | closed.
OPEN_STATUSES = ("starting", "ready")
SESSION_TERMINAL = ("saved", "failed", "closed")
#: A check: checking -> done | failed | closed.
CHECK_OPEN = ("checking",)

#: A record outlives its own expiry by this much, so the reaper still finds it and stops its workload.
RECORD_MARGIN_S = 300
#: A view ticket's life: long enough to open the socket, short enough that a leaked one is stale.
TICKET_TTL_S = 120

_VNC_ALPHABET = string.ascii_letters + string.digits


def index_member(kind: str, record_id: str) -> str:
    """A record's name in the index of open browsers: `session:<id>` or `check:<id>`."""
    return f"{kind}:{record_id}"


def new_id() -> str:
    """A fresh session or check id."""
    return secrets.token_hex(16)


def new_token() -> str:
    """A random bearer for a workload or a view ticket. Only its SHA-256 is ever stored."""
    return secrets.token_urlsafe(32)


def new_vnc_password() -> str:
    """The password of one session's screen. Eight characters: x11vnc silently cuts a longer one."""
    return "".join(secrets.choice(_VNC_ALPHABET) for _ in range(8))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def token_matches(token: str, stored_hash: Optional[str]) -> bool:
    """Constant-time comparison of a presented token with the stored hash."""
    if not token or not stored_hash:
        return False
    return hmac.compare_digest(token_hash(token).encode(), str(stored_hash).encode())


def iso(ts: float) -> str:
    """A clock reading as the `expires_at` a record and an answer carry."""
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")
