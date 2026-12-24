"""The tapes of what a bot heard, kept for replay beside the recordings: their keys and their upload."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.errors import InvalidSignalTape, SessionNotFound
from vexa_meeting_api.outputs.recordings.media import content_type_of
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

# The ``media_type`` that means "a captured-signal tape, not playable media" (O-TEL-1).
SIGNAL_MEDIA_TYPE = "signal"

SIGNAL_MEDIA_FORMAT = "jsonl"

# ── captured-signal tapes (O-TEL-1) ─────────────────────────────────────────────────────────────
# A tape is NOT a recording. It is an internal fixture — the raw captured-signal.v1 stream a bot
# teed for offline replay — and it deliberately does NOT fold into ``meeting.data['recordings']``:
# folding would make a "recording" appear in ``GET /recordings`` for every meeting the user never
# asked to record, carrying a media_files entry no player can open.
#
# Its keyspace is TOP-LEVEL ``signal/`` rather than a ``signal/`` folder nested inside a recording's
# prefix. That is the janitor's constraint, not an aesthetic one: the budget sweep lists every tape
# in the bucket on a timer, and a nested layout would force it to page through every recording chunk
# object in the deployment to find them. A top-level prefix keeps the sweep O(tapes).
_SIGNAL_PREFIX = "signal"

SIGNAL_ROOT_PREFIX = f"{_SIGNAL_PREFIX}/"

# The files one bot session leaves: the frame/hint tape, the STT round-trip sidecar, the Teams
# closed-caption sidecar, the transport (RTP contributing-source) sidecar, and the observations
# sidecar (every typed diagnostic the capture path emitted, which used to live only in a pod's
# log). A CLOSED set — the part name lands in an object key, so it is never caller-shaped (the
# session_uid in the key is already constrained by find_session).
#
# `stt`, `captions`, `csrc` and `observations` are SIDECARS rather than record types inside the
# tape because
# captured-signal.v1 is sealed at three records (SessionHeader · CapturedFrame · HintEvent): a
# fourth would make every stored session fail its own contract, and the replay loader validates
# line by line, so the tape would stop replaying the moment a Teams meeting produced a caption.
# Adding a caption or transition record to the contract is a v2 decision, not a side effect of
# wiring a lane.
#
# `botlog` and `transcript` are the two parts that are not signal at all. The first is what the bot
# SAID about its own run — the commentary a human debugs from, which until now lived only in a pod
# deleted minutes later, so every "why did it do that?" began by asking for a log nobody still had.
# It is also the ONLY part that may arrive TRUNCATED (with the drop named inside it) rather than
# skipped: nothing folds a log, a human reads it. The second is the transcript a viewer was
# actually left with after every retraction — a fold over the publish stream that every consumer
# performs and nobody stored, so "what did this meeting say?" could only be answered by re-running
# it against a redis that no longer exists.
SIGNAL_TAPE_PARTS = ("captured-signal", "stt", "captions", "csrc", "observations", "botlog", "transcript")

# Not every part is JSONL — the bot log is plain text, and its key must carry its real extension or
# a curator who downloads it gets a file their tools will try to parse a line at a time as JSON.
SIGNAL_TAPE_PART_FORMATS = {"botlog": "txt"}

# Promotion marker: an object beside a tape meaning "this one is in the regression library, keep
# it". A marker OBJECT rather than a DB flag so the janitor stays PURE STORAGE — it needs no DB
# session, and a promoted tape survives even if its meeting row is gone.
SIGNAL_PROMOTED_MARKER = "PROMOTED"


def signal_meeting_prefix(*, user_id: int, meeting_id: int) -> str:
    """The prefix holding EVERY tape of one owned meeting (all its bot sessions) — what a deletion of
    that meeting's fixtures erases."""
    return f"{SIGNAL_ROOT_PREFIX}{user_id}/{meeting_id}/"


def signal_tape_prefix(*, user_id: int, meeting_id: int, session_uid: str) -> str:
    """The prefix holding ONE bot session's tape (both parts + any promotion marker).

    Keyed by the SESSION, not by a recording id: a tape exists for meetings that were never
    recorded, so there is often no recording to hang it off, and minting a synthetic recording id
    would only create a second identifier for the same thing. ``meeting_id`` is the join back to the
    meeting row; ``session_uid`` (the bot's connectionId) is what a curator actually looks up.
    """
    return f"{signal_meeting_prefix(user_id=user_id, meeting_id=meeting_id)}{session_uid}/"


