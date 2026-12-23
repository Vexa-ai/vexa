"""When a segment was said. Its ``start`` is an epoch second (live lines, chat, a recording transcribed with
its clock known) or an offset into the meeting (an import, a recording without a clock)."""
from __future__ import annotations

from typing import Any

from .gaps import _epoch

#: A start at or above this is an epoch second: an offset into a meeting never comes near it.
EPOCH_THRESHOLD_S = 1_000_000_000  # 2001-09-09


def in_time_order(segments, meeting_start: Any) -> list:
    """``segments`` by the moment each was said, both forms of a start on one clock."""
    origin = _epoch(meeting_start) or 0.0

    def moment(seg: dict) -> float:
        start = float(seg.get("start") or 0.0)
        return start if start >= EPOCH_THRESHOLD_S else origin + start

    return sorted(segments, key=moment)
