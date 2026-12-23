"""What the profile routes need from outside: meeting rows, bot accounts, and the deployment's store."""
from __future__ import annotations

from typing import Optional, Protocol


class SessionRows(Protocol):
    """The meeting behind a bot's session."""

    async def get_meeting(self, meeting_id: int) -> Optional[dict]: ...

    async def get_meeting_by_session(self, *, session_uid: str) -> Optional[dict]:
        """The meeting row, with ``latest_session_uid``: the newest session of that meeting."""
        ...

    async def latest_auth_session(self, identity_key: str) -> Optional[dict]:
        """``{session_uid, meeting_id, status, end_time, updated_at}`` of the newest session spawned on
        the deployment's signed-in profile."""
        ...


class AccountProfiles(Protocol):
    """Profiles kept per bot account. ``bot_accounts.BotAccounts`` is the production side; both calls
    raise ``AccountRefused``."""

    @property
    def configured(self) -> bool: ...

    async def restore_files(self, account_id: str) -> list[tuple[str, bytes]]: ...

    async def write_back(
        self, account_id: str, files: list[tuple[str, bytes]], *, signed_in_at: Optional[str]
    ) -> dict:
        """Stores the whole profile. 409 when the account was signed in again, or signed out, since
        ``signed_in_at``."""
        ...


class SessionWriter(Protocol):
    async def put(self, key: str, data: bytes) -> None:
        """Store ``data`` at ``key`` in the bucket the bots restore from."""
        ...
