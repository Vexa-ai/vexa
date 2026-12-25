"""The transcript a new one replaced, kept as one object in the storage the recordings use.

Each version is its own object, named by the run that replaced it, so the version a meeting has stays
whole until the replacement is committed. ``meeting.data.transcription_run.previous`` names the current one.
"""
from __future__ import annotations

import json
from typing import Callable

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.deletion import erase_prefix
from vexa_meeting_api.outputs.recordings.ports import Storage
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault

ROOT = "previous-transcripts/"
#: Set in a version's body once somebody's words were taken out of it.
SCRUBBED = "speaker_erased"


def _prefix(user_id: int, meeting_id: int) -> str:
    return f"{ROOT}{int(user_id)}/{int(meeting_id)}/"


class PreviousTranscripts:
    """The ``Versions`` port over the recordings' object storage."""

    def __init__(self, storage: Storage, deleting: Callable):
        """``deleting(user_id, meeting_id)``: the store's, which refuses while a legal hold is in force."""
        self._storage = storage
        self._deleting = deleting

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

    async def all_rows(self, user_id: int, meeting_id: int) -> list:
        """The rows of every version of this meeting. Raises any storage fault."""
        prefix = _prefix(user_id, meeting_id)
        return [row for key in await self._storage.list(prefix) if key.startswith(prefix)
                for row in json.loads(await self._storage.get(key))["rows"]]

    async def remove_speaker(self, user_id: int, meeting_id: int, is_theirs: Callable[[dict], bool]) -> dict:
        """Take one person's rows out of every version of this meeting and read each back. Answers the
        ``segment_ids`` and the number of ``segments`` taken out, the number each version has left (``versions``),
        all the rows left (``rows_left``), and whether any version had somebody taken out, now or by an earlier
        call (``scrubbed``). Raises a legal hold's refusal and any storage fault: the versions already done stay
        so, and asking again does the rest."""
        prefix = _prefix(user_id, meeting_id)
        found = {"segment_ids": [], "segments": 0, "versions": {}, "scrubbed": False, "rows_left": []}
        for key in [k for k in await self._storage.list(prefix) if k.startswith(prefix)]:
            version = json.loads(await self._storage.get(key))
            rows = version["rows"]
            theirs = [r for r in rows if is_theirs(r)]
            left = [r for r in rows if not is_theirs(r)]
            if theirs:
                version = {**version, "rows": left, SCRUBBED: True}
                body = json.dumps(version, ensure_ascii=False).encode("utf-8")
                async with self._deleting(user_id, meeting_id):
                    await self._storage.upload(key, body, content_type="application/json")
                if await self._storage.get(key) != body:
                    raise RuntimeError("an earlier transcript was not read back as it was written")
            found["segment_ids"] += [str(r["segment_id"]) for r in theirs if r.get("segment_id")]
            found["segments"] += len(theirs)
            found["versions"][key.removeprefix(prefix).removesuffix(".json")] = len(left)
            found["rows_left"] += left
            found["scrubbed"] = found["scrubbed"] or bool(version.get(SCRUBBED))
        return found

    async def drop(self, user_id: int, meeting_id: int, version: str) -> None:
        """Remove one version. What a legal hold keeps, or a storage fault leaves behind, goes with the meeting."""
        try:
            async with self._deleting(user_id, meeting_id):
                await self._storage.delete(f"{_prefix(user_id, meeting_id)}{version}.json")
        except Exception as e:  # noqa: BLE001
            log_event("previous_transcript_not_removed", audience="system", level="warning",
                      span="transcribe", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"error_type": type(e).__name__})


async def delete_previous_transcripts(storage: Storage, *, user_id: int, meeting_id: int) -> "list[str]":
    """Erase every kept version of this meeting (called when the meeting is erased). A fault is raised, so
    the erasure stops before the database part and can be asked for again."""
    return await erase_prefix(storage, _prefix(user_id, meeting_id))
