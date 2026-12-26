"""POST /internal/join-evidence/screenshot: a bot whose join failed uploads one PNG."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from vexa_meeting_api.outputs.join_screenshots.errors import ScreenshotRefused
from vexa_meeting_api.outputs.join_screenshots.upload import (
    JOIN_SCREENSHOT_MAX_BYTES,
    require_plain_session_uid,
    store_screenshot,
)
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.upload_request import upload_scope


def build_router(repo: RecordingRepo, storage: Storage, *, token_secret: Optional[str] = None) -> APIRouter:
    router = APIRouter()

    @router.post("/internal/join-evidence/screenshot", include_in_schema=False)
    async def internal_upload_join_screenshot(
        file: UploadFile = File(...),
        session_uid: str = Form(...),
        authorization: Optional[str] = Header(default=None),
    ):
        try:
            require_plain_session_uid(session_uid)
            # The credential before the bytes: an unauthenticated caller learns nothing about
            # sizes or sessions. Same credential as a recording upload.
            token_meeting_id = upload_scope(authorization, session_uid, token_secret)
            data = await file.read(JOIN_SCREENSHOT_MAX_BYTES + 1)
            out = await store_screenshot(repo, storage, session_uid=session_uid, data=data,
                                         token_meeting_id=token_meeting_id)
        except ScreenshotRefused as e:
            raise HTTPException(status_code=e.status, detail=e.detail)
        return JSONResponse(content=out)

    return router
