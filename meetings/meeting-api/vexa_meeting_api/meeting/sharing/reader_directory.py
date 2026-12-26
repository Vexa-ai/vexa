"""What identity knows about a person, asked for over the internal tier: their verified
address, for the owner's access list, and the workspaces they may write to, for a caller with
no signed request to read them from.

A lookup that fails answers `None` and never fails the request that asked.
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.doors.outbound.workspace_roles import EDITOR_ROLES

TIMEOUT_S = 2.0
#: The most readers one view of the access list looks up; the next view goes on with the rest.
MAX_LOOKUPS = 25
#: How long a reader identity did not name goes behind the others, so a view with more unnamed
#: readers than ``MAX_LOOKUPS`` goes on with the rest.
UNANSWERED_FOR_S = 600.0
#: The most lookups one view has open at once.
LOOKUPS_AT_ONCE = 5
#: The most unanswered readers one process remembers.
MAX_UNANSWERED = 10_000

EmailOf = Callable[[int], Awaitable[Optional[str]]]


class Unanswered:
    """Readers identity did not name, each until ``UNANSWERED_FOR_S`` after it did not, for
    whatever reason: no address, an error or no answer in time."""

    def __init__(self) -> None:
        self._until: "dict[int, float]" = {}

    def __contains__(self, user_id: int) -> bool:
        until = self._until.get(user_id)
        if until is None:
            return False
        if until > time.monotonic():
            return True
        del self._until[user_id]
        return False

    def add(self, user_id: int) -> None:
        if len(self._until) >= MAX_UNANSWERED:
            self._until.clear()
        self._until[user_id] = time.monotonic() + UNANSWERED_FOR_S


async def look_up(email_of: EmailOf, user_ids: "list[int]", unanswered: Unanswered) -> "dict[int, str]":
    """The addresses of at most ``MAX_LOOKUPS`` of ``user_ids``, at most ``LOOKUPS_AT_ONCE`` asked
    at a time and ``TIMEOUT_S`` waited for in all. Readers recently unanswered are asked last, so
    they are asked again whenever there is room; one not named in time is remembered as
    unanswered."""
    fresh = [uid for uid in user_ids if uid not in unanswered]
    asked = (fresh + [uid for uid in user_ids if uid in unanswered])[:MAX_LOOKUPS]
    if not asked:
        return {}
    gate = asyncio.Semaphore(LOOKUPS_AT_ONCE)

    async def one(uid: int) -> Optional[str]:
        async with gate:
            return await email_of(uid)
    tasks = {asyncio.ensure_future(one(uid)): uid for uid in asked}
    done, pending = await asyncio.wait(tasks, timeout=TIMEOUT_S)
    for task in pending:
        task.cancel()
    emails = {}
    for task, uid in tasks.items():
        email = task.result() if task in done and not task.exception() else None
        if email:
            emails[uid] = email
        else:
            unanswered.add(uid)
    return emails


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
            # The roles that may write are identity's (admin-api `validate.WRITE_ROLES`), the same set
            # meeting-api checks a bound meeting's editors against.
            return {str(m["workspace_id"]) for m in rows
                    if isinstance(m, dict) and m.get("workspace_id")
                    and str(m.get("role") or "").lower() in EDITOR_ROLES}
        except Exception:  # noqa: BLE001 — unknown is "may write nowhere", decided by the caller
            return None

    return writable_of
