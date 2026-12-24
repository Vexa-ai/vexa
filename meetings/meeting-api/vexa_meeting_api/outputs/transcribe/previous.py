"""The transcript a new one replaced, kept as one object in the storage the recordings use.

Each version is its own object, named by the run that replaced it, so the version a meeting has stays
whole until the replacement is committed. ``meeting.data.transcription_run.previous`` names the current one.
"""
from __future__ import annotations

import json

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.deletion import erase_prefix
from vexa_meeting_api.outputs.recordings.ports import Storage
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault

ROOT = "previous-transcripts/"


def _prefix(user_id: int, meeting_id: int) -> str:
    return f"{ROOT}{int(user_id)}/{int(meeting_id)}/"


class PreviousTranscripts:
    """The ``Versions`` port over the recordings' object storage."""

    def __init__(self, storage: Storage):
        self._storage = storage

    async def keep(self, user_id: int, meeting_id: int, version: str, rows: list) -> None:
        key = f"{_prefix(user_id, meeting_id)}{version}.json"
        body = json.dumps({"rows": rows}, ensure_ascii=False).encode("utf-8")
        try:
            await self._storage.upload(key, body, content_type="application/json")
            stored = await self._storage.get(key)
        except Exception as e:  # noqa: BLE001, a storage fault must be typed, not a 500
            raise TranscribeFault("not_kept", f"the present transcript could not be kept: {type(e).__name__}") from e
        if stored != body:
            raise TranscribeFault("not_kept", "the present transcript was not read back as it was written")

    async def read(self, user_id: int, meeting_id: int, version: str) -> list:
        try:
            return json.loads(await self._storage.get(f"{_prefix(user_id, meeting_id)}{version}.json"))["rows"]
        except Exception as e:  # noqa: BLE001
            raise TranscribeFault("unavailable", f"the previous transcript cannot be read: {type(e).__name__}") from e

    async def drop(self, user_id: int, meeting_id: int, version: str) -> None:
        """Remove one version. What a storage fault leaves behind goes with the meeting."""
        try:
            await self._storage.delete(f"{_prefix(user_id, meeting_id)}{version}.json")
        except Exception as e:  # noqa: BLE001
            log_event("previous_transcript_not_removed", audience="system", level="warning",
                      span="transcribe", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"error_type": type(e).__name__})


async def delete_previous_transcripts(storage: Storage, *, user_id: int, meeting_id: int) -> "list[str]":
    """Erase every kept version of this meeting (called when the meeting is erased). A fault is raised, so
    the erasure stops before the database part and can be asked for again."""
    return await erase_prefix(storage, _prefix(user_id, meeting_id))
