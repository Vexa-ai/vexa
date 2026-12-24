"""The bundle's ``transcript.json``: every segment timed in seconds from the meeting's start."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.outputs.bundle.archive import clean_text
from vexa_meeting_api.outputs.transcripts.segment_time import EPOCH_THRESHOLD_S

MAX_SPEAKER_CHARS = 256
MAX_TEXT_CHARS = 8000
MAX_LANGUAGE_CHARS = 16


def transcript_segments(doc_segments: list, base: Optional[datetime]) -> list:
    """``[{start, end, speaker, text, language}]`` in time order, text cleaned and capped, each
    time relative to ``base`` whichever way it was stored. An end never precedes its start."""
    out = []
    for seg in doc_segments or []:
        start = _relative(seg, base, "start", "absolute_start_time")
        end = max(start, _relative(seg, base, "end", "absolute_end_time"))
        out.append({
            "start": start,
            "end": end,
            "speaker": clean_text(seg.get("speaker"), MAX_SPEAKER_CHARS) or None,
            "text": clean_text(seg.get("text"), MAX_TEXT_CHARS) or "",
            "language": clean_text(seg.get("language"), MAX_LANGUAGE_CHARS) or None,
        })
    out.sort(key=lambda s: (s["start"], s["end"]))
    return out


def parse_time(dt) -> Optional[datetime]:
    """A stored time as an aware datetime; None for nothing or for text that is not a time."""
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(dt).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def iso(dt: Optional[datetime]) -> Optional[str]:
    """UTC ISO-8601 with ``Z``."""
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _relative(seg: dict, base: Optional[datetime], key: str, abs_key: str) -> float:
    """A segment's time as seconds from the meeting's start, whichever form it was stored in."""
    absolute = parse_time(seg.get(abs_key))
    if absolute is not None and base is not None:
        return max(0.0, round((absolute - base).total_seconds(), 3))
    try:
        value = float(seg.get(key) or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if value >= EPOCH_THRESHOLD_S and base is not None:
        value = value - base.timestamp()
    return max(0.0, round(value, 3))
