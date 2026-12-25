"""What role a person holds in a workspace, asked of identity.

An answer identity cannot give is an error of its own (`RoleUnavailable`), never a guess in either direction.
"""
from __future__ import annotations

import os
from typing import Optional, Protocol, runtime_checkable

import httpx

#: The roles that may change a meeting bound to the workspace.
EDITOR_ROLES = frozenset({"owner", "contributor"})


class RoleUnavailable(Exception):
    """Identity could not say what role the caller holds."""


@runtime_checkable
class WorkspaceRoles(Protocol):
    """The caller's role in a workspace, as identity records it (``users.data.memberships[]``)."""

    async def role_of(self, user_id: int, workspace_id: str) -> Optional[str]:
        """The role, or None when the caller is not a member. Raises ``RoleUnavailable``."""
        ...


class IdentityWorkspaceRoles:
    """Reads ``GET /internal/users/{id}/memberships`` on identity's admin-api over the internal tier."""

    def __init__(self, admin_api_url: str, internal_secret: str, timeout_s: float = 5.0) -> None:
        self._url = admin_api_url.rstrip("/")
        self._secret = internal_secret
        self._timeout = timeout_s

    async def role_of(self, user_id: int, workspace_id: str) -> Optional[str]:
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                r = await client.get(f"{self._url}/internal/users/{user_id}/memberships",
                                     headers={"X-Internal-Secret": self._secret})
        except Exception as e:  # noqa: BLE001  any transport fault is "unknown", never a role
            raise RoleUnavailable(type(e).__name__) from e
        if r.status_code != 200:
            raise RoleUnavailable(f"identity answered {r.status_code}")
        try:
            answer = r.json()
        except ValueError as e:
            raise RoleUnavailable("identity answered no memberships object") from e
        if not isinstance(answer, dict):
            raise RoleUnavailable("identity answered no memberships object")
        memberships = answer.get("memberships") or []
        if not isinstance(memberships, list):
            raise RoleUnavailable("identity answered no memberships list")
        for m in memberships:
            if isinstance(m, dict) and str(m.get("workspace_id")) == workspace_id:
                role = m.get("role")
                return role if isinstance(role, str) else None
        return None


class NoWorkspaceRoles:
    """A deployment without an identity edge configured: no member's role can be confirmed."""

    async def role_of(self, user_id: int, workspace_id: str) -> Optional[str]:
        raise RoleUnavailable("ADMIN_API_URL / INTERNAL_API_SECRET are not set")


def workspace_roles_from_env() -> WorkspaceRoles:
    """Identity, when `ADMIN_API_URL` and `INTERNAL_API_SECRET` are both set."""
    url = (os.getenv("ADMIN_API_URL") or "").strip()
    secret = os.getenv("INTERNAL_API_SECRET") or ""
    return IdentityWorkspaceRoles(url, secret) if url and secret else NoWorkspaceRoles()
