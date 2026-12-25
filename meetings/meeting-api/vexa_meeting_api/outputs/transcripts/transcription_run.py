"""The record of a transcription of a meeting's recording: ``meeting.data.transcription_run``.

One per meeting, the latest: ``{id, state, started_at, expires_at}`` while ``running``, then ``done``
(``segments``) or ``failed`` (``reason``), with ``finished_at``. ``recent`` holds when the runs of the last
day started, whatever became of them. ``previous``, the replaced text kept in object storage
(``transcribe/previous.py``), outlives the runs. Both transcript stores decide by these functions, under
the lock that writes the row.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from vexa_meeting_api.outputs.transcripts.ports import REFUSED_SPEAKERS_FIELD, SPEAKERS_ERASED_FIELD

FIELD = "transcription_run"
TERMINAL_STATUSES = ("completed", "failed")

#: Every run sends the whole recording to the speech backend, so a meeting takes this many in WINDOW.
MAX_RUNS = 5
WINDOW = timedelta(hours=24)


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _recent(data: dict, now: datetime) -> list:
    return [s for s in (data.get(FIELD) or {}).get("recent") or [] if _at(s) > now - WINDOW]


def is_running(data: dict, now: datetime) -> bool:
    """Whether a run holds the meeting. A ``running`` record past ``expires_at`` belongs to a process that is
    gone, and does not."""
    run = data.get(FIELD) or {}
    return run.get("state") == "running" and _at(run["expires_at"]) > now


def refusal(status: str, data: dict, now: datetime, *, counted: bool = True) -> Optional[str]:
    """Why a run may not start on this row, or None. The recording still has the voice of a person whose words
    were taken out, so it is not transcribed again; an earlier transcript, which lost them too, may come back."""
    if data.get("artifact_deletion"):
        return "not_found"
    if status not in TERMINAL_STATUSES:
        return "not_completed"
    if counted and data.get(SPEAKERS_ERASED_FIELD):
        return "speaker_erased"
    if data.get(REFUSED_SPEAKERS_FIELD):
        # Somebody asked to be left out and the erase has not run: words from the recording carry no name, and the
        # erase, which goes by name, would leave theirs.
        return "speaker_refused"
    if is_running(data, now):
        return "already_running"
    if counted and len(_recent(data, now)) >= MAX_RUNS:
        return "too_many_runs"
    return None


def _kept(run: dict) -> dict:
    return {k: run[k] for k in ("recent", "previous") if k in run}


def started(data: dict, now: datetime, lease_sec: int, *, counted: bool = True) -> dict:
    recent = [*_recent(data, now), *([_iso(now)] if counted else [])]
    return {**_kept(data.get(FIELD) or {}), "id": uuid.uuid4().hex, "state": "running", "started_at": _iso(now),
            "expires_at": _iso(now + timedelta(seconds=lease_sec)), "recent": recent}


def finished(run: dict, now: datetime, **outcome) -> dict:
    return {**_kept(run), "id": run["id"], "started_at": run["started_at"], "finished_at": _iso(now), **outcome}


def after_speaker_erase(run: dict, now: datetime, versions: dict) -> dict:
    """The record once a person's words are gone: ``previous`` counts what it has left, and is not offered when that
    is nothing; a run whose process is gone may not write any more."""
    if run.get("state") == "running":
        run = finished(run, now, state="failed", reason="interrupted")
    previous = run.get("previous")
    if not previous or previous.get("id") not in versions:
        return run
    left = versions[previous["id"]]
    kept = {k: v for k, v in run.items() if k != "previous"}
    return {**kept, "previous": {**previous, "segments": left}} if left else kept


def holds(status: str, data: dict, run_id: str) -> bool:
    """Whether ``run_id`` may still write: it is the row's running run, the meeting is neither deleted nor live
    again, and nobody asked meanwhile to be left out whose words are not erased yet."""
    run = data.get(FIELD) or {}
    return (run.get("id") == run_id and run.get("state") == "running"
            and status in TERMINAL_STATUSES and not data.get("artifact_deletion")
            and not data.get(REFUSED_SPEAKERS_FIELD))


def lost_because(data: dict) -> str:
    """Why a run that no longer ``holds`` writes nothing: somebody asked to be left out meanwhile, or the meeting was
    deleted, went live again or was taken by another run."""
    return "speaker_refused" if data.get(REFUSED_SPEAKERS_FIELD) else "not_found"
