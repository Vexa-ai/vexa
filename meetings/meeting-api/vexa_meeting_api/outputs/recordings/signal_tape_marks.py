"""Which tapes are kept beyond the ordinary ones, why, and until when.

A mark is an object beside the tape (``PROMOTED``) that holds ``{why, until, by}``. While it is in force the byte
budget does not take the tape, and the tape has the age of a promoted one. After ``until`` the tape is an ordinary
one again. An empty mark, put there by hand, has no end.

An instance admin sets one by a route. The service sets one by itself when a call ended with a fault it can see and
``SIGNAL_TAPE_FAULT_DAYS`` is set. The mark holds no name, no word and no account number.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import NamedTuple, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.errors import SessionNotFound
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_PROMOTED_MARKER, part_of_file, signal_tape_prefix

#: Why a tape is kept: a closed set, so that a mark never carries what somebody said or who they are.
REASONS = ("no_words", "words_missing", "not_let_in", "cut_off", "ended_badly", "late_words", "wrong_speaker", "example")

#: A call shorter than this without a word may just have been a short one.
NO_WORDS_AFTER_S = 300.0
#: Less lost sound than this, over the whole call, is no reason to keep its tape.
WORDS_MISSING_AFTER_S = 10.0

#: The ends of a failed run that somebody chose, or that no tape can explain.
_NO_FAULT_OF_OURS = frozenset({"stopped", "left_alone", "startup_alone", "evicted", "awaiting_admission_rejected",
                               "meeting_not_found", "validation_error"})
_NOT_LET_IN = frozenset({"awaiting_admission_timeout", "platform_join_refused"})


class Mark(NamedTuple):
    why: Optional[str]
    until: Optional[datetime]

    def in_force(self, now: float) -> bool:
        return self.until is None or now < self.until.timestamp()


async def read_mark(storage: Storage, key: str) -> Mark:
    """The mark stored at ``key``. One that cannot be read keeps its tape, and is reported."""
    try:
        body = await storage.get(key)
        if not body.strip():
            return Mark(None, None)
        held = json.loads(body)
        until = datetime.fromisoformat(held["until"])
        return Mark(held["why"] if held["why"] in REASONS else None,
                    until if until.tzinfo else until.replace(tzinfo=timezone.utc))
    except Exception as e:  # noqa: BLE001 — whatever is wrong with a mark, the tape stays
        log_event("signal_tape_mark_unreadable", audience="operator", level="warning", span="recordings.signal",
                  fields={"key": key, "error": type(e).__name__})
        return Mark(None, None)


async def set_mark(repo: RecordingRepo, storage: Storage, *, user_id: int, meeting_id: int, session_uid: str,
                   why: str, days: int, by: str, admin: Optional[int] = None) -> Mark:
    """Keep one tape for ``days`` from now; a mark that was there is replaced. ``user_id`` is the meeting's owner;
    ``admin``, who marks it, goes to the log and not into the mark.
    ``SessionNotFound`` when the meeting was deleted meanwhile."""
    mark = Mark(why, (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0))
    key = signal_tape_prefix(user_id=user_id, meeting_id=meeting_id, session_uid=session_uid) + SIGNAL_PROMOTED_MARKER
    await storage.upload(key, json.dumps({"why": why, "until": mark.until.isoformat(), "by": by}).encode(),
                         content_type="application/json")
    if await repo.find_session(session_uid) is None:
        await storage.delete(key)
        raise SessionNotFound("Meeting data was deleted")
    if not any(part_of_file(k.rsplit("/", 1)[1]) for k in await storage.list(key.rsplit("/", 1)[0] + "/")):
        # The sweep or a withdrawal took the tape meanwhile: nobody is told that it is kept.
        await storage.delete(key)
        raise SessionNotFound("The tape was deleted")
    log_event("signal_tape_marked", audience="operator", span="recordings.signal", meeting_id=str(meeting_id),
              fields={"session_uid": session_uid, "why": why, "until": mark.until.isoformat(), "by": by,
                      "admin": admin})
    return mark


async def mark_if_faulty(repo: RecordingRepo, storage: Storage, *, meeting_id: int, session_uid: str,
                         days: int) -> None:
    """Mark the tape of a call that ended with a fault. Asked as the tape arrives: the bot reports the end of the
    call before it uploads. It never raises: a tape without its mark is an ordinary tape."""
    try:
        user_id = await repo.owner_of(meeting_id)
        if user_id is None:
            return
        key = signal_tape_prefix(user_id=user_id, meeting_id=meeting_id, session_uid=session_uid)
        if await storage.exists(key + SIGNAL_PROMOTED_MARKER):
            return
        end = await repo.how_it_ended(session_uid)
        why = fault_of(**end) if end else None
        if why:
            await set_mark(repo, storage, user_id=user_id, meeting_id=meeting_id, session_uid=session_uid,
                           why=why, days=days, by="service")
    except SessionNotFound:
        return
    except Exception as e:  # noqa: BLE001 — see above
        log_event("signal_tape_mark_failed", audience="operator", level="warning", span="recordings.signal",
                  meeting_id=str(meeting_id), fields={"session_uid": session_uid, "error": type(e).__name__})


def fault_of(*, status: str, data: dict, words: bool) -> Optional[str]:
    """What went wrong with a finished call, one of ``REASONS``, or None. ``data`` is the meeting row's, ``words``
    whether it has any transcript. Late words and a wrong speaker cannot be seen here: an admin marks those."""
    reason = data.get("completion_reason")
    if status == "failed":
        if reason in _NOT_LET_IN:
            return "not_let_in"
        return None if reason in _NO_FAULT_OF_OURS or data.get("stop_requested") else "ended_badly"
    if status != "completed":
        return None
    if data.get("transcribe_enabled", True):
        if not words and _seconds_inside(data) >= NO_WORDS_AFTER_S:
            return "no_words"
        # A continued meeting keeps what its earlier bots reported, and the row does not say whose it was.
        first = not data.get("completion_history")
        lost = sum(float(g["end"]) - float(g["start"]) for g in data.get("transcript_gaps") or [])
        if first and (data.get("stt_fault") or lost >= WORDS_MISSING_AFTER_S):
            return "words_missing"
    return "cut_off" if reason == "max_bot_time_exceeded" else None


def _seconds_inside(data: dict) -> float:
    """From the last time the bot was let in to the end; 0 when the row does not say."""
    trail = data.get("status_transition") or []
    inside = [e["timestamp"] for e in trail if e.get("to") == "active" and e.get("timestamp")]
    if not inside or not trail[-1].get("timestamp"):
        return 0.0
    let_in, end = (datetime.fromisoformat(str(t).replace("Z", "+00:00")) for t in (inside[-1], trail[-1]["timestamp"]))
    return (end - let_in).total_seconds()
