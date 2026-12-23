"""When a segment was said. Its ``start`` is an epoch second (live lines, chat, a recording transcribed with
its clock known) or an offset into the meeting (an import, a recording without a clock)."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.outputs.transcripts.gaps import EPOCH_THRESHOLD_S, _epoch


def in_time_order(segments, meeting_start: Any) -> list:
    """``segments`` by the moment each was said, both forms of a start on one clock."""
    origin = _epoch(meeting_start) or 0.0

    def moment(seg: dict) -> float:
        start = float(seg.get("start") or 0.0)
        return start if start >= EPOCH_THRESHOLD_S else origin + start

    return sorted(segments, key=moment)
