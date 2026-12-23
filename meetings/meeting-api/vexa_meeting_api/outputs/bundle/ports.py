"""What the bundle needs from outside. It owns no table and no store method of its own: an import
is the writes the product already makes, in order.

Recordings and object storage are ``vexa_meeting_api.outputs.recordings.RecordingRepo`` and ``Storage``.
"""
from __future__ import annotations

from datetime import datetime
from typing import Awaitable, Callable, Optional, Protocol, runtime_checkable

from vexa_meeting_api.outputs.recordings import RecordingRepo, Storage

#: ``recordings.finalize_master``: make a recording's master current and return its object key.
Finalize = Callable[..., Awaitable[Optional[str]]]


@runtime_checkable
class BundleMeetings(Protocol):
    """The meeting rows and transcript as an export reads them and an import writes them."""

    async def list_meetings(self, user_id: int, *, meeting_id: Optional[int] = None,
                            member_workspaces: "set[str] | None" = None,
                            metadata_filter: Optional[dict] = None) -> list[dict]:
        """Meetings the caller can see; ``shared`` is False on the ones they own."""
        ...

    async def get_transcript_by_id(self, user_id: int, meeting_id: int) -> Optional[dict]:
        """The meeting's transcript document, with its ``segments``."""
        ...

    async def create_planned_meeting(self, user_id: int, *, platform: str,
                                     native_meeting_id: Optional[str], title: Optional[str],
                                     auto_join: bool) -> dict:
        """A planned row owned by the caller."""
        ...

    async def annotate_meeting(self, user_id: int, meeting_id: int, *, title: Optional[str],
                               metadata: dict, notes: Optional[str]) -> Optional[dict]: ...

    async def complete_transcript_import(self, user_id: int, meeting_id: int, *, segments: list,
                                         started_at: datetime, ended_at: datetime, source: str,
                                         session_uid: str) -> Optional[dict]:
        """Store the segments and complete the row. The last write of an import."""
        ...

    async def delete_planned_meeting(self, user_id: int, meeting_id: int) -> Optional[bool]: ...
