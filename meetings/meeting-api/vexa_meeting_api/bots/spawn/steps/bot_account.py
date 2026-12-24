"""Which bot account a bot joins as, resolved the same way for a fresh request and a queued one."""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.sign_in import BOT_ACCOUNT_PREFIX

NOT_CONFIGURED = "bot accounts are not configured on this deployment"


async def resolve_bot_account(repo: MeetingRepo, bot_accounts: Any, user_id: int, platform: str,
                              native_meeting_id: Optional[str], choice: Optional[str]) -> Optional[dict]:
    """The account for ``choice`` (an id, "default", "none" or None), or None for a guest.

    "default" is the person's most recently verified account for the platform, else a company account
    they may use. The room's memory of how it admitted bots and each account's current load are weighed
    in. Raises ``BotAccountRefused`` when the chosen account cannot be used.
    """
    from vexa_meeting_api.bots.bot_accounts import BotAccountRefused
    from vexa_meeting_api.bots.spawn.room_memory import room_verdict

    if bot_accounts is None:
        if choice not in (None, "default", "none"):
            raise BotAccountRefused(409, NOT_CONFIGURED)
        return None
    room = await room_verdict(repo, platform, native_meeting_id) if choice in (None, "default") else None

    async def load(account: dict) -> int:
        return await repo.count_active_by_userdata(f"{BOT_ACCOUNT_PREFIX}{account['id']}")

    return await bot_accounts.resolve_for_spawn(user_id, platform, choice, room=room, load=load)
