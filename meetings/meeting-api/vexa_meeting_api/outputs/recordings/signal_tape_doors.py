"""Reading a stored tape: which ones a meeting has, and one part of one. And the mark that keeps one longer.

For an instance admin only: a tape is kept to repeat a fault, and is no part of what the meeting's owner is shown. A
part is handed out only when the read log has taken a row for it, whatever ``READ_LOG_STRICT`` says; with the log off
there is no way to read one here. Whoever holds a key of the storage itself reads past this door and leaves no row.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Awaitable, Callable, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.errors import SessionNotFound
from vexa_meeting_api.outputs.recordings.media import content_type_of
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.signal_tape_marks import REASONS, Mark, read_mark, set_mark
from vexa_meeting_api.outputs.recordings.signal_tapes import (
    SIGNAL_MARKERS, SIGNAL_OPEN_MARKER, SIGNAL_PROMOTED_MARKER, SIGNAL_WITHDRAWN_MARKER, part_of_file, signal_meeting_prefix, signal_tape_prefix,
)

NOT_FOUND = "No such captured-signal tape"


class NewMark(BaseModel):
    """Why a tape is kept, and for how many days from now."""
    model_config = ConfigDict(extra="forbid")

    why: Literal[REASONS]
    days: StrictInt = Field(ge=1, le=366)


def build_router(repo: RecordingRepo, storage: Storage, *, is_admin: Callable[[int], Awaitable[bool]]) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_person)])

    async def _owner(user_id: int, meeting_id: int) -> int:
        """Whose meeting it is, for an admin. 403 for anybody else, whether there is one or not."""
        if not await is_admin(user_id):
            raise HTTPException(status_code=403, detail="Only an instance admin may read or mark a captured-signal tape")
        owner = await repo.owner_of(meeting_id)
        if owner is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        return owner

    async def _tapes(user_id: int, meeting_id: int) -> dict[str, dict]:
        """The meeting's tapes by bot session."""
        owner = await _owner(user_id, meeting_id)
        return _by_session(await storage.list_detailed(signal_meeting_prefix(user_id=owner, meeting_id=meeting_id)))

    async def _marked(user_id: int, meeting_id: int, session_uid: str) -> int:
        """The owner of a meeting that has a tape of this bot session; 404 when it has none."""
        owner = await _owner(user_id, meeting_id)
        prefix = signal_tape_prefix(user_id=owner, meeting_id=meeting_id, session_uid=session_uid)
        if session_uid not in _by_session(await storage.list_detailed(prefix)):
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return owner

    @router.get("/meetings/{meeting_id}/signal-tapes")
    async def list_signal_tapes(meeting_id: int, x_user_id: Optional[str] = Header(default=None)):
        """Which tapes a meeting has. It shows no content, so it writes no row."""
        tapes = await _tapes(resolve_user_id(x_user_id), meeting_id)
        now = datetime.now(timezone.utc).timestamp()
        marks = {session: await read_mark(storage, tape["mark"]) for session, tape in tapes.items() if tape["mark"]}
        marks = {session: mark for session, mark in marks.items() if mark.in_force(now)}
        return {"meeting_id": meeting_id, "tapes": [
            {"session_uid": session, "stored_at": _instant(tape["stored"]), "promoted": session in marks,
             **_shown(marks.get(session)),
             "parts": [{"part": name, "bytes": o["size"]} for name, o in tape["parts"].items()]}
            for session, tape in tapes.items()]}

    @router.put("/meetings/{meeting_id}/signal-tapes/{session_uid}/mark")
    async def mark_signal_tape(meeting_id: int, session_uid: str, body: NewMark,
                               x_user_id: Optional[str] = Header(default=None)):
        """Keep one tape beyond the ordinary ones, or change why and until when. It shows no content: no row."""
        user_id = resolve_user_id(x_user_id)
        owner = await _marked(user_id, meeting_id, session_uid)
        try:
            mark = await set_mark(repo, storage, user_id=owner, meeting_id=meeting_id, session_uid=session_uid,
                                  why=body.why, days=body.days, by="admin", admin=user_id)
        except SessionNotFound:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return {"meeting_id": meeting_id, "session_uid": session_uid, "promoted": True, **_shown(mark)}

    @router.delete("/meetings/{meeting_id}/signal-tapes/{session_uid}/mark")
    async def unmark_signal_tape(meeting_id: int, session_uid: str, x_user_id: Optional[str] = Header(default=None)):
        """Make it an ordinary tape again, which goes with its age or for the budget."""
        user_id = resolve_user_id(x_user_id)
        owner = await _marked(user_id, meeting_id, session_uid)
        prefix = signal_tape_prefix(user_id=owner, meeting_id=meeting_id, session_uid=session_uid)
        await storage.delete(prefix + SIGNAL_PROMOTED_MARKER)
        log_event("signal_tape_unmarked", audience="operator", span="recordings.signal", meeting_id=str(meeting_id),
                  fields={"session_uid": session_uid, "admin": user_id})
        return {"meeting_id": meeting_id, "session_uid": session_uid, "promoted": False, **_shown(None)}

    @router.get("/meetings/{meeting_id}/signal-tapes/{session_uid}/{part}")
    async def read_signal_tape(meeting_id: int, session_uid: str, part: str, request: Request,
                               x_user_id: Optional[str] = Header(default=None)):
        """One part of one tape, as a file."""
        user_id = resolve_user_id(x_user_id)
        found = (await _tapes(user_id, meeting_id)).get(session_uid, {}).get("parts", {}).get(part)
        if found is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        await read_log.note_read(request, read_log.RAW_COPY, read_log.What(meeting_id))
        log_event("signal_tape_read", audience="operator", span="recordings.signal", user_id=user_id,
                  meeting_id=str(meeting_id), fields={"session_uid": session_uid, "part": part, "bytes": found["size"]})
        name = found["key"].rsplit("/", 1)[1]
        kind, headers = content_type_of(name.rsplit(".", 1)[1]), {
            "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "private, no-store",
            "Content-Length": str(found["size"])}
        if not found["size"]:
            return Response(content=b"", media_type=kind, headers=headers)
        # Opened before the response starts, so a storage fault is a 5xx and not a cut-off body.
        return StreamingResponse(await storage.open_range(found["key"], 0, found["size"] - 1), media_type=kind,
                                 headers=headers)

    return router


