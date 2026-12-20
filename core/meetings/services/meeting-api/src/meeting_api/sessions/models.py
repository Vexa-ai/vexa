"""The meeting-api SQLAlchemy models — the per-service mirror of the backing-stack
``meetings`` / ``transcriptions`` / ``meeting_sessions`` tables.

SELF-CONTAINED per-service mirror (the SSOT is ``identity/services/admin-api/.../schema/
models.py``). Co-located here — NOT imported across the lane seam — for the same reason
``obs.py`` is duplicated per service: it keeps the cross-domain import-boundary gates
(``gate:isolation-py`` / ``gate:graph-py``) clean while binding the SAME physical Postgres
schema (identical table names + columns). ``gate:isolation-py`` PRE-ALLOWS a ``meeting_api →
admin_api`` edge for these models, but we DO NOT take it: mirroring keeps the monolith
import-free of the identity domain (no real edge is created), exactly as the folded collector
already did.

SQLAlchemy is imported at MODULE load, so this module is only imported lazily by the production
``bot_spawn`` / ``recordings`` / ``collector.adapters`` paths at runtime — never during the gate
venv's test run (the in-memory fakes never touch it). That is why ``pyproject.toml`` carries no
``greenlet`` pin.

Recordings + notes live in ``meetings.data`` JSONB (there is NO separate recordings table — see
``schema/MIGRATION-0001-drop-recordings.md``). ``MeetingSession`` keys N sessions per meeting by
``session_uid`` (one per bot connection), the linkage ``bot_spawn`` eager-creates on spawn and
``recordings`` looks up on chunk upload.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    case,
    event,
    exists,
    inspect,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func, text

Base = declarative_base()


class Meeting(Base):
    __tablename__ = "meetings"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    platform = Column(String(100), nullable=False)
    platform_specific_id = Column(String(255), index=True, nullable=True)
    status = Column(String(50), nullable=False, default="requested", index=True)
    bot_container_id = Column(String(255), nullable=True)
    start_time = Column(DateTime, nullable=True)
    end_time = Column(DateTime, nullable=True)
    # recordings[] are stored in this JSONB blob — NOT in a `recordings` table.
    data = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=lambda: {})
    created_at = Column(DateTime, server_default=func.now(), index=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    transcriptions = relationship("Transcription", back_populates="meeting")
    sessions = relationship(
        "MeetingSession", back_populates="meeting", cascade="all, delete-orphan"
    )

    @property
    def native_meeting_id(self):
        return self.platform_specific_id

    __table_args__ = (
        Index(
            "ix_meeting_user_platform_native_id_created_at",
            "user_id", "platform", "platform_specific_id", "created_at",
        ),
        Index("ix_meeting_data_gin", "data", postgresql_using="gin"),
        # #800: the collector's list_meetings UNIONs three access branches, one scan path each —
        # owner top-N, transcript-share containment, workspace top-N. The whole-column GIN above
        # cannot serve a containment probe on the `transcript_viewers` key alone, and the
        # single-column created_at index invites the catastrophic backward-walk plan the UNION
        # exists to avoid.
        # ⚠ PROD ROLLOUT: build these CONCURRENTLY out-of-band before deploying (vexa-platform
        # O-book O4); in-band CREATE INDEX locks `meetings` under live traffic.
        Index("ix_meeting_user_created_at", "user_id", "created_at"),
        Index("ix_meeting_transcript_viewers_gin",
              text("(data -> 'transcript_viewers') jsonb_path_ops"), postgresql_using="gin"),
        Index("ix_meeting_workspace_created_at", text("(data ->> 'workspace_id')"), "created_at"),
        # #1222: the list_view sort is (non-terminal pin, MEETING EVENT time, id) — see
        # collector/adapters.py list_meetings — so the owner/workspace union branches need THAT
        # key index-walkable, not created_at. `meeting_event_time()` is the IMMUTABLE SQL wrapper
        # for COALESCE(data.scheduled_at, start_time, created_at); the admin-api schema sync
        # creates it (_sync_functions) before any index DDL, so a metadata.create_all from THIS
        # mirror alone (no function in the DB) cannot build these two — run the admin-api sync or
        # MIGRATION-0005 first. The expressions must stay verbatim-equal to the query's ORDER BY
        # or the planner won't substitute the index.
        Index("ix_meeting_user_event_order", "user_id",
              text("(status IN ('active', 'awaiting_admission', 'joining', 'requested', "
                   "'scheduled', 'stopping'))"),
              text("meeting_event_time(data, start_time, created_at)"),
              "id"),
        Index("ix_meeting_workspace_event_order", text("(data ->> 'workspace_id')"),
              text("(status IN ('active', 'awaiting_admission', 'joining', 'requested', "
                   "'scheduled', 'stopping'))"),
              text("meeting_event_time(data, start_time, created_at)"),
              "id"),
        # ROB1/ROB2 DB-level backstop: at most ONE ACTIVE (non-terminal) meeting per
        # (user, platform, native_meeting_id). A unique PARTIAL index — terminal rows
        # (completed/failed) are NOT covered, so continue_meeting can reopen a prior terminal row and
        # a user can re-meet the same native id once the previous run ends. Concurrent duplicate
        # spawns that slip past the in-txn advisory-lock dedup (e.g. across meeting-api processes) hit
        # this index → IntegrityError → mapped to DuplicateMeeting in create_meeting_guarded.
        Index(
            "uq_meeting_active_user_platform_native",
            "user_id", "platform", "platform_specific_id",
            unique=True,
            postgresql_where=text("status NOT IN ('completed', 'failed')"),
        ),
    )


class Transcription(Base):
    __tablename__ = "transcriptions"

    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id"), nullable=False, index=True)
    start_time = Column(Float, nullable=False)
    end_time = Column(Float, nullable=False)
    text = Column(Text, nullable=False)
    speaker = Column(String(255), nullable=True)
    language = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    session_uid = Column(String, nullable=True, index=True)
    segment_id = Column(String, nullable=True)
    # transcript.v1 `Source` — how the row was attributed; `chat` marks an in-meeting chat line
    # (speaker = sender), which GET /bots/{platform}/{native}/chat reads back. NULL on speech rows
    # from producers that never stamped one.
    source = Column(String(32), nullable=True)

    meeting = relationship("Meeting", back_populates="transcriptions")

    __table_args__ = (
        Index("ix_transcription_meeting_start", "meeting_id", "start_time"),
        # The segment identity the db-writer upserts on (ON CONFLICT (meeting_id, segment_id)
        # WHERE segment_id IS NOT NULL) — mirrors the AUTHORITATIVE admin-api schema
        # (admin_api.schema.models), which owns the table; kept in sync here so a
        # metadata.create_all from this mirror builds the same shape.
        Index("ix_transcription_meeting_segment", "meeting_id", "segment_id",
              unique=True, postgresql_where=segment_id.isnot(None)),
    )


class MeetingSession(Base):
    """N sessions per meeting, keyed by ``session_uid``: one per launch, and only the spawn creates them.

    ``bot_spawn.request_bot`` creates the row for every launch it makes (a first launch, a Meet respawn's pod, a continued
    meeting, a claimed plan), with ``session_uid`` == the ``connectionId`` minted into the bot's invocation; a bot that
    reconnects keeps its session. The newest row is the bot that runs the meeting: the lifecycle callback applies only its
    reports. ``recordings`` looks the row up by ``session_uid`` when the bot uploads a chunk, so the upload finds its
    meeting even before the bot reports ``active``.
    """

    __tablename__ = "meeting_sessions"

    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id"), nullable=False, index=True)
    session_uid = Column(String, nullable=False, index=True)
    session_start_time = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    meeting = relationship("Meeting", back_populates="sessions")

    __table_args__ = (
        UniqueConstraint("meeting_id", "session_uid", name="_meeting_session_uc"),
    )


@event.listens_for(Meeting, "before_update")
def _keep_the_age_of_a_start(mapper, connection, m) -> None:
    """``sessions.stale_requested`` judges a ``requested`` row with no session by ``updated_at``, the time of
    its start. A write that leaves it ``requested`` (a title, a calendar's event, a mark of a sweep) does
    not renew that time, whoever writes it."""
    columns = inspect(m).attrs
    if m.status != "requested" or columns.status.history.has_changes() or columns.updated_at.history.added:
        return
    m.updated_at = case(
        (exists().where(MeetingSession.meeting_id == Meeting.id), func.now()),
        else_=func.coalesce(Meeting.updated_at, func.now()))
