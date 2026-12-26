"""Take what one person said out of a finished meeting: ``POST /meetings/{meeting_id}/speakers/erase``.

The earlier transcripts in object storage lose the person first, then, in one transaction, the transcript's rows and
the person's name on the meeting, so a storage fault leaves the transcript as it was and the same call is made again.
Then whoever holds a copy is told: the owner's webhook, the live readers, and the readers of ``?since=``.

The recording is left as it is, unless the request asks for the person to be silenced in it (``outputs/silence``). Then
the times that needs are kept in the first step, before anything is erased; a recording that cannot be cut by them
refuses the whole request; and the loop cuts it once the words are gone. The raw capture is never cut: it stays, or is
deleted whole when that is asked. What somebody wrote about the meeting is not searched. The answer says what is still
there. It has counts and ids, never the name or the words, and so do the log line and the webhook.
"""
from __future__ import annotations

import json
from functools import partial
from typing import TYPE_CHECKING, Any, Callable, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.meeting.retention.hold import HoldRefusal
from vexa_meeting_api.outputs.transcripts import one_speaker

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

SPAN = "meetings.speakers.erase"

_DELETE_IT = "Nothing was changed. To remove the voice, delete the recording: DELETE /recordings/{recording_id}"

_REFUSED = {
    "deleted": (410, "The transcript and recordings of this meeting were deleted"),
    "not_completed": (409, "What a person said can be erased once the meeting has ended"),
    "already_running": (409, "The recording of this meeting is being transcribed; try again when that has ended"),
    "unsaved": (409, "The last words of this meeting are still being stored; try again in a minute"),
    "changed": (409, "Another transcript was put in place meanwhile; try again"),
    "no_recording": (409, "This meeting has no recording to silence anybody in"),
    "several_recordings": (409, f"This meeting was recorded more than once, so a time in its transcript is not one place "
                                f"in one recording. {_DELETE_IT}"),
    "recording_has_video": (409, f"This recording shows the screen, and the picture would still show the person. "
                                 f"{_DELETE_IT}"),
    "recording_in_another_store": (409, "The recording is in a storage this deployment is not configured with"),
    "recording_unfinished": (409, f"The recording has no end, so its times cannot be checked. {_DELETE_IT}"),
    "recording_incomplete": (409, f"Parts of the recording are missing, so its times cannot be trusted. {_DELETE_IT}"),
    "recording_format": (409, f"A recording in this format cannot be cut. {_DELETE_IT}"),
    "recording_clock_unknown": (409, f"When this recording began is not known, so the times of the transcript cannot be "
                                     f"found in it. {_DELETE_IT}"),
    "recording_clock_mismatch": (409, f"The transcript has lines outside the time that was recorded. {_DELETE_IT}"),
    "recording_place_unknown": (409, f"The recording's files are not where its record says. {_DELETE_IT}"),
    "transcript_clock_unknown": (409, f"The transcript's times are not on the recording's clock. {_DELETE_IT}"),
    "no_speaker_times": (409, "There is no time at which this person spoke: the name is spelled differently in the "
                              f"transcript, or their words were erased before. {_DELETE_IT}"),
    "silencing_unfinished": (409, "Somebody else is being silenced in this recording; try again in a minute"),
    "ambiguous_speaker": (409, "More than one participant of this meeting has this name, and the transcript does not "
                               "tell them apart. Send all_with_this_name: true to erase the words of all of them"),
}


class EraseRefused(Exception):
    """Nothing was taken out of the transcript, for the reason ``code``."""

    def __init__(self, code: str, status: int, detail: str):
        super().__init__(detail)
        self.code, self.status = code, status


