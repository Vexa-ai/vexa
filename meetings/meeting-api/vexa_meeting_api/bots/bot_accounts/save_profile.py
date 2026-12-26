"""The sign-in browser hands over the signed-in profile: it becomes a saved bot account."""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.account_lookup import get_account, require_broker
from vexa_meeting_api.bots.bot_accounts.broker_http import new_account_id
from vexa_meeting_api.bots.bot_accounts.company_policy import owner_of
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerConflict, BrokerError
from vexa_meeting_api.bots.bot_accounts.platforms import PLATFORM_LABELS, SESSION_ID, default_display_name
from vexa_meeting_api.bots.bot_accounts.ports import Ports, BrokerClient
from vexa_meeting_api.bots.bot_accounts.session_watch import finish_session
from vexa_meeting_api.machinery.infra.logs import log_event

#: How long a save holds the lock of its (owner, platform), and how long another save waits for it.
SAVE_LOCK_TTL_S = 30
SAVE_LOCK_WAIT_S = 10.0


async def save_profile(ports: Ports, session_id: str, token: str, files: list) -> tuple[dict, Optional[str]]:
    """Store the profile as the session's account. Returns the answer and the workload to stop once
    the answer is sent."""
    broker = require_broker(ports)
    rec = await _open_session_of(ports, session_id, token)
    owner, platform = rec["owner"], rec["platform"]

    if rec.get("account_id"):
        account_id = rec["account_id"]
        account = await _same_account_again(ports, rec)
        stored = await _put(broker, account_id, account, files, owner)
    else:
        account_id, account = _new_account(rec)
        async with _one_save_at_a_time(ports, owner, platform):
            await room_for_new_account(ports, owner, platform)
            stored = await _put(broker, account_id, account, files, owner)

    rec["account_id"] = account_id
    await finish_session(ports, rec, "saved", None)
    log_event("bot_account_saved", audience="user", span="bot_accounts", user_id=rec["user_id"],
              fields={"account_id": account_id, "owner": owner, "platform": platform, "files": len(files)})
    return {"account_id": stored.get("id", account_id), "files": len(files)}, rec.get("workload_id")


async def room_for_new_account(ports: Ports, owner: str, platform: str) -> None:
    """409 when this owner already holds as many accounts on the platform as their cap allows."""
    cap = ports.settings.account_cap(owner)
    try:
        rows = await require_broker(ports).list([owner], actor=owner)
    except BrokerError as e:
        raise BotAccountRefused(503, str(e)) from None
    held = sum(1 for a in rows if a.get("owner") == owner and a.get("platform") == platform)
    if held >= cap:
        raise BotAccountRefused(409, f"at most {cap} saved {PLATFORM_LABELS[platform]} bot accounts per owner "
                                     "— delete one, or sign an existing one in again")


async def _open_session_of(ports: Ports, session_id: str, token: str) -> dict:
    """The session this token belongs to: 401 for a wrong token, 409 once it is no longer open."""
    rec = await ports.store.load("session", session_id) if SESSION_ID.match(session_id or "") else None
    if rec is None or not records.token_matches(token, rec.get("token_hash")):
        raise BotAccountRefused(401, "invalid browser-session token")
    if rec.get("status") not in records.OPEN_STATUSES or rec.get("expires_ts", 0) <= ports.clock():
        raise BotAccountRefused(409, "this browser session is no longer open")
    return rec


async def _same_account_again(ports: Ports, rec: dict) -> dict:
    """Signing in again: the stored account must still have this owner and platform (409)."""
    owner, platform = rec["owner"], rec["platform"]
    current, _files = await get_account(ports, rec["account_id"], actor=owner)
    if current.get("owner") != owner or current.get("platform") != platform:
        raise BotAccountRefused(409, "the bot account's owner or platform differs")
    return _metadata(rec, rec.get("display_name") or current.get("display_name"))


def _new_account(rec: dict) -> tuple[str, dict]:
    """A fresh id and the account's metadata: owner, platform, who created it, its name."""
    return new_account_id(), _metadata(rec, rec.get("display_name"))


def _metadata(rec: dict, display_name: Optional[str]) -> dict:
    return {"owner": rec["owner"], "platform": rec["platform"], "created_by": owner_of(rec["user_id"]),
            "display_name": display_name or default_display_name(rec["platform"])}


@asynccontextmanager
async def _one_save_at_a_time(ports: Ports, owner: str, platform: str) -> AsyncIterator[None]:
    """A lock per (owner, platform) across replicas, so two saves cannot both pass the count.
    Waits up to `SAVE_LOCK_WAIT_S`, then 409."""
    key = f"{owner}:{platform}"
    deadline = time.monotonic() + SAVE_LOCK_WAIT_S
    while (token := await ports.store.lock(key, ttl_s=SAVE_LOCK_TTL_S)) is None:
        if time.monotonic() >= deadline:
            raise BotAccountRefused(409, "another bot account is being saved for this owner — try again")
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        await ports.store.unlock(key, token)


async def _put(broker: BrokerClient, account_id: str, account: dict, files: list, owner: str) -> dict:
    """Write to the store: 409 when owner or platform differs, 502 when the store fails."""
    try:
        return await broker.put(account_id, account=account, files=files, actor=owner)
    except BrokerConflict:
        raise BotAccountRefused(409, "the bot account's owner or platform differs") from None
    except BrokerError as e:
        raise BotAccountRefused(502, str(e)) from None
