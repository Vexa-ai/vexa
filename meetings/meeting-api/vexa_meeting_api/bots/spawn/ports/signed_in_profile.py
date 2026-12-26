"""Which meetings hold a stored signed-in browser profile."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class SignedInProfile(Protocol):
    async def find_active_by_userdata(self, userdata_s3_path: str) -> Optional[dict]:
        """Any account's open meeting started with this profile, or None: one stored session runs one bot.
        A row marked WORKLOAD_LEFT still holds it, whatever its status."""
        ...

    async def count_active_by_userdata(
        self,
        userdata_s3_path: str,
        exclude_meeting_id: Optional[int] = None,
    ) -> int:
        """How many open meetings of any account carry this profile: the load on one bot account."""
        ...

    async def latest_auth_session(self, userdata_s3_path: str) -> Optional[dict]:
        """The newest session started with this profile, any status: `{meeting_id, session_uid, status, end_time,
        updated_at}`. Only that session may write the profile back."""
        ...
