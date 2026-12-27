"""Ports (Protocols) — the seams that let the SAME ``create_app`` / ``ingest`` run with real
adapters in production and injected fakes in tests.

The transcripts talk to two collaborators:

  * **Postgres / Redis** as the transcript store — the meeting record (``meeting.data`` JSONB +
    transcript segments) is read for ``GET /transcripts`` / ``GET /meetings`` and authorized for
    ``POST /ws/authorize-subscribe`` (``router.py``); the segment-ingestion worker
    appends new segments (``ingest.py``).
  * **Redis** as the bus — the worker XREADGROUPs the ``transcription_segments`` stream
    (``stream_worker.py``) and PUBLISHes change-only updates to
    ``tc:meeting:{id}:mutable`` (``services/redis.md`` — the pubsub the gateway ``/ws`` fans in).

Each collaborator is a ``typing.Protocol`` so the app depends on BEHAVIOR, not a concrete client.
``sql.py`` and ``redis_bus.py`` supply the production implementations (SQLAlchemy/redis-asyncio); the eval +
conformance harness supply in-process fakes (an in-memory store + fakeredis). Both satisfy these
Protocols structurally — no inheritance required.
"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, AsyncIterator, Callable, Iterable, Optional, Protocol, runtime_checkable

from vexa_meeting_api.outputs.transcripts.cursor import retracted_key


#: The meeting-row field a typed delete of a meeting's transcript and recordings stamps — api.v1's
#: ``MeetingResponse.data.artifact_deletion`` (schema ``ArtifactDeletion``), which agent-api and the
#: terminal read to show the meeting as deleted. ``deletion_stamp`` is its one shape.
ARTIFACT_DELETION_FIELD = "artifact_deletion"
#: ``Meeting.data`` key: when deleting the whole account finished with this meeting (ISO-8601, Z).
ACCOUNT_ERASED_FIELD = "account_erased_at"
#: api.v1 ``ArtifactDeletion.state`` — both mean the transcript and recordings are gone. Pinned to the
#: sealed schema by ``vexa_meeting_api/meeting/record/tests/test_deletion_stamp.py``.
ARTIFACT_DELETION_STATES = ("pending", "completed")
_DELETION_SCOPE = "primary_transcript_recording_and_fixture_storage"
_DELETION_BACKUP_RESIDUALS = "expire_under_deployment_retention_policy"


#: ``meeting.data`` key set when a meeting is deleted while its bot still runs; the deletion then
#: completes at the terminal lifecycle callback.
DELETE_WHEN_ENDED_FIELD = "delete_when_ended"
#: Set inside it when a legal hold kept that deletion from being done; it is done once the hold is lifted.
WAITS_FOR_HOLD = "waits_for_hold"
#: How many such deletions one pass of the retry tries at most, and how many waiting ones it reads.
DEFERRED_DELETES_PER_PASS = 50
DEFERRED_DELETES_READ = 1000
#: A meeting that ended less than this long ago is left to its own end, which runs the delete itself.
DEFERRED_DELETE_SETTLE_S = 60


def deferred_delete_left(status: Any, data: Any) -> bool:
    """A meeting that ended, was deleted while its bot ran, and whose deletion has not completed."""
    if status not in ("completed", "failed") or not isinstance(data, dict) or not data.get(DELETE_WHEN_ENDED_FIELD):
        return False
    if isinstance(data.get(DELETE_WHEN_ENDED_FIELD), dict) and data[DELETE_WHEN_ENDED_FIELD].get(WAITS_FOR_HOLD):
        return False    # a legal hold keeps it; the retention sweep finishes it once the hold is lifted
    stamp = data.get(ARTIFACT_DELETION_FIELD)
    return not (isinstance(stamp, dict) and stamp.get("state", "completed") == "completed")


#: ``meeting.data`` key: when somebody's words were taken out of this transcript, ``[{"at", "segments"}]``. Whose
#: they were is not kept.
SPEAKERS_ERASED_FIELD = "speakers_erased"

#: Who asked in the meeting's chat to be left out: their names, until what they said before is erased (``refusals.py``).
REFUSED_SPEAKERS_FIELD = "refused_speakers"

#: The silencing of one person in the recording, and the times it needs until it is done (``outputs/silence``).
SILENCING_FIELD = "recording_silencing"
SILENCING_TIMES_FIELD = "recording_silencing_times"


def takes_no_more_words(data: Any) -> bool:
    """Whether nothing may be added to this meeting's transcript any more: it was deleted, or one person's words
    were taken out of it. The row does not know whose, so a late line cannot be told from theirs."""
    return isinstance(data, dict) and bool(data.get(ARTIFACT_DELETION_FIELD) or data.get(SPEAKERS_ERASED_FIELD))


def deletion_stamp(state: str, *, at: str, prior: "Optional[dict]" = None) -> dict:
    """The ``ArtifactDeletion`` value for ``state`` (``pending`` while the delete runs, ``completed``
    once it is done), at time ``at`` (ISO-8601, Z). A pending stamp keeps the first request time."""
    if state == "pending":
        return {"state": "pending", "requested_at": (prior or {}).get("requested_at") or at,
                "scope": _DELETION_SCOPE, "backup_residuals": _DELETION_BACKUP_RESIDUALS}
    if state == "completed":
        return {"state": "completed", "completed_at": at,
                "scope": _DELETION_SCOPE, "backup_residuals": _DELETION_BACKUP_RESIDUALS}
    raise ValueError(f"not an ArtifactDeletion state: {state!r}")


def meeting_is_erased(data: Any) -> bool:
    """Whether a meeting's ``data`` carries an ``ArtifactDeletion`` stamp — its transcript and
    recordings are being deleted (``pending``) or deleted (``completed``), and nothing may write them
    again. A value present in another shape still reads as erased (fail closed: a reader that missed
    a reshaped stamp would bring deleted data back) and is reported."""
    stamp = data.get(ARTIFACT_DELETION_FIELD) if isinstance(data, dict) else None
    if stamp is None:
        return False
    if not (isinstance(stamp, dict) and stamp.get("state") in ARTIFACT_DELETION_STATES):
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event("artifact_deletion_unreadable", audience="operator", level="warning",
                  span="meetings.deletion", fields={"type": type(stamp).__name__})
    return True


#: What a finished meeting's row keeps in ``data`` when the meeting is erased. Everything else goes, also a field that is
#: not known here: one that names somebody or quotes what was said cannot be left by forgetting it. A new field that has
#: to outlive the meeting, because billing or the calendar sync reads it, is added here; one with people in it is not, nor
#: the title: it often names somebody.
KEPT_FIELDS = frozenset({
    # the meeting, and where it belongs
    "scheduled_at", "calendar_scheduled_at", "end_at", "cancelled_at", "constructed_meeting_url", "meeting_url", "workspace_id",
    "workspace_source", "workspace_unbound", "room", "room_principal", "share_settings",
    # the calendar event it came from, by which the calendar sync knows that this event is over
    "calendar_uid", "calendar_managed", "calendar_connection_id", "calendar_name", "calendar_event_ref",
    "calendar_sources", "auto_join", "auto_join_user_set", "auto_join_waiting", "auto_join_last_attempt",
    "auto_join_next_retry", "booking",
    # what the bot was asked to do
    "transcribe_enabled", "recording_enabled", "transcription_language", "transcription_provider",
    "voice_agent_enabled", "max_bot_time", "bot_account_id", "bot_account_verified_at", "auth_userdata_path", "call",
    "voice_note", "webhook_url", "webhook_events", "bot_hot", "bot_hot_used", "bot_hot_before",
    # how its runs went, and what they count for
    "status_transition", "completion_reason", "completion_history", "failure_stage",
    "join_evidence", "bot_hot_ran", "bot_resources", "stop_requested", "stop_requested_at", "bot_wrote_at",
    "start_heard", "workload_left", "meet_respawn", "waiting_told_again", "admission_queue",
    "stt_fault", "recording_fault", "transcript_gaps", "transcript_finalize_failed", "segments_captured",
    "service_authority", "service_provenance", "billing_treatment", "transcript_import", "upload",
    # which hosts were sent the participants' sound
    "outbound_events",
    # the deletion
    ARTIFACT_DELETION_FIELD, DELETE_WHEN_ENDED_FIELD, ACCOUNT_ERASED_FIELD,
})
_HOT_RAN = {"join", "capture", "joined", "confirm", "audio_ms", "no_audio_ms", "audio_signal", "source", "version", "sha256",
            "key_id", "fallback", "load_ms", "requested"}
#: The kept fields in which texts, names or the calendar's copy of an event may lie, and the keys that stay in them at any
#: depth: ids, codes, times and counts. Every other key goes, as above: a text that explains a failure may quote a page, an
#: address or a name. ``doors/outbound/stored_text.py`` lists the fields with free text (``TEXT_KEYS``).
KEPT_WITHIN = {
    "share_settings": {"recording"},
    "calendar_sources": {"id", "name", "uid", "auto_join", "bot_name"},
    "status_transition": {"from", "to", "timestamp", "timestamp_source", "source", "completion_reason", "failure_stage"},
    "completion_history": {"completion_reason", "failure_stage", "reopened_at"},
    "join_evidence": {"reason", "attribution", "source", "stage", "lobby_budget_ms", "node",
                      "timings", "time_to_lobby_ms", "time_in_lobby_ms", "total_ms",
                      "platform_response", "call", "status", "codes", "refused_at", "cta"},
    "call": {"session_id", "transcribed", "transcription_switchable", "max_duration_sec"},   # no room, no server
    "stt_fault": {"kinds", "kind", "count", "status", "first_at", "total"},
    "recording_fault": {"kind"},
    "transcript_gaps": {"start", "end", "absolute_start_time", "absolute_end_time"},
    "bot_hot_ran": _HOT_RAN,
    "bot_hot_before": _HOT_RAN | {"bot_hot", "bot_hot_ran", "variant", "reason", "rollout_rev", "fingerprint", "launched",
                                  "status", "completion_reason", "stopped"},
    "meet_respawn": {"attempts", "at", "refused", "signed_in"},        # how the room admits a bot (room_memory.py)
    "outbound_events": {"participant_audio_hosts"},
}


#: What goes with the meeting, by name. A field in neither list goes too, and ``report_unlisted_fields`` names it in the
#: log, so that one that should have been kept is noticed.
GONE_FIELDS = frozenset({
    # what was planned, written, said and recorded, and who was there
    "title", "name", "agenda", "notes", "docs", "metadata", "attendees", "participants", "retained_context", "speaker_events",
    "chat_messages", "recordings", "recording_deleted_sessions", "processed", "transcription_run", "gap_fill", "audio_levels",
    "voices", "voices_lines",
    # whose words were taken out or refused, and the silencing of one person in the recording
    "speakers_erased", "refused_speakers", "recording_silencing", "recording_silencing_times", "chat_leave_out_words",
    # who may read it
    "share_grants", "share_removed", "share_viewers", "transcript_viewers",
    # texts about failures, which may quote a page or name somebody
    "reason", "failure_reason", "last_error", "error_details", "auto_join_error", "bot_logs", "bot_logs_truncated",
    # what a run needed while it ran, and what was sent for it
    "source", "source_keep", "queued_request", "leave_times", "leave_times_held", "chat_notice_first", "chat_unavailable",
    "webhook_delivery", "webhook_deliveries", "transcript_finalize_retried_at",
    # how loud the call was
    "audio_levels",
    # the key its webhooks were signed with: the last one is sent from the row as it was read before the erase
    "webhook_secret",
})
_FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,47}")
_reported: set = set()


#: Fields that say, by being there, that transcription failed for a part of the meeting. What a meeting is charged for is
#: worked out from them, also after the erase, so one that was filled stays filled whatever it held.
_FAULT_LEFT = {"stt_fault": {"kind": "unknown"}, "transcript_gaps": [{}]}


#: Texts beside settings and codes, in two more kept fields.
LOST_WITHIN = {"bot_hot": "problems", "service_authority": "message"}

#: The known codes of a platform's answer, the rollout's variants a launch was not given, and host names.
_WHOLE = ("codes", "stopped", "participant_audio_hosts")


def _only(keys: set, value: Any) -> Any:
    """The named keys of an object, or of each object of a list. In a list, what is no object goes. Kept whole: those in
    ``_WHOLE``."""
    if isinstance(value, dict):
        return {k: v if k in _WHOLE else _only(keys, v) for k, v in value.items() if k in keys}
    return [_only(keys, v) for v in value if isinstance(v, dict)] if isinstance(value, list) else value


def without_erased_fields(data: dict) -> dict:
    """``data`` after the erase. Doing it again changes nothing, which is how a row is known to be erased."""
    kept = {key: value for key, value in data.items() if key in KEPT_FIELDS}
    for field, keys in KEPT_WITHIN.items():
        if field in kept:
            kept[field] = _only(keys, kept[field]) if isinstance(kept[field], (dict, list)) else None
    for field, key in LOST_WITHIN.items():
        if isinstance(kept.get(field), dict):
            kept[field] = {k: v for k, v in kept[field].items() if k != key}
    for field, left in _FAULT_LEFT.items():
        if data.get(field) and not kept[field]:
            kept[field] = copy.deepcopy(left)
    return kept


def report_unlisted_fields(data: Any) -> None:
    """Name in the log the fields of an erased meeting's ``data`` that are in neither list, each once in the life of the
    process. Never a value; what does not look like a field's name is only counted, since it may be somebody's text."""
    new = {k for k in data if k not in KEPT_FIELDS and k not in GONE_FIELDS} - _reported if isinstance(data, dict) else set()
    if not new:
        return
    from vexa_meeting_api.machinery.infra.logs import log_event

    _reported.update(new)
    names = sorted(k for k in new if _FIELD_NAME.fullmatch(k))
    log_event("meeting_erase_unlisted_fields", audience="system", level="warning", span="meetings.deletion",
              fields={"names": names, "others": len(new) - len(names)})


def erased_meeting_cache_keys(meeting_id) -> tuple[str, ...]:
    """Every Redis key that holds a meeting's transcript, removed when its owner deletes it.

    * ``meeting:{id}:segments`` — the in-flight segment hash (``db_writer.segments_hash_key``);
    * ``proc:meeting:{id}`` — the cleaned-notes stream the db-writer folds into the row;
    * ``tc:meeting:{id}`` — the live transcript feed the collector appends every persisted segment
      to (``ingest._transcript_stream``), which the live view and the chat replay from the start;
    * ``meeting:{id}:retracted`` — the withdrawn segment ids (``cursor.retracted_key``).

    ``tc:meeting:{id}:mutable`` is a pub/sub CHANNEL, not a key: nothing is stored there. Both
    stores' finalize steps delete exactly this tuple, and a test ties it to the writers' own key
    functions so a new transcript key cannot be added without being erased."""
    return (f"meeting:{meeting_id}:segments", f"proc:meeting:{meeting_id}", f"tc:meeting:{meeting_id}",
            retracted_key(meeting_id))


# A bot runs the meeting: the lifecycle owns its status.
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES  # noqa: E402,F401 — the one shared set


@runtime_checkable
class TranscriptStore(Protocol):
    """Read a meeting's transcript; list a user's meetings; append a segment; authorize a
    subscribe. ``sql.py`` reads the
    ``meetings`` / ``transcriptions`` tables (``meeting.data`` JSONB is the recordings/notes
    home — there is NO separate recordings table)."""

    async def get_transcript(
        self, user_id: int, platform: str, native_meeting_id: str,
        since: "Optional[datetime]" = None,
    ) -> Optional[dict]:
        """The transcript document for ``(user, platform, native_id)`` — an api.v1
        ``TranscriptionResponse``-shaped dict (id, platform, status, start/end, segments[], …),
        or ``None`` when the user owns no such meeting (the route maps ``None`` → 404). Of several
        meetings on the link: the one a bot is in, or else the newest. With ``since``, ``segments``
        holds only what changed at or after it (``cursor``)."""
        ...

    async def get_transcript_by_id(
        self, user_id: int, meeting_id: int, member_workspaces: "Optional[set[str]]" = None,
        since: "Optional[datetime]" = None,
    ) -> Optional[dict]:
        """The transcript document for a SPECIFIC meeting ROW (``meeting.id``), authorized by owner OR
        transcript-share viewer OR bound-workspace member (``member_workspaces``) — the same api.v1
        ``TranscriptionResponse`` shape ``get_transcript`` returns, or ``None`` when unauthorized.

        P0 (wrong-row hydration fix): ``get_transcript`` resolves ``(user, platform, native_id)`` to
        the NEWEST matching row whose transcript is not deleted, so a user with several rows on the same native link always reads the
        latest — the terminal can't address an OLDER row's notes. This by-ROW-id path lets the
        terminal fetch EXACTLY the row it is displaying (each row is a distinct meeting run). Still
        owner-scoped: a row owned by another user returns ``None`` (404), never another tenant's data."""
        ...

    async def retracted_segments(self, meeting_id: int) -> "dict[str, str]":
        """The segment ids withdrawn from a meeting lately, each with when (ISO-8601)."""
        ...

    async def completion_summary(
        self, user_id: int, *, since: "datetime", until: "datetime", platform: Optional[str] = None,
    ) -> dict:
        """Counts of the user's OWN meetings created in ``[since, until)``, by status and by
        completion reason (``projection.completion_counts``)."""
        ...

    async def listen_calls(
        self, user_id: int, *, member_workspaces: "Optional[set[str]]" = None,
        held_ids: "tuple | list | set" = (), statuses: "tuple | list" = (),
    ) -> "list[dict]":
        """The listening tick's one narrow read (``link_events``): the caller's calls in ``statuses``
        on each access branch, plus every ``held_ids`` call whatever its state, each as ``{id, user_id,
        status, platform, native_meeting_id, title, workspace_id, access, mark}`` — ``access`` the
        three-way label (``share_access.access_of``) or None, ``mark`` where its transcript last moved
        (None: unknown, read it). Never the transcript, never the ``data`` blob. A held call the caller
        cannot read comes back as ``{id, access: None}`` and nothing else."""
    async def find_owned_native_meetings(
        self, user_id: int, platform: str, native_meeting_id: str,
    ) -> list[dict]:
        """``{id, status, created_at}`` of every meeting of this person on that link, newest first;
        never one shared with them."""
        ...

    async def list_meetings(
        self,
        user_id: int,
        *,
        status: Optional[str] = None,
        platform: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        member_workspaces: "Optional[set[str]]" = None,
        metadata_filter: "Optional[dict]" = None,
        updated_after: "Optional[datetime]" = None,
    ) -> list[dict]:
        """The user's meetings, newest first — a list of api.v1 ``MeetingResponse``-shaped dicts
        (the body of ``MeetingListResponse``).

        ``metadata_filter`` selects rows whose ``data.metadata`` CONTAINS the given object (JSONB
        ``@>``, served by ``ix_meeting_data_gin``). It is what turns the list from a log into a
        queryable store: an agent that stamped ``{"crm_deal": "acme-42"}`` onto its meetings can
        ask for exactly those back instead of paging the account and filtering client-side."""
        ...

    async def authorize_subscribe(
        self, user_id: int, platform: str, native_meeting_id: str,
        member_workspaces: "Optional[set[str]]" = None, *, meeting_id: Optional[int] = None,
    ) -> Optional[int]:
        """Resolve ``(user, platform, native_id)`` → the internal ``meeting_id`` the caller may subscribe
        to, or ``None``. Two branches: OWNERSHIP (the caller owns the meeting) OR MEMBERSHIP (the meeting is
        bound — ``data.workspace_id`` — to a shared workspace in ``member_workspaces``, the caller's set).
        Of several meetings on the link: the one a bot is in, or else the newest. With ``meeting_id``: that one
        or ``None``, never another.
        The authorization boundary (``ws_authorize_subscribe``)."""
        ...

    async def bind_workspace(
        self, user_id: int, platform: str, native_meeting_id: str, workspace_id: str, *, meeting_id: Optional[int] = None
    ) -> "Optional[str]":
        """OWNER-scoped: bind the meeting to a shared workspace (``data.workspace_id``) so its members can
        subscribe to the live feed. Returns the bound id, or ``None`` when the user owns no such meeting."""
        ...

    async def mint_transcript_share(
        self, user_id: int, platform: str, native_meeting_id: str, *,
        mode: str = "open", allowed_emails: "Optional[list]" = None, expires_in_sec: int = 86400,
    ) -> "Optional[dict]":
        """OWNER-scoped: mint an INDEPENDENT transcript share grant (``data.share_grants[]``, hash-at-rest).
        Returns {id, token, ...} once, or ``None`` when the user owns no such meeting."""
        ...

    async def mint_transcript_share_by_id(
        self, user_id: int, meeting_id: int, *,
        mode: str = "open", allowed_emails: "Optional[list]" = None, expires_in_sec: int = 86400,
    ) -> "Optional[dict]":
        """OWNER-scoped mint addressed by the ROW id — the identity a meeting always has. Same grant and
        same one-time token as the pair-keyed mint; ``None`` when the row is unknown OR not the caller's."""
        ...

    async def get_share_access(self, user_id: int, meeting_id: int) -> "Optional[dict]":
        """OWNER-scoped: who can read this meeting — ``share_access.access_view``. ``None`` when the
        row is unknown or not the caller's."""
        ...

    async def stamp_share_mail(self, user_id: int, meeting_id: int, grant_id: str) -> None:
        """OWNER-scoped: record that an invite mail was handed over for ``grant_id``."""
        ...

    async def count_share_mails_since(self, user_id: int, since_iso: str) -> int:
        """Invite mails this owner handed over since ``since_iso`` (the hourly cap's count)."""
        ...

    async def backfill_share_roster(self, user_id: int, meeting_id: int,
                                    emails: "dict[int, str]") -> "Optional[dict]":
        """OWNER-scoped, one-time per reader: name the readers who redeemed before the roster
        existed, from ``{user_id: address}``. Answers the access view; ``None`` for a row that is
        not the caller's."""
        ...

    async def revoke_share_grant(self, user_id: int, meeting_id: int, grant_id: str) -> "Optional[dict]":
        """OWNER-scoped: revoke one grant and drop the people who joined through it. ``None`` when the
        row or the grant is not found."""
        ...

    async def remove_share_viewer(self, user_id: int, meeting_id: int, viewer_id: int) -> "Optional[dict]":
        """OWNER-scoped: remove one person's access. ``None`` when they had none."""
        ...

    async def set_share_settings(self, user_id: int, meeting_id: int, *, recording: bool) -> "Optional[dict]":
        """OWNER-scoped: whether people the meeting is shared with may play its recording."""
        ...

    async def complete_transcript_import(
        self, user_id: int, meeting_id: int, *, segments: list, started_at, ended_at,
        source: str, session_uid: str,
    ) -> "Optional[dict]":
        """OWNER-scoped: land an ALREADY-HAPPENED meeting's transcript on the row and complete it.

        The import route's whole persistence. One transaction: the segments are upserted into
        ``transcriptions`` through the SAME sink the db-writer flushes with (the ``(meeting_id,
        segment_id)`` identity), the row's ``status`` becomes ``completed``, ``start_time`` /
        ``end_time`` become the window the caller states (the ONE thing a bot run cannot express —
        it derives both from ``now()``), and ``data.transcript_import`` records the provenance.

        IDEMPOTENT on ``session_uid``, which the caller derives from ``(source, meeting_id)``: a
        second import of the same source onto the same row writes NOTHING and reports
        ``imported: False``. The segment ids are derived from the same ``session_uid``, so even a
        write that did land twice would upsert in place rather than duplicate.

        Returns the completed row summary, ``{"error": "conflict", ...}`` when the row is inside the
        bot FSM (this never fights the FSM — a live meeting is completed by its bot, not by an
        import), ``{"error": "speaker_erased"}`` when one person's words were taken out of the row's
        transcript, or ``None`` when the caller owns no such row (→ 404, no existence oracle).
        """
        ...

    async def begin_speaker_erase(self, user_id: int, meeting_id: int, name: str, *,
                                  all_with_this_name: bool, silence: Optional[dict] = None,
                                  account: bool = False) -> dict:
        """OWNER-scoped: whether the words of the person called ``name`` may be taken out now. ``{"run": ...}``,
        the row's ``transcription_run`` record, or ``{"refused": kind}`` (``not_found``, ``unsaved``, and
        ``one_speaker.refusal``). Raises ``HoldRefusal`` under a legal hold.

        ``silence``, ``{"store": ..., "earlier": [...]}``: the person is to be silenced in the recording too, which is
        in that storage; ``earlier`` are the rows of the kept earlier transcripts. The times it needs are written on
        the row, and ``silencing`` is its id; or it is refused for a reason of ``silence.record.planned``. Without
        it nothing is written.

        ``account``: nobody asks as the owner, so a room's meeting that the account pays for is reached too
        (``access_list.deletable``)."""
        ...

    async def erase_speaker(self, user_id: int, meeting_id: int, name: str, *, all_with_this_name: bool, run: dict,
                            versions: dict, version_segments: int, scrubbed_before: bool,
                            silencing: Optional[str] = None, account: bool = False) -> dict:
        """OWNER-scoped, one transaction under the row lock: delete the person's rows, chat lines included, take
        their name off the row and mark it (``one_speaker.after_erase``). Refuses as ``begin_speaker_erase``
        does, and with ``changed`` when ``run`` is no longer the row's record: another transcript was made or
        put back since the earlier ones were gone through.

        ``versions`` is what each earlier transcript has left, ``version_segments`` how many were taken out of
        them. Answers ``segments``, ``chat_messages``, ``rows`` (how many rows went, with ``segment_ids`` those that
        had an id), ``removed``, ``segments_without_speaker``,
        ``people_with_this_name``, ``free_text``, ``recordings``, ``marked`` and ``row``, the meeting as it was.
        ``silencing``, what ``begin_speaker_erase`` answered: that cut is due with this commit, and the answer's
        ``silencing`` is its record. ``account`` as in ``begin_speaker_erase``."""
        ...

    async def change_silencing(self, meeting_id: int, change: Callable, *, destroys: bool = False) -> Any:
        """Run ``change(data) -> (data, result)`` on the meeting's ``data`` under the row lock, store what it made, and
        return ``result``; None when there is no such meeting. ``destroys``: refused under a legal hold."""
        ...

    async def note_silencing(self, meeting_id: int) -> None:
        """Tell the loop that this meeting has a recording to silence. ``silencing_settled`` takes it back, and
        ``silencings_noted`` answers the meetings noted."""
        ...

    async def silencing_settled(self, meeting_id: int) -> None: ...

    async def silencings_noted(self) -> list: ...

    async def find_silencings(self) -> list:
        """Every meeting with an unfinished silencing, read from the table: what a lost note left behind."""
        ...

    async def remember_refusal(self, meeting_id: int, name: str) -> None:
        """Keep the name of somebody who asked to be left out, and tell the loop. Raises when it could not be stored."""
        ...

    async def refusals_noted(self, *, search: bool = False) -> list:
        """The meetings the loop was told of. ``search``: also every one the table has, for a note that was lost."""
        ...

    async def refusals_of(self, meeting_id: int) -> Optional[dict]:
        """``user_id``, ``status``, ``ended_s_ago`` (None when the end is not known), ``names`` of those who asked, and
        ``seen``, every name the transcript and the row have. None when there is no such meeting."""
        ...

    async def forget_refusal(self, meeting_id: int, name: str) -> None:
        """What this person said is erased: their name goes too."""
        ...

    async def refusals_settled(self, meeting_id: int) -> None:
        """Take the meeting off the loop's list."""
        ...

    async def forget_live_transcript(self, meeting_id: int, segment_ids: list) -> None:
        """Drop the meeting's live copies from Redis, and keep ``segment_ids`` as withdrawn for ``?since=``."""
        ...

    async def speaker_was_erased(self, meeting_id: int) -> bool:
        """Whether one person's words were taken out of this transcript (``data.speakers_erased``)."""
        ...

    async def start_transcription_run(self, user_id: int, meeting_id: int, *, lease_sec: int,
                                      counted: bool = True) -> dict:
        """Take the caller's own meeting for one change of its transcript, across every process:
        ``{"run_id": ...}``, or ``{"refused": kind}`` (``not_found``, ``not_completed``,
        ``already_running``, ``too_many_runs``, ``unsaved``: live segments are still to be stored). The
        hold ends with the run, or after ``lease_sec`` when its process died (``transcription_run``).
        ``counted`` False: the run is outside the daily bound: one that sends nothing to the speech backend, and
        a meeting's first transcript, which was never bounded."""
        ...

    async def speech_rows(self, meeting_id: int) -> dict:
        """What a replacement removes: ``{"rows", "started_at", "run", "voices"}``, the stored speech rows with every
        field that is written back, the meeting's start in epoch seconds, its ``transcription_run`` and its
        ``voices`` record. An ``outcome`` of ``replace_transcript`` that holds ``voices`` writes that record."""
        ...

    async def replace_transcript(self, meeting_id: int, run_id: str, segments: list, *, replaced: list,
                                 outcome: dict) -> Optional[str]:
        """Replace the speech rows with ``segments`` and mark the run ``done`` with ``outcome``, in one
        transaction; captured chat rows stay. None when done. Nothing is written and a reason returned when
        the run no longer holds the meeting (``not_found``) or its rows are not ``replaced`` any more
        (``changed``)."""
        ...

    async def refuse_voices(self, user_id: int, meeting_id: int) -> Optional[dict]:
        """Someone in the room said no to voices: in one transaction under the row's lock, the lines a voice
        labelled get back the speaker they had, ``meeting.data.voices`` becomes ``withdrawn`` and no run that
        started before it may write (``voices_record``). ``{"lines_restored"}``, or None when the caller owns
        no such meeting."""
        ...

    async def meetings_with_gaps(self, ended_after, now, *, most: int = 20) -> list:
        """``[{"id", "user_id"}]`` of the meetings that ended after ``ended_after`` with sound that was never
        transcribed (``gap_fill.wanted``) and whose next step is due, the longest ended first."""
        ...

    async def start_gap_fill(self, meeting_id: int, now, *, lease_sec: int) -> Optional[dict]:
        """Begin a step and count it (``gap_fill.begun``): ``{"run_id", "gaps", "fill"}``, or None when none is due,
        somebody transcribes the meeting, or its live rows are not stored yet."""
        ...

    async def fail_gap_fill(self, meeting_id: int, run_id: str) -> None:
        """Give the meeting back with nothing added (``gap_fill.failed``)."""
        ...

    async def save_gap_fill(self, meeting_id: int, run_id: str, fill: dict, *, rows: list, gaps: list,
                            heard_in) -> bool:
        """End a step: ``rows`` are added, no other row is touched, and ``gaps`` are what is still missing, all in
        one transaction. False, and nothing written, when the step may no longer write (``gap_fill.filled``) or a
        transcript made on request has the words by now (``transcribed_since``)."""
        ...

    async def transcribed_since(self, meeting_id: int, moment: float) -> bool:
        """Whether a transcript made on request from the recording was stored after ``moment`` (epoch seconds)."""
        ...

    async def fail_transcription_run(self, meeting_id: int, run_id: str, reason: str) -> None:
        """Mark the run ``failed``; the transcript is not touched. A run that no longer holds the meeting
        writes nothing."""
        ...

    async def fail_upload(self, meeting_id: int, fault: dict) -> "Optional[dict]":
        """End an uploaded recording's ``idle`` row ``failed`` with ``fault`` (``source``, ``kind``) in
        ``data.upload.fault`` and in words in ``data.failure_reason``. Returns the row, or ``None``
        for an unknown id or any row that is not an upload waiting for its transcript."""
        ...

    async def fail_overdue_uploads(self, now) -> list:
        """Fail every ``idle`` upload row past its ``data.upload.deadline`` (its job died with its
        process) with fault ``upload: interrupted``; returns the rows failed."""
        ...

    async def redeem_transcript_share(
        self, user_id: int, user_email: "Optional[str]", token: str
    ) -> "Optional[dict]":
        """Redeem a transcript share token (any authed user) → adds them to ``data.transcript_viewers[]``.
        Returns {meeting_id, ok}, {error}, or ``None`` (malformed/unknown token). The token IS the authz."""
        ...

    async def get_meeting_participants(
        self, user_id: int, platform: str, native_meeting_id: str
    ) -> Optional[dict]:
        """OWNER-scoped read of everything 0.12 actually PERSISTS about who was in a meeting.

        Returns ``{"meeting_id": int, "invited": [{email, name?, response_status?}], "speakers": [str],
        "observed": [str] | None, "stated": [str]}``,
        or ``None`` when the caller owns no such meeting (the route maps ``None`` → 404 — never an
        empty roster, which would leak "this meeting exists but is empty" across a tenant boundary).

        Four sources, and they are NOT the same thing:

        * ``invited`` — ``meeting.data['attendees']``, the ATTENDEE lines of the calendar invitation
          the meeting was imported from (``calendar_sync.ics._attendees``). Real people, silent
          ones included — but only for meetings that came in through a connected calendar feed, and
          it records who was ASKED, not who showed up.
        * ``speakers`` — ``SELECT DISTINCT transcriptions.speaker``, first-heard first. People who
          were heard AND whose name resolved. Not an attendance list: a participant who never spoke,
          or whose platform tile never yielded a name, is absent by construction.

        * ``observed`` — the names on ``meeting.data['retained_context']``, the roster the bot saw
          (Vexa-ai/vexa#861). ``None``, not ``[]``, when the bot reported none. This port must never
          synthesize it from the two above: speech and invitations are not attendance.
        * ``stated`` — ``meeting.data['participants']``, the names given with an uploaded recording."""
        ...

    async def transcript_erased(self, meeting_id: int) -> bool:
        """Whether the meeting's transcript takes no more words (``takes_no_more_words``): its owner deleted
        it, is deleting it, or had one person's words taken out of it. Ingest refuses every message for such
        a meeting and the db-writer flushes nothing for it, so a segment that arrives afterwards re-creates no
        feed, no live hash and no rows. Cross-user (the collector is the trusted internal consumer). An unknown
        id is not erased."""
        ...

    async def append_segment(self, meeting_id: int, segment: dict) -> None:
        """Persist one ingested transcript segment for ``meeting_id`` (keyed by its
        ``segment_id`` — stable identity, last-write-wins, exactly the collector's Redis-hash
        persistence)."""
        ...

    async def changed_after(self, meeting_id: int, segment_ids: list[str], moment: datetime) -> set[str]:
        """Which of these segments were stored finished, or withdrawn, after ``moment``. Ingest asks
        it before it takes in a message that waited, so an old version never replaces a newer one."""
        ...

    async def live_rows(self, meeting_id: int) -> dict:
        """OPTIONAL: the live tail, ``{segment_id: row}`` from the ``meeting:{id}:segments`` hash
        (rows the db-writer has not flushed yet). Ingest reads it to publish a speaker's COMPLETE open-draft
        set; it is called via ``getattr`` inside a ``try``, so a store without it (or a raising read) falls
        back to the entry-only bundle. Persistence never depends on it."""
        ...

    async def delete_segments(self, meeting_id: int, segment_ids: list) -> None:
        """Withdraw retracted drafts by ``segment_id``: drop them from the live segments hash (before an
        un-flushed draft reaches Postgres) AND delete any already-flushed rows. Idempotent — a missing id
        is a no-op. The mixed lane's full-replace pending tail leaves stale drafts otherwise."""
        ...

    async def connect_doc(
        self, user_id: int, platform: str, native_meeting_id: str, doc: dict, *, meeting_id: Optional[int] = None
    ) -> Optional[list[dict]]:
        """Append a workspace-doc ref ``{workspace, path, title?, kind?}`` to the owned meeting's
        ``meeting.data['docs']`` (created if absent), deduped by ``path`` (idempotent — re-connecting
        the same path updates in place). Returns the updated ``docs`` list, or ``None`` when the user
        owns no such meeting (the route maps ``None`` → 404). Doc BODIES live in the agent workspace;
        only refs land here."""
        ...

    async def disconnect_doc(
        self, user_id: int, platform: str, native_meeting_id: str, path: str, *, meeting_id: Optional[int] = None
    ) -> Optional[list[dict]]:
        """Remove the doc ref with ``path`` from the owned meeting's ``meeting.data['docs']``.
        Returns the updated ``docs`` list (idempotent if absent), or ``None`` when not owned/found."""
        ...

    async def set_intent(
        self,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        status: str,
        scheduled_at: Optional[str] = None,
        *, meeting_id: Optional[int] = None,
    ) -> Optional[dict]:
        """Write an INTENT status (``idle`` / ``scheduled`` ONLY) onto the owned meeting's
        ``meetings.status`` column — the user is the source of truth for these pre-FSM states.
        For ``scheduled`` the ISO8601 ``scheduled_at`` is stamped into ``meeting.data``; for
        ``idle`` it is cleared. NEVER reaches the bot FSM / ``LifecycleSink.apply_change``: a row
        that is not a plan (a bot owns it, or it ended) is left as it is and answers
        ``{"error": "conflict", "status": …}``, decided under the row lock.

        Returns a small dict ``{id, user_id, platform, native_id, status, scheduled_at, changed}``
        describing the row after the write (``changed`` is False when the status was already the
        requested value AND scheduled_at is unchanged — an idempotent no-op that must NOT re-publish),
        or ``None`` when the user owns no such meeting."""
        ...

    async def create_planned_meeting(
        self,
        user_id: int,
        *,
        platform: str,
        native_meeting_id: Optional[str],
        title: Optional[str] = None,
        scheduled_at: Optional[str] = None,
        meeting_url: Optional[str] = None,
        workspace_id: Optional[str] = None,
        auto_join: bool = True,
        calendar_uid: Optional[str] = None,
        calendar_source: Optional[dict] = None,
        workspace_source: Optional[str] = None,
        attendees: Optional[list] = None,
        auto_join_last_attempt: Optional[str] = None,
        auto_join_error: Optional[str] = None,
        auto_join_waiting: Optional[dict] = None,
        upload: Optional[dict] = None,
    ) -> dict:
        """Create a PLANNED meeting row — status ``scheduled`` (when ``scheduled_at`` is set) or
        ``idle`` — with NO bot spawned. Link-less plans use ``platform='unknown'`` +
        ``native_meeting_id=None`` (mutations then address the ROW id). ``title`` /
        ``scheduled_at`` / ``workspace_id`` / ``auto_join`` land in ``meeting.data``.

        Serializes with concurrent spawns via the same per-user advisory lock
        ``create_meeting_guarded`` takes. Returns the created row (``list_meetings`` shape), or
        ``{"error": "duplicate"}`` when a NON-TERMINAL row already exists for
        ``(user, platform, native)`` (the route maps it → 409).

        ``auto_join_last_attempt`` / ``auto_join_error`` seed the row with an auto-join backoff
        earned elsewhere. Calendar sync passes them when this row replaces a TERMINAL row the
        auto-join sweep already dispatched for, so a re-imported occurrence is not due the instant
        it exists. They must land in the INSERT, never in a follow-up patch: a sweep tick between
        the two would spawn. ``auto_join_waiting``: see ``update_planned_meeting``."""
        ...

    async def update_planned_meeting(
        self, user_id: int, meeting_id: int, updates: dict
    ) -> Optional[dict]:
        """OWNER-scoped, ROW-id-addressed edit of a PLANNED meeting. Refused unless the row's
        status is an intent status (``idle``/``scheduled``) — the bot FSM is never fought.

        ``updates`` carries only the keys the caller sent (PATCH semantics): ``title`` (None
        clears), ``scheduled_at`` (ISO8601; None clears → status flips to ``idle``; a value flips
        to ``scheduled``), ``scheduled_at_user_set`` (the user set that time: a calendar's row keeps the
        event's own as ``data.calendar_scheduled_at``), ``platform``+``native_meeting_id``+``constructed_meeting_url`` (from a
        parsed ``meeting_url``), ``workspace_id`` (None unbinds), ``auto_join`` (bool),
        ``auto_join_error``/``auto_join_last_attempt``/``auto_join_next_retry`` (None clears; only
        calendar sync sends them, when it moves the row to another occurrence — never a PATCH body).
        ``auto_join_waiting`` (calendar sync: the planned row waits for its link; None clears, and so
        does giving the row a link).

        Returns the updated row (``list_meetings`` shape), ``None`` when the user owns no such
        row (→ 404), ``{"error": "conflict"}`` when the row advanced into the FSM (→ 409), or
        ``{"error": "duplicate"}`` when a new native id collides with another non-terminal row."""
        ...

    async def attach_calendar_source(
        self, user_id: int, meeting_id: int, *, calendar_uid: str,
        calendar_sources: Optional[list] = None,
    ) -> Optional[dict]:
        """Stamp calendar IDENTITY onto a row in ANY status — including one the bot FSM owns.

        The narrow complement of ``update_planned_meeting``: calendar sync uses it when an imported
        event's meeting is ALREADY LIVE, so the live row carries the calendar's uid/sources instead
        of a duplicate planned row being created beside it (which the auto-join sweep would then
        dispatch a SECOND bot for). Writes ONLY ``calendar_uid`` / ``calendar_sources`` and the
        singular ``calendar_connection_id`` / ``calendar_name`` mirrors — never ``auto_join``,
        ``auto_join_user_set``, ``calendar_managed``, ``scheduled_at`` or ``status``.

        Returns the row (``list_meetings`` shape), or ``None`` when the user owns no such row."""
        ...

    async def search_transcripts(
        self,
        user_id: int,
        query: str,
        *,
        limit: int = 20,
        offset: int = 0,
        platform: Optional[str] = None,
        native_meeting_id: Optional[str] = None,
        meeting_db_id: Optional[int] = None,
    ) -> list[dict]:
        """Full-text search over the CALLER'S OWN transcript segments, ranked, with snippets.

        ``meeting_db_id`` restricts the search to ONE row. ``native_meeting_id`` cannot: a Google
        Meet room code is reused across sessions, so it names a room, not a meeting, and every
        session ever held on that link answers to it. When both are given the row id wins — it is
        the identity that is exact.

        Answers the question metadata cannot: not "meetings I tagged X" but "meetings where
        someone SAID X". Without it the only way to answer that is to pull every transcript and
        read it — precisely the thing an agent must not do.

        Lexical, not semantic: Postgres FTS over ``to_tsvector('english', text)``. The query is
        parsed with ``websearch_to_tsquery`` so a caller gets quoted phrases, ``or`` and ``-term``
        negation for free, and — unlike ``to_tsquery`` — malformed input never raises. Ranked by
        ``ts_rank_cd`` (cover density: term frequency weighted by proximity; NOT BM25 — no IDF, no
        length normalisation). Each hit carries a ``ts_headline`` snippet rather than the whole
        segment, which is what keeps a result cheap in a calling model's context.

        ``'english'`` is the text-search config for BOTH indexing and querying, and it must stay
        the same on both sides or the index goes unused. It is not an English-only decision:
        English stemming leaves unknown tokens (e.g. Cyrillic) untouched, so non-English terms
        still match EXACTLY — what is lost is stemming for those languages, while ``'simple'``
        would have thrown away English stemming for everyone.

        OWNER-SCOPED ONLY — fail-closed, and deliberately narrower than ``list_meetings``, which
        also surfaces share-recipient and workspace-member rows. Widening search to those is a
        separate decision with its own review; a search that over-returns is a disclosure.

        Each hit: ``meeting_id`` · ``platform`` · ``native_meeting_id`` · ``start``/``end`` ·
        ``speaker`` · ``language`` · ``rank`` · ``snippet`` · ``text``. Newest-meeting-first
        within equal rank so a tie is deterministic."""
        ...

    async def annotate_meeting(
        self, user_id: int, meeting_id: int, *,
        title: Optional[str] = None,
        metadata: "Optional[dict]" = None,
        notes: Optional[str] = None,
    ) -> Optional[dict]:
        """Attach the CALLER's own annotations to a row in ANY status — including one the bot FSM
        owns, and including one already completed.

        The sibling of ``attach_calendar_source`` (identity stamped onto a live row) rather than of
        ``update_planned_meeting`` (which refuses an FSM row, because dispatch parameters must not
        change under a running bot). The distinction is what is being written, not when:
        ``update_planned_meeting`` edits the INSTRUCTIONS for a meeting — url, schedule, auto-join
        — and changing those mid-flight fights the FSM. ``title`` and ``metadata`` are the caller's
        DESCRIPTION of a meeting. Nothing in the pipeline reads them, so writing them can never
        re-arm, re-dispatch or re-route anything — and the moments a description is most worth
        writing are exactly the ones the FSM owns: mid-meeting, and after it ends.

        ``metadata`` is arbitrary caller-owned JSON stored at ``data.metadata``. It ALWAYS merges
        key-wise; a key set to ``None`` deletes that one key. There is deliberately NO whole-object
        replace: every writer shares one API key, so a replace would let a caller destroy keys
        written by another agent — or by the human — that it never saw. Merge plus explicit nulls
        expresses every legitimate edit while making it impossible to affect a key you did not
        name. It is the join key between a Vexa meeting and everything else the caller knows —
        a CRM record, a ticket, its own summary — and it is queryable through
        ``list_meetings(metadata_filter=...)``.

        ``notes`` replaces ``data.notes`` (the meeting's free-text notes; an empty string clears
        them). No route takes it: it is the meeting-bundle import restoring the notes a bundle
        carries, through the one writer of the row's description.

        Returns the updated row (``list_meetings`` shape), or ``None`` when the user owns no such
        row (→ 404). Never returns a conflict: there is no state in which annotating is refused."""
        ...

    async def account_meetings(self, user_id: int) -> list[dict]:
        """``{id, status, platform, native_meeting_id, erased, created_at}`` of EVERY meeting keyed to this account, a
        room's included: what deleting the account erases. ``erased``: ``mark_account_erased`` was called
        for it. ``created_at``: epoch seconds. The three deletion methods below reach the same rows
        with ``account=True``; without it they stay owner-scoped."""
        ...

    async def forget_viewer(self, user_id: int) -> dict:
        """Take this person out of the sharing of every meeting of others that they can read by a share. A meeting
        they were removed from before is not looked for, and one under a legal hold stays as it is. Returns ``{left, held}``: how many meetings of each."""
        ...

    async def mark_account_erased(self, user_id: int, meeting_id: int) -> None:
        """Record that everything of this meeting is erased for the account's delete, its caches included,
        so a repeated call goes on with the next one. A row that is gone already is no error."""
        ...

    async def delete_planned_meeting(
        self, user_id: int, meeting_id: int, *, account: bool = False, by_user: bool = False
    ) -> Optional[bool]:
        """OWNER-scoped delete of a PLANNED (``idle``/``scheduled``) row. Returns ``True`` on
        delete, ``None`` when the user owns no such row (→ 404), ``False`` when the row is
        FSM-owned (→ 409). An FSM row is never deletable from here. ``by_user``: the person deleted it, so calendar
        sync does not plan this date of its event again (``deleted_plan_dates``)."""
        ...

    async def deleted_plan_dates(self, user_id: int, calendar_id: Optional[str], uids: Iterable[str]) -> dict[str, str]:
        """``{uid: date}`` of the events of one calendar whose plan the person deleted (``meeting/record/deleted_plans.py``).
        Empty when that cannot be read: the calendar is followed, and the next pass that can read it retires what was
        planned again meanwhile."""
        ...

    async def forget_deleted_plans(self, user_id: int) -> None:
        """Remove what ``deleted_plan_dates`` reads of this person, for the account's delete."""
        ...

    async def prepare_completed_artifact_deletion(
        self, user_id: int, meeting_id: int, *, account: bool = False,
        check_recording: Optional[Callable[[dict], None]] = None,
    ) -> Optional[dict]:
        """OWNER-scoped snapshot for a completed/failed meeting's artifact erasure.

        Returns ``None`` for unknown/unowned, ``{"error": "conflict"}`` while the FSM is active,
        or a retryable snapshot containing the persisted recording metadata. It records a
        ``pending`` tombstone under the row lock so ``continue_meeting`` cannot reopen the row, but
        retains every artifact and path; storage failures therefore remain addressable/retryable.

        ``check_recording`` is called for every recording under the same lock, before the tombstone.
        What it raises reaches the caller and leaves the row as it was.
        """
        ...

    async def mark_delete_when_ended(
        self, user_id: int, meeting_id: int, *, check_recording: Optional[Callable[[dict], None]] = None
    ) -> Optional[dict]:
        """OWNER-scoped: record that the person deleted this meeting while its bot was still
        running, so the deletion completes when the lifecycle ends (``DELETE_WHEN_ENDED_FIELD``).
        Returns ``None`` for unknown/unowned, ``{"terminal": True}`` if it already ended (delete
        now), else ``{"platform", "native_meeting_id"}`` so the caller can stop the bot. ``check_recording``
        is as above: what it raises leaves nothing recorded."""
        ...

    async def delete_when_ended_requested(self, user_id: int, meeting_id: int) -> bool:
        """Whether ``mark_delete_when_ended`` was recorded for this owner's meeting."""
        ...

    async def deferred_deletes_left(self) -> list[tuple[int, int]]:
        """``(owner, meeting id)`` of every ended meeting that carries ``DELETE_WHEN_ENDED_FIELD``, whose
        deletion has not completed and whose row was last written ``DEFERRED_DELETE_SETTLE_S`` or more
        ago, oldest first, at most ``DEFERRED_DELETES_READ``."""
        ...

    async def finalize_completed_artifact_deletion(
        self, user_id: int, meeting_id: int, *, account: bool = False
    ) -> Optional[bool]:
        """After object deletion succeeds, erase transcript rows and recording metadata atomically.

        The terminal meeting/lifecycle row is retained with an artifact-deletion tombstone. Returns
        ``None`` for unknown/unowned and ``False`` if the meeting is no longer terminal. Repeated
        calls on the tombstone are successful no-ops.
        """
        ...

    # A legal hold on the meeting, its account or its workspace refuses each of the deletions above with
    # ``meeting.retention.hold.HoldRefusal``, decided under the same row lock. The holds themselves, and the
    # ages after which meetings are erased, are ``meeting.retention.sql.SqlRetention``.


