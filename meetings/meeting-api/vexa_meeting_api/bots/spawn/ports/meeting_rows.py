"""A meeting row: find it, read it fresh, write it, end it."""
from __future__ import annotations

from typing import Callable, Optional, Protocol, runtime_checkable


@runtime_checkable
class MeetingRows(Protocol):
    async def find_active(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The caller's open meeting for the room, or None. A row here means the room is taken."""
        ...

    async def find_active_rows(self, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
        """Every open row the caller has for the room, newest first, `stopping` included.
        A stop means the meeting, not one bot, so the stop route needs all of them."""
        ...

    async def find_active_rows_bound(
        self,
        platform: str,
        native_meeting_id: str,
        workspace_ids: list[str],
    ) -> list[dict]:
        """Every open row for the room bound to one of these workspaces, whoever owns it, newest first.
        It only scopes the rows; the caller checks the role."""
        ...

    async def find_latest(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        """The caller's most recent meeting for the room in any status; continue_meeting reuses it when ended."""
        ...

    async def find_by_container(self, *, bot_container_id: str) -> Optional[dict]:
        """The meeting a workload belongs to and its latest session:
        `{meeting_id, status, session_uid, stop_requested, respawn_retired}`, or None."""
        ...

    async def get_meeting(self, meeting_id: int) -> Optional[dict]:
        """One row by id, read now. Never served from a snapshot: its readers exist because the row may have changed."""
        ...

    async def create_meeting(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
    ) -> dict:
        """Insert a row in `requested` and return it. No dedup and no seat count: see Seats."""
        ...

    async def set_bot_container(self, *, meeting_id: int, bot_container_id: str) -> dict:
        """Record the workload the runtime assigned and return the row."""
        ...

    async def note_start(self, *, bot_container_id: str, heard: str) -> Optional[dict]:
        """Keep on the row that names this workload what its start heard (START_HEARD), under the row's lock:
        `{meeting_id, session_uid, both}`. None, and nothing written, once its bot has reported."""
        ...

    async def fail_meeting(
        self,
        *,
        meeting_id: int,
        reason: str,
        failure_stage: Optional[str] = "requested",
        completion_reason: str = "start_failed",
        data: Optional[dict] = None,
        only_if: Optional[Callable[[str, Optional[dict]], bool]] = None,
        unstarted_only: bool = False,
        workload: Optional[str] = None,
    ) -> Optional[dict]:
        """End a meeting as `failed` by id, for a start that died before any session could carry the status.
        A recorded stop outranks `completion_reason`. `only_if` and `unstarted_only` are asked under the row's lock;
        a row that fails them is left alone and the answer is None. `failure_stage=None` writes no stage."""
        ...

    async def merge_meeting_data(self, meeting_id: int, patch: dict, *, quiet: bool = False,
                                 only_if: Optional[dict] = None) -> bool:
        """Merge `patch` into the row's `data` under its lock; a None value removes the key.
        `quiet` leaves `updated_at` alone, so a sweep's own note does not make the row look alive.
        With `only_if`, nothing is written unless `data` still holds each of its values, so of two
        callers that ask for the same values one gets them. Whether it was written."""
        ...


#: ``data`` key: a workload that nothing may run as any more, until the runtime deleted it or does not know
#: it: the one named by a row that a new start ended (``ENDED_BY_START``), and one that the runtime reported
#: or refused as not started (its own call to the substrate may only have had no answer). Whoever writes it
#: deletes it after the commit, and the reconcile sweep goes on with what is left.
WORKLOAD_LEFT = "workload_left"

#: ``data`` key: what a start heard of the workload it asked for, ``{"workload", "heard"}``. ``NO_ANSWER``:
#: its create call got no answer. ``START_FAILED``: the runtime reported that it did not start. Whoever
#: writes the second of the two ends the row. It stays on the ended row: a bot that reports from this
#: workload all the same is stopped (``lifecycle/callbacks/bot_events.py``).
START_HEARD = "start_heard"
NO_ANSWER, START_FAILED = "no_answer", "start_failed"

#: The ``failure_reason`` of an account's own ``stale_requested`` rows that its new start in the room ends,
#: as its owner's stop would.
ENDED_BY_START = "ended by a new start in the same room; no bot had joined"


def both_heard(data: dict, workload: str, heard: str) -> bool:
    """Add ``heard`` of ``workload`` to a row's ``data``; True, with ``WORKLOAD_LEFT``, once both are
    there. What was heard of an earlier workload of the row goes."""
    was = data.get(START_HEARD)
    known = set(was.get("heard") or ()) if isinstance(was, dict) and was.get("workload") == workload else set()
    known.add(heard)
    data[START_HEARD] = {"workload": workload, "heard": sorted(known)}
    both = known >= {NO_ANSWER, START_FAILED}
    if both:
        data[WORKLOAD_LEFT] = workload
    return both


def not_started(workload: str) -> dict:
    """The marks of a row whose start the runtime refused."""
    return {START_HEARD: {"workload": workload, "heard": [START_FAILED]}, WORKLOAD_LEFT: workload}
