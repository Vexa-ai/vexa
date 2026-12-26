"""The record of one silencing, on the meeting's row. Pure functions; both stores decide by them, under the row lock.

``recording_silencing`` is what the owner reads: ``{id, recording_id, state, requested_at, ...}``. The states:

- ``planned``: the times are kept, and the words are still in the transcript;
- ``waiting``: the words are gone and the recording is to be cut;
- ``removing``: the silenced file is the recording, and the files before it are being deleted;
- ``done``, with how much was silenced, or ``failed``, with a ``reason``: the recording is as it was.

``recording_silencing_times`` are the times ``plan.times_of`` found. No reader gets them, and they are gone as soon as
the recording is cut or cannot be.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Optional

from vexa_meeting_api.outputs.recordings.finalize import FINALIZED_BY
from vexa_meeting_api.outputs.silence import plan
from vexa_meeting_api.outputs.transcripts.ports import (
    ARTIFACT_DELETION_FIELD, SILENCING_FIELD as FIELD, SILENCING_TIMES_FIELD as TIMES, SPEAKERS_ERASED_FIELD,
)

#: How often one cut is begun. A recording that takes the process down with it is not tried for ever.
MAX_ATTEMPTS = 7
#: A held meeting is asked about again after this.
HELD_FOR = timedelta(hours=1)

UNFINISHED = ("waiting", "removing")


def _iso(at: datetime) -> str:
    return at.isoformat().replace("+00:00", "Z")


def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _pause(attempts: int) -> timedelta:
    """1, 4, 16 minutes and so on, at most 17 hours: together about a day."""
    return timedelta(minutes=min(4 ** max(0, attempts - 1), 1_024))


# ── the request ──────────────────────────────────────────────────────────────────────────────────


def planned(data: dict, rows: list, earlier: list, name: str, store: str, now: datetime) -> "tuple[dict, dict]":
    """``data`` with the times this person's silencing needs, and ``{"silencing": id}`` or ``{"refused": code}``.

    A cut that was asked for before and has not been made keeps its times, and these are added to it. When there are
    no times of this person any more, such a cut is what the caller asked for the first time, and it goes on."""
    before = data.get(FIELD) or {}
    recording, refused = plan.the_recording(data, rows, store)
    times = None
    if refused is None:
        times, refused = plan.times_of(data, recording, rows, earlier, name)
    if times is not None:
        # The file is only opened by the job. What the row shows to be wrong is refused before a word is erased.
        wall = plan.wall_ms(recording)
        try:
            plan.spans(times, wall, wall)
        except plan.ClockMismatch:
            refused = "recording_clock_mismatch"
    if refused == "no_speaker_times" and before.get("state") in ("planned", *UNFINISHED):
        return data, {"silencing": before["id"]}
    if refused:
        return data, {"refused": refused}
    if before.get("state") == "removing":
        return data, {"refused": "silencing_unfinished"}      # it still has files with the voice to delete
    if data.get(TIMES) and before.get("recording_id") == recording["id"]:
        times = plan.merge_times(data[TIMES], times)
    # The words of an earlier request are gone already, so its cut does not wait for this one.
    state = "waiting" if before.get("state") == "waiting" else "planned"
    record = {"id": uuid.uuid4().hex, "recording_id": recording["id"], "state": state, "requested_at": _iso(now),
              "attempts": 0}
    return {**data, FIELD: record, TIMES: times}, {"silencing": record["id"]}


def after_words_erased(data: dict, now: datetime, silencing: Optional[str]) -> Optional[dict]:
    """``data`` as the erase of the words leaves it, in the same transaction: a planned cut is due now, or is dropped
    when this request does not ask for one. None: the cut this request planned is no longer there."""
    record = data.get(FIELD) or {}
    if silencing is None:
        return _dropped(data) if record.get("state") == "planned" else data
    if not record:
        return None
    if record["state"] == "planned":
        data = {**data, FIELD: {**record, "state": "waiting"}}
    if not data.get(SPEAKERS_ERASED_FIELD):
        # The person was only shown speaking, and has no line. The meeting takes no more words either way.
        data = {**data, SPEAKERS_ERASED_FIELD: [{"at": _iso(now), "segments": 0}]}
    return data


def _dropped(data: dict) -> dict:
    return {k: v for k, v in data.items() if k not in (FIELD, TIMES)}


# ── the job ──────────────────────────────────────────────────────────────────────────────────────


def begun(data: dict, now: datetime) -> "tuple[dict, dict]":
    """Take the next step of a cut that is due: ``{"silencing", "state", "recording", "times"}``. ``state`` is
    ``settled`` when nothing is left to do, and ``later`` when it is not due yet.

    The attempt and the time of the next are written first, so a process that dies in the step does not come back to
    it at once."""
    record = data.get(FIELD) or {}
    if data.get(ARTIFACT_DELETION_FIELD) or record.get("state") not in UNFINISHED:
        return data, {"state": "settled"}
    if record.get("retry_at") and _at(record["retry_at"]) > now:
        return data, {"state": "later"}
    recording = _recording(data, record)
    if recording is None:
        return failed(data, now, record["id"], "recording_deleted")[0], {"state": "settled"}
    if record["state"] == "waiting" and record["attempts"] >= MAX_ATTEMPTS:
        return failed(data, now, record["id"], record.get("reason") or "interrupted")[0], {"state": "settled"}
    attempts = record["attempts"] + 1
    record = {**record, "attempts": attempts, "retry_at": _iso(now + _pause(attempts))}
    return {**data, FIELD: record}, {
        "silencing": record["id"], "state": record["state"], "recording": recording, "times": data.get(TIMES)}


def _recording(data: dict, record: dict) -> Optional[dict]:
    return next((r for r in data.get("recordings") or [] if isinstance(r, dict)
                 and r.get("id") == record["recording_id"] and not r.get("deletion_pending")), None)


def _is_current(data: dict, silencing: str, state: str) -> bool:
    record = data.get(FIELD) or {}
    return record.get("id") == silencing and record.get("state") == state and not data.get(ARTIFACT_DELETION_FIELD)


def swapped(data: dict, now: datetime, silencing: str, *, before: dict, media: dict, silenced_ms: int,
            others_words_ms: int) -> "tuple[dict, bool]":
    """Make the silenced file the recording, and forget the times. False, and nothing changed, when the recording is
    no longer the one that was cut (``before``), or another request added to the times."""
    if not _is_current(data, silencing, "waiting"):
        return data, False
    record, times = data[FIELD], data[TIMES]
    recording = _recording(data, record)
    if recording is None or recording != before:
        return data, False
    old = recording["media_files"][0]
    file = {k: v for k, v in old.items() if k not in ("parts", "last_chunk_size_bytes")}
    # No chunk is left that a master could be made from again (recordings/finalize.py).
    file = {**file, **media, "chunk_count": 0, "assembled_chunk_count": 0, "is_final": True,
            "finalized_at": _iso(now), "finalized_by": FINALIZED_BY,
            **({"seekable_version": 1} if old["format"] == "webm" else {})}
    after = {**recording, "media_files": [file], "silenced_at": _iso(now)}
    record = {k: v for k, v in record.items() if k not in ("retry_at", "reason")}
    record = {**record, "state": "removing", "attempts": 0, "silenced_seconds": round(silenced_ms / 1000, 1),
              "others_words_seconds": round(others_words_ms / 1000, 1), "speaker_events": times["speaker_events"]}
    out = {k: v for k, v in data.items() if k != TIMES}
    out["recordings"] = [after if r is recording else r for r in data["recordings"]]
    return {**out, FIELD: record}, True


def finished(data: dict, now: datetime, silencing: str) -> "tuple[dict, bool]":
    """The files before the silenced one are gone."""
    if not _is_current(data, silencing, "removing"):
        return data, False
    record = {k: v for k, v in data[FIELD].items() if k not in ("attempts", "retry_at", "reason")}
    return {**data, FIELD: {**record, "state": "done", "finished_at": _iso(now)}}, True


def failed(data: dict, now: datetime, silencing: str, reason: str) -> "tuple[dict, None]":
    """The recording cannot be cut, and trying again would not help: say why, and forget the times."""
    record = data.get(FIELD) or {}
    if record.get("id") != silencing or record.get("state") not in UNFINISHED:
        return data, None
    record = {k: v for k, v in record.items() if k not in ("attempts", "retry_at")}
    out = {k: v for k, v in data.items() if k != TIMES}
    return {**out, FIELD: {**record, "state": "failed", "reason": reason, "finished_at": _iso(now)}}, None


def put_off(data: dict, now: datetime, silencing: str, reason: str, *, held: bool) -> "tuple[dict, None]":
    """The step was not done, and is tried again. One that a legal hold refused does not count as tried."""
    record = data.get(FIELD) or {}
    if record.get("id") != silencing or record.get("state") not in UNFINISHED:
        return data, None
    record = {**record, "reason": reason}
    if held:
        record.update(attempts=max(0, record["attempts"] - 1), retry_at=_iso(now + HELD_FOR))
    return {**data, FIELD: record}, None


def shown(data: dict) -> Optional[dict]:
    """The record as an answer has it."""
    record = data.get(FIELD)
    return {k: v for k, v in record.items() if k not in ("id", "attempts")} if record else None
