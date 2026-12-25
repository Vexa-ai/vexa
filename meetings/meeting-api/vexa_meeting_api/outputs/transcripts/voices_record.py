"""The voices of a recording from one microphone (``transcribe/voices.py``), on its meeting's row.

Two keys of ``meeting.data``, written together under the lock that writes the row:

- ``voices``, which readers see: ``{"state": "working" | "done" | "failed" | "withdrawn", "names": {"1": "Anna"}}``.
- ``voices_lines``, the service's own bookkeeping, never shown (``meeting/record/projection.py``):
  ``{"labels": {segment_id: "1" | "1+2"}, "before": {segment_id: speaker}}``, so that a «no» can put each line's
  speaker back. ``"1+2"`` is a line where two voices talk at once.

Neither holds anything that describes a voice: only line ids, voice numbers, names a person gave and speakers.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime

SHOWN = "voices"
LINES = "voices_lines"
#: Joins the voices of a line where two talk at once: "1+2".
BOTH = "+"


def _iso(now: datetime) -> str:
    return now.isoformat().replace("+00:00", "Z")


def withdrawn(now: datetime) -> dict:
    return {"state": "withdrawn", "at": _iso(now)}


def refused_by_no(data: dict, outcome: dict) -> bool:
    """Whether a run's ``outcome`` would write voices onto a meeting where someone said no: decided by the row as it
    is under the writer's lock, whatever the clocks of the processes say."""
    return ((data.get(SHOWN) or {}).get("state") == "withdrawn"
            and any(key in outcome for key in (SHOWN, LINES)))


def speaker_for(voice: str, names: dict) -> str:
    """What a line of ``voice`` is shown under: the name a person gave, else «Voice N»; for a line of two voices,
    both, as «Voice 1 and Voice 2»."""
    return " and ".join(names.get(v) or f"Voice {v}" for v in voice.split(BOTH))


def restored(rows: list, data: dict) -> list:
    """The rows a voice labelled, each with the speaker it had before. A row shown under a voice's label some other
    way (a transcript made again takes speakers by time) gets the speaker most rows had."""
    lines = data.get(LINES) or {}
    labels = lines.get("labels") or {}
    before = lines.get("before") or {}
    names = (data.get(SHOWN) or {}).get("names") or {}
    shown = {speaker_for(v, names) for v in labels.values()} | set(names.values())
    usual = Counter(v for v in before.values() if v).most_common(1)
    fallback = usual[0][0] if usual else None
    back = []
    for row in rows:
        sid = row["segment_id"]
        if sid in labels or (row.get("speaker") and row["speaker"] in shown):
            speaker = before.get(sid, fallback)
            if speaker != row.get("speaker"):
                back.append({**row, "speaker": speaker})
    return back


def mark_lines(segments: "dict[str, dict]", data: dict) -> None:
    """Each labelled line of a meeting whose voices are done gets ``speaker_key`` (``voice:N``, ``voice:both``) and
    ``speaker_from`` (``voice``, or ``person`` where a person named that voice), in place."""
    shown = data.get(SHOWN) or {}
    if shown.get("state") != "done":
        return
    names = shown.get("names") or {}
    for sid, voice in ((data.get(LINES) or {}).get("labels") or {}).items():
        seg = segments.get(sid)
        if seg is not None:
            both = BOTH in voice
            seg["speaker_key"] = "voice:both" if both else f"voice:{voice}"
            seg["speaker_from"] = "person" if any(v in names for v in voice.split(BOTH)) else "voice"