def _by_session(objects: list[dict]) -> dict[str, dict]:
    """``signal/<user>/<meeting>/<session>/<file>`` by session, by name, so that numbered sound is in its order. An
    object that is no part of a tape is not shown, and neither is a tape whose meeting said no, or may have."""
    tapes: dict[str, dict] = {}
    for o in sorted(objects, key=lambda o: o["key"]):
        session, name = o["key"].split("/")[3:5] if o["key"].count("/") == 4 else (None, None)
        part = part_of_file(name) if name else None
        if part is None and name not in SIGNAL_MARKERS:
            continue
        tape = tapes.setdefault(session, {"parts": {}, "mark": None, "stored": None, "hidden": False})
        if part is None:
            if name in (SIGNAL_WITHDRAWN_MARKER, SIGNAL_OPEN_MARKER):
                tape["hidden"] = True
            elif name == SIGNAL_PROMOTED_MARKER:
                tape["mark"] = o["key"]
            continue
        tape["parts"][part] = o
        tape["stored"] = min(tape["stored"] or o["last_modified"], o["last_modified"])
    return {session: tape for session, tape in tapes.items() if tape["parts"] and not tape["hidden"]}


def _shown(mark: Optional[Mark]) -> dict:
    return {"why": mark and mark.why, "until": mark.until.isoformat() if mark and mark.until else None}


def _instant(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
