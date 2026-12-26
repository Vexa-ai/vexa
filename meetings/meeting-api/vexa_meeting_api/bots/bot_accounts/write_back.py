"""A meeting bot takes its account's profile at launch and hands the rotated one back at teardown."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.bot_accounts.account_lookup import SERVICE_ACTOR, get_account, require_broker
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError, BrokerPreconditionFailed
from vexa_meeting_api.bots.bot_accounts.ports import Ports


class StaleSignIn(BotAccountRefused):
    """409: the account was signed in again or signed out since this bot started, or the bot's
    sign-in is unknown. An older profile never replaces a newer sign-in."""


async def restore_files(ports: Ports, account_id: str) -> list:
    """The account's profile files, for the bot that joins as it."""
    _account, files = await get_account(ports, account_id, actor=SERVICE_ACTOR)
    return files


async def write_back(ports: Ports, account_id: str, files: list, *, signed_in_at: Optional[str]) -> dict:
    """Store a bot's rotated profile only while the account is `ok` and still at the sign-in the bot
    was spawned from (`signed_in_at`: the account's `verified_at` recorded at spawn). The store
    checks both under its lock, so every bot of one sign-in may write (the last wins) and none of an
    older one. Raises `StaleSignIn`; 502 when the store fails."""
    if not signed_in_at:
        raise StaleSignIn(409, "this bot's sign-in is unknown: its profile is not written back")
    broker = require_broker(ports)
    account, _ = await get_account(ports, account_id, actor=SERVICE_ACTOR)
    try:
        return await broker.put(account_id, account=account, files=files, actor=account["owner"],
                                if_verified_at=signed_in_at)
    except BrokerPreconditionFailed:
        raise StaleSignIn(409, "the bot account was signed in again or signed out since this bot "
                                 "started: its profile is not written back") from None
    except BrokerError as e:
        raise BotAccountRefused(502, str(e)) from None
