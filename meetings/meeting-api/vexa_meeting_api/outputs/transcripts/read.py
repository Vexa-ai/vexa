"""Reading one transcript for a person: which row they mean, whether they may see it, and what is added to it."""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import HTTPException

from vexa_meeting_api.doors.inbound.caller import instant_param, member_workspaces_of
from vexa_meeting_api.outputs.transcripts.cursor import Cursor
from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore


def cursor_of(since: Optional[str]) -> Optional[Cursor]:
    at = instant_param(since, "since")
    return None if at is None else Cursor.of(at)


def since_arg(cursor: Optional[Cursor]) -> dict:
    """The store argument of an incremental read; none for a whole one."""
    return {"since": cursor.since} if cursor is not None and cursor.since else {}


class TranscriptReads:
    """The steps the transcript routes share."""

    def __init__(self, store: TranscriptStore, log_event: Callable[..., dict]):
        self.store = store
        self.log_event = log_event

    async def visible_rows(self, user_id, member_workspaces, *, platform=None, meeting_id=None) -> list:
        """The rows this caller can see — owner, transcript viewer or bound-workspace member, the
        SAME access union ``GET /meetings`` lists — narrowed by platform or exact id. Never raises:
        a failed read narrows to nothing, which keeps the plain 404."""
        try:
            got = await self.store.list_meetings(user_id, platform=platform, meeting_id=meeting_id,
                                            limit=50, member_workspaces=member_workspaces)
        except Exception:  # noqa: BLE001 — the transcript read already answered; this is the extra
            return []
        return list(got[0] if isinstance(got, tuple) else (got or []))

    def raise_if_erased(self, row) -> None:
        """410 when ``row`` — a meeting this caller can SEE — had its transcript deleted.

        THE ROW SURVIVES A DELETE AS HISTORY, so it is still in the caller's list, and a 404 "Meeting
        not found" on the pair that list just returned read as "this id does not resolve". Only a caller who can see the meeting is told; anyone else
        gets the same 404 an absent meeting gets, so a delete reveals nothing to a stranger."""
        data = (row or {}).get("data") if isinstance((row or {}).get("data"), dict) else {}
        stamp = data.get("artifact_deletion") or {}
        if not (row and stamp and stamp.get("state", "completed") == "completed"):
            return
        raise HTTPException(status_code=410, detail={
            "error": "transcript_deleted",
            "meeting_id": row.get("id"),
            "deleted_at": stamp.get("completed_at"),
            "message": ("This meeting's transcript and recording were deleted by its owner. The "
                        "meeting stays in the list as history; there are no words to read."),
        })

    async def attach_gaps(self, doc: dict) -> None:
        """``gaps`` for a reader that asked. The row is already authorized — the
        document was served to this caller — so this only reads its stored report. A store without
        the method (an older fake) answers ``[]``; a read fault never fails the transcript."""
        from vexa_meeting_api.outputs.transcripts.gaps import render_gaps

        reader = getattr(self.store, "get_transcript_gaps", None)
        raw: list = []
        if reader is not None and doc.get("id") is not None:
            try:
                raw = await reader(doc["id"])
            except Exception:  # noqa: BLE001 — the transcript is served regardless
                raw = []
        doc["gaps"] = render_gaps(raw, doc.get("start_time"))

    async def stamp_cursor(self, doc: dict, cursor: "Optional[Cursor]") -> None:
        if cursor is not None:
            cursor.stamp(doc, await self.store.retracted_segments(doc["id"]) if cursor.since else {})

    async def room_transcript_owned(self, user_id, platform: str, native_meeting_id: str,
                                     x_user_workspaces: Optional[str], span: str,
                                     cursor: "Optional[Cursor]" = None) -> "tuple[dict, bool]":
        """``_room_transcript`` and whether the caller is the meeting's personal OWNER: the
        native-keyed read matches the caller's own rows only (``_owned``), so a document found there
        is theirs; one found through the access union (a share, a workspace) is not."""
        doc = await self.store.get_transcript(user_id, platform, native_meeting_id, **since_arg(cursor))
        owned = doc is not None
        if doc is None:
            # A MEETING SENT INTO A WORKSPACE IS ITS MEMBERS' TOO (#1783):
            # the link resolves to the caller's own rows only. The running, or else the newest, row on that
            # link the caller reads as a workspace member (or a transcript viewer) is read through the exact-row door,
            # which decides access again.
            member_workspaces = member_workspaces_of(x_user_workspaces)
            mid = await self.store.authorize_subscribe(user_id, platform, native_meeting_id, member_workspaces)
            if mid is not None:
                doc = await self.store.get_transcript_by_id(user_id, mid, member_workspaces, **since_arg(cursor))
            if doc is None:
                # No readable meeting on the link: a deleted one the caller sees among their newest says so.
                rows = [r for r in await self.visible_rows(user_id, member_workspaces, platform=platform)
                        if str(r.get("native_meeting_id") or "") == native_meeting_id and r.get("id") is not None]
                if rows:
                    self.raise_if_erased(max(rows, key=lambda r: r["id"]))
        if doc is None:
            self.log_event(
                "transcript_not_found",
                audience="system",
                level="warning",
                span=span,
                user_id=user_id,
                meeting_id=f"{platform}/{native_meeting_id}",
            )
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        return doc, owned

    async def room_transcript(self, user_id, platform: str, native_meeting_id: str,
                               x_user_workspaces: Optional[str], span: str,
                               cursor: "Optional[Cursor]" = None) -> dict:
        """The transcript document a room link names for this caller — 404 when there is none."""
        doc, _owned = await self.room_transcript_owned(user_id, platform, native_meeting_id,
                                                   x_user_workspaces, span, cursor)
        return doc
