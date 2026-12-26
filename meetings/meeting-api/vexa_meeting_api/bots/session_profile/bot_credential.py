"""The bot's proof at these routes: its MeetingToken, admitted for exactly the session in the path."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from vexa_meeting_api.doors.inbound.meeting_token import InvalidMeetingToken, admit_session


def bearer_token(authorization: Optional[str]) -> str:
    """The token of an ``Authorization: Bearer ...`` header, or the empty string."""
    if not authorization:
        return ""
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def admitted_meeting(
    authorization: Optional[str], session_uid: str, *, secret: Optional[str], missing: str
) -> int:
    """The meeting id the token is bound to. 401 with ``missing`` when there is no token, 401
    ``invalid session token`` when it is not this session's."""
    token = bearer_token(authorization)
    if not token:
        raise HTTPException(status_code=401, detail=missing)
    try:
        return int(admit_session(token, session_uid=session_uid, secret=secret)["meeting_id"])
    except (InvalidMeetingToken, KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=401, detail=f"invalid session token: {e}")
