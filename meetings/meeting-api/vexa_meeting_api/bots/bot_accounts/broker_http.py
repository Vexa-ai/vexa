"""BrokerClient over HTTP: every request one signed call to the credential broker that keeps the accounts.

No ``X-Vexa-Identity`` rides these calls: meeting-api acts for a bot, and the assertion's ``actor``
names whom for: ``user:<id>``, ``company`` or ``meeting-api``.
"""
from __future__ import annotations

import base64
import json
import os
import uuid
from typing import Any, Optional

from vexa_meeting_api.bots.bot_accounts import broker_assertion
from vexa_meeting_api.bots.bot_accounts.errors import (
    BrokerConflict,
    BrokerError,
    BrokerNotConfigured,
    BrokerNotFound,
    BrokerPreconditionFailed,
)

BROKER_URL_ENV = "VEXA_BOT_ACCOUNTS_BROKER_URL"
BROKER_KEY_FILE_ENV = "VEXA_BOT_ACCOUNTS_KEY_FILE"
#: The one route for bot accounts, the one for a person's chosen Default per platform, the one for their LiveKit server.
BROKER_PATH = "/api/internal/bot-account"
DEFAULTS_PATH = "/api/internal/default-credential"
LIVEKIT_PATH = "/api/internal/livekit-server"
#: What each route's answer must hold.
ANSWERS = {BROKER_PATH: ("accounts", list), DEFAULTS_PATH: ("defaults", dict), LIVEKIT_PATH: ("server", (dict, type(None)))}
ROLE = "bots"


def broker_from_env(env: Optional[dict] = None) -> Optional["HttpBrokerClient"]:
    """The configured broker client, or ``None`` when either setting is unset or the key file does
    not exist yet (the feature then answers 409 ``NOT_CONFIGURED``). A key file that exists but is
    unusable (unreadable, short, published) is a configuration fault: ``BrokerNotConfigured``, so the
    boot can refuse it loudly."""
    env = os.environ if env is None else env
    url = (env.get(BROKER_URL_ENV) or "").strip()
    key_file = (env.get(BROKER_KEY_FILE_ENV) or "").strip()
    if not url or not key_file:
        return None
    if not os.path.exists(key_file):
        # A deployment upgraded from before bot accounts has the path wired but no key yet (the key
        # generator runs once, at a stack's first start). That is "not configured", said once, not a
        # refused boot: meetings keep running, and the feature answers 409 until the key exists.
        print(json.dumps({"event": "bot_accounts_unconfigured", "service": "meeting-api",
                          "reason": "VEXA_BOT_ACCOUNTS_KEY_FILE names no file yet"}), flush=True)
        return None
    try:
        key = broker_assertion.load_key(key_file)
    except broker_assertion.KeyUnavailable as e:
        raise BrokerNotConfigured(f"VEXA_BOT_ACCOUNTS_KEY_FILE is not usable: {e}") from None
    return HttpBrokerClient(url, key)


def new_account_id() -> str:
    return uuid.uuid4().hex


def _encode_files(files: list[tuple[str, bytes]]) -> list[dict]:
    return [{"path": p, "data": base64.b64encode(d).decode("ascii")} for p, d in files]


def _decode_files(entries: Any) -> list[tuple[str, bytes]]:
    out: list[tuple[str, bytes]] = []
    for e in entries or []:
        out.append((str(e["path"]), base64.b64decode(e["data"])))
    return out


