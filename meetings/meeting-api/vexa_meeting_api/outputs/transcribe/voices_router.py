"""The voices of a recording from one microphone (``voices.py``), beta:

- ``POST /meetings/{meeting_id}/voices`` ``{"confirm": "<consent id>"}``: label the lines «Voice 1», «Voice 2». Without
  the confirmation, 428 with the text the owner confirms (``consent``).
- ``DELETE /meetings/{meeting_id}/voices``: someone in the room said no. The labels go at once; none come again.
- ``PUT /meetings/{meeting_id}/voices/{voice}`` ``{"name": "Anna"}``: a name for «Voice N», this meeting only;
  ``null`` puts «Voice N» back.

Owner only. Switched on by naming ``room_voices`` in ``VEXA_FEATURES``; ``all`` alone does not switch it on.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

from fastapi import APIRouter, Body, Header, HTTPException

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.machinery.infra import features
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault
from vexa_meeting_api.outputs.transcribe.voices import CONSENT, FEATURE, make_labels, refuse_voices, rename_voice

SUMMARY = "telling voices apart in a recording from one microphone"

_STATUS = {
    "consent_required": 428,
    "refused": 409,
    "not_kept": 409,
    "voices_failed": 502,
    "bad_name": 422,
    "no_segments": 409,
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


def build_voices_router(store, separator_for, every_master) -> APIRouter:
    """``separator_for(user_id)`` answers the ``Separator`` beside that caller's speech backend."""
    router = APIRouter()

    def _refuse(fault: TranscribeFault, user_id: int, meeting_id: int, span: str):
        log_event("voices_refused", audience="user", level="warning", span=span, user_id=user_id,
                  meeting_id=str(meeting_id), fields={"reason": fault.kind})
        detail = {"reason": fault.kind, "message": fault.detail}
        if fault.kind == "consent_required":
            detail["consent"] = CONSENT
        if fault.kind == "voices_failed":
            detail["text_unchanged"] = True
        return HTTPException(status_code=_STATUS.get(fault.kind, 502), detail=detail)

    def _check(x_user_id: Optional[str]) -> int:
        user_id = resolve_user_id(x_user_id)
        if not switched_on():
            raise HTTPException(status_code=403, detail=features.refusal(FEATURE, SUMMARY))
        return user_id

    @router.post("/meetings/{meeting_id}/voices")
    async def label_voices(meeting_id: int, body: Optional[dict] = Body(default=None),
                           x_user_id: Optional[str] = Header(default=None)):
        """Beta: label a finished meeting's lines by voice. The body confirms that everyone in the room was
        told and agreed (``consent`` in the 428 answer); only times and voice numbers leave the separator."""
        user_id = _check(x_user_id)
        try:
            result = await make_labels(store=store, separator=await separator_for(user_id),
                                       every_master=every_master, user_id=user_id, meeting_id=meeting_id,
                                       confirm=(body or {}).get("confirm"))
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id, "voices") from None
        log_event("voices_labelled", audience="user", span="voices", user_id=user_id, meeting_id=str(meeting_id),
                  fields={"voices": result["voices"], "lines": result["lines_labelled"]})
        return result

    @router.delete("/meetings/{meeting_id}/voices")
    async def no_voices(meeting_id: int, x_user_id: Optional[str] = Header(default=None)):
        """Someone in the room said no: the labels already made are removed now, and none are made again.
        Answered whether or not the feature is switched on, so a «no» is never refused."""
        user_id = resolve_user_id(x_user_id)
        try:
            result = await refuse_voices(store=store, user_id=user_id, meeting_id=meeting_id)
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id, "voices") from None
        log_event("voices_refused_by_room", audience="user", span="voices", user_id=user_id,
                  meeting_id=str(meeting_id), fields={"lines": result["lines_restored"]})
        return result

    @router.put("/meetings/{meeting_id}/voices/{voice}")
    async def name_voice(meeting_id: int, voice: int, body: Optional[dict] = Body(default=None),
                         x_user_id: Optional[str] = Header(default=None)):
        """A name for «Voice N» in this meeting only, or ``null`` for «Voice N» again."""
        user_id = _check(x_user_id)
        name = (body or {}).get("name")
        if name is not None and not isinstance(name, str):
            raise HTTPException(status_code=422, detail="'name' is a string or null")
        try:
            return await rename_voice(store=store, user_id=user_id, meeting_id=meeting_id, voice=voice, name=name)
        except TranscribeFault as fault:
            raise _refuse(fault, user_id, meeting_id, "voices") from None

    return router