class SpeakerErase:
    """Erases one person's words from one meeting."""

    def __init__(self, store: TranscriptStore, redis: RedisBus, log_event: Callable[..., dict], *,
                 versions: Any = None, raw_capture: Optional[Callable] = None, announce: Optional[Callable] = None,
                 recordings_store: Optional[str] = None, delete_raw_capture: Optional[Callable] = None):
        """``versions``: the kept earlier transcripts (``transcribe.PreviousTranscripts``). ``raw_capture(user_id,
        meeting_id)``: whether raw capture of the meeting is stored. ``announce(row, segment_ids=, segments=)``
        starts telling the owner's webhook. ``recordings_store``: which storage the recordings are in
        (``Storage.store``). ``delete_raw_capture(user_id, meeting_id)`` deletes the raw capture and answers how many
        files that were; a legal hold refuses it."""
        self.store, self.redis, self.log_event = store, redis, log_event
        self.versions, self.raw_capture, self.announce = versions, raw_capture, announce
        self.recordings_store, self.delete_raw_capture = recordings_store, delete_raw_capture

    async def erase(self, user_id: int, meeting_id: int, name: str, *, all_with_this_name: bool = False,
                    silence_recording: bool = False, with_raw_capture: bool = False, account: bool = False) -> dict:
        """``account``: for the erase that nobody asks for as the owner (``erase_refused.py``). It reaches every meeting
        kept for ``user_id``, a room's included, and logs only what it removed."""
        silence = {"silence": await self._silence(user_id, meeting_id)} if silence_recording else {}
        begun = self._allowed(await self.store.begin_speaker_erase(
            user_id, meeting_id, name, all_with_this_name=all_with_this_name, account=account, **silence))
        earlier = await self._erase_from_versions(user_id, meeting_id, name)
        done = self._allowed(await self.store.erase_speaker(
            user_id, meeting_id, name, all_with_this_name=all_with_this_name, run=begun["run"],
            versions=earlier["versions"], version_segments=earlier["segments"], scrubbed_before=earlier["scrubbed"],
            silencing=begun.get("silencing"), account=account))
        if begun.get("silencing"):
            await self._note_silencing(user_id, meeting_id)

        segment_ids = list(dict.fromkeys([*done["segment_ids"], *earlier["segment_ids"]]))
        segments = done["rows"] + earlier["segments"]
        if segments:
            self._announce(done["row"], segment_ids, segments)
        if done["marked"]:
            await self._clear_live_copies(user_id, meeting_id, segment_ids)
        raw_capture_files = await self._delete_raw_capture(user_id, meeting_id) if with_raw_capture else None

        removed = {"segments": done["segments"], "chat_messages": done["chat_messages"],
                   "earlier_transcript_segments": earlier["segments"], **done["removed"]}
        answer = {
            "meeting_id": meeting_id,
            "status": "erased" if any(removed.values()) else "nothing_left",
            "removed": removed,
            "people_with_this_name": done["people_with_this_name"],
            "still_there": {
                "recordings": done["recordings"],
                "raw_capture": await self._raw_capture(user_id, meeting_id),
                "segments_without_speaker": done["segments_without_speaker"],
                "earlier_segments_without_speaker": sum(one_speaker.is_unnamed(r) for r in earlier["rows_left"]),
                "not_searched": done["free_text"],
            },
        }
        if silence_recording:
            answer["recording"] = done["silencing"]
        if raw_capture_files is not None:
            answer["raw_capture_files_deleted"] = raw_capture_files
        if answer["status"] == "erased" or not account:
            self.log_event("meeting_speaker_erased", audience="user", span=SPAN, user_id=user_id,
                           meeting_id=str(meeting_id), fields={"status": answer["status"], **removed})
        return answer

    def _allowed(self, answer: dict) -> dict:
        refused = answer.get("refused")
        if refused == "not_found":
            raise HTTPException(status_code=404, detail="Meeting not found")
        if refused:
            status, detail = _REFUSED[refused]
            raise EraseRefused(refused, status, detail)
        return answer

    async def _silence(self, user_id: int, meeting_id: int) -> dict:
        """What the store needs to plan the silencing. The rows of the earlier transcripts are only read for a meeting
        of this caller: their key has the caller's id."""
        if self.versions is None or self.recordings_store is None:
            raise EraseRefused("storage_unavailable", 503, "The recordings cannot be reached")
        try:
            earlier = await self.versions.all_rows(user_id, meeting_id)
        except Exception as e:  # noqa: BLE001
            self._warn("speaker_erase_storage_failed", user_id, meeting_id, e)
            raise EraseRefused("storage_unavailable", 503, "The earlier transcripts of this meeting could not be read, "
                               "so nothing was changed; try again") from e
        return {"store": self.recordings_store, "earlier": earlier}

    async def _note_silencing(self, user_id: int, meeting_id: int) -> None:
        try:
            await self.store.note_silencing(meeting_id)
        except Exception as e:  # noqa: BLE001 — the loop finds it in the table within the hour
            self._warn("speaker_erase_silencing_not_noted", user_id, meeting_id, e)

    async def _delete_raw_capture(self, user_id: int, meeting_id: int) -> int:
        try:
            if self.delete_raw_capture is None:
                raise RuntimeError("no raw capture storage")
            return await self.delete_raw_capture(user_id, meeting_id)
        except HoldRefusal:
            raise
        except Exception as e:  # noqa: BLE001
            self._warn("speaker_erase_capture_left", user_id, meeting_id, e)
            raise EraseRefused("raw_capture_left", 503, "The words were taken out of the transcript, but the raw capture "
                               "could not be deleted; send the same request again") from e

    async def _erase_from_versions(self, user_id: int, meeting_id: int, name: str) -> dict:
        if self.versions is None:
            raise EraseRefused("storage_unavailable", 503, "The earlier transcripts cannot be reached")
        try:
            return await self.versions.remove_speaker(user_id, meeting_id, partial(one_speaker.is_said_by, name))
        except HoldRefusal:
            raise
        except Exception as e:  # noqa: BLE001 — a storage fault of any kind: nothing further is done
            self._warn("speaker_erase_storage_failed", user_id, meeting_id, e)
            raise EraseRefused("storage_unavailable", 503, "The earlier transcripts of this meeting could not be gone "
                               "through, so the transcript was not changed; try again") from e

    def _announce(self, row: dict, segment_ids: list, segments: int) -> None:
        if self.announce is None:
            return
        try:
            self.announce(row, segment_ids=segment_ids, segments=segments)
        except Exception as e:  # noqa: BLE001 — the words are gone; telling others is best-effort
            self._warn("speaker_erase_announce_failed", row["user_id"], row["id"], e)

    async def _clear_live_copies(self, user_id: int, meeting_id: int, segment_ids: list) -> None:
        """Every call on a marked meeting drops them, so a call after one that failed here finishes that. It has no
        ids left to tell: an open page loses the lines when it loads again."""
        try:
            await self.store.forget_live_transcript(meeting_id, segment_ids)
        except Exception as e:  # noqa: BLE001
            self._warn("speaker_erase_live_copy_left", user_id, meeting_id, e)
            raise EraseRefused("live_copy_left", 503, "The words were taken out of the transcript, but its live copy "
                               "could not be cleared; send the same request again") from e
        if self.redis is None or not segment_ids:
            return
        try:
            await self.redis.publish(f"tc:meeting:{meeting_id}:mutable", json.dumps(
                {"type": "transcript_retract", "meeting": {"id": meeting_id}, "segment_ids": segment_ids}))
        except Exception as e:  # noqa: BLE001 — a page that is open keeps the lines until it loads again
            self._warn("speaker_erase_publish_failed", user_id, meeting_id, e)

    async def _raw_capture(self, user_id: int, meeting_id: int) -> Optional[bool]:
        """None when the storage does not say."""
        if self.raw_capture is None:
            return None
        try:
            return bool(await self.raw_capture(user_id, meeting_id))
        except Exception as e:  # noqa: BLE001
            self._warn("speaker_erase_capture_unknown", user_id, meeting_id, e)
            return None

    def _warn(self, event: str, user_id: int, meeting_id: int, error: Exception) -> None:
        self.log_event(event, audience="system", level="warning", span=SPAN, user_id=user_id,
                       meeting_id=str(meeting_id), fields={"error_type": type(error).__name__})


