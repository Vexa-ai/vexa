"""POST /voice-notes/recorder: the `record_voice_note` tool.

An assistant has no microphone, so the tool only asks the person's open Minutes tab to start the
recorder. Nothing is created here: the meeting row is made when recording starts in the browser,
so a request nobody follows up leaves nothing behind. A run with nobody present is refused before
this is reached (`human_session_required`): there is nobody to speak.
"""
from __future__ import annotations

from typing import Optional

from fastapi import Header, HTTPException

UI_ACTION = "open_voice_note"

INSTRUCTION = (
    "The recorder was asked to open in the person's Minutes tab; you recorded nothing and cannot "
    "hear the note. Do not say it is recording until the person confirms. If they are not in "
    "Minutes, tell them to open a new chat there and choose 'Record a voice note'. When they press "
    "Stop the note is a meeting like any other: find it with list_meetings (platform voice_note, "
    "newest first) and read it with get_meeting_transcript."
)


async def record_voice_note(x_user_id: Optional[str] = Header(default=None)):
    """Open the voice-note recorder in the person's Minutes tab, so they can dictate a note
    that is transcribed like a meeting. You cannot record or hear audio yourself: this only
    asks the person's open Minutes tab to start the recorder, and they speak and press Stop.
    Call it when the person asks to record, dictate or take a voice note. It is refused in a
    run with nobody present (a routine or background flow). Afterwards the note is a meeting
    with platform voice_note: find it with list_meetings and read it with
    get_meeting_transcript."""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    return {"status": "awaiting_user", "ui_action": UI_ACTION, "instruction": INSTRUCTION}
