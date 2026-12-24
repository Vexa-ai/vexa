"""The two routes of session-profile.v1, for bots only: restore a profile, write it back.

Neither is in the published API, and the gateway forwards nothing here."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import APIRouter, Header, HTTPException, Request

from vexa_meeting_api.bots.session_profile.bot_credential import admitted_meeting
from vexa_meeting_api.bots.session_profile.errors import (
    InvalidSessionProfile,
    ProfileRefused,
    ProfileStoreFailed,
)
from vexa_meeting_api.bots.session_profile.ports import AccountProfiles, SessionRows, SessionWriter
from vexa_meeting_api.bots.session_profile.profile import SESSION_RESTORE_ROUTE, SESSION_WRITEBACK_ROUTE
from vexa_meeting_api.bots.session_profile.restore import Restore
from vexa_meeting_api.bots.session_profile.storage_s3 import S3SessionWriter
from vexa_meeting_api.bots.session_profile.write_back import WriteBack
from vexa_meeting_api.bots.spawn import AuthSessionConfig
from vexa_meeting_api.machinery.infra.logs import log_event


def build_router(
    meeting_repo: SessionRows,
    *,
    token_secret: Optional[str] = None,
    writer_factory: Optional[Callable[[AuthSessionConfig], SessionWriter]] = None,
    clock: Optional[Callable[[], datetime]] = None,
    bot_accounts: Optional[AccountProfiles] = None,
) -> APIRouter:
    router = APIRouter()
    write_back = WriteBack(
        meeting_repo, bot_accounts, writer_factory or _s3_writer, clock or (lambda: datetime.now(timezone.utc))
    )
    restore = Restore(meeting_repo, bot_accounts)

    # PUT /internal/browser-session/{session_uid}
    @router.put(SESSION_WRITEBACK_ROUTE, include_in_schema=False)
    async def write_back_session(
        session_uid: str, request: Request, authorization: Optional[str] = Header(default=None)
    ):
        meeting_id = admitted_meeting(authorization, session_uid, secret=token_secret,
                                      missing="a session write-back needs the bot's MeetingToken")
        try:
            return await write_back(meeting_id, session_uid, request)
        except ProfileRefused as e:
            raise _refusal(e, meeting_id, event="session_writeback_refused", span="session.writeback")
        except InvalidSessionProfile as e:
            raise _refusal(ProfileRefused(422, str(e), reason=str(e)), meeting_id,
                           event="session_writeback_refused", span="session.writeback")
        except ProfileStoreFailed as e:
            log_event("session_writeback_store_failed", audience="system", level="error",
                      span="session.writeback", meeting_id=str(meeting_id),
                      fields={"written": e.written, "of": e.of, "error": type(e.cause).__name__})
            raise HTTPException(status_code=502, detail="the session store did not accept the write-back")

    # GET /internal/browser-session/{session_uid}
    @router.get(SESSION_RESTORE_ROUTE, include_in_schema=False)
    async def restore_browser_session(session_uid: str, authorization: Optional[str] = Header(default=None)):
        meeting_id = admitted_meeting(authorization, session_uid, secret=token_secret,
                                      missing="a session restore needs the bot's MeetingToken")
        try:
            return await restore(meeting_id, session_uid)
        except ProfileRefused as e:
            raise _refusal(e, meeting_id, event="bot_account_restore_refused", span="bot_accounts")

    return router


def _refusal(e: ProfileRefused, meeting_id: int, *, event: str, span: str) -> HTTPException:
    """The refusal as its HTTP answer, with one log line when it names a reason."""
    if e.reason:
        log_event(event, audience="system", level="warning", span=span, meeting_id=str(meeting_id),
                  fields={"reason": e.reason, **e.fields})
    return HTTPException(status_code=e.status, detail=e.detail)


def _s3_writer(store: AuthSessionConfig) -> SessionWriter:
    return S3SessionWriter.from_env(endpoint_url=store.s3_endpoint, bucket=store.s3_bucket)
