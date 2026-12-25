"""The voices of a voice note (``voices.py``), beta, by the note's platform and native id with ``?meeting_id=``:

- ``POST   /meetings/voice_note/{native_meeting_id}/voices``: tell the voices apart now (also done by itself when a note
  ends, where its owner switched it on).
- ``PUT    /meetings/voice_note/{native_meeting_id}/voices/{n}`` ``{"name": "Anna"}``: a name for «Voice N», this meeting
  only; ``null`` puts «Voice N» back. ``409`` until the voices are told apart.
- ``DELETE /meetings/voice_note/{native_meeting_id}/voices``: someone in the room said no. The labels go at once and none
  come again. Taken at any time, also where the feature is off.

Owner only: ``404`` for anyone else. Switched on by naming ``room_voices`` in ``VEXA_FEATURES``; ``all`` alone
does not switch it on.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

from fastapi import APIRouter, Body, Header, HTTPException, Query

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.machinery.infra import features
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault
from vexa_meeting_api.outputs.transcribe.voices import (
    FEATURE, IN_PERSON, PLATFORM, make_labels, refuse_voices, rename_voice,
)

SUMMARY = "telling voices apart in a recording from one microphone"

_STATUS = {
    "switch_off": 409,
    "withdrawn": 409,
    "not_kept": 409,
    "not_done": 409,
    "voices_failed": 502,
    "bad_name": 422,
    "no_segments": 409,
    "not_one_microphone": 409,
    "not_found": 404,
    "not_completed": 409,
    "already_running": 409,
    "changed": 409,
    "own_backend": 409,
    "busy": 429,
}


def switched_on(env: Optional[Mapping[str, str]] = None) -> bool:
    """``room_voices`` named in ``VEXA_FEATURES``; ``all`` does not include it."""
    raw = str((env if env is not None else os.environ).get(features.ENV) or "")
    on = False
    for token in (t.strip().lower() for t in raw.split(",")):
        if token.lstrip("-+") == FEATURE:
            on = not token.startswith("-")
    return on


def build_voices_router(store, separator_for, every_master, switch) -> APIRouter:
    """``separator_for(user_id)`` answers the ``Separator`` beside that caller's speech backend; ``switch(user_id)``
    whether the owner's ``in_person`` setting names the confirmation text."""
    router = APIRouter()

    async def _meeting(user_id: int, native_meeting_id: str, meeting_id: int) -> None:
        rows = await store.list_meetings(user_id, meeting_id=meeting_id, slim=True)
        row = rows[0] if rows else None
        if row is None or row.get("shared") or row.get("native_meeting_id") != native_meeting_id:
            raise HTTPException(status_code=404, detail={"reason": "not_found", "message": "no such voice note"})

    def _refuse(fault: TranscribeFault, user_id: int, meeting_id: int):
        log_event("voices_refused", audience="user", level="warning", span="voices", user_id=user_id,
                  meeting_id=str(meeting_id), fields={"reason": fault.kind})
        detail = {"reason": fault.kind, "message": fault.detail}
        if fault.kind == "voices_failed":
            detail["text_unchanged"] = True
        if fault.kind == "switch_off":
            detail["setting"] = {"in_person": IN_PERSON}
        return HTTPException(status_code=_STATUS.get(fault.kind, 502), detail=detail)

    def _on() -> None:
        if not switched_on():
            raise HTTPException(status_code=403, detail=features.refusal(FEATURE, SUMMARY))

    @router.post(f"/meetings/{PLATFORM}/{{native_meeting_id}}/voices")
    async def label_voices(native_meeting_id: str, meeting_id: int = Query(...),
                           x_user_id: Optional[str] = Header(default=None)):
        """Beta: label a finished voice note's lines by voice, where its owner switched recording in a room on.
        Only times and voice numbers leave the separator."""
        user_id = resolve_user_id(x_user_id)
        _on()
        await _meeting(user_id, native_meeting_id, meeting_id)
        try:
            result = await make_labels(store=store, separator=await separator_for(user_id),
                                       every_master=every_master, switch=switch, user_id=user_id,
                                       meeting_id=meeting_id)
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id) from None
        log_event("voices_labelled", audience="user", span="voices", user_id=user_id, meeting_id=str(meeting_id),
                  fields={"voices": result["voices"], "lines": result["lines_labelled"]})
        return result

    @router.delete(f"/meetings/{PLATFORM}/{{native_meeting_id}}/voices")
    async def no_voices(native_meeting_id: str, meeting_id: int = Query(...),
                        x_user_id: Optional[str] = Header(default=None)):
        """Someone in the room said no: the labels already made are removed now, and none are made again.
        Answered whether or not the feature is switched on, so a «no» is never refused."""
        user_id = resolve_user_id(x_user_id)
        await _meeting(user_id, native_meeting_id, meeting_id)
        try:
            result = await refuse_voices(store=store, user_id=user_id, meeting_id=meeting_id)
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id) from None
        log_event("voices_withdrawn", audience="user", span="voices", user_id=user_id,
                  meeting_id=str(meeting_id), fields={"lines": result["lines_restored"]})
        return result

    @router.put(f"/meetings/{PLATFORM}/{{native_meeting_id}}/voices/{{voice}}")
    async def name_voice(native_meeting_id: str, voice: str, meeting_id: int = Query(...),
                         body: Optional[dict] = Body(default=None), x_user_id: Optional[str] = Header(default=None)):
        """A name for «Voice N» in this meeting only, or ``null`` for «Voice N» again."""
        user_id = resolve_user_id(x_user_id)
        _on()
        await _meeting(user_id, native_meeting_id, meeting_id)
        name = (body or {}).get("name")
        if name is not None and not isinstance(name, str):
            raise HTTPException(status_code=422, detail="'name' is a string or null")
        try:
            return await rename_voice(store=store, user_id=user_id, meeting_id=meeting_id, voice=voice, name=name)
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id) from None

    return router
