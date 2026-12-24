"""Timestamps on the wire: ISO-8601 with a timezone, always carried as UTC."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def parse_time(value: Any, field: str) -> datetime:
    """An ISO timestamp from the wire as a UTC datetime. Raises ValueError naming ``field``."""
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} must be an ISO timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO timestamp") from exc
    return utc(parsed)


def utc(value: datetime) -> datetime:
    """``value`` in UTC. Raises ValueError for a datetime without a timezone."""
    if value.tzinfo is None:
        raise ValueError("service-authority timestamps must include a timezone")
    return value.astimezone(timezone.utc)


def wire_time(value: datetime) -> str:
    """``value`` as the wire writes it."""
    return utc(value).isoformat()
