"""Who may upload: the bot with its meeting's token, or the internal tier."""
from __future__ import annotations

from typing import Optional
import os
import hmac

from fastapi import HTTPException

from vexa_meeting_api.doors.inbound.meeting_token import InvalidMeetingToken, admit_session


def _bearer_token(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing recording upload token")
    return authorization.split(" ", 1)[1].strip()


def upload_scope(authorization: Optional[str], session_uid: str,
                  token_secret: Optional[str]) -> Optional[int]:
    """Authenticate one upload. Returns the MeetingToken's meeting id (which the service checks
    against the session's meeting), or ``None`` for the internal tier, which is scoped by the
    session alone. A MeetingToken admits only the session it is bound to
    (``meeting_token.admit_session``, the rule the lifecycle callback applies too). Raises 401."""
    bearer = _bearer_token(authorization)
    internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
    if internal_secret and bearer and hmac.compare_digest(bearer.encode(), internal_secret.encode()):
        return None
    try:
        claims = admit_session(bearer, session_uid=session_uid, secret=token_secret)
        return int(claims["meeting_id"])
    except (InvalidMeetingToken, KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=401, detail=f"Invalid recording upload token: {e}")
