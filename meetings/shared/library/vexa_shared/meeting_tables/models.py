"""``meetings``, ``transcriptions`` and ``meeting_sessions``, declared once, with the two tables that say how
long a meeting is kept: ``legal_holds`` and ``retention_policies``.

Recordings and notes live in ``meetings.data``; there is no recordings table.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func, text

from vexa_shared.meeting_tables.index_texts import (MEETING_EVENT_TIME_SQL, listed_first_sql,
                                                    not_terminal_sql)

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
    data = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"), default=lambda: {})
    created_at = Column(DateTime, server_default=func.now(), index=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    transcriptions = relationship("Transcription", back_populates="meeting")
    sessions = relationship("MeetingSession", back_populates="meeting", cascade="all, delete-orphan")

    @property
    def native_meeting_id(self):
        return self.platform_specific_id

    # On a live database the indexes below are created CONCURRENTLY, out of band, before the release
    # that needs them: an in-band CREATE INDEX locks `meetings` under traffic.
    __table_args__ = (
        Index("ix_meeting_user_platform_native_id_created_at",
              "user_id", "platform", "platform_specific_id", "created_at"),
        Index("ix_meeting_data_gin", "data", postgresql_using="gin"),
        # Listing meetings is a UNION of three ways in, one index each: the owner's, a shared
        # transcript's viewers, a workspace's.
        Index("ix_meeting_user_created_at", "user_id", "created_at"),
        Index("ix_meeting_transcript_viewers_gin",
              text("(data -> 'transcript_viewers') jsonb_path_ops"), postgresql_using="gin"),
        Index("ix_meeting_workspace_created_at", text("(data ->> 'workspace_id')"), "created_at"),
        # The list's sort: live meetings first, then the meeting's own time, then id.
        Index("ix_meeting_user_event_order", "user_id",
              text(listed_first_sql()), text(MEETING_EVENT_TIME_SQL), "id"),
        Index("ix_meeting_workspace_event_order", text("(data ->> 'workspace_id')"),
              text(listed_first_sql()), text(MEETING_EVENT_TIME_SQL), "id"),
        # At most one meeting that has not ended per (user, platform, link). Two requests that pass
        # the in-transaction check at once meet here; the second becomes DuplicateMeeting.
        Index("uq_meeting_active_user_platform_native",
              "user_id", "platform", "platform_specific_id",
              unique=True, postgresql_where=text(not_terminal_sql())),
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
    # transcript.v1 `Source`: how the row was attributed. `chat` marks an in-meeting chat line, whose
    # speaker is its sender. NULL on speech rows whose producer set none.
    source = Column(String(32), nullable=True)

    meeting = relationship("Meeting", back_populates="transcriptions")

    __table_args__ = (
        Index("ix_transcription_meeting_start", "meeting_id", "start_time"),
        # What the transcript writer upserts on.
        Index("ix_transcription_meeting_segment", "meeting_id", "segment_id",
              unique=True, postgresql_where=segment_id.isnot(None)),
    )


class MeetingSession(Base):
    """One bot connection to a meeting, keyed by ``session_uid``: one per launch, created only by the
    launch.

    ``session_uid`` is the connection id put into the bot's invocation; a bot that reconnects keeps its
    session. The newest row is the bot that runs the meeting: only its status reports are applied. An
    uploaded recording chunk finds its meeting through this row, before the bot reports ``active``.
    """

    __tablename__ = "meeting_sessions"

    id = Column(Integer, primary_key=True, index=True)
    meeting_id = Column(Integer, ForeignKey("meetings.id"), nullable=False, index=True)
    session_uid = Column(String, nullable=False, index=True)
    session_start_time = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    meeting = relationship("Meeting", back_populates="sessions")

    __table_args__ = (
        UniqueConstraint("meeting_id", "session_uid", name="_meeting_session_uc"),
    )


class LegalHold(Base):
    """A decision that nothing of a meeting, an account or a workspace may be deleted. In force until
    ``lifted_at`` is set; the row stays after that, as the record of who held what, and when."""

    __tablename__ = "legal_holds"

    id = Column(Integer, primary_key=True)
    scope = Column(String(16), nullable=False)                 # meeting, account or workspace
    target = Column(Text, nullable=False)                      # the meeting's, account's or workspace's id
    reason = Column(Text, nullable=False)
    placed_by = Column(Integer, nullable=False)                # the user id of the person who placed it
    placed_as = Column(String(16), nullable=False)             # operator or owner
    placed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    lifted_by = Column(Integer, nullable=True)
    lifted_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_legal_holds_in_force", "scope", "target", postgresql_where=text("lifted_at IS NULL")),
    )


class RetentionPolicy(Base):
    """After how many days the meetings of an account or a workspace are erased. No row, no age."""

    __tablename__ = "retention_policies"

    scope = Column(String(16), primary_key=True)               # account or workspace
    target = Column(Text, primary_key=True)
    days = Column(Integer, nullable=False)
    set_by = Column(Integer, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
