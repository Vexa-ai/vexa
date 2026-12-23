"""Who calls and what they ask for, read from the request. A value that cannot be read is refused here."""
from __future__ import annotations

from typing import Optional
from datetime import datetime

from fastapi import HTTPException

from vexa_meeting_api.machinery.infra.instants import parse_instant


def resolve_user_id(x_user_id: Optional[str]) -> int:
    """The gateway injects ``x-user-id`` after it resolves ``x-api-key`` (anti-spoofing: it
    strips any client-supplied identity header first). Missing → 401 fail-closed."""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")


def instant_param(value: Optional[str], param: str) -> Optional[datetime]:
    """An ISO-8601 query parameter; one that cannot be read is a 422, never silently ignored."""
    if value is None:
        return None
    at = parse_instant(value)
    if at is None:
        raise HTTPException(status_code=422, detail=f"'{param}' must be an ISO-8601 date-time")
    return at
