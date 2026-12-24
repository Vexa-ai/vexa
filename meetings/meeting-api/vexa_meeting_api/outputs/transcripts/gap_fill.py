"""How far the words of a meeting's missing sound were taken from its recording: ``meeting.data.gap_fill``.

``{tries, next_at, done, done_to, at, seconds, segments}``: failed steps in a row and when the next is due, whether
nothing more is to come, the epoch second up to which the gaps were gone through, and what was transcribed and added.
Both transcript stores decide by these functions, under the lock that writes the row.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.outputs.transcripts import transcription_run

FIELD = "gap_fill"
GAPS = "transcript_gaps"


def wanted(status: str, data: dict, now: str) -> bool:
    """Whether a step on this meeting is due: it is over, had this deployment's transcription, reported gaps and has
    a recording, and none of it was deleted."""
    fill = data.get(FIELD) or {}
    return bool(status in transcription_run.TERMINAL_STATUSES and data.get(GAPS) and data.get("recordings")
                and data.get("transcription_provider") == "vexa" and not data.get("artifact_deletion")
                and not fill.get("done") and fill.get("next_at", "") <= now)


def read(data: dict) -> dict:
    return {"gaps": data.get(GAPS) or [], "fill": data.get(FIELD) or {}}


def saved(status: str, data: dict, run_id: str, now: datetime, fill: dict, rows: Optional[list],
          gaps: Optional[list]) -> Optional[dict]:
    """The row's ``data`` with ``fill``, and with ``rows`` the run over; None when the run lost the meeting."""
    if not transcription_run.holds(status, data, run_id):
        return None
    data[FIELD] = fill
    if rows is not None:
        data[GAPS] = gaps
        data[transcription_run.FIELD] = transcription_run.finished(
            data[transcription_run.FIELD], now, state="done", segments=len(rows))
    return data
