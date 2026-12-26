"""A person's Default account per platform: the one a bot joins as when no account is named."""
from __future__ import annotations

import asyncio

from vexa_meeting_api.bots.bot_accounts.account_lookup import visible_account
from vexa_meeting_api.bots.bot_accounts.company_policy import owner_of, usable
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event

#: How long a default bot waits for the store of saved accounts. A hung store makes the bot a guest, never a slow spawn.
DEFAULT_LIST_TIMEOUT_S = 2.0


async def set_default(ports: Ports, user_id: int, account_id: str, on: bool) -> dict:
    """`on` makes this account the person's Default for its platform; `off` clears it only while it
    is this one, in one compare-and-clear in the store. A company account must be usable to them (403).
    Logs `bot_account_default`."""
    account = await visible_account(ports, user_id, account_id)
    if account.get("owner") == "company":
        roles = await ports.admin.roles(user_id)
        if not usable(account, user_id=user_id, policy=ports.policy(), roles=roles):
            raise BotAccountRefused(403, "this company bot account is not available to you")
    mine, platform = owner_of(user_id), account.get("platform")
    try:
        chosen = await ports.broker.set_default(mine, platform, account_id if on else None, actor=mine,
                                               if_id=None if on else account_id)
    except BrokerError as e:
        raise BotAccountRefused(503, str(e)) from None
    log_event("bot_account_default", audience="user", span="bot_accounts", user_id=user_id,
              fields={"account_id": account_id, "platform": platform, "on": bool(on)})
    return {"account_id": account_id, "platform": platform, "default": chosen.get(platform) == account_id}


async def chosen_defaults(ports: Ports, owner: str) -> dict:
    """`{platform: account_id}` for this owner. A store that cannot answer in time is no choice:
    a list or a spawn never fails on it."""
    get = getattr(ports.broker, "defaults", None)
    if get is None:
        return {}
    try:
        return dict(await asyncio.wait_for(get(owner, actor=owner), DEFAULT_LIST_TIMEOUT_S) or {})
    except (BrokerError, asyncio.TimeoutError):
        return {}
