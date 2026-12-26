"""A bot that joins as a bot account reads that account's profile before it launches."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from vexa_meeting_api.bots.session_profile.errors import AccountRefused, ProfileRefused
from vexa_meeting_api.bots.session_profile.live_bot import has_ended, is_newest, newest_session_of_meeting
from vexa_meeting_api.bots.session_profile.ports import AccountProfiles, SessionRows
from vexa_meeting_api.bots.session_profile.upload_body import files_body
from vexa_meeting_api.machinery.infra.logs import log_event


@dataclass
class Restore:
    rows: SessionRows
    accounts: Optional[AccountProfiles]

    async def __call__(self, meeting_id: int, session_uid: str) -> dict:
        """409 when bot accounts are not configured; 404 when the meeting was not spawned on an
        account; 403 unless this is the meeting's newest session, still running, on that same account;
        502 when the profile store does not answer. Logs the file count, never a byte."""
        account_id = await self._account_of(meeting_id)
        latest = await newest_session_of_meeting(self.rows, session_uid)
        if (
            not is_newest(latest, session_uid=session_uid, meeting_id=meeting_id)
            or (latest.get("data") or {}).get("bot_account_id") != account_id
            or has_ended(latest)
        ):
            raise ProfileRefused(403, "this session is not the live bot of its bot account",
                                 reason="not the live bot of this account")
        try:
            files = await self.accounts.restore_files(account_id)
        except AccountRefused as e:
            if e.status == 503:
                raise ProfileRefused(502, "the profile store did not answer")
            raise ProfileRefused(e.status, e.detail)
        log_event("bot_account_restored", audience="system", span="bot_accounts",
                  meeting_id=str(meeting_id), fields={"account_id": account_id, "files": len(files)})
        return files_body(files)

    async def _account_of(self, meeting_id: int) -> str:
        if self.accounts is None or not self.accounts.configured:
            raise ProfileRefused(409, "bot accounts are not configured on this deployment")
        meeting = await self.rows.get_meeting(meeting_id)
        account_id = ((meeting or {}).get("data") or {}).get("bot_account_id")
        if not account_id:
            raise ProfileRefused(404, "this session was not spawned with a bot account")
        return account_id
