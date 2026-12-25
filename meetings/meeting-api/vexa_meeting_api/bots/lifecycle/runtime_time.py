"""The time the runtime saw a bot's workload stopped, as a sweep's end event carries it.

It is when the runtime found the stop, not when the bot left: a runtime that was down when the workload ended
stamps the time it looked again. The trail marks it ``timestamp_source: runtime``; service provenance reads
only ``producer`` entries, so it does not read this one.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

#: The key of a sweep's end event that holds the runtime's stop time.
RUNTIME_TIMESTAMP = "runtime_timestamp"


def runtime_stopped_at(info: Optional[dict]) -> Optional[str]:
    """``stoppedAt`` of the runtime's answer about a workload, when it is a time with a zone; else None."""
    if not isinstance(info, dict):
        return None
    return zoned_time(info.get("stoppedAt", info.get("stopped_at")))


def zoned_time(value: Any) -> Optional[str]:
    """``value`` when it is an ISO time with a zone, else None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return text if parsed.tzinfo is not None else None
