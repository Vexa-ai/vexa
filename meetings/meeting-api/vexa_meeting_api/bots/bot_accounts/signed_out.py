"""A bot found its account signed out: mark the account, and tell the meeting how to fix it."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.bot_accounts.account_lookup import SERVICE_ACTOR
from vexa_meeting_api.bots.bot_accounts.company_policy import owner_of
from vexa_meeting_api.bots.bot_accounts.errors import BrokerError
from vexa_meeting_api.bots.bot_accounts.join_as import SIGNED_OUT_REMEDY
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.lifecycle import CompletionReason

#: The completion reason of a bot whose restored profile was not signed in.
AUTH_SESSION_MISSING = CompletionReason.AUTH_SESSION_MISSING.value


async def on_terminal(ports: Ports, meeting_row: dict, completion_reason: Optional[str]) -> Optional[dict]:
    """Called when a meeting ends. For a bot that joined as an account and ended
    `auth_session_missing`: set the account `signed_out` and return
    `{"bot_account": {id, state: "signed_out", remedy}}` for the meeting's data; None otherwise, and None
    when the account was signed in again after the bot started, since the bot speaks only of the older
    sign-in. Logs `bot_account_signed_out`; a failure of the store is logged (`bot_account_signout_failed`)
    and the meeting still gets its answer."""
    data = (meeting_row or {}).get("data") or {}
    account_id = data.get("bot_account_id")
    if not account_id or completion_reason != AUTH_SESSION_MISSING or ports.broker is None:
        return None
    if await _signed_in_again(ports, meeting_row, account_id, data.get("bot_account_verified_at")):
        return None
    try:
        await ports.broker.state(account_id, "signed_out", actor=SERVICE_ACTOR)
    except BrokerError as e:
        log_event("bot_account_signout_failed", audience="system", level="warning",
                  span="bot_accounts", meeting_id=str(meeting_row.get("id")),
                  fields={"account_id": account_id, "error": type(e).__name__})
    log_event("bot_account_signed_out", audience="user", span="bot_accounts",
              user_id=meeting_row.get("user_id"), meeting_id=str(meeting_row.get("id")),
              fields={"account_id": account_id})
    return {"bot_account": {"id": account_id, "state": "signed_out", "remedy": SIGNED_OUT_REMEDY}}


async def _signed_in_again(ports: Ports, meeting_row: dict, account_id: str,
                           bot_signed_in_at: Optional[str]) -> bool:
    """The account holds a newer sign-in than the one the bot started with. Read from the listing, which
    carries no profile files. False when the bot recorded none, or the account cannot be read."""
    if not bot_signed_in_at:
        return False
    try:
        listed = await ports.broker.list([owner_of(int(meeting_row["user_id"])), "company"], actor=SERVICE_ACTOR)
    except (BrokerError, KeyError, TypeError, ValueError):
        return False
    account = next((a for a in listed if a.get("id") == account_id), None)
    if account is None:
        return False
    verified_at = account.get("verified_at")
    return bool(verified_at) and verified_at != bot_signed_in_at
