"""Which of a person's meetings a write by (platform, native id) is for."""
from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from fastapi import HTTPException

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore


#: What a write by (platform, native id) does when several of the caller's meetings share the link.
AMBIGUOUS_WRITES_ENV = "VEXA_NATIVE_WRITES_AMBIGUOUS"


def refuse_ambiguous_writes() -> bool:
    """``newest`` (default): the write takes the newest. ``refuse``: 409 with the candidates."""
    import os

    return (os.environ.get(AMBIGUOUS_WRITES_ENV) or "").strip().lower() == "refuse"


# --- native-id → owned ROW resolver (#579 C1). Resolve (platform, native) to the caller's
# NEWEST OWNED row, exactly the rule the native transcript/authorize paths use (list_meetings is
# created_at-desc). OWNER-scoped: `shared` rows (a workspace/transcript-share grant) are excluded
# so a viewer can never mutate/delete someone else's meeting via the native path. None → 404. ---
async def resolve_owned_native(store: TranscriptStore, user_id: int, platform: str, native_meeting_id: str):
    meetings = await store.list_meetings(user_id, platform=platform)
    for m in meetings:  # newest-first
        if (not m.get("shared")
                and m.get("platform") == platform
                and m.get("native_meeting_id") == native_meeting_id):
            return m.get("id")
    return None


async def selected_row(store: TranscriptStore, user_id: int, platform: str, native_meeting_id: str,
                        meeting_id: Optional[int], *, deleting: bool = False) -> Optional[int]:
    """The exact row a write by (platform, native) is for, when the caller names it or must.

    ``meeting_id`` (the query parameter) names it: another person's, or one on another link, is a
    404. Without it ``None``: the write keeps taking the newest owned row. Under
    ``VEXA_NATIVE_WRITES_AMBIGUOUS=refuse`` a link with several owned meetings answers 409 with the
    candidates, unless one of them alone has not ended yet; a delete asks even then."""
    if meeting_id is None and not refuse_ambiguous_writes():
        return None
    rows = await store.find_owned_native_meetings(user_id, platform, native_meeting_id)
    if meeting_id is not None:
        if all(r["id"] != meeting_id for r in rows):
            raise HTTPException(status_code=404,
                                detail=f"Meeting {meeting_id} not found for platform {platform} "
                                       f"and ID {native_meeting_id}")
        return meeting_id
    if len(rows) < 2:
        return None
    running = [r for r in rows if r["status"] not in ("completed", "failed")]
    if len(running) == 1 and not deleting:
        return running[0]["id"]
    raise HTTPException(status_code=409, detail={
        "message": "Several of your meetings share this link; name one with ?meeting_id=<id>",
        "candidates": [{k: r.get(k) for k in ("id", "created_at", "status")} for r in rows],
    })
