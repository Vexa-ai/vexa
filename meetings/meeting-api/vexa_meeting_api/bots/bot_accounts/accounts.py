"""BotAccounts: the object the routes, the spawn and the lifecycle hold. Each method is one flow file."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from vexa_meeting_api.bots.bot_accounts import (
    default_account,
    delete_account,
    join_as,
    list_accounts,
    reap,
    save_profile,
    session_watch,
    sign_in_session,
    signed_out,
    verify,
    view_ticket,
    write_back,
)
from vexa_meeting_api.bots.bot_accounts.browser_workload import stop_browser
from vexa_meeting_api.bots.bot_accounts.ports import Ports


@dataclass
class BotAccounts(Ports):
    """The ports (see `Ports`) and, over them, everything a caller may ask."""

    # a person and their accounts
    async def list_for(self, user_id: int) -> dict:
        return await list_accounts.list_for(self, user_id)

    async def set_default(self, user_id: int, account_id: str, on: bool) -> dict:
        return await default_account.set_default(self, user_id, account_id, on)

    async def delete_account(self, user_id: int, account_id: str) -> dict:
        return await delete_account.delete_account(self, user_id, account_id)

    # signing an account in
    async def open_session(self, user_id: int, body: dict) -> dict:
        return await sign_in_session.open_session(self, user_id, body)

    async def owned_session(self, user_id: int, session_id: str, *, refresh: bool = True) -> dict:
        return await session_watch.owned_session(self, user_id, session_id, refresh=refresh)

    @staticmethod
    def session_view(rec: dict) -> dict:
        return session_watch.session_view(rec)

    async def close_session(self, user_id: int, session_id: str) -> dict:
        return await session_watch.close_session(self, user_id, session_id)

    async def mint_ticket(self, rec: dict) -> str:
        return await view_ticket.mint_ticket(self, rec)

    async def ticket_for(self, user_id: int, session_id: str) -> dict:
        return await view_ticket.ticket_for(self, user_id, session_id)

    async def take_ticket(self, session_id: str, ticket: str) -> Optional[dict]:
        return await view_ticket.take_ticket(self, session_id, ticket)

    async def save_profile(self, session_id: str, token: str, files: list) -> tuple[dict, Optional[str]]:
        return await save_profile.save_profile(self, session_id, token, files)

    # checking an account is still signed in
    async def verify(self, user_id: int, account_id: str) -> dict:
        return await verify.verify(self, user_id, account_id)

    async def check_profile(self, check_id: str, token: str) -> list:
        return await verify.check_profile(self, check_id, token)

    async def check_result(self, check_id: str, token: str, body: Any) -> tuple[dict, Optional[str]]:
        return await verify.check_result(self, check_id, token, body)

    # a meeting bot that joins as an account
    async def resolve_for_spawn(self, user_id: int, meeting_platform: str, choice: Optional[str], *,
                                room: Optional[str] = None, load=None) -> Optional[dict]:
        return await join_as.resolve_for_spawn(self, user_id, meeting_platform, choice, room=room, load=load)

    async def restore_files(self, account_id: str) -> list:
        return await write_back.restore_files(self, account_id)

    async def write_back(self, account_id: str, files: list, *, signed_in_at: Optional[str]) -> dict:
        return await write_back.write_back(self, account_id, files, signed_in_at=signed_in_at)

    async def on_terminal(self, meeting_row: dict, completion_reason: Optional[str]) -> Optional[dict]:
        return await signed_out.on_terminal(self, meeting_row, completion_reason)

    # housekeeping
    async def reap(self) -> int:
        return await reap.reap(self)

    async def stop_workload(self, workload_id: Optional[str], *, why: str) -> None:
        """Stop a sign-in or check browser once its last answer has been sent."""
        await stop_browser(self, workload_id, why=why)

    def host_for(self, workload_id: str) -> str:
        return self.settings.host_for(workload_id)
