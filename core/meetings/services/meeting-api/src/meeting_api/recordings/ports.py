"""Ports (Protocols) for the recordings flow — chunk upload + finalize → master in
``meeting.data`` JSONB.

The parent ``recordings.internal_upload_recording`` + ``recording_finalizer`` talk to two
collaborators:

  * **object storage (MinIO/S3)** — each chunk is uploaded under a per-(recording, session, type)
    key; finalize concatenates the chunks into a master and uploads that. Expressed as a ``Storage``
    Protocol: ``upload(key, data, content_type)``, ``list(prefix)``, ``get(key)``.
  * **the meeting store** — resolve the ``MeetingSession`` by ``session_uid`` (the upload arrives
    with the bot's ``connectionId``), and read/modify-under-lock ``meeting.data['recordings']``.
    Expressed as a ``RecordingRepo`` Protocol.

Each is a ``typing.Protocol`` so the app depends on BEHAVIOR, not a concrete client. ``adapters.py``
supplies the production implementations (MinIO + SQLAlchemy); the module's tests supply in-process
fakes (an in-memory blob store + an in-memory meeting store).
"""
from __future__ import annotations

from typing import AsyncIterator, Optional, Protocol, runtime_checkable


class MeetingErased(Exception):
    """``RecordingRepo.mutate_recordings`` refused the write: the meeting row is gone, or it carries
    an api.v1 ``ArtifactDeletion`` stamp (its recordings are deleted, or being deleted). Decided
    under the same row lock the write would hold, so nothing folds into a meeting a delete has
    already claimed — not even a write that passed the earlier session lookup."""


@runtime_checkable
class Storage(Protocol):
    """Object storage for recording chunks + masters (MinIO/S3 in prod)."""

    async def upload(self, key: str, data: bytes, *, content_type: str) -> None: ...

    async def list(self, prefix: str) -> list[str]:
        """Object keys under ``prefix`` (sorted) — used by finalize to gather a recording's chunks."""
        ...

    async def get(self, key: str) -> bytes: ...

    async def exists(self, key: str) -> bool: ...

    async def size(self, key: str) -> int:
        """Object byte size WITHOUT fetching the body — lets the raw media route resolve
        ``Content-Range`` / a 416 for an HTTP Range without downloading the whole master."""
        ...

    async def get_range(self, key: str, start: int, end: int) -> bytes:
        """The INCLUSIVE byte slice ``[start, end]`` — S3/MinIO pass the Range through to
        ``get_object`` so seeking fetches only the requested window, not the whole object."""
        ...

    async def open_range(self, key: str, start: int, end: int) -> AsyncIterator[bytes]:
        """Open the INCLUSIVE byte window ``[start, end]`` and return an async iterator over it in
        bounded pieces. The storage request is made by this call (so a missing object or a backend
        fault raises here, before any response starts); the bytes arrive as the iterator is
        consumed, and closing it early releases the backend stream. The raw media route serves
        every 200 and 206 through this, so no read holds a whole object in memory."""
        ...

    async def list_detailed(self, prefix: str) -> list[dict]:
        """``[{key, size, last_modified}]`` under ``prefix`` — key, byte size and mtime in ONE call.

        The captured-signal budget janitor needs all three for every tape to decide what to evict.
        Doing that with ``list`` plus a ``size``/head per key would be one network round-trip per
        object on a sweep that runs on a timer; ``list_objects_v2`` already returns Size and
        LastModified in the listing, so the port exposes what the backend gives away for free.
        """
        ...

    async def delete(self, key: str) -> None:
        """Remove ONE object. The only destructive operation on this port, used solely by the
        captured-signal budget janitor — stated here rather than reached for through the concrete
        client, so the blast radius is visible in the interface."""
        ...


@runtime_checkable
class RecordingRepo(Protocol):
    """The DB side of recordings: resolve the session, read/modify ``meeting.data['recordings']``."""

    async def find_session(self, session_uid: str) -> Optional[dict]:
        """The ``MeetingSession`` for ``session_uid`` → ``{meeting_id, session_uid}`` (the bot's
        ``connectionId``), or ``None`` when no session exists yet (upload before spawn)."""
        ...

    async def get_recordings(self, meeting_id: int) -> list[dict]:
        """The current ``meeting.data['recordings']`` list (under the same read the writer locks)."""
        ...

    async def mutate_recordings(self, meeting_id: int, mutator, *, by_bot: bool = False):
        """ATOMIC read→modify→write of ``meeting.data['recordings']`` under a SINGLE row lock (G3).
        ``mutator(recordings) -> (new_recordings, result)`` runs while the lock is held — a separate
        read and write-back (the port's old ``put_recordings``, now gone) released the lock between
        them, so a concurrent chunk-upload / finalize clobbered the other (lost update). It is the
        only write of the list. Returns ``result``. ``by_bot`` is the bot's own chunk: after a stop it
        is what keeps the bot's teardown waiting (``bot_spawn.ports.quiet_since``).

        Raises ``MeetingErased`` — without calling ``mutator`` — when the locked row is gone or
        carries an ``ArtifactDeletion`` stamp."""
        ...

    async def owner_of(self, meeting_id: int) -> Optional[int]:
        """The ``user_id`` that owns ``meeting_id`` — used to scope ``GET /recordings`` listing."""
        ...

    async def prepare_recording_deletion(
        self, user_id: int, recording_id: int
    ) -> Optional[dict]:
        """Lock and mark one owner-scoped recording deletion-pending while retaining its paths.

        Returns ``None`` for unknown/unowned and ``{"error": "conflict"}`` for a non-terminal
        meeting. The pending marker prevents ``continue_meeting`` from reopening the terminal row
        while object deletion is in flight.
        """
        ...

    async def list_meeting_recordings(self, user_id: int) -> list[dict]:
        """Every recording across the user's meetings (for ``GET /recordings``)."""
        ...

    async def list_shared_recordings(self, user_id: int, member_workspaces: "set[str] | None" = None,
                                     *, meeting_id: "int | None" = None) -> list[dict]:
        """Recordings of meetings the caller does NOT own but may read — a transcript-share recipient
        (``data.transcript_viewers``) or a member of the bound workspace — and ONLY those whose owner
        allowed recipients the recording (``data.share_settings.recording``). ``meeting_id`` narrows
        to one meeting. Empty otherwise: default-deny (P20)."""
        ...