def _asked(body: Any) -> "tuple[str, dict]":
    """The name and the choices in a request's body. No refusal repeats what was sent: it is a person's name."""
    if not isinstance(body, dict) or set(body) - {"speaker", "all_with_this_name", "recordings", "raw_capture"}:
        raise HTTPException(status_code=422, detail="the body is an object with 'speaker' and, if needed, "
                                                    "'all_with_this_name', 'recordings' and 'raw_capture'")
    name, everyone = one_speaker.spoken_name(body.get("speaker")), body.get("all_with_this_name", False)
    if name is None or len(body["speaker"].strip()) > one_speaker.MAX_NAME:
        raise HTTPException(status_code=422, detail="'speaker' is the name as the transcript shows it, at most "
                                                    f"{one_speaker.MAX_NAME} characters")
    if not isinstance(everyone, bool):
        raise HTTPException(status_code=422, detail="'all_with_this_name' is true or false")
    for key, choice in (("recordings", "silence"), ("raw_capture", "delete")):
        if key in body and body[key] != choice:
            raise HTTPException(status_code=422, detail=f"'{key}' is left out, or is '{choice}'")
    return name, {"all_with_this_name": everyone, "silence_recording": "recordings" in body,
                  "with_raw_capture": "raw_capture" in body}


def build_router(erase: SpeakerErase) -> APIRouter:
    router = APIRouter()

    @router.post("/meetings/{meeting_id}/speakers/erase", dependencies=[Depends(require_person)])
    async def erase_speaker(meeting_id: int, request: Request, x_user_id: Optional[str] = Header(default=None)):
        """Body ``{"speaker": "<name as the transcript shows it>", "all_with_this_name": false}``, with
        ``"recordings": "silence"`` and ``"raw_capture": "delete"`` when asked. The owner's own meeting only, once it
        has ended; asking twice is safe."""
        user_id = resolve_user_id(x_user_id)
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="invalid JSON body")
        name, choices = _asked(body)
        try:
            return await erase.erase(user_id, meeting_id, name, **choices)
        except EraseRefused as refused:
            return JSONResponse(status_code=refused.status, content={"detail": str(refused), "code": refused.code})

    return router