def signal_tape_key(*, user_id: int, meeting_id: int, session_uid: str, part: str,
                    media_format: str = "jsonl") -> str:
    """The object key for one tape part. ``part`` MUST be in ``SIGNAL_TAPE_PARTS``."""
    if part not in SIGNAL_TAPE_PARTS:
        raise ValueError(f"unknown signal tape part {part!r}; known: {list(SIGNAL_TAPE_PARTS)}")
    prefix = signal_tape_prefix(user_id=user_id, meeting_id=meeting_id, session_uid=session_uid)
    return f"{prefix}{part}.{media_format}"


async def upload_signal_tape(
    repo: RecordingRepo,
    storage: Storage,
    *,
    token_meeting_id: Optional[int],
    session_uid: str,
    data: bytes,
    part: str,
    media_format: str = SIGNAL_MEDIA_FORMAT,
) -> dict:
    """Store ONE captured-signal tape part for a bot session (O-TEL-1 fixture collection).

    Deliberately NOT ``upload_chunk`` with a third media_type. Three properties differ, and each of
    them is the reason:

      * **No JSONB fold.** A tape is an internal fixture, not the user's recording. Folding it into
        ``meeting.data['recordings']`` would surface a phantom recording in ``GET /recordings`` for
        every meeting the user never asked to record.
      * **No master, no chunk sequence.** The bot uploads a whole flushed file once at teardown;
        there is nothing to assemble and nothing to finalize-on-read.
      * **Its own keyspace** (``signal/…``), so the budget janitor can list every tape in the
        deployment without paging through the recordings prefix.

    Returns ``{"status": "stored", "storage_path", "bytes"}``. Raises ``SessionNotFound`` (404) when
    the session is unknown — unlike a chunk there is no "pending" case, because a tape is only ever
    uploaded at teardown, long after the session row exists — and ``InvalidSignalTape`` (422) for an
    unknown part/format, since the part name lands in an object key.
    """
    if part not in SIGNAL_TAPE_PARTS:
        raise InvalidSignalTape(
            f"unknown signal tape part {part!r}; known: {list(SIGNAL_TAPE_PARTS)}"
        )
    # Most parts are JSONL; the bot log is plain text. The expected format is a property of the
    # PART, not of the caller, so an uploader cannot choose an extension — the key would otherwise
    # be caller-shaped, and a curator downloading `botlog.jsonl` would get a text file their tools
    # try to parse a line at a time as JSON.
    expected = SIGNAL_TAPE_PART_FORMATS.get(part, SIGNAL_MEDIA_FORMAT)
    if media_format != expected:
        raise InvalidSignalTape(
            f"signal tape part {part!r} is {expected}, got {media_format!r}"
        )

    session = await repo.find_session(session_uid)
    if session is None:
        raise SessionNotFound(f"no MeetingSession for session_uid {session_uid}")
    meeting_id = session["meeting_id"]
    if token_meeting_id is not None and meeting_id != token_meeting_id:
        # Same fail-closed rule as a chunk upload: a MeetingToken minted for another meeting must
        # not be able to write into this one's prefix.
        raise SessionNotFound("MeetingToken meeting_id does not match the session's meeting")

    owner = await repo.owner_of(meeting_id)
    key = signal_tape_key(user_id=owner or 0, meeting_id=meeting_id, session_uid=session_uid,
                          part=part, media_format=media_format)
    await storage.upload(key, data, content_type=content_type_of(media_format))
    # A deletion may have started while this last teardown upload was in flight.
    if await repo.find_session(session_uid) is None:
        await storage.delete(key)
        raise SessionNotFound("Meeting data was deleted")
    log_event(
        "signal_tape_stored", audience="operator", span="recordings.signal",
        user_id=owner, meeting_id=str(meeting_id),
        fields={"session_uid": session_uid, "part": part, "bytes": len(data),
                "storage_path": key},
    )
    return {"status": "stored", "storage_path": key, "bytes": len(data),
            "meeting_id": meeting_id, "part": part}
