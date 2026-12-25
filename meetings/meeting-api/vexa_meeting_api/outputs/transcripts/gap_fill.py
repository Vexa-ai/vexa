"""How far the words of a meeting's missing sound were taken from its recording: ``meeting.data.gap_fill``.

``{tries, next_at, done, done_to, at, seconds, segments, run}``: failed steps in a row and when the next is due,
whether nothing more is to come, the epoch second up to which the gaps were gone through, what was transcribed and
added, and while a step runs ``{id, started_at, expires_at}``. Both transcript stores decide by these functions,
under the lock that writes the row.

A step is not a transcription that a person asked for (``transcription_run``): it shows on no answer and stands in
nobody's way. When a person starts one meanwhile and it does not fail, the step's words are dropped and it is due
again later.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Iterable, Optional

from vexa_meeting_api.outputs.transcripts import transcription_run
from vexa_meeting_api.outputs.transcripts.ports import REFUSED_SPEAKERS_FIELD, SPEAKERS_ERASED_FIELD

FIELD = "gap_fill"
GAPS = "transcript_gaps"

#: Failed or broken-off steps in a row after which a meeting is left as it is.
MAX_TRIES = 4
TRY_AGAIN = timedelta(minutes=10)


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _asked_for(data: dict) -> dict:
    return data.get(transcription_run.FIELD) or {}


def _somebody_left_out(data: dict) -> bool:
    """One person's words were taken out of the transcript, or somebody asked to be left out and the erase has not
    run yet. The recording still has their voice, and the words heard in it carry no name: they would come back."""
    return bool(data.get(SPEAKERS_ERASED_FIELD) or data.get(REFUSED_SPEAKERS_FIELD))


def wanted(status: str, data: dict, now: datetime) -> bool:
    """Whether a step on this meeting is due: it is over, had this deployment's transcription, reported gaps and has
    a recording, none of it was deleted, and nobody's words were taken out or refused."""
    fill = data.get(FIELD) or {}
    return bool(status in transcription_run.TERMINAL_STATUSES and data.get(GAPS) and data.get("recordings")
                and data.get("transcription_provider") == "vexa" and not data.get("artifact_deletion")
                and not _somebody_left_out(data)
                and not fill.get("done") and fill.get("next_at", "") <= _iso(now))


def begun(status: str, data: dict, now: datetime, lease_sec: int) -> Optional[dict]:
    """The row's ``data`` with a step begun, or None when none is due or somebody transcribes the meeting.

    The try is counted here, before the work: a step that takes its process down must not come back for ever."""
    fill = data.get(FIELD) or {}
    if not wanted(status, data, now) or transcription_run.refusal(status, data, now, counted=False):
        return None
    if fill.get("run") and _at(fill["run"]["expires_at"]) > now:
        return None
    tries = fill.get("tries", 0) + 1
    run = {"id": uuid.uuid4().hex, "started_at": _iso(now), "expires_at": _iso(now + timedelta(seconds=lease_sec))}
    data[FIELD] = {**fill, "tries": tries, "next_at": _iso(now + TRY_AGAIN), "done": tries >= MAX_TRIES, "run": run}
    return data


def _holds(status: str, data: dict, run_id: str) -> bool:
    """Whether the step ``run_id`` may still write: the meeting is neither deleted nor live again, nobody's words
    were taken out or refused meanwhile, and no person started a transcription since the step began that did not
    fail: a failed one wrote no words."""
    run = (data.get(FIELD) or {}).get("run") or {}
    asked = _asked_for(data).get("started_at") if _asked_for(data).get("state") != "failed" else None
    return (run.get("id") == run_id and status in transcription_run.TERMINAL_STATUSES
            and not data.get("artifact_deletion") and not _somebody_left_out(data)
            and not (asked and _at(asked) >= _at(run["started_at"])))


def failed(status: str, data: dict, run_id: str) -> Optional[dict]:
    """The row's ``data`` with the step over and nothing added; None when it lost the meeting."""
    if not _holds(status, data, run_id):
        return None
    data[FIELD] = {k: v for k, v in data[FIELD].items() if k != "run"}
    return data


def filled(status: str, data: dict, run_id: str, fill: dict, gaps: list, heard_in: Iterable) -> Optional[dict]:
    """The row's ``data`` with ``fill``, the step over and ``gaps`` still missing; None when the step lost the
    meeting, or a recording it heard words in (``heard_in``) was deleted meanwhile."""
    kept = {r.get("id") for r in data.get("recordings") or [] if not r.get("deletion_pending")}
    if not _holds(status, data, run_id) or not set(heard_in) <= kept:
        return None
    data[FIELD], data[GAPS] = fill, gaps
    return data
