"""Owner-scoped recording-object deletion primitives.

Object storage is erased before JSONB metadata is removed.  That ordering is deliberate: if an
S3/MinIO delete fails, the persisted paths remain addressable and the same request can be retried.
"""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.outputs.recordings.errors import MeetingErased
from vexa_meeting_api.outputs.recordings.signal_tapes import signal_meeting_prefix
from vexa_meeting_api.outputs.recordings.storage_keys import recording_stores
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

#: What a delete answers for. Backups expire under the deployment's own retention.
DELETION_SCOPE = "primary_object_storage"


class RecordingInAnotherStore(Exception):
    """The recording has bytes in a store this deployment is not configured with, so they cannot be
    deleted from here. Its metadata stays: it is what says where the bytes are."""

    def __init__(self, recording_id, stores: list[str], configured: str):
        self.recording_id, self.stores, self.configured = recording_id, stores, configured
        super().__init__(
            f"Recording {recording_id} was not deleted: it is kept in {' and '.join(stores)} storage, "
            f"and this deployment is configured with {configured} storage"
        )


def refuse_other_store(storage: Storage, recording: dict) -> None:
    """Raise ``RecordingInAnotherStore`` unless every byte of ``recording`` is in ``storage``'s store.
    A store answers a delete of a name it never held as done, so asking it would report success."""
    others = sorted(recording_stores(recording) - {storage.store})
    if others:
        raise RecordingInAnotherStore(recording.get("id"), others, storage.store)


def _recording_prefix(recording: dict) -> Optional[str]:
    """Return the canonical key prefix for every chunk/master belonging to ``recording``."""
    user_id = recording.get("user_id")
    recording_id = recording.get("id")
    session_uid = recording.get("session_uid")
    if user_id is None or recording_id is None or not session_uid:
        return None
    return f"recordings/{user_id}/{recording_id}/{session_uid}/"


def _owner_prefix(recording: dict) -> Optional[str]:
    """The owner's whole object namespace — the boundary a deletion may never reach past."""
    user_id = recording.get("user_id")
    return f"recordings/{user_id}/" if user_id is not None else None


async def recording_object_keys(storage: Storage, recording: dict) -> list[str]:
    """Discover every current object plus any explicitly persisted legacy/master path."""
    keys: set[str] = set()
    prefix = _recording_prefix(recording)
    if prefix:
        keys.update(await storage.list(prefix))
    owner_prefix = _owner_prefix(recording)
    for media_file in recording.get("media_files") or []:
        path = media_file.get("storage_path") if isinstance(media_file, dict) else None
        # A persisted path is data, not authority. Every writer derives it from
        # ``chunk_storage_key(user_id=owner, ...)``, so it already lies inside the owner's namespace
        # and this rejects nothing today. It is what keeps the blast radius owner-bounded if a
        # ``storage_path`` ever becomes writable from a request, or a backend normalises ``..``:
        # the worst such a path could then do is name another object of the SAME owner.
        if path and owner_prefix and path.startswith(owner_prefix):
            keys.add(path)
    return sorted(keys)


async def delete_recording_objects(storage: Storage, recording: dict) -> list[str]:
    """Delete all discoverable objects idempotently and return the keys attempted.
    ``RecordingInAnotherStore`` before the first one when they are not all in this store."""
    refuse_other_store(storage, recording)
    keys = await recording_object_keys(storage, recording)
    for key in keys:
        await storage.delete(key)
    return keys


async def delete_owned_recording(
    repo: RecordingRepo, storage: Storage, *, user_id: int, recording_id: int
) -> Optional[dict]:
    """Delete one caller-owned recording; unknown and unowned ids are indistinguishable (None).
    Raises ``MeetingNotTerminal`` while the meeting may still record.

    Storage deletion completes before the atomic JSONB mutation.  A storage exception therefore
    leaves the recording metadata intact for a safe retry. A recording kept in another store is
    refused before it is marked, so it stays as it was.
    """
    for owned in await repo.list_meeting_recordings(user_id):
        if owned.get("id") == recording_id:
            refuse_other_store(storage, owned)
    recording = await repo.prepare_recording_deletion(user_id, recording_id)
    if recording is None:
        return None
    meeting_id = int(recording["meeting_id"])
    deleted_keys = await delete_recording_objects(storage, recording)

    def _remove(current: list[dict]):
        remaining = [r for r in current if r.get("id") != recording_id]
        return remaining, len(remaining) != len(current)

    try:
        await repo.mutate_recordings(meeting_id, _remove)
    except MeetingErased:
        # The whole meeting's recordings are being deleted too. That delete owns the metadata now
        # and removes this entry with the rest; this recording's objects are already gone.
        pass
    return {
        "status": "deleted",
        "recording_id": recording_id,
        "meeting_id": meeting_id,
        "objects_deleted": len(deleted_keys),
        "scope": DELETION_SCOPE,
    }


async def delete_meeting_fixtures(storage: Storage, *, user_id: int, meeting_id: int) -> list[str]:
    """Erase all session tapes and promotion markers belonging to this owned meeting."""
    prefix = signal_meeting_prefix(user_id=int(user_id), meeting_id=int(meeting_id))
    keys = [key for key in await storage.list(prefix) if key.startswith(prefix)]
    for key in keys:
        await storage.delete(key)
    return keys
