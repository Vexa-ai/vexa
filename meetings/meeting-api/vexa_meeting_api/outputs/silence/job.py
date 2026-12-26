"""The job that silences a person in a recording: make the silenced file, put it in place, delete what was before.

The background loop runs one at a time (``boot/loops_outbound.py``). Each step is written on the meeting's row before
the next begins, so a process that dies leaves either the recording as it was, or the silenced one with the earlier
files still to be deleted, and the next pass goes on from there. Nothing is deleted before the new file was read back.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from functools import partial
from typing import Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event as _log_event
from vexa_meeting_api.meeting.retention.hold import HeldStorage, HoldRefusal
from vexa_meeting_api.outputs.recordings.deletion import _recording_prefix
from vexa_meeting_api.outputs.recordings.errors import MediaMetadataFault, ObjectsLeft
from vexa_meeting_api.outputs.recordings.finalize import finalize_master, master_is_current
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.silence import plan, record
from vexa_meeting_api.outputs.silence.cut import silence_audio

SPAN = "recordings.silence"


class CannotSilence(Exception):
    """This recording cannot be cut, however often it is tried. ``args[0]`` is the reason the owner reads."""


class NotReadBack(Exception):
    """An object did not come back from the storage as it was written."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RecordingSilencer:
    def __init__(self, store, recordings: RecordingRepo, storage: Storage, *, cut: Callable = silence_audio,
                 log_event: Callable[..., dict] = _log_event, now: Callable[[], datetime] = _now):
        """``store``: the transcript store, which keeps the record of each silencing and answers for legal holds."""
        self.store, self.recordings, self.storage = store, recordings, storage
        self.cut, self.log_event, self.now = cut, log_event, now

    async def one_pass(self, *, search: bool = False) -> None:
        """Do what is due. ``search``: look through the table too, for one whose note was lost."""
        if search:
            for meeting_id in await self.store.find_silencings():
                await self.store.note_silencing(meeting_id)
        for meeting_id in await self.store.silencings_noted():
            await self._next_step(meeting_id)

    async def _next_step(self, meeting_id: int) -> None:
        step = await self._change(meeting_id, record.begun)
        if step is None or step["state"] == "settled":
            await self.store.silencing_settled(meeting_id)
            return
        if step["state"] == "later":
            return
        silencing, recording = step["silencing"], step["recording"]
        held = HeldStorage(self.storage, partial(self.store.deleting, recording.get("user_id") or 0, meeting_id))
        try:
            async with self.store.deleting(recording.get("user_id") or 0, meeting_id):
                pass        # a held meeting is not even cut
            if step["state"] == "waiting":
                if not await self._replace(meeting_id, silencing, recording, step["times"], held):
                    return
            await self._delete_the_rest(meeting_id, silencing, held)
        except (CannotSilence, plan.ClockMismatch) as e:
            reason = e.args[0] if isinstance(e, CannotSilence) else "recording_clock_mismatch"
            await self._change(meeting_id, record.failed, silencing, reason)
            self._log("recording_silencing_failed", meeting_id, "error", reason=reason)
        except HoldRefusal as e:
            await self._change(meeting_id, record.put_off, silencing, e.code, held=True)
        except Exception as e:  # noqa: BLE001: whatever it was, the record says so and the step is tried again
            reason = "not_cut" if isinstance(e, MediaMetadataFault) else "storage_unavailable"
            await self._change(meeting_id, record.put_off, silencing, reason, held=False)
            self._log("recording_silencing_put_off", meeting_id, "warning", reason=reason, error_type=type(e).__name__)

    async def _replace(self, meeting_id: int, silencing: str, recording: dict, times: dict, held: HeldStorage) -> bool:
        """Make the silenced file and put it in the recording's place. False when something changed meanwhile: the
        recording is as it was, and the next pass looks again."""
        self._refuse(recording)
        if not master_is_current(recording["media_files"][0]):
            await finalize_master(self.recordings, self.storage, meeting_id=meeting_id, recording_id=recording["id"])
            recording = await self._recording(meeting_id, recording["id"])
            if recording is None:
                return False
            self._refuse(recording)
            if not master_is_current(recording["media_files"][0]):
                raise NotReadBack("the recording has no finished file")
        file, prefix = recording["media_files"][0], _recording_prefix(recording)

        done = await asyncio.to_thread(
            self.cut, await self.storage.get(file["storage_path"]), file["format"],
            partial(plan.spans, times, wall=plan.wall_ms(recording)))
        key = f"{prefix}audio/silenced-{uuid.uuid4().hex}/master.{file['format']}"
        await self.storage.upload(key, done.data, content_type=f"audio/{file['format']}")
        if await self.storage.get(key) != done.data:
            raise NotReadBack("the silenced file was not read back as it was written")
        placed = await self._change(
            meeting_id, record.swapped, silencing, before=recording, silenced_ms=done.spans["silenced_ms"],
            others_words_ms=done.spans["others_words_ms"], destroys=True,
            media={"storage_path": key, "file_size_bytes": len(done.data),
                   "duration_seconds": done.duration_ms / 1000})
        if not placed:
            await held.delete(key)
        return bool(placed)

    async def _delete_the_rest(self, meeting_id: int, silencing: str, held: HeldStorage) -> None:
        """Everything of the recording but its silenced file: the chunks, the file they made, and what an attempt that
        did not end left behind."""
        recording = await self._recording(meeting_id, None)
        if recording is None:
            return
        file, prefix = recording["media_files"][0], _recording_prefix(recording)
        if await self.storage.size(file["storage_path"]) != file["file_size_bytes"]:
            raise NotReadBack("the silenced file is not in its place, so the earlier ones stay")
        rest = [k for k in await self.storage.list(prefix) if k != file["storage_path"]]
        for key in rest:
            await held.delete(key)
        left = [k for k in await self.storage.list(prefix) if k != file["storage_path"]]
        if left:
            raise ObjectsLeft(len(left))
        if await self._change(meeting_id, record.finished, silencing):
            await self.store.silencing_settled(meeting_id)
            self._log("recording_silenced", meeting_id, "info", objects_deleted=len(rest))

    def _refuse(self, recording: dict) -> None:
        reason = plan.recording_refusal(recording, self.storage.store)
        if reason:
            raise CannotSilence(reason)

    async def _recording(self, meeting_id: int, recording_id) -> Optional[dict]:
        """The recording as it is stored now; without an id, the one whose silencing is on the row."""
        def look(data: dict):
            wanted = recording_id or (data.get(record.FIELD) or {}).get("recording_id")
            return data, next((r for r in data.get("recordings") or [] if r.get("id") == wanted
                               and not r.get("deletion_pending")), None)

        return await self.store.change_silencing(meeting_id, look)

    async def _change(self, meeting_id: int, what: Callable, *args, destroys: bool = False, **more):
        return await self.store.change_silencing(
            meeting_id, lambda data: what(data, self.now(), *args, **more), destroys=destroys)

    def _log(self, event: str, meeting_id: int, level: str, **fields) -> None:
        self.log_event(event, audience="system", level=level, span=SPAN, meeting_id=str(meeting_id), fields=fields)