@runtime_checkable
class PubSub(Protocol):
    """A redis-style pub/sub subscription (provided for symmetry with the gateway's RedisBus —
    the collector PUBLISHes, the gateway SUBSCRIBEs)."""

    async def subscribe(self, *channels: str) -> None: ...

    async def unsubscribe(self, *channels: str) -> None: ...

    async def close(self) -> None: ...

    def listen(self) -> AsyncIterator[dict]: ...


@runtime_checkable
class RedisBus(Protocol):
    """The bus the segment-ingestion worker consumes from and publishes to.

      * ``read_segments(...)`` — drain the ``transcription_segments`` stream (XREADGROUP in
        prod; a deterministic batch read in the eval) → ``[(message_id, fields), ...]``.
      * ``ack(...)`` — acknowledge processed message ids (XACK).
      * ``publish(channel, data)`` — fan a change-only update out on
        ``tc:meeting:{id}:mutable`` (the gateway ``/ws`` subscribes; ``services/redis.md``).

    Both redis-asyncio and fakeredis satisfy this shape; the eval calls ``ingest`` /
    ``consume_segments`` explicitly (no background loop), like the runtime scheduler's tick.
    """

    async def read_segments(
        self, *, group: str, consumer: str, stream: str, count: int = 10
    ) -> list[tuple[str, dict]]:
        ...

    async def reclaim_orphans(
        self, *, group: str, stream: str, consumer: str, min_idle_ms: int, count: int = 10
    ) -> list[tuple[str, dict]]:
        """#636: reclaim DELIVERED-but-un-acked entries idle longer than ``min_idle_ms`` from ANY
        consumer's PEL into ``consumer`` (XAUTOCLAIM) → ``[(message_id, fields), ...]``. A crashed
        replica's orphaned batch is otherwise never re-delivered; this is the seam a surviving
        replica uses to pick it up. One bounded call per tick (XAUTOCLAIM returns a continuation
        cursor; the next tick continues) — never loops-to-exhaustion inside one call."""
        ...

    async def times_delivered(self, *, group: str, stream: str, message_id: str) -> int:
        """How many times an unacknowledged entry was handed out; 0 when it is not waiting."""
        ...

    async def list_consumers(
        self, *, group: str, stream: str
    ) -> list[dict]:
        """#660: enumerate the group's consumers (XINFO CONSUMERS) → ``[{"name", "pending", "idle"},
        ...]`` (idle in ms). The seam the reclaim sweep uses to find ABANDONED per-recreate ghosts.
        Degrades to ``[]`` on a Redis that lacks the command (same no-op-on-unsupported contract as
        ``reclaim_orphans``) so the consume path is never broken."""
        ...

    async def delete_consumer(self, *, group: str, stream: str, consumer: str) -> int:
        """#660: XGROUP DELCONSUMER — remove ``consumer`` from ``group``. Returns the number of
        pending entries the consumer held (0 for a safely-pruned ghost). The caller only ever deletes
        a consumer it has already confirmed holds ``pending == 0``."""
        ...

    async def ack(self, *, group: str, stream: str, message_ids: list[str]) -> None: ...

    async def publish(self, channel: str, data: str) -> Any: ...

    async def xadd(self, stream: str, payload: dict) -> Any:
        """Append one entry to a redis STREAM (``payload`` is the inner JSON, stored under the
        ``payload`` field). The collector is the SINGLE writer of the per-meeting native transcript
        feed ``tc:meeting:{native}`` (P23) — the copilot worker + terminal SSE read it."""
        ...

    async def settle_chat_send(
        self, request_id: str, *, meeting_id: int, posted: bool, reason: Optional[str] = None
    ) -> bool:
        """Apply a bot's ``chat_send_result`` to the chat send it names (``chat_delivery.py``):
        only a ``queued`` send into ``meeting_id`` changes. Returns whether one did."""
        ...
