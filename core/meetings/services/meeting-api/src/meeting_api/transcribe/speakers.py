"""Speaker names for a new transcript, taken from the one it replaces by when each person spoke.

A recording is one mixed track, so the new rows have no names of their own. Both transcripts are put on one
clock, epoch seconds; where either's clock is not known, no name is carried.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

#: A start at or past this is an epoch second, below it an offset (``collector.adapters``).
_EPOCH_THRESHOLD_S = 1_000_000_000
#: Overlaps closer than this are a tie: float noise, and no evidence for either speaker.
_TIE_SEC = 0.001


def spoken_spans(kept: dict) -> "list[tuple[float, float, str]]":
    """(start, end, speaker) in epoch seconds of the rows ``speech_rows`` answered. A row without a speaker
    is kept as "", so that speech by an unknown person counts against the known ones."""
    spans = []
    for row in kept["rows"]:
        start, end = float(row["start"]), float(row["end"])
        if start < _EPOCH_THRESHOLD_S:
            zero = kept["run"].get("clock") if row.get("source") == "deferred" else kept["started_at"]
            if zero is None:
                continue
            start, end = start + zero, end + zero
        if end > start:
            spans.append((start, end, (row.get("speaker") or "").strip()))
    return sorted(spans)


def speaker_of(start: float, end: float, spans: "list[tuple[float, float, str]]") -> Optional[str]:
    """Who spoke longest between ``start`` and ``end``; None for nobody, a tie, or an unknown person."""
    spoke: "dict[str, float]" = defaultdict(float)
    until: "dict[str, float]" = {}
    for s, e, who in spans:
        if s >= end:
            break
        # Rows of one person may overlap each other; a moment counts once.
        s = max(s, start, until.get(who, start))
        e = min(e, end)
        if e > s:
            spoke[who] += e - s
            until[who] = e
    ranked = sorted(spoke.items(), key=lambda pair: -pair[1])
    if not ranked or (len(ranked) > 1 and ranked[0][1] - ranked[1][1] < _TIE_SEC):
        return None
    return ranked[0][0] or None


def with_names(segments: list, clock: Optional[float], kept: dict) -> list:
    """``segments``, whose times count from ``clock``, with the speakers of the rows they replace."""
    if clock is None:
        return segments
    spans = spoken_spans(kept)
    return [{**s, "speaker": speaker_of(s["start"] + clock, s["end"] + clock, spans)} for s in segments]