class HttpBrokerClient:
    """Signs each request as role ``bots``. The assertion binds the method, the exact path and the SHA-256 of the
    exact body bytes, so the bytes signed are the bytes sent."""

    def __init__(self, base_url: str, key: bytes, *, client: Any = None, timeout: float = 15.0):
        self._url = base_url.rstrip("/")
        self._key = key
        self._client = client
        self._timeout = timeout

    async def _call(self, body: dict, *, actor: str, path: str = BROKER_PATH) -> dict:
        raw = json.dumps(body, separators=(",", ":")).encode()
        header = broker_assertion.sign(
            self._key, role=ROLE, actor=actor, session=f"bot-accounts-{uuid.uuid4().hex}",
            method="POST", path=path, body=raw,
        )
        headers = {broker_assertion.HEADER: header, "content-type": "application/json"}
        try:
            if self._client is not None:
                resp = await self._client.post(f"{self._url}{path}", content=raw,
                                               headers=headers, timeout=self._timeout)
            else:
                import httpx

                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(f"{self._url}{path}", content=raw, headers=headers)
        except Exception as e:  # noqa: BLE001 — any transport failure is one typed fault
            raise BrokerError(f"the bot-account store could not be reached ({type(e).__name__})") from None
        if resp.status_code == 404:
            raise BrokerNotFound("no such bot account")
        if resp.status_code == 409:
            raise BrokerConflict("the bot account's owner or platform differs")
        if resp.status_code == 412:
            raise BrokerPreconditionFailed("the bot account was signed in again or signed out since this bot started")
        if resp.status_code in (401, 403):
            raise BrokerNotConfigured("the bot-account store refused meeting-api's assertion")
        if resp.status_code != 200:
            raise BrokerError(f"the bot-account store answered {resp.status_code}")
        try:
            out = resp.json()
        except ValueError:
            raise BrokerError("the bot-account store answered a body that is not JSON") from None
        field, kind = ANSWERS[path]
        if not isinstance(out, dict) or field not in out or not isinstance(out[field], kind):
            raise BrokerError("the bot-account store answered an unexpected body")
        return out

    async def list(self, owners: list[str], *, actor: str) -> list[dict]:
        out = await self._call({"action": "list", "owners": list(owners)}, actor=actor)
        return list(out["accounts"])

    async def get(self, account_id: str, *, actor: str) -> tuple[dict, list[tuple[str, bytes]]]:
        out = await self._call({"action": "get", "id": account_id}, actor=actor)
        if not out["accounts"]:
            raise BrokerNotFound("no such bot account")
        return out["accounts"][0], _decode_files(out.get("files"))

    async def put(self, account_id: str, *, account: dict, files: list[tuple[str, bytes]],
                  actor: str, if_verified_at: Optional[str] = None) -> dict:
        body = {"action": "put", "id": account_id,
                "account": {k: account[k] for k in ("owner", "platform", "display_name", "created_by")},
                "files": _encode_files(files)}
        if if_verified_at is not None:
            body["if_verified_at"] = if_verified_at
        out = await self._call(body, actor=actor)
        if not out["accounts"]:
            raise BrokerError("the bot-account store stored nothing")
        return out["accounts"][0]

    async def state(self, account_id: str, state: str, *, actor: str) -> dict:
        out = await self._call({"action": "state", "id": account_id, "state": state}, actor=actor)
        if not out["accounts"]:
            raise BrokerNotFound("no such bot account")
        return out["accounts"][0]

    async def delete(self, account_id: str, *, actor: str) -> Optional[dict]:
        out = await self._call({"action": "delete", "id": account_id}, actor=actor)
        return out["accounts"][0] if out["accounts"] else None

    async def defaults(self, owner: str, *, actor: str) -> dict:
        out = await self._call({"action": "read", "owner": owner}, actor=actor, path=DEFAULTS_PATH)
        return dict(out["defaults"])

    async def set_default(self, owner: str, platform: str, account_id: Optional[str], *, actor: str,
                          if_id: Optional[str] = None) -> dict:
        body = ({"action": "set", "owner": owner, "provider": platform, "id": account_id} if account_id
                else {"action": "clear", "owner": owner, "provider": platform, **({"if_id": if_id} if if_id else {})})
        out = await self._call(body, actor=actor, path=DEFAULTS_PATH)
        return dict(out["defaults"])

    async def livekit_server(self, user_id: int, action: str, **fields: Any) -> tuple[Optional[dict], Optional[str]]:
        who = f"user:{user_id}"
        out = await self._call({"action": action, "owner": who, **fields}, actor=who, path=LIVEKIT_PATH)
        return out["server"], out.get("token")
