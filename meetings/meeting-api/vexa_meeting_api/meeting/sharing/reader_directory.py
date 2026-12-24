"""What identity knows about a person, asked for over the internal tier: their verified
address, for the owner's access list, and the workspaces they may write to, for a caller with
no signed request to read them from.

A lookup that fails answers `None` and never fails the request that asked.
"""
from __future__ import annotations

import os
from typing import Awaitable, Callable, Optional

TIMEOUT_S = 2.0
#: The most readers one view of the access list looks up; the next view goes on with the rest.
MAX_LOOKUPS = 25

EmailOf = Callable[[int], Awaitable[Optional[str]]]


def from_env() -> "Optional[EmailOf]":
    """The address lookup, or ``None`` when this deployment has no identity door. An unanswered lookup
    leaves the reader listed by id, still removable; the next view asks again."""
    base = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    secret = os.getenv("INTERNAL_API_SECRET") or ""
    if not base or not secret:
        return None

    async def email_of(user_id: int) -> Optional[str]:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
                r = await client.get(f"{base}/internal/users/{int(user_id)}/email",
                                     headers={"X-Internal-Secret": secret})
            if r.status_code != 200:
                return None
            email = (r.json() or {}).get("email")
            return str(email).strip().lower() or None if email else None
        except Exception:  # noqa: BLE001 — a missing name is a degraded list, never a failed one
            return None

    return email_of


WritableOf = Callable[[int], Awaitable[Optional["set[str]"]]]

#: The membership roles that may write into a shared workspace — identity's rule
#: (admin-api `validate.WRITE_ROLES`), read here off the same membership index.
WRITE_ROLES = frozenset({"contributor", "owner"})


def writable_from_env() -> "Optional[WritableOf]":
    """The lookup of the workspaces a person may write to now, or ``None`` when this deployment has no
    identity door. The lookup answers ``None`` when identity cannot; the caller must read that as "may
    write nowhere"."""
    base = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    secret = os.getenv("INTERNAL_API_SECRET") or ""
    if not base or not secret:
        return None

    async def writable_of(user_id: int) -> "Optional[set[str]]":
        import httpx

        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
                r = await client.get(f"{base}/internal/users/{int(user_id)}/memberships",
                                     headers={"X-Internal-Secret": secret})
            if r.status_code != 200:
                return None
            rows = (r.json() or {}).get("memberships") or []
            return {str(m["workspace_id"]) for m in rows
                    if isinstance(m, dict) and m.get("workspace_id")
                    and str(m.get("role") or "").lower() in WRITE_ROLES}
        except Exception:  # noqa: BLE001 — unknown is "may write nowhere", decided by the caller
            return None

    return writable_of
