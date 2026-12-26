"""Deleting a meeting: a plan at once, a finished one with its recordings, a running one when it ends."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from fastapi import HTTPException

from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status
from vexa_meeting_api.meeting.retention.hold import HoldRefusal

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

#: What `DELETE /meetings/...` does while the meeting's bot is still in it or finishing.
DELETE_LIVE_ENV = "VEXA_MEETING_DELETE_LIVE"


def delete_live_mode() -> str:
    """``refuse`` (default — the 0.12 contract: 409 until the lifecycle is terminal) or ``stop`` (ask the
    bot to leave, answer 202 ``deletion_scheduled``, delete when the meeting ends). Unknown → refuse."""
    import os

    return "stop" if (os.environ.get(DELETE_LIVE_ENV) or "").strip().lower() == "stop" else "refuse"


_LEAVE_DETAIL = {
    "asked": "The bot is leaving this meeting; its transcript and recordings are deleted when it ends.",
    "shutting_down": "The leave command could not be sent; the bot is being shut down. This meeting's "
                     "transcript and recordings are deleted when it ends.",
    "not_asked": "The bot could not be asked to leave now; this meeting's transcript and recordings are "
                 "deleted when it ends.",
}


def scheduled_body(meeting_id: int, *, bot: str = "asked") -> dict:
    """The answer to a delete while the bot is still running: accepted, finished when it ends.
    ``bot`` says what became of the bot: ``asked`` to leave, ``shutting_down`` (the leave command
    could not be sent, so its container is being stopped) or ``not_asked``."""
    return {"status": "deletion_scheduled", "id": meeting_id, "detail": _LEAVE_DETAIL[bot]}


class MeetingDeletion:
    """Deletes one meeting: the plan's row, or the words and recordings of one that ended."""

    def __init__(self, store: TranscriptStore, redis: RedisBus, log_event: Callable[..., dict], *,
                 artifact_object_deleter: Optional[Callable] = None, artifact_store_check: Optional[Callable] = None,
                 fixture_object_deleter: Optional[Callable] = None, meeting_stopper: Optional[Callable] = None,
                 meeting_deleted: Optional[Callable] = None):
        self.store = store
        self.redis = redis
        self.log_event = log_event
        self.artifact_object_deleter = artifact_object_deleter
        self.artifact_store_check = artifact_store_check
        self.fixture_object_deleter = fixture_object_deleter
        self.meeting_stopper = meeting_stopper
        self.meeting_deleted = meeting_deleted
        self._failed_before: set = set()      # deletions the last pass of the retry could not finish

    async def _delete_when_ended(self, user_id: int, meeting_id: int) -> Optional[dict]:
        """The bot is still running or finishing: ask it to leave and record the deletion, which
        completes when the lifecycle ends (``complete_deferred_delete``). ``None`` = it ended
        meanwhile, so the caller deletes now."""
        marked = await self.store.mark_delete_when_ended(
            user_id, meeting_id, check_recording=self.artifact_store_check)
        if marked is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if marked.get("terminal"):
            return None
        bot = "asked"
        try:
            await self.meeting_stopper(user_id, marked["platform"], marked["native_meeting_id"])
        except HTTPException as e:
            # The deletion is recorded above and completes at the end whatever the stop answers.
            # 404 = no bot left to ask, or it is already leaving. 503 = the command bus is down and
            # the stop has begun shutting the bot down. 422 = no stop for the platform: not asked.
            if e.status_code not in (404, 422, 503):
                raise
            bot = {404: "asked", 503: "shutting_down"}.get(e.status_code, "not_asked")
        self.log_event(
            "meeting_delete_scheduled", audience="user", span="meetings.artifacts.delete",
            user_id=user_id, meeting_id=str(meeting_id), fields={"bot": bot},
        )
        return {"kind": "deferred", "bot": bot}

    async def _owned_row(self, user_id: int, meeting_id: int) -> Optional[dict]:
        """The caller's OWN row by id, read before a delete so its announcement can name the meeting (a
        planned row is gone after). Only when someone listens; None on any failure or a row not theirs."""
        if self.meeting_deleted is None:
            return None
        try:   # slim: the light projection, never a full meetings.data read on the delete path
            got = await self.store.list_meetings(user_id, meeting_id=meeting_id, limit=5, slim=True)
        except Exception:  # noqa: BLE001 — the announcement then names the meeting by id and user only
            return None
        for row in list(got[0] if isinstance(got, tuple) else (got or [])):
            if isinstance(row, dict) and row.get("id") == meeting_id and row.get("user_id") == user_id:
                return row
        return None

    def _announce_deleted(self, row: Optional[dict], user_id: int, meeting_id: int) -> None:
        # A deleted meeting tells the named system targets, so it leaves the owner's list. Only a
        # COMPLETED delete is announced (never a deferred one: that announces when it completes at the end).
        if self.meeting_deleted is None:
            return
        try:
            self.meeting_deleted(row, user_id=user_id, meeting_id=meeting_id)
        except Exception as e:  # noqa: BLE001 — the delete already happened; announcing it is best-effort
            self.log_event("meeting_deleted_announce_failed", audience="system", level="warning",
                      span="meetings.delete", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"error_type": type(e).__name__})

    async def delete(self, user_id: int, meeting_id: int, *, may_defer: bool = True,
                                    account: bool = False, plans: bool = True, by_user: bool = False) -> dict:
        """``plans=False``: a meeting that is a plan by now stays, and is refused as one that has not ended.
        ``by_user``: the person meant this very meeting, so calendar sync does not plan it again."""
        before = await self._owned_row(user_id, meeting_id)
        result = await self.store.delete_planned_meeting(
            user_id, meeting_id, account=account, by_user=by_user) if plans else False
        if result is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        if result is False:
            plan = await self.store.prepare_completed_artifact_deletion(
                user_id, meeting_id, account=account, check_recording=self.artifact_store_check)
            if plan is None:
                raise HTTPException(status_code=404, detail="Meeting not found")
            # VEXA_MEETING_DELETE_LIVE: `refuse` (default) keeps the 0.12 answer, 409 while the
            # lifecycle is not terminal; `stop` asks the bot to leave and deletes at the end (202).
            if (plan.get("error") == "conflict" and may_defer and self.meeting_stopper is not None
                    and delete_live_mode() == "stop"):
                deferred = await self._delete_when_ended(user_id, meeting_id)
                if deferred is not None:
                    return deferred
                plan = await self.store.prepare_completed_artifact_deletion(
                    user_id, meeting_id, account=account, check_recording=self.artifact_store_check)
                if plan is None:
                    raise HTTPException(status_code=404, detail="Meeting not found")
            if plan.get("error") == "conflict":
                raise HTTPException(
                    status_code=409,
                    detail="Meeting artifacts can only be deleted after the lifecycle is terminal",
                )

            recordings = list(plan.get("recordings") or [])
            if recordings and self.artifact_object_deleter is None:
                raise HTTPException(status_code=503, detail="Artifact storage deletion unavailable")
            deleted_objects = 0
            for recording in recordings:
                # Storage FIRST. Any exception deliberately aborts before DB paths/transcripts are
                # scrubbed, so the same owner-scoped request can retry with the original keys.
                deleted_objects += len(await self.artifact_object_deleter({**recording, "meeting_id": meeting_id}))

            if self.fixture_object_deleter is None:
                raise HTTPException(status_code=503, detail="Fixture storage deletion unavailable")
            deleted_objects += len(await self.fixture_object_deleter(user_id, meeting_id))

            finalized = await self.store.finalize_completed_artifact_deletion(user_id, meeting_id, account=account)
            if finalized is None:
                raise HTTPException(status_code=404, detail="Meeting not found")
            if finalized is False:
                raise HTTPException(
                    status_code=409,
                    detail="Meeting artifacts can only be deleted after the lifecycle is terminal",
                )
            self.log_event(
                "meeting_artifacts_deleted", audience="user", span="meetings.artifacts.delete",
                user_id=user_id, meeting_id=str(meeting_id),
                fields={"recordings": len(recordings), "objects": deleted_objects,
                        "already_deleted": bool(plan.get("already_deleted"))},
            )
            self._announce_deleted(before, user_id, meeting_id)
            return {
                "kind": "artifacts", "objects_deleted": deleted_objects,
                "already_deleted": bool(plan.get("already_deleted")),
            }
        self.log_event(
            "meeting_plan_deleted", audience="user", span="meetings.plan.delete",
            user_id=user_id, meeting_id=str(meeting_id), fields={},
        )
        await publish_user_meeting_status(
            self.redis, user_id=user_id, meeting_id=meeting_id, native_id=None,
            status="deleted", when=None, log_event=self.log_event,
        )
        self._announce_deleted(before, user_id, meeting_id)
        return {"kind": "plan"}

    async def complete_deferred(self, user_id: int, meeting_id: int) -> Optional[dict]:
        """Called when a meeting's lifecycle ends: finish a deletion the person asked for while its
        bot was still running. Nothing happens for a meeting nobody asked to delete. Under a legal hold the
        deletion is marked as waiting, and the retention sweep finishes it once the hold is lifted."""
        if not await self.store.delete_when_ended_requested(user_id, meeting_id):
            return None
        try:
            return await self.delete(user_id, meeting_id, may_defer=False)
        except HoldRefusal:
            await self.store.wait_for_hold(user_id, meeting_id)
            self.log_event("meeting_delete_waits_for_hold", audience="user", span="meetings.artifacts.delete",
                           user_id=user_id, meeting_id=str(meeting_id), fields={})
            return None

    async def complete_left_deferred(self) -> int:
        """Retry every deletion asked for while a bot ran whose meeting has ended and is not deleted yet:
        the try at the end failed, or the meeting ended with no bot to report it (a stop ended the row).
        At most ``DEFERRED_DELETES_PER_PASS`` are tried; those that failed in the pass before go after the
        rest, so deletions that keep failing never hold up the others. Returns how many finished."""
        from vexa_meeting_api.outputs.transcripts.ports import DEFERRED_DELETES_PER_PASS

        left = await self.store.deferred_deletes_left()
        line = [m for m in left if m not in self._failed_before] + [m for m in left if m in self._failed_before]
        done, failed = 0, set()
        for user_id, meeting_id in line[:DEFERRED_DELETES_PER_PASS]:
            try:
                await self.complete_deferred(user_id, meeting_id)
                done += 1
            except Exception as e:  # noqa: BLE001 — a later pass tries it again
                failed.add((user_id, meeting_id))
                self.log_event("meeting_delete_on_end_retry_failed", audience="system", level="warning",
                               span="meetings.artifacts.delete", user_id=user_id, meeting_id=str(meeting_id),
                               fields={"error_type": type(e).__name__})
        untried = set(line[DEFERRED_DELETES_PER_PASS:])
        self._failed_before = failed | (self._failed_before & untried)
        return done
