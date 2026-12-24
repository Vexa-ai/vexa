"""Which bot account a new bot joins as, or none: the bot then joins as a guest."""
from __future__ import annotations

import asyncio
import random
from typing import Awaitable, Callable, Optional

from vexa_meeting_api.bots.bot_accounts import default_account, feature
from vexa_meeting_api.bots.bot_accounts.account_lookup import visible_account
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company, owner_of, usable
from vexa_meeting_api.bots.bot_accounts.default_account import chosen_defaults
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError
from vexa_meeting_api.bots.bot_accounts.platforms import ACCOUNT_ID, MEETING_PLATFORM_ACCOUNT
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.bots.bot_accounts.settings import account_meeting_cap
from vexa_meeting_api.machinery.infra.logs import log_event

SIGNED_OUT_REMEDY = "browser_session_open"
#: The one room verdict for which a default bot may take a company account.
ROOM_NEEDS_SIGN_IN = "needs_sign_in"

#: An account to the live meetings on it now.
Load = Callable[[dict], Awaitable[int]]


async def resolve_for_spawn(ports: Ports, user_id: int, meeting_platform: str, choice: Optional[str], *,
                            room: Optional[str] = None, load: Optional[Load] = None) -> Optional[dict]:
    """`choice` is an account id, `"default"` (also when absent) or `"none"`.

    A named account is held to every rule and refused loudly. A default never refuses: anything
    wrong with it means a guest bot."""
    choice = "default" if choice is None else choice
    if choice == "none":
        return None
    platform = MEETING_PLATFORM_ACCOUNT.get(meeting_platform)
    if choice != "default":
        return await _named_account(ports, user_id, choice, meeting_platform, platform, load)
    return await _default_account(ports, user_id, platform, room, load)


async def _named_account(ports: Ports, user_id: int, account_id: str, meeting_platform: str,
                         platform: Optional[str], load: Optional[Load]) -> dict:
    """In this order: a well-formed id (422), the feature on (403), a platform bots can sign in to
    (422), visible (404), usable when the company's (403), the meeting's platform (422), signed in
    (409 with the remedy), under its meeting limit (409)."""
    if not isinstance(account_id, str) or not ACCOUNT_ID.match(account_id):
        raise BotAccountRefused(422, "bot_account must be a bot account id, 'default' or 'none'")
    if not ports.feature_on():
        # VEXA_FEATURES without browser_bots closes the explicit signed-in path too, with the
        # /bot-accounts routes' own refusal body.
        raise BotAccountRefused(403, feature.refusal(feature.FEATURE, feature.SUMMARY))
    if platform is None:
        raise BotAccountRefused(422, f"a {meeting_platform} bot cannot join as a bot account")
    account = await visible_account(ports, user_id, account_id)
    if account.get("owner") == "company":
        roles = await ports.admin.roles(user_id)
        if not usable(account, user_id=user_id, policy=ports.policy(), roles=roles):
            raise BotAccountRefused(403, "this company bot account is not available to you")
    if account.get("platform") != platform:
        raise BotAccountRefused(
            422, f"bot account {account_id} is a {account.get('platform')} account; this meeting needs {platform}")
    if account.get("state") != "ok":
        raise BotAccountRefused(409, {
            "detail": f"bot account {account_id} is signed out — sign it in again",
            "bot_account": {"id": account_id, "state": account.get("state"), "remedy": SIGNED_OUT_REMEDY},
        })
    if load is not None and await load(account) >= account_meeting_cap():
        raise BotAccountRefused(409, (
            f"bot account {account_id} is already in {account_meeting_cap()} meetings, its limit; "
            "send the bot without naming an account and Vexa picks a free one"))
    return account


async def _default_account(ports: Ports, user_id: int, platform: Optional[str], room: Optional[str],
                           load: Optional[Load]) -> Optional[dict]:
    """First that fits, each needing state `ok` and room under the meeting limit:
    1. the person's chosen Default (a company one only for a room that needs sign-in, and usable to them);
    2. their own most recently verified account;
    3. for a room that needs sign-in, a usable company account picked at random.
    None when the feature is off, the store of saved accounts is absent or slow (`bot_account_default_unavailable`),
    or every company account is full (`bot_account_pool_full`)."""
    if ports.broker is None or platform is None or not ports.feature_on():
        return None
    if not await _could_hold_any_account(ports, user_id):
        return None
    mine = owner_of(user_id)
    chosen_task = asyncio.ensure_future(chosen_defaults(ports, mine))   # alongside the list: one wait, not two
    try:
        accounts = await asyncio.wait_for(ports.broker.list([mine, "company"], actor=mine),
                                          default_account.DEFAULT_LIST_TIMEOUT_S)
    except (BrokerError, asyncio.TimeoutError) as e:
        chosen_task.cancel()
        log_event("bot_account_default_unavailable", audience="system", level="warning",
                  span="bot_accounts", user_id=user_id,
                  fields={"error": "timeout" if isinstance(e, asyncio.TimeoutError) else str(e)})
        return None
    ok = [a for a in accounts if a.get("platform") == platform and a.get("state") == "ok"]

    def newest(rows):
        return max(rows, key=lambda a: a.get("verified_at") or "", default=None)

    # The person's chosen Default for this platform comes first, while it is still listed,
    # ok and usable to them and has room; anything else about it falls through to the rule below, never to a refusal.
    chosen_id = (await chosen_task).get(platform)
    chosen = next((a for a in ok if a.get("id") == chosen_id), None) if chosen_id else None
    if chosen is not None and chosen.get("owner") == "company" and room is not None and room != ROOM_NEEDS_SIGN_IN:
        chosen = None                                 # a company Default keeps the pool's room rule
    if chosen is not None and chosen.get("owner") == "company":
        roles = await ports.admin.roles(user_id)
        if not usable(chosen, user_id=user_id, policy=ports.policy(), roles=roles):
            chosen = None
    if chosen is not None and (load is None or await load(chosen) < account_meeting_cap()):
        return chosen
    own = newest([a for a in ok if a.get("owner") == mine])
    if own is not None and (load is None or await load(own) < account_meeting_cap()):
        return own
    if room is not None and room != ROOM_NEEDS_SIGN_IN:
        return None                                   # anonymous admits here, or nobody knows yet
    company = [a for a in ok if a.get("owner") == "company"]
    if not company:
        return None
    roles = await ports.admin.roles(user_id)
    policy = ports.policy()
    mine_ok = [a for a in company if usable(a, user_id=user_id, policy=policy, roles=roles)]
    cap = account_meeting_cap()
    free = [a for a in mine_ok if load is None or await load(a) < cap]
    if not free:
        if mine_ok:
            log_event("bot_account_pool_full", audience="system", level="warning", span="bot_accounts",
                      user_id=user_id, fields={"accounts": len(mine_ok), "cap": cap})
        return None
    return random.choice(free)


async def _could_hold_any_account(ports: Ports, user_id: int) -> bool:
    """With sessions narrowed, a person who may open none and use no company account has no account
    to join as: the store is not asked at all."""
    if ports.settings.sessions_who == "all":
        return True
    roles = await ports.admin.roles(user_id)
    return manages_company(roles, sessions_who=ports.settings.sessions_who) or usable(
        {"owner": "company"}, user_id=user_id, policy=ports.policy(), roles=roles)
