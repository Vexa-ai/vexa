"""Who is calling: the person the gateway signed, read off the request."""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException


def resolve_user_id(x_user_id: Optional[str]) -> int:
    """The caller's user id from the header the gateway sets. 401 when it is missing or not a number."""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Missing user identity")
    try:
        return int(x_user_id)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="Invalid user identity")
