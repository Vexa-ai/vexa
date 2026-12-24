"""What a queued request was allowed when it was made, asked again when its seat comes up."""
from __future__ import annotations

import httpx
import os
from typing import Any, Optional

from vexa_meeting_api.bots.spawn.admission_queue import Refused, StillQueued

#: Workspace roles that may put a meeting into the workspace (``workspace_write``).
WRITE_ROLES = ("owner", "contributor")


class KeysUnavailable(Exception):
    """Identity could not say whether a key is live."""


class IdentityApiKeys:
    """Reads ``GET /internal/users/{id}/api-keys/{key_id}`` on identity's admin-api (internal tier)."""

    def __init__(self, admin_api_url: str, internal_secret: str, timeout_s: float = 5.0) -> None:
        self._url = admin_api_url.rstrip("/")
        self._secret = internal_secret
        self._timeout = timeout_s

    async def is_active(self, user_id: int, key_id: int) -> bool:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(f"{self._url}/internal/users/{int(user_id)}/api-keys/{int(key_id)}",
                                     headers={"X-Internal-Secret": self._secret})
        except Exception as e:  # noqa: BLE001 — any transport fault is "unknown", never "live"
            raise KeysUnavailable(type(e).__name__) from e
        if r.status_code != 200:
            raise KeysUnavailable(f"identity answered {r.status_code}")
        try:
            body = r.json()
        except ValueError as e:
            raise KeysUnavailable("identity answered no JSON") from e
        if not isinstance(body, dict) or not isinstance(body.get("active"), bool):
            raise KeysUnavailable("identity answered no state")
        return body["active"]


class NoApiKeys:
    """A deployment without an identity edge: no key can be confirmed live."""

    async def is_active(self, user_id: int, key_id: int) -> bool:
        raise KeysUnavailable("ADMIN_API_URL / INTERNAL_API_SECRET are not set")


def api_keys_from_env() -> Any:
    url = (os.getenv("ADMIN_API_URL") or "").strip()
    secret = os.getenv("INTERNAL_API_SECRET") or ""
    return IdentityApiKeys(url, secret) if url and secret else NoApiKeys()


async def check_key(keys: Any, user_id: int, key_id: Any) -> None:
    """At admit, the API key that queued the request must still be live, read now from identity.
    Revoked or expired (or no key recorded): ``Refused``. Identity unreadable: ``StillQueued``."""
    if not isinstance(key_id, int) or isinstance(key_id, bool) or key_id <= 0:
        raise Refused("api_key_revoked")
    try:
        active = await keys.is_active(user_id, key_id)
    except KeysUnavailable as e:
        raise StillQueued(f"API key state unreadable: {e}") from e
    if not active:
        raise Refused("api_key_revoked")


async def check_workspace(roles: Any, user_id: int, workspace_id: Optional[str]) -> None:
    """At admit, the requester must still be able to write to the meeting's workspace, read now from
    identity. Not a member or read-only: ``Refused``. Identity unreadable: ``StillQueued``."""
    if not workspace_id:
        return
    from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable

    try:
        role = await roles.role_of(user_id, workspace_id)
    except RoleUnavailable as e:
        raise StillQueued(f"workspace membership unreadable: {e}") from e
    if role not in WRITE_ROLES:
        raise Refused("workspace_access_lost")
