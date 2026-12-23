"""The meeting-bundle routes (api.v1), and the HTTP answer of each failure.

A refusal of an archive answers ``{"detail": {"code", "detail"}}`` with one contract code, so a
client tells a bad hash from a duplicate from an oversized file without reading prose.

An upload is spooled to a temporary file, never held whole in memory, and one process reads at
most ``archive.limits.MAX_CONCURRENT_INTAKES`` archives at once: the next is refused, not queued.
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from vexa_meeting_api.outputs.bundle.archive import (
    MAX_BUNDLE_BYTES, MAX_PARTS_BYTES, BundleRefused, IntakeSlots, read_parts, spool,
)
from vexa_meeting_api.outputs.bundle.errors import (
    ExportError, MasterUnreadable, MediaNotCarried, MeetingNotFound, MeetingStillLive,
    NoPlayableMaster, NotTheOwner,
)
from vexa_meeting_api.outputs.bundle.export import export_meeting
from vexa_meeting_api.outputs.bundle.import_ import import_bundle
from vexa_meeting_api.outputs.bundle.ports import BundleMeetings, Finalize
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage

IMPORT_PATH = "/meetings/import"
EXPORT_PATH = "/meetings/{meeting_id}/export"

# Each export failure has exactly one HTTP answer.
ANSWERS: dict[type[ExportError], int] = {
    MeetingNotFound: 404,
    NotTheOwner: 403,
    MeetingStillLive: 409,
    MediaNotCarried: 500,
    NoPlayableMaster: 502,
    MasterUnreadable: 502,
}

# A refused archive answers by its contract code; every code not listed is about the archive's
# content and answers 422.
REFUSAL_ANSWERS = {"too_large": 413, "duplicate_import": 409, "busy": 429}
REFUSAL_DEFAULT = 422
BUSY_RETRY_AFTER_S = "30"


def _resolve_user_id(x_user_id: Optional[str]) -> int:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def build_router(
    store: BundleMeetings, recording_repo: RecordingRepo, storage: Storage, *,
    finalize: Finalize, log_event: Callable, secret: Optional[str] = None,
    slots: Optional[IntakeSlots] = None,
) -> APIRouter:
    """The import route and the two export routes. ``slots`` bounds the archives read at once."""
    router = APIRouter()
    slots = slots or IntakeSlots()

    # The literal `import` segment is never an integer meeting id, so this route and
    # `/meetings/{meeting_id}/...` cannot answer for each other.
    @router.post(IMPORT_PATH)
    async def import_meeting(
        request: Request,
        dry_run: bool = Query(default=False, description="Answer what would be imported; write nothing."),
        x_user_id: Optional[str] = Header(default=None),
    ):
        # The archive is the request body. With `dry_run`, 200 and what the import would create;
        # without, 201 and the new meeting.
        user_id = _resolve_user_id(x_user_id)
        try:
            with slots:
                raw = await spool(request.stream(), MAX_BUNDLE_BYTES, request.headers.get("content-length"))
                with raw:
                    result = await import_bundle(store, recording_repo, storage, user_id=user_id,
                                                 raw=raw, dry_run=dry_run, log_event=log_event)
        except BundleRefused as refused:
            raise _refused(refused, span="meetings.bundle.import", user_id=user_id,
                           fields={"dry_run": dry_run})
        return JSONResponse(status_code=200 if dry_run else 201, content=result)

    @router.get(EXPORT_PATH)
    async def export_meeting_bundle(
        meeting_id: int,
        media: bool = Query(default=True, description="Include recordings (false: transcript and metadata only)."),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        return await export(meeting_id, media, x_user_id, x_user_workspaces)

    @router.post(EXPORT_PATH)
    async def export_meeting_bundle_with_parts(
        meeting_id: int,
        request: Request,
        media: bool = Query(default=True, description="Include recordings (false: transcript and metadata only)."),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        # The body is a parts archive: the meeting's workspace files and its notes page.
        user_id = _resolve_user_id(x_user_id)
        try:
            with slots:
                raw = await spool(request.stream(), MAX_PARTS_BYTES, request.headers.get("content-length"))
                with raw:
                    parts = read_parts(raw)
        except BundleRefused as refused:
            raise _refused(refused, span="meetings.bundle.export", user_id=user_id,
                           meeting_id=meeting_id, fields={"parts": True})
        return await export(meeting_id, media, x_user_id, x_user_workspaces, parts=parts)

    async def export(meeting_id: int, media: bool, x_user_id, x_user_workspaces, parts=None) -> Response:
        """Run one export and answer the zip as a download, never cached. Logs
        ``meeting_bundle_exported`` or ``meeting_bundle_export_failed``. The caller's workspaces
        are read so a member who can see the meeting is told it is not theirs to export, not
        that it is missing."""
        user_id = _resolve_user_id(x_user_id)
        member_workspaces = {w.strip() for w in (x_user_workspaces or "").split(",") if w.strip()}
        try:
            archive, filename = await export_meeting(
                store, recording_repo, storage, user_id=user_id, meeting_id=meeting_id,
                member_workspaces=member_workspaces, parts=parts,
                secret=secret, include_media=media, finalize=finalize)
        except ExportError as e:
            status = ANSWERS[type(e)]
            log_event("meeting_bundle_export_failed", audience="user", level="warning",
                      span="meetings.bundle.export", user_id=user_id, meeting_id=str(meeting_id),
                      fields={"status": status, "detail": e.detail})
            raise HTTPException(status_code=status, detail=e.detail)
        log_event("meeting_bundle_exported", audience="user", span="meetings.bundle.export",
                  user_id=user_id, meeting_id=str(meeting_id),
                  fields={"bytes": len(archive), "media": media,
                          "workspace_files": len(parts[0]) if parts else 0,
                          "notes_page": bool(parts and parts[1] is not None)})
        return Response(content=archive, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(archive)),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        })

    def _refused(refused: BundleRefused, *, span: str, user_id: int,
                 meeting_id: Optional[int] = None, fields: dict) -> HTTPException:
        """Log ``meeting_bundle_refused`` and build the answer: the status of the refusal's code,
        its contract body as the detail, and ``Retry-After`` when the server is busy."""
        of_meeting = {} if meeting_id is None else {"meeting_id": str(meeting_id)}
        log_event("meeting_bundle_refused", audience="user", level="warning", span=span, user_id=user_id,
                  **of_meeting, fields={"code": refused.code, "detail": refused.detail, **fields})
        status = REFUSAL_ANSWERS.get(refused.code, REFUSAL_DEFAULT)
        return HTTPException(status_code=status, detail=refused.body(),
                             headers={"Retry-After": BUSY_RETRY_AFTER_S} if status == 429 else None)

    return router
