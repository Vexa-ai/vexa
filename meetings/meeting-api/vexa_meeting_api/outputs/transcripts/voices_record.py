"""``meeting.data.voices``: the labels a recording's voices gave its lines (``transcribe/voices.py``), and the «no».

``{"state": "labelled", "consent", "labels": {segment_id: "Voice N"}, "before": {segment_id: speaker}, "names":
{"N": name}, "voices", "two_at_once"}``, or ``{"state": "refused", "at"}`` once someone in the room said no. It
holds labels and names only: nothing that describes a voice. Both transcript stores decide by these functions,
under the lock that writes the row.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Optional


def refused(now: datetime) -> dict:
    return {"state": "refused", "at": now.isoformat().replace("+00:00", "Z")}


def refused_at(record: Optional[dict]) -> Optional[str]:
    record = record or {}
    return record.get("at") if record.get("state") == "refused" else None


def restored(rows: list, record: Optional[dict]) -> list:
    """The rows whose speaker a voice gave, each with the speaker it had before; a row given «Voice N» or one
    of its names some other way (a transcript made again takes speakers by time) gets the speaker most rows had."""
    record = record or {}
    labels = record.get("labels") or {}
    before = record.get("before") or {}
    shown = set(labels.values()) | set((record.get("names") or {}).values())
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
