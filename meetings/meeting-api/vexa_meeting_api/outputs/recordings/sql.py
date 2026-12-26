"""``RecordingRepo`` over Postgres: the ``meetings`` and ``meeting_sessions`` tables, with the
recordings list inside ``meetings.data``."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import String, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.spawn.ports import BOT_WROTE_AT
from vexa_meeting_api.meeting.retention.hold import assert_not_held
from vexa_meeting_api.meeting.retention.sql import SqlHoldCheck
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession, Transcription
from vexa_meeting_api.outputs.recordings.errors import MeetingErased, MeetingNotTerminal
from vexa_meeting_api.outputs.recordings.record import ENDED_STATUSES, settle_deleted_sessions
from vexa_meeting_api.outputs.recordings.shared_access import may_read_shared_recording
from vexa_meeting_api.outputs.transcripts.ports import meeting_is_erased


class SqlAlchemyRecordingRepo(SqlHoldCheck):
    """Every write of the recordings list happens inside ``mutate_recordings``, under
    ``SELECT ... FOR UPDATE`` on the meeting row."""

    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def find_session(self, session_uid):
        async with self._session_factory() as db:
            s = (
                await db.execute(
                    select(MeetingSession).where(MeetingSession.session_uid == session_uid)
                )
            ).scalars().first()
            if not s:
                return None
            return upload_session(s, await self._locked_meeting(db, s.meeting_id))

    async def _locked_meeting(self, db, meeting_id):
        return (
            await db.execute(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
        ).scalars().first()

    async def get_recordings(self, meeting_id):
        async with self._session_factory() as db:
            m = await self._locked_meeting(db, meeting_id)
            if m is None:
                return []
            data = m.data if isinstance(m.data, dict) else {}
            return list(data.get("recordings", []))

    async def mutate_recordings(self, meeting_id, mutator, *, by_bot=False, deleting=False):
        """Lock the row, refuse an erased meeting, run the mutator, write, commit. The lock is held
        from the read to the commit, so uploads and finalizing serialize. A bot's chunk on a
        stopping meeting also stamps ``BOT_WROTE_AT``, which holds the bot's teardown."""
        async with self._session_factory() as db:
            m = await self._locked_meeting(db, meeting_id)
            data = writable_meeting_data(m)
            recordings = list(data.get("recordings", []))
            new_recordings, result = mutator(recordings)
            settle_deleted_sessions(data, recordings, list(new_recordings), by_bot=by_bot, deleting=deleting)
            data["recordings"] = list(new_recordings)
            if by_bot and m.status == "stopping":
                data[BOT_WROTE_AT] = datetime.now(timezone.utc).isoformat()
            m.data = data
            flag_modified(m, "data")
            await db.commit()
            return result

    async def owner_of(self, meeting_id):
        async with self._session_factory() as db:
            m = (await db.execute(select(Meeting).where(Meeting.id == meeting_id))).scalars().first()
            return m.user_id if m else None

    async def meeting_ended(self, meeting_id):
        async with self._session_factory() as db:
            status = (await db.execute(select(Meeting.status).where(Meeting.id == meeting_id))).scalar()
            return status in ENDED_STATUSES

    async def how_it_ended(self, session_uid):
        async with self._session_factory() as db:
            session = (await db.execute(
                select(MeetingSession).where(MeetingSession.session_uid == session_uid))).scalars().first()
            if session is None:
                return None
            newest = (await db.execute(select(func.max(MeetingSession.id)).where(
                MeetingSession.meeting_id == session.meeting_id))).scalar_one()
            m = (await db.execute(select(Meeting).where(Meeting.id == session.meeting_id))).scalars().first()
            if newest != session.id or m is None or m.status not in ("completed", "failed") \
                    or meeting_is_erased(m.data):
                return None
            words = (await db.execute(select(Transcription.id).where(
                Transcription.meeting_id == m.id).limit(1))).first() is not None
            return {"status": m.status, "data": dict(m.data) if isinstance(m.data, dict) else {}, "words": words}

    async def prepare_recording_deletion(self, user_id, recording_id):
        async with self._session_factory() as db:
            # Only the meeting that holds the recording is locked; the containment test is served by the
            # `data` GIN index.
            meetings = (await db.execute(
                select(Meeting).where(Meeting.user_id == user_id,
                                      Meeting.data.contains({"recordings": [{"id": recording_id}]}))
                .with_for_update()
            )).scalars().all()
            for meeting in meetings:
                data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
                recordings = list(data.get("recordings") or [])
                recording = next((r for r in recordings if r.get("id") == recording_id), None)
                if recording is None:
                    continue
                if meeting.status not in ("completed", "failed"):
                    raise MeetingNotTerminal()
                await assert_not_held(db, meeting)
                prepared = {
                    **recording, "deletion_pending": True, "meeting_id": meeting.id,
                }
                data["recordings"] = [
                    prepared if r.get("id") == recording_id else r for r in recordings
                ]
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
                return prepared
            return None

    async def recording_holders(self, recording_id):
        """Served by the ``data`` GIN index: the meetings whose recordings contain the id."""
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.user_id, Meeting.data)
                .where(Meeting.data.contains({"recordings": [{"id": recording_id}]}))
            )).all()
        return [{"meeting_id": row.id, "user_id": row.user_id, "recording": r}
                for row in rows for r in ((row.data or {}).get("recordings") or [])
                if isinstance(r, dict) and r.get("id") == recording_id]

    async def list_meeting_recordings(self, user_id):
        async with self._session_factory() as db:
            rows = (
                await db.execute(select(Meeting).where(Meeting.user_id == user_id))
            ).scalars().all()
            out = []
            for m in rows:
                data = m.data if isinstance(m.data, dict) else {}
                for r in data.get("recordings", []):
                    out.append({**r, "meeting_id": m.id})
            return out

    async def list_shared_recordings(self, user_id, member_workspaces=None, *, meeting_id=None):
        """Index-backed like the meetings list's access union: the viewer branch is the
        ``transcript_viewers`` GIN containment, the workspace branch the bound-workspace column; the
        permission (``share_settings.recording``) is then decided per row by ``shared_access``."""
        # Literal-key `->` / `->>`: the exact expressions of ix_meeting_transcript_viewers_gin and the
        # workspace indexes, so the OR plans as a BitmapOr. `data["k"]` renders the PG14
        # subscript `data['k']` on SQLAlchemy 2.0.54, which no index matches (a seq scan per call).
        viewers = Meeting.data.op("->", return_type=JSONB)(literal_column("'transcript_viewers'"))
        access = [viewers.op("@>")(func.to_jsonb(user_id))]
        if member_workspaces:
            workspace = Meeting.data.op("->>", return_type=String)(literal_column("'workspace_id'"))
            access.append(workspace.in_(list(member_workspaces)))
        stmt = select(Meeting).where(or_(*access), Meeting.user_id != user_id)
        if meeting_id is not None:
            stmt = stmt.where(Meeting.id == int(meeting_id))
        async with self._session_factory() as db:
            rows = (await db.execute(stmt)).scalars().all()
            out = []
            for m in rows:
                data = m.data if isinstance(m.data, dict) else {}
                if may_read_shared_recording(data, user_id, member_workspaces):
                    out.extend({**r, "meeting_id": m.id} for r in data.get("recordings", []))
            return out


def upload_session(session_row: Optional[MeetingSession], meeting_row: Optional[Meeting]) -> Optional[dict]:
    """The session an upload may write to, from its ``meeting_sessions`` row and its meeting row: none
    when the meeting is gone or carries an api.v1 ``ArtifactDeletion`` stamp (its transcript and
    recordings are deleted, or being deleted, and nothing may write them again)."""
    if session_row is None or meeting_row is None or meeting_is_erased(meeting_row.data):
        return None
    return {"meeting_id": session_row.meeting_id, "session_uid": session_row.session_uid}


def writable_meeting_data(meeting_row: Optional[Meeting]) -> dict:
    """A copy of the ``data`` a recordings write may modify, from the meeting row it holds locked —
    or ``MeetingErased`` when the row is gone or carries an api.v1 ``ArtifactDeletion`` stamp. The
    same rule as ``upload_session``, applied again under the write's own lock: the session lookup
    ran before the upload, and a delete may have stamped the row since."""
    if meeting_row is None or meeting_is_erased(meeting_row.data):
        raise MeetingErased(getattr(meeting_row, "id", None))
    return dict(meeting_row.data) if isinstance(meeting_row.data, dict) else {}
