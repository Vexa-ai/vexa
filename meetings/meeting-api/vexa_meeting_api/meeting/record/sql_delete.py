"""Deleting a meeting, and all meetings of an account, over the tables."""
from __future__ import annotations

import logging
from typing import Iterable, Optional

from vexa_meeting_api.meeting.record import deleted_plans
from vexa_meeting_api.meeting.retention.hold import assert_not_held
from vexa_meeting_api.meeting.sharing.sql import deletable, owned_by
from vexa_meeting_api.outputs.transcripts.ports import (
    ACCOUNT_ERASED_FIELD, ARTIFACT_DELETION_FIELD, deletion_stamp, report_unlisted_fields, without_erased_fields,
)

log = logging.getLogger(__name__)


class SqlMeetingDeletion:
    """The deletion part of the store. Uses the session factory of the class it is mixed into."""

    async def account_meetings(self, user_id):
        from datetime import timezone

        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.status, Meeting.platform, Meeting.platform_specific_id, Meeting.created_at,
                       Meeting.data.has_key(ACCOUNT_ERASED_FIELD).label("erased"))
                .where(Meeting.user_id == user_id).order_by(Meeting.id))).all()
        return [{"id": r.id, "status": r.status, "platform": r.platform,
                 "native_meeting_id": r.platform_specific_id, "erased": bool(r.erased),
                 "created_at": r.created_at.replace(tzinfo=timezone.utc).timestamp() if r.created_at else None}
                for r in rows]

    async def mark_account_erased(self, user_id, meeting_id) -> None:
        from datetime import datetime, timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, Meeting.user_id == user_id).with_for_update()
            )).scalars().first()
            if meeting is None:
                return
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            data[ACCOUNT_ERASED_FIELD] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()

    async def delete_planned_meeting(self, user_id, meeting_id, *, account=False, by_user=False) -> "Optional[bool]":
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, deletable(Meeting, user_id, account))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            await assert_not_held(db, meeting)      # before the status: a held call's bot is not asked to leave
            if meeting.status not in ("idle", "scheduled"):
                return False
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            await db.delete(meeting)
            await db.commit()
        if by_user and self._redis is not None:
            try:
                await deleted_plans.note(self._redis, user_id, data)
            except Exception as e:  # noqa: BLE001, the plan is gone, which is what was asked for
                log.warning("meeting %s was deleted and its calendar may plan it again: %s", meeting_id, type(e).__name__)
        return True

    async def deleted_plan_dates(self, user_id, calendar_id: Optional[str], uids: Iterable[str]) -> dict:
        try:
            return await deleted_plans.noted(self._redis, user_id, calendar_id, uids)
        except Exception as e:  # noqa: BLE001, a calendar is followed also while Redis is away; the next read puts it right
            log.warning("the calendar of user %s may plan meetings they deleted: %s", user_id, type(e).__name__)
            return {}

    async def forget_deleted_plans(self, user_id) -> None:
        if self._redis is not None:
            await deleted_plans.forget(self._redis, user_id)

    async def prepare_completed_artifact_deletion(
        self, user_id, meeting_id, *, account=False, check_recording=None
    ) -> "Optional[dict]":
        from datetime import datetime, timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, deletable(Meeting, user_id, account))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("completed", "failed"):
                return {"error": "conflict"}
            await assert_not_held(db, meeting)
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if check_recording is not None:
                for recording in data.get("recordings") or []:
                    check_recording(recording)
            prior = data.get("artifact_deletion") or {}
            already_deleted = bool(
                prior and prior.get("state", "completed") == "completed"
            )
            if not already_deleted:
                data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
                    "pending", prior=prior,
                    at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
            return {
                "meeting_id": meeting.id,
                "recordings": list(data.get("recordings") or []),
                "already_deleted": already_deleted,
            }

    async def mark_delete_when_ended(self, user_id, meeting_id, *, check_recording=None) -> "Optional[dict]":
        from datetime import datetime, timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.outputs.transcripts.ports import DELETE_WHEN_ENDED_FIELD

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, owned_by(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status in ("completed", "failed"):
                return {"terminal": True}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if check_recording is not None:
                for recording in data.get("recordings") or []:
                    check_recording(recording)
            if not data.get(DELETE_WHEN_ENDED_FIELD):
                data[DELETE_WHEN_ENDED_FIELD] = {
                    "requested_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
            return {"platform": meeting.platform, "native_meeting_id": meeting.platform_specific_id}

    async def delete_when_ended_requested(self, user_id, meeting_id) -> bool:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.outputs.transcripts.ports import DELETE_WHEN_ENDED_FIELD

        async with self._session_factory() as db:
            data = (await db.execute(
                select(Meeting.data).where(Meeting.id == meeting_id, owned_by(Meeting, user_id))
            )).scalars().first()
            return bool(isinstance(data, dict) and data.get(DELETE_WHEN_ENDED_FIELD))

    async def deferred_deletes_left(self) -> "list[tuple[int, int]]":
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from sqlalchemy import func, or_, text

        from vexa_meeting_api.outputs.transcripts.ports import (
            DEFERRED_DELETE_SETTLE_S, DEFERRED_DELETES_READ, DELETE_WHEN_ENDED_FIELD, WAITS_FOR_HOLD,
        )

        # Both key tests are served by the `data` GIN index. The clock is the database's, which writes
        # updated_at.
        settled = func.now() - text(f"interval '{int(DEFERRED_DELETE_SETTLE_S)} seconds'")
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.user_id, Meeting.id)
                .where(Meeting.data.has_key(DELETE_WHEN_ENDED_FIELD),
                       ~Meeting.data.contains({ARTIFACT_DELETION_FIELD: {"state": "completed"}}),
                       # A legal hold keeps it: the retention sweep finishes it once the hold is lifted.
                       ~Meeting.data.contains({DELETE_WHEN_ENDED_FIELD: {WAITS_FOR_HOLD: True}}),
                       Meeting.status.in_(("completed", "failed")),
                       or_(Meeting.updated_at.is_(None), Meeting.updated_at < settled))
                .order_by(Meeting.id).limit(DEFERRED_DELETES_READ)
            )).all()
        return [(r.user_id, r.id) for r in rows]

    async def finalize_completed_artifact_deletion(self, user_id, meeting_id, *, account=False) -> "Optional[bool]":
        from datetime import datetime, timezone

        from sqlalchemy import delete, select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription
        from vexa_meeting_api.outputs.transcripts.ports import without_erased_fields

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, deletable(Meeting, user_id, account))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("completed", "failed"):
                return False
            await assert_not_held(db, meeting)
            await db.execute(delete(Transcription).where(Transcription.meeting_id == meeting_id))
            before = meeting.data if isinstance(meeting.data, dict) else {}
            data = without_erased_fields(before)
            data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
                "completed", at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
        report_unlisted_fields(before)

        # The DB tombstone makes this retryable: if Redis cleanup fails, a repeat reaches this same
        # terminal row and tries the cache/stream cleanup again without resurrecting durable data.
        if self._redis is not None:
            from vexa_meeting_api.outputs.transcripts.ports import erased_meeting_cache_keys

            await self._redis.delete(*erased_meeting_cache_keys(meeting_id))
            await self._redis.srem("active_meetings", str(meeting_id))
        return True
