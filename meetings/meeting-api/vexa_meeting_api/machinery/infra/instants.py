"""Instants as they travel in requests and answers: ISO-8601, in UTC."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional


def parse_instant(raw) -> Optional[datetime]:
    """An ISO-8601 instant as an aware UTC datetime (one without an offset is UTC), or None."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    # A "+" in a query string that was not percent-encoded arrives as a space.
    text = raw.strip().replace(" ", "+") if "T" in raw else raw.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
        return (parsed.astimezone(timezone.utc) if parsed.tzinfo
                else parsed.replace(tzinfo=timezone.utc))
    except (ValueError, OverflowError):
        return None


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
