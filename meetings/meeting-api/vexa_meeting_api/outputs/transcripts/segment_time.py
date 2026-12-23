"""When a segment was said. Its ``start`` is an epoch second (live lines, chat, a recording transcribed with
its clock known) or an offset into the meeting (an import, a recording without a clock)."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from vexa_meeting_api.outputs.transcripts.gaps import EPOCH_THRESHOLD_S, _epoch


def in_time_order(segments, meeting_start: Any) -> list:
    """``segments`` by the moment each was said, both forms of a start on one clock."""
    origin = _epoch(meeting_start) or 0.0

    def moment(seg: dict) -> float:
        start = float(seg.get("start") or 0.0)
        return start if start >= EPOCH_THRESHOLD_S else origin + start

    return sorted(segments, key=moment)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt) -> Optional[str]:
    """UTC ISO-8601 (``…Z``) for a naive-or-aware datetime. The meeting time columns are naive but
    hold UTC (the DB session is UTC); a bare ``isoformat()`` is zone-less, so a browser's ``new Date()``
    parses it as LOCAL and renders it offset by the viewer's UTC offset. Stamping UTC fixes that."""
    if dt is None:
        return None
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.isoformat().replace("+00:00", "Z")
