"""The arithmetic of missing sound: which stretch comes next, who spoke in it, and what is still missing after.

A gap is what the bot reported at ``meeting.data.transcript_gaps``: epoch seconds, a speaker when known, a reason.
Gaps of several speakers may overlap; the recording is one mixed track, so overlapping gaps are one stretch.
"""
from __future__ import annotations

from typing import Iterable, Optional

Span = "tuple[float, float]"

#: Stretches closer than this are sent as one.
JOIN_SEC = 1.0
#: Shorter than this holds no word.
SHORTEST_SEC = 0.3
#: The live lane's name for somebody it could not name.
UNNAMED = "Speaker"


def next_stretches(gaps: list, done_to: float, most_sec: float) -> "tuple[list, float]":
    """The stretches after ``done_to``, in order, ``most_sec`` of sound at most, and the moment up to which they
    cover the gaps. An empty list: nothing is left."""
    joined: list = []
    for start, end in sorted((max(float(g["start"]), done_to), float(g["end"])) for g in gaps):
        if end - start < SHORTEST_SEC:
            continue
        if joined and start - joined[-1][1] <= JOIN_SEC:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    taken, room = [], most_sec
    for start, end in joined:
        if room < SHORTEST_SEC:
            break
        end = min(end, start + room)
        taken.append((start, end))
        room -= end - start
    return taken, taken[-1][1] if taken else done_to


def without(gaps: list, heard: "Iterable[Span]") -> list:
    """``gaps`` less what was ``heard``. A gap heard in part stays with its remaining parts."""
    left = []
    for gap in gaps:
        parts = [(float(gap["start"]), float(gap["end"]))]
        for start, end in heard:
            parts = [p for a, b in parts for p in ((a, min(b, start)), (max(a, end), b)) if p[1] > p[0]]
        for a, b in parts:
            if (a, b) == (gap["start"], gap["end"]):
                left.append(gap)
            elif b - a >= SHORTEST_SEC:
                left.append(_moved(gap, a, b))
    return left


def _moved(gap: dict, start: float, end: float) -> dict:
    from vexa_meeting_api.outputs.transcripts.segment_time import iso_utc
    from datetime import datetime, timezone

    def iso(at: float) -> str:
        return iso_utc(datetime.fromtimestamp(at, timezone.utc))

    return {**gap, "start": start, "end": end, "absolute_start_time": iso(start), "absolute_end_time": iso(end)}


def speaker_in(gaps: list, start: float, end: float) -> Optional[str]:
    """Whose sound was missing between ``start`` and ``end``; None for nobody known, or for more than one."""
    names = {(g.get("speaker") or UNNAMED) for g in gaps if g["start"] < end and g["end"] > start}
    return names.pop() if len(names) == 1 and UNNAMED not in names else None


def new_words(segments: list, stretch: "Span", spoken: list) -> list:
    """The segments that belong to ``stretch`` and are not in the transcript already. ``spoken`` are the
    (start, end, speaker) spans the transcript has: on one mixed track, the words of somebody whose sound was
    transcribed come again beside those that were missing."""
    kept = []
    for s in segments:
        start, end = max(s["start"], stretch[0]), min(s["end"], stretch[1])
        if not stretch[0] <= (s["start"] + s["end"]) / 2 <= stretch[1] or end <= start:
            continue
        covered = _covered(start, end, spoken)
        if covered * 2 > end - start:
            continue
        kept.append({**s, "start": start, "end": end})
    return kept


def _covered(start: float, end: float, spans: list) -> float:
    covered, upto = 0.0, start
    for a, b, *_ in sorted(spans):
        a, b = max(a, upto), min(b, end)
        if b > a:
            covered += b - a
            upto = b
    return covered
