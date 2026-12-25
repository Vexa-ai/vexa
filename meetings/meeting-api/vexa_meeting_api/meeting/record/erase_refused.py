"""Erase, once a meeting has ended, what somebody had said before they asked in its chat to be left out.

The bot names the person when they ask, and the name waits on the row (``outputs/transcripts/refusals.py``). A background
loop does here what the owner can do by hand (``erase_speaker.py``), so the same is erased, the same stays, and the
webhook is told the same. A meeting that a room's bot made has no owner; it is erased there all the same. A legal hold, words still being stored, or a storage that does not answer leaves
the name where it is, and the next pass tries again.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable

from fastapi import HTTPException

from vexa_meeting_api.meeting.record.erase_speaker import EraseRefused, SpeakerErase
from vexa_meeting_api.meeting.retention.hold import HoldRefusal
from vexa_meeting_api.outputs.transcripts.refusals import spellings
from vexa_meeting_api.outputs.transcripts.transcription_run import TERMINAL_STATUSES

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

SPAN = "meetings.speakers.erase_refused"

#: The first erase closes the transcript to later words, so the last ones of the others get this long to arrive.
AFTER_END_S = 120
#: Until then an entry of the bot's stream may still be stored (``stream_worker.RETRY_FOR``), so a name under which
#: nothing was found is looked for again.
LATE_WORDS_S = 70 * 60


class RefusedErase:
    def __init__(self, store: TranscriptStore, erase: SpeakerErase, log_event: Callable[..., dict]):
        self.store, self.erase, self.log_event = store, erase, log_event

    async def one_pass(self, *, search: bool = False) -> None:
        """Do what is due. ``search``: look through the table too, for a meeting whose note was lost."""
        for meeting_id in await self.store.refusals_noted(search=search):
            try:
                await self._one_meeting(meeting_id)
            except Exception as e:  # noqa: BLE001 — one meeting's fault does not keep the others waiting
                self._log("refused_speaker_erase_failed", meeting_id, "warning", error_type=type(e).__name__)

    async def _one_meeting(self, meeting_id: int) -> None:
        meeting = await self.store.refusals_of(meeting_id)
        if meeting is None or not meeting["names"]:
            await self.store.refusals_settled(meeting_id)
            return
        ended = meeting["ended_s_ago"]
        if meeting["status"] not in TERMINAL_STATUSES or (ended is not None and ended < AFTER_END_S):
            return
        late_words = ended is not None and ended < LATE_WORDS_S
        for name in meeting["names"]:
            found = await self._erase(meeting, meeting_id, name)
            if found is None or (late_words and not found):
                continue
            if not found:
                self._log("refused_speaker_nothing_found", meeting_id, "info")
            await self.store.forget_refusal(meeting_id, name)

    async def _erase(self, meeting: dict, meeting_id: int, name: str) -> "bool | None":
        """Whether anything was found under this name; None when it has to be tried again.

        A chat line proves a name, not a person: of two people called the same, the words of both go."""
        found = False
        try:
            for spelling in spellings(name, meeting["seen"]):
                answer = await self.erase.erase(meeting["user_id"], meeting_id, spelling, all_with_this_name=True,
                                                account=True)
                found = found or answer["status"] == "erased"
        except HTTPException as e:
            if e.status_code != 404:
                raise
            return True   # the meeting's row is gone, and its words with it
        except HoldRefusal:
            self._log("refused_speaker_erase_waits", meeting_id, "info", reason="legal_hold")
            return None
        except EraseRefused as refused:
            if refused.code == "deleted":
                return True
            self._log("refused_speaker_erase_waits", meeting_id, "info", reason=refused.code)
            return None
        return found

    def _log(self, event: str, meeting_id: int, level: str, **fields) -> None:
        self.log_event(event, audience="system", level=level, span=SPAN, meeting_id=str(meeting_id), fields=fields)
