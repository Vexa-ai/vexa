"""An account whose deletion was asked for and is not finished: the stamp that says so.

The stamp is part of the account's own row (``User.data``), so it goes with the row, and no other account
can carry it. While it is there the account is closed: its keys and sessions are refused, no new session is
made, and no service learns anything it could act on for the person. The operator still sees the account.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Optional

#: ``{requested_at, attempts, last_attempt_at, last_error}``, times in UTC with one fixed width, so they
#: compare as text. ``requested_at`` names this request: a request withdrawn and made again is another one.
KEY = "deletion"


def stamp_time(when: Optional[datetime] = None) -> str:
    return (when or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def pending(data: Any) -> Optional[Mapping[str, Any]]:
    """The stamp, or None for an account nobody asked to delete."""
    found = data.get(KEY) if isinstance(data, Mapping) else None
    return found if isinstance(found, Mapping) else None


def is_pending(data: Any) -> bool:
    return pending(data) is not None
