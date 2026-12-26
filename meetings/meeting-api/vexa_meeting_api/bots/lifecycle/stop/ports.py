"""What a stop needs from outside: the meeting rows, and the runtime's workloads."""
from __future__ import annotations

from typing import Any, Callable, Optional, Protocol, runtime_checkable


@runtime_checkable
class StopRows(Protocol):
    """The meeting rows, as a stop reads and writes them. The store of `bots/spawn` satisfies it."""

    async def find_active_rows(self, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
        """Every row of the user for the room that has not ended, newest first."""
        ...

    async def find_latest(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The user's newest row for the room, ended or not."""
        ...

    async def get_meeting(self, meeting_id: int) -> Optional[dict]:
        ...

    async def list_sessions(self, *, meeting_id: int) -> list[str]:
        """The meeting's session uids, oldest first."""
        ...

    async def update_meeting_status(self, *, session_uid: str, status: str, data: dict,
                                    only_from: Optional[str] = None) -> Optional[dict]:
        """Write a status and merge data, only while the row is still at `only_from`; None when it was not."""
        ...

    async def merge_meeting_data(self, meeting_id: int, data: dict, *, quiet: bool = False) -> Any:
        ...

    async def fail_meeting(self, *, meeting_id: int, reason: str, failure_stage: Optional[str],
                           completion_reason: str, data: Optional[dict] = None,
                           only_if: Optional[Callable[[str, dict], bool]] = None,
                           unstarted_only: bool = False, workload: Optional[str] = None) -> Optional[dict]:
        """End the row as failed, under the row lock, while its condition still holds; None when it did not."""
        ...


@runtime_checkable
class Workloads(Protocol):
    """The runtime (runtime.v1), as far as a stop uses it."""

    async def delete_workload(self, workload_id: str) -> Any:
        """Delete one workload. Raises WorkloadUnknown when the runtime does not know it."""
        ...
