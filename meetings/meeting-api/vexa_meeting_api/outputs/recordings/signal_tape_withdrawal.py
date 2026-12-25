"""Taking back a tape whose meeting said no, also when its bot had sent parts of it already.

A bot may send its tape in parts while the meeting goes on. When somebody then says no, the bot asks for them to be
deleted. A part may be on its way at that moment, so a withdrawn tape has an object beside it (``WITHDRAWN``) that is
written before anything is deleted; the upload looks for it after it wrote. Whichever comes second sees the other.

What a legal hold keeps is left for the janitor, which tries at every sweep. So is a no that nobody could pass on: a
tape in parts is open until its bot closes it, and one that stays open is withdrawn after ``OPEN_FOR_S``, unless its
meeting had no way to say no.
"""
from __future__ import annotations

from functools import partial
from typing import Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.retention.hold import HeldStorage, HoldRefusal
from vexa_meeting_api.outputs.recordings.errors import SessionNotFound
from vexa_meeting_api.outputs.recordings.ports import RecordingRepo, Storage
from vexa_meeting_api.outputs.recordings.signal_tape_marks import mark_if_faulty
from vexa_meeting_api.outputs.recordings.signal_tapes import (
    SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER, SIGNAL_WITHDRAWN_MARKER, session_of, signal_tape_prefix,
)

#: How long an open tape waits for its bot after the last part. A quiet meeting may take hours to fill a part.
OPEN_FOR_S = 86400.0

#: How a bot's last word begins when the meeting said no, was not told, or could not be heard saying no.
_SAID_NO = ("chat_stop:", "chat_notice_not_posted", "chat_not_readable")


async def withdraw_signal_tape(repo: RecordingRepo, storage: Storage, *, deleting: Callable, session_uid: str,
                               token_meeting_id: Optional[int] = None) -> dict:
    """Refuse every later part of this bot session's tape and delete the ones stored. Answers ``{status, deleted}``;
    ``status`` is ``held`` while a legal hold keeps them. Asking again does no harm. ``SessionNotFound`` as for an upload."""
    meeting_id = await session_of(repo, session_uid, token_meeting_id)
    owner = await repo.owner_of(meeting_id) or 0
    prefix = signal_tape_prefix(user_id=owner, meeting_id=meeting_id, session_uid=session_uid)
    await storage.upload(prefix + SIGNAL_WITHDRAWN_MARKER, b"{}", content_type="application/json")
    if await repo.find_session(session_uid) is None:
        await storage.delete(prefix + SIGNAL_WITHDRAWN_MARKER)
        raise SessionNotFound("Meeting data was deleted")
    try:
        deleted = await delete_withdrawn(storage, prefix, deleting=deleting)
        status = "withdrawn"
    except HoldRefusal:
        deleted, status = 0, "held"
    log_event("signal_tape_withdrawn", audience="operator", span="recordings.signal", meeting_id=str(meeting_id),
              fields={"session_uid": session_uid, "status": status, "deleted": deleted})
    return {"status": status, "deleted": deleted}


async def close_signal_tape(repo: RecordingRepo, storage: Storage, *, session_uid: str,
                            token_meeting_id: Optional[int] = None) -> dict:
    """The meeting is over and nobody said no: its tape in parts is an ordinary one now. A withdrawn one stays
    withdrawn. ``SessionNotFound`` as for an upload."""
    meeting_id = await session_of(repo, session_uid, token_meeting_id)
    prefix = signal_tape_prefix(user_id=await repo.owner_of(meeting_id) or 0, meeting_id=meeting_id,
                                session_uid=session_uid)
    keys = await storage.list(prefix)
    if prefix + SIGNAL_WITHDRAWN_MARKER in keys:
        return {"status": "withdrawn"}
    for marker in (SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER):
        if prefix + marker in keys:
            await storage.delete(prefix + marker)
    return {"status": "closed"}


async def give_up_open_tape(storage: Storage, tape: dict) -> None:
    """What the janitor does with a tape that its bot never closed: withdraw it, or, where nobody could have said no,
    make it an ordinary one."""
    prefix = tape["prefix"]
    if prefix + SIGNAL_OPEN_MARKER not in tape["keys"]:
        await storage.delete(prefix + SIGNAL_OPEN_NO_REFUSAL_MARKER)
        return
    await storage.upload(prefix + SIGNAL_WITHDRAWN_MARKER, b"{}", content_type="application/json")
    tape["keys"].append(prefix + SIGNAL_WITHDRAWN_MARKER)
    log_event("signal_tape_never_closed", audience="operator", span="recordings.signal.janitor",
              meeting_id=prefix.split("/")[2], fields={"prefix": prefix})


async def delete_withdrawn(storage: Storage, prefix: str, *, deleting: Callable) -> int:
    """Delete what lies beside the ``WITHDRAWN`` object of one tape, a mark that kept it included. ``HoldRefusal``
    at the first object a legal hold keeps."""
    _, user_id, meeting_id, _ = prefix.split("/", 3)
    guarded = HeldStorage(storage, partial(deleting, int(user_id), int(meeting_id)))
    keys = [key for key in await storage.list(prefix) if key != prefix + SIGNAL_WITHDRAWN_MARKER]
    for key in keys:
        await guarded.delete(key)
    return len(keys)


async def settle_at_end(repo: RecordingRepo, storage: Storage, *, deleting: Callable, meeting_id: int,
                        session_uid: str, reason: Optional[str], fault_days: Optional[int]) -> None:
    """What the end of a bot's run means for the parts it had sent. A run that ended with a no withdraws them, should
    the bot not have managed to. A run that ended with a fault marks them: a bot that died sends nothing afterwards at
    whose arrival they could be marked. A run that had sent none is left to the upload that follows."""
    owner = await repo.owner_of(meeting_id) or 0
    if not await storage.list(signal_tape_prefix(user_id=owner, meeting_id=meeting_id, session_uid=session_uid)):
        return
    if (reason or "").startswith(_SAID_NO):
        await withdraw_signal_tape(repo, storage, deleting=deleting, session_uid=session_uid)
    elif fault_days is not None:
        await mark_if_faulty(repo, storage, meeting_id=meeting_id, session_uid=session_uid, days=fault_days)
