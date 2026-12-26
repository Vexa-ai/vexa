"""What the recordings flow needs from outside: where the objects are stored (`Storage`) and the
meeting rows that hold the recordings list (`RecordingRepo`). `storage_s3.py` and `sql.py` are the
production sides, `fakes.py` the in-process ones.
"""
from __future__ import annotations

from typing import Any, AsyncIterator, BinaryIO, Callable, Optional, Protocol, runtime_checkable

#: `recordings -> (new recordings, result)`: one change of a meeting's list, run under its row lock.
RecordingsMutator = Callable[[list[dict]], "tuple[list[dict], Any]"]


@runtime_checkable
class Storage(Protocol):
    """Object storage for recording chunks + masters (an S3-compatible store, Azure Blob or
    Google Cloud Storage in prod)."""

    #: ``s3``, ``azure`` or ``gcs``: which store this is, in the terms of ``storage_keys.store_of``.
    store: str

    async def upload(self, key: str, data: "bytes | BinaryIO", *, content_type: str) -> None:
        """Store one object under this key, in place of an earlier one. An open file, read from where it stands to its
        end, is not taken into memory whole by the stores that can send it in pieces."""
        ...

    async def list(self, prefix: str) -> list[str]:
        """Object keys under ``prefix`` (sorted) — used by finalize to gather a recording's chunks."""
        ...

    async def get(self, key: str) -> bytes: ...

    async def exists(self, key: str) -> bool:
        """False only when the store says the object is not there; raises ``StorageUnavailable`` when it
        could not say."""
        ...

    async def size(self, key: str) -> int:
        """Object byte size WITHOUT fetching the body — lets the raw media route resolve
        ``Content-Range`` / a 416 for an HTTP Range without downloading the whole master."""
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

    async def mutate_recordings(self, meeting_id: int, mutator: RecordingsMutator, *,
                                by_bot: bool = False, deleting: bool = False):
        """Read, change and write ``meeting.data['recordings']`` under one row lock, so concurrent
        chunk uploads and finalizing cannot lose each other's change. The only write of the list. Returns ``result``. ``by_bot`` is the bot's own chunk: after a stop it
        is what keeps the bot's teardown waiting (``bots.spawn.ports.quiet_since``).

        ``deleting`` is an owner's delete: the sessions whose bot recording it removes are kept
        (``record.DELETED_SESSIONS``), and a later ``by_bot`` write that would make a recording for one of
        them again raises ``RecordingDeleted`` and writes nothing.

        Raises ``MeetingErased`` — without calling ``mutator`` — when the locked row is gone or
        carries an ``ArtifactDeletion`` stamp."""
        ...

    async def owner_of(self, meeting_id: int) -> Optional[int]:
        """The ``user_id`` that owns ``meeting_id`` — used to scope ``GET /recordings`` listing."""
        ...

    async def meeting_ended(self, meeting_id: int) -> bool:
        """True when the meeting is ``completed`` or ``failed``: its bot has left and sends no more chunks."""
        ...

    async def how_it_ended(self, session_uid: str) -> Optional[dict]:
        """``{status, data, words}`` of the meeting whose newest bot is this one, once it is over: ``data`` is the
        row's, ``words`` whether it has any transcript. ``None`` while it runs, when another bot came after this
        one, and when it is deleted."""
        ...

    async def prepare_recording_deletion(
        self, user_id: int, recording_id: int
    ) -> Optional[dict]:
        """Lock and mark one owner-scoped recording deletion-pending while retaining its paths.

        Returns ``None`` for unknown/unowned; raises ``MeetingNotTerminal`` while the meeting may
        still produce more. The pending marker prevents ``continue_meeting`` from reopening the terminal row
        while object deletion is in flight.
        """
        ...

    async def list_meeting_recordings(self, user_id: int) -> list[dict]:
        """Every recording across the user's meetings (for ``GET /recordings``)."""
        ...

    async def recording_holders(self, recording_id: int) -> list[dict]:
        """``{"meeting_id", "user_id", "recording"}`` of each meeting whose recordings hold this id, whoever
        owns it. Says nothing of who may read it: the caller decides that."""
        ...

    async def list_shared_recordings(self, user_id: int, member_workspaces: "set[str] | None" = None,
                                     *, meeting_id: "int | None" = None) -> list[dict]:
        """Recordings of meetings the caller does NOT own but may read — a transcript-share recipient
        (``data.transcript_viewers``) or a member of the bound workspace — and ONLY those whose owner
        allowed recipients the recording (``data.share_settings.recording``). ``meeting_id`` narrows
        to one meeting. Empty otherwise: default-deny (P20)."""
        ...
