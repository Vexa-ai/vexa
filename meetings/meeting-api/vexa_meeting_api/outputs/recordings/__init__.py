"""recordings — chunk upload + finalize → master in ``meeting.data`` JSONB (recording.v1).

Front door (P6): import from here, never a deep module path.

Port of the parent ``recordings.internal_upload_recording`` + ``recording_finalizer`` + the
``recording_jsonb`` writer. The bot streams recording chunks (authenticated by the MeetingToken it
carries); each chunk lands in object storage and is folded into the recording's JSONB payload under
``meeting.data['recordings']`` (there is NO separate recordings table). Finalize concatenates a
recording's chunks into a master via the golden-locked ``build_recording_master`` codec and stamps
the JSONB media-file.

Collaborators (object storage, the meeting store) are injected as PORTS so the same flow runs with
real adapters (MinIO + SQLAlchemy) in prod and in-process fakes in tests.

Public surface:
  * ``build_router(repo, storage)`` — the mountable routes (the unified app mounts them):
    POST ``/internal/recordings/upload``, GET ``/recordings``, GET ``/recordings/{id}/master``.
  * ``upload_chunk(...)`` / ``finalize_master(...)`` — the flow core (callable directly in tests).
  * ``apply_chunk_to_recording`` / ``chunk_storage_key`` / ``master_storage_key`` /
    ``new_recording_numeric_id`` — the pure JSONB record materializers.
  * ``Storage`` / ``RecordingRepo`` ports + ``SessionNotFound`` + ``MeetingErased`` (a recordings
    write refused because the meeting's recordings are deleted).
  * ``storage_s3.S3Storage`` / ``sql.SqlAlchemyRecordingRepo`` — the production sides of the ports.
  * ``fakes`` — ``InMemoryStorage`` / ``InMemoryRecordingRepo`` (offline drivers).
"""
from __future__ import annotations

from vexa_meeting_api.outputs.recordings.record import apply_chunk_to_recording, new_recording_numeric_id
from vexa_meeting_api.outputs.recordings.signal_tapes import (
    SIGNAL_MEDIA_TYPE, SIGNAL_PROMOTED_MARKER, SIGNAL_ROOT_PREFIX, SIGNAL_TAPE_PARTS,
    SIGNAL_TAPE_PART_FORMATS, SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER, SIGNAL_WITHDRAWN_MARKER,
    signal_tape_key, signal_tape_prefix, upload_signal_tape,
)
from vexa_meeting_api.outputs.recordings.signal_tape_withdrawal import settle_at_end as settle_signal_tape_at_end
from vexa_meeting_api.outputs.recordings.storage_keys import chunk_storage_key, master_storage_key
from vexa_meeting_api.outputs.recordings.errors import (
    InvalidSignalTape, MeetingErased, MeetingNotTerminal, SessionNotFound,
)
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.router import build_router
from vexa_meeting_api.outputs.recordings.finalize import finalize_master
from vexa_meeting_api.outputs.recordings.upload import upload_chunk
from vexa_meeting_api.outputs.recordings.signal_tape_doors import build_router as build_signal_tape_router
from vexa_meeting_api.outputs.recordings.signal_tape_budget import DEFAULT_BUDGET_BYTES, DEFAULT_MIN_AGE_S, sweep_signal_tapes

__all__ = [
    "build_router",
    "upload_chunk",
    "finalize_master",
    "apply_chunk_to_recording",
    "chunk_storage_key",
    "master_storage_key",
    "new_recording_numeric_id",
    "RecordingRepo",
    "Storage",
    "SessionNotFound",
    "MeetingErased",
    "MeetingNotTerminal",
    # captured-signal tapes (O-TEL-1): the upload path + the keep-side budget janitor.
    "upload_signal_tape",
    "build_signal_tape_router",
    "settle_signal_tape_at_end",
    "InvalidSignalTape",
    "SIGNAL_MEDIA_TYPE",
    "SIGNAL_TAPE_PARTS",
    "SIGNAL_TAPE_PART_FORMATS",
    "SIGNAL_PROMOTED_MARKER",
    "SIGNAL_WITHDRAWN_MARKER",
    "SIGNAL_OPEN_MARKER",
    "SIGNAL_OPEN_NO_REFUSAL_MARKER",
    "SIGNAL_ROOT_PREFIX",
    "signal_tape_key",
    "signal_tape_prefix",
    "sweep_signal_tapes",
    "DEFAULT_BUDGET_BYTES",
    "DEFAULT_MIN_AGE_S",
]
