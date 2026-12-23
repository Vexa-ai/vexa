"""POST /meetings/{meeting_id}/transcribe, the sealed api.v1 route (#525).

The route either stores a transcript made from a completed meeting's recording or
refuses with a typed reason. Fault→HTTP mapping lives
here; the flow itself is ``service.transcribe_meeting``.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Body, Header, HTTPException

from vexa_meeting_api.machinery.infra import features
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.transcribe.service import TranscribeFault, restore_transcript, transcribe_meeting

FEATURE = "recording_transcribe"
#: Transcribing a meeting again, on top of FEATURE.
FEATURE_AGAIN = "recording_retranscribe"
SUMMARY_AGAIN = "transcribing a meeting's recording again"
SUMMARY = "transcribing a recorded meeting after it ended"

_FAULT_STATUS = {
    "not_found": 404,
    "not_completed": 409,         # still recording, a partial transcript would 409-block the full one
    "no_recording": 404,          # prepared: a reasoned 404, never a 500
    "already_transcribed": 409,   # a meeting that has a transcript keeps it
    "already_running": 409,       # concurrent duplicate, the first run is still transcribing
    "own_backend": 409,           # the caller's bots use their own endpoint, not this deployment's
    "changed": 409,               # the transcript was written to while the run worked
    "no_previous": 404,
    "not_kept": 503,              # the present transcript could not be stored, so it was not replaced
    "too_many_runs": 429,         # the meeting had its runs of the day
    "busy": 429,                  # this process is transcribing its limit of recordings
    "no_segments": 502,
    "empty_result": 502,          # a second run heard nothing: the transcript it had stays
    "provider_rejected": 502,
    "unavailable": 503,
    "stt_unconfigured": 503,
}


def _resolve_user_id(x_user_id: Optional[str]) -> int:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def build_router(store, stt_for, resolve_master, every_master=None, versions=None, *,
                 authority_configured: bool = False) -> APIRouter:
    """``stt_for(user_id)`` answers the ``SttTranscriber`` that caller's recordings go to."""
    router = APIRouter()

    @router.post("/meetings/{meeting_id}/transcribe")
    async def transcribe(
        meeting_id: int,
        body: Optional[dict] = Body(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ):
        """api/meetings.mdx: transcribe a completed meeting recording. Optional body
        ``{"language": "en"}`` forwards a language hint to the STT backend; ``{"replace": true}`` lets
        the result replace the transcript the meeting has, and ``{"restore": true}`` transcribes nothing and puts the
        replaced transcript back, both where FEATURE_AGAIN is on."""
        user_id = _resolve_user_id(x_user_id)
        if not features.switched_on(FEATURE):
            raise HTTPException(status_code=403, detail=features.refusal(FEATURE, SUMMARY))
        if authority_configured:
            raise HTTPException(status_code=403, detail="this deployment's service authority admits bots only")
        language = (body or {}).get("language")
        if language is not None and (not isinstance(language, str) or len(language) > 16):
            raise HTTPException(status_code=422, detail="'language' is not a language code")
        again = features.switched_on(FEATURE_AGAIN)
        replace, restore = ((body or {}).get(k) is True for k in ("replace", "restore"))
        if restore and not again:
            raise HTTPException(status_code=403, detail=features.refusal(FEATURE_AGAIN, SUMMARY_AGAIN))
        if restore and replace:
            raise HTTPException(status_code=422, detail="'replace' and 'restore' exclude each other")
        try:
            result = await restore_transcript(
                store=store, versions=versions, user_id=user_id, meeting_id=meeting_id,
            ) if restore else await transcribe_meeting(
                store=store, stt=await stt_for(user_id), resolve_master=resolve_master,
                user_id=user_id, meeting_id=meeting_id, language=language,
                every_master=every_master if again else None, versions=versions, replace=replace,
            )
        except TranscribeFault as fault:
            log_event(
                "deferred_transcribe_refused", audience="user", level="warning",
                span="transcribe", user_id=user_id, meeting_id=str(meeting_id),
                fields={"reason": fault.kind, "provider_code": fault.provider_code},
            )
            detail = {"reason": fault.kind, "message": fault.detail}
            if fault.provider_code:
                detail["provider_code"] = fault.provider_code
            raise HTTPException(
                status_code=_FAULT_STATUS.get(fault.kind, 502), detail=detail,
                headers={"Retry-After": "60"} if fault.kind == "busy" else None,
            )
        log_event(
            "transcript_restored" if restore else "deferred_transcribed", audience="user", span="transcribe",
            user_id=user_id, meeting_id=str(meeting_id),
            fields={"segments_stored": result["segments_stored"], "language": result.get("language")},
        )
        return result

    return router
