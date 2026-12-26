"""AdminOracle over identity: is this person an instance admin, are they the admin account."""
from __future__ import annotations

import os
import time
from typing import Any, Callable

from vexa_meeting_api.bots.bot_accounts.company_policy import NO_ROLES

IDENTITY_URL_ENV = "ADMIN_API_URL"
INTERNAL_API_SECRET_ENV = "INTERNAL_API_SECRET"
ROLES_PATH = "/internal/users/{user_id}/is-admin"
ROLES_CACHE_TTL_S = 30.0


class HttpAdminOracle:
    """Answers are cached per person. An unset URL or secret, an unreachable identity, a non-200 or a
    malformed body is `NO_ROLES`, and a failure is never cached."""

    def __init__(self, admin_api_url: str, internal_secret: str, *, client: Any = None,
                 ttl_s: float = ROLES_CACHE_TTL_S, clock: Callable[[], float] = time.monotonic):
        self._url = (admin_api_url or "").rstrip("/")
        self._secret = internal_secret or ""
        self._client = client
        self._ttl = ttl_s
        self._clock = clock
        self._cache: dict[int, tuple[float, dict]] = {}

    @classmethod
    def from_env(cls) -> "HttpAdminOracle":
        return cls(os.getenv(IDENTITY_URL_ENV) or "", os.getenv(INTERNAL_API_SECRET_ENV) or "")

    async def roles(self, user_id: int) -> dict:
        if not (self._url and self._secret):
            return dict(NO_ROLES)
        now = self._clock()
        hit = self._cache.get(user_id)
        if hit and hit[0] > now:
            return dict(hit[1])
        url = self._url + ROLES_PATH.format(user_id=int(user_id))
        headers = {"X-Internal-Secret": self._secret}
        try:
            if self._client is not None:
                r = await self._client.get(url, headers=headers, timeout=5.0)
            else:
                import httpx

                async with httpx.AsyncClient(timeout=5.0) as client:
                    r = await client.get(url, headers=headers)
            if r.status_code != 200:
                return dict(NO_ROLES)
            body = r.json()
        except Exception:  # noqa: BLE001 — fail closed: neither role
            return dict(NO_ROLES)
        if not isinstance(body, dict):
            return dict(NO_ROLES)
        out = {"is_admin": body.get("is_admin") is True,
               "admin_account": body.get("admin_account") is True}
        self._cache[user_id] = (now + self._ttl, out)
        return dict(out)
