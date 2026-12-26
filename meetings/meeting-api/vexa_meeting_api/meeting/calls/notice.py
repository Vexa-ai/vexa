"""The room's metadata: the transcription notice every participant's client shows, and the owner,
session and meeting the room belongs to."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.meeting.calls.limits import CallLimits

PLATFORM = "vexa_call"


def room_notice(*, owner: str, session_id: Optional[str], transcribed: bool,
                limits: CallLimits) -> dict:
    """The notice a new room carries. Everyone in the call can read it, so `owner` is the owner's identity in this
    room (`seat.py`) and not their account."""
    return {
        "vexa_call": 1,
        "transcribed": transcribed,
        "transcription_switchable": limits.transcription_switchable,
        "shared_screen_transcribed": transcribed and limits.screen_share_audio,
        "owner": owner,
        "session_id": session_id,
    }


def ended_notice(meeting_row: dict, *, owner: str) -> dict:
    """The notice of a room whose meeting has ended, rebuilt from the meeting row, with
    `meeting_id` and `ended: true`. It says nothing of the shared screen: the row does not keep it."""
    data = meeting_row.get("data") if isinstance(meeting_row.get("data"), dict) else {}
    call = data.get("call") if isinstance(data.get("call"), dict) else {}
    return {
        "vexa_call": 1,
        "transcribed": bool(call.get("transcribed", True)),
        "transcription_switchable": bool(call.get("transcription_switchable", False)),
        "owner": owner,
        "session_id": call.get("session_id"),
        "meeting_id": meeting_row.get("id"),
        "ended": True,
    }
