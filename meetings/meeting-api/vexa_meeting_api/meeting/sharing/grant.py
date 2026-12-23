"""A share grant as a value: how one is made, how its secret is hashed, and why one is
refused. No storage here, so the Postgres side and the stand-in decide with the same lines."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional


def secret_hash(secret: str) -> str:
    """How a grant's secret is kept at rest."""
    return hashlib.sha256(secret.encode()).hexdigest()


def build_share_grant(mode: str, allowed_emails, expires_in_sec: int) -> "tuple[dict, str]":
    """The share-grant record and its one-time secret. ONE definition, because there are now two
    ways to address the meeting it is minted on — the (platform, native) pair and the ROW id — and
    two copies of the hash-at-rest shape would be two places to get the hashing wrong."""
    secret = secrets.token_urlsafe(24)
    grant = {
        "id": secrets.token_hex(8),
        "secret_hash": secret_hash(secret),
        "mode": mode,
        "allowed_emails": list(allowed_emails or []),
        "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=int(expires_in_sec))).isoformat(),
        "revoked": False,
        # When it was minted: a person the owner removed is refused by any grant minted BEFORE the
        # removal and admitted by a fresh invite minted after it (access_list.redeem_refusal).
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    return grant, secret


def validate_transcript_grant(grant: dict, user_email: Optional[str]) -> Optional[str]:
    """Shared (fake + real) validation of a transcript share grant → an error code, or None if OK.
    open = anyone authenticated; restricted = the caller's verified email ∈ allowed_emails."""
    if grant.get("revoked"):
        return "revoked"
    if grant_expired(grant.get("expires_at")):
        return "expired"
    if grant.get("mode") == "restricted":
        allowed = {e.lower() for e in grant.get("allowed_emails", [])}
        if not user_email or user_email.lower() not in allowed:
            return "not_allowed"
    return None


def grant_expired(iso: Optional[str]) -> bool:
    """True if the ISO-8601 timestamp is in the past (None = never expires)."""
    if not iso:
        return False
    try:
        exp = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp < datetime.now(timezone.utc)
    except ValueError:
        return False
