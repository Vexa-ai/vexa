"""Deleting an account: asked for once, tried again until it is done, or withdrawn.

The request is stamped on the account's row before anything is erased (``people/pending_deletion.py``), so it
outlives a restart of either service. One attempt has the Meeting API erase the meetings and their files
(``erasure``) and then removes the rows. An attempt that fails says so to its caller and in the log
(``account_delete_failed``), and ``retry_forever`` makes the next one.

An attempt acts on one account and one request. It reads both again under the row's lock after the Meeting
API has answered: a request withdrawn meanwhile removes no row, and an account number is never enough.

A legal hold on the account or on any meeting of it refuses the request, and nothing is recorded. One placed
while a request is pending makes every attempt fail until it is lifted; the attempt after that deletes.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from vexa_identity import db as app_db
from vexa_identity.accounts import erasure
from vexa_identity.logs import log_event
from vexa_identity.membership import orgs as orgs_mod
from vexa_identity.membership.leave import leave_everywhere
from vexa_identity.people import pending_deletion
from vexa_identity.person.photo import storage as photo_storage_mod
from vexa_identity.schema.models import APIToken, Meeting, MeetingSession, PersonPhoto, Transcription, User

#: How long after an attempt began the next one may begin. Longer than one may take (``erasure.ERASE_TIMEOUT_S``).
RETRY_AFTER_S = 300.0
#: What every failed answer ends with.
TRIED_AGAIN = ("The account is closed and its deletion is tried again until it succeeds. "
               "DELETE /admin/users/{user_id}/deletion withdraws it")


async def delete_now(db: AsyncSession, user_id: int) -> None:
    """The operator's request: stamp the account and make the first attempt. Asking again while one is
    pending makes another attempt at the same request. 404 for no such account; 503 with nothing recorded
    where nothing says how to reach the Meeting API; 409 with nothing recorded under a legal hold; 409 or 502
    for an attempt that failed."""
    if (await _user(db, user_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    await erasure.refuse_if_held(db, user_id)
    erasure.meeting_api_to_ask(has_meetings=bool(await _meeting_ids(db, user_id)))
    request = await _stamp_attempt(db, await _user(db, user_id, lock=True))
    if request is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    await _attempt(db, user_id, request)


async def withdraw(db: AsyncSession, user_id: int) -> User:
    """Take the request back and open the account again. What was erased does not come back."""
    user = await _user(db, user_id, lock=True)
    if user is None or not pending_deletion.is_pending(user.data):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no deletion of this account is pending")
    user.data = {k: v for k, v in user.data.items() if k != pending_deletion.KEY}
    await db.commit()
    log_event("account_delete_withdrawn", audience="system", span="account.delete", user_id=user_id)
    return user


async def retry_due(*, now: Optional[datetime] = None) -> int:
    """Make one attempt at every deletion whose last one began ``RETRY_AFTER_S`` ago. Returns how many.
    Several replicas share the work: each account is claimed under its row's lock before the attempt."""
    now = now or datetime.now(timezone.utc)
    cutoff = pending_deletion.stamp_time(now - timedelta(seconds=RETRY_AFTER_S))
    stamped = User.data[pending_deletion.KEY]["last_attempt_at"].astext
    tried = 0
    while True:
        async with app_db.session() as db:
            user = (await db.execute(
                select(User).where(stamped <= cutoff).order_by(User.id).limit(1).with_for_update(skip_locked=True)
            )).scalar_one_or_none()
            if user is None:
                return tried
            user_id = user.id
            request = await _stamp_attempt(db, user, max(now, datetime.now(timezone.utc)))
            tried += 1
            try:
                await _attempt(db, user_id, request)
            except Exception:  # noqa: BLE001, logged by the attempt; the accounts after this one have their turn too
                pass


async def retry_forever(*, sleep=asyncio.sleep) -> None:
    """The loop admin-api runs beside its requests. Nothing that goes wrong in one round ends it."""
    while True:
        try:
            await retry_due()
        except Exception as e:  # noqa: BLE001, the next round asks again
            log_event("account_delete_retry_failed", audience="system", level="error", span="account.delete",
                      fields={"error_type": type(e).__name__})
        await sleep(RETRY_AFTER_S)


async def _user(db: AsyncSession, user_id: int, *, lock: bool = False) -> Optional[User]:
    statement = select(User).where(User.id == user_id).execution_options(populate_existing=True)
    return (await db.execute(statement.with_for_update() if lock else statement)).scalar_one_or_none()


async def _meeting_ids(db: AsyncSession, user_id: int) -> set[int]:
    return {row[0] for row in (await db.execute(select(Meeting.id).where(Meeting.user_id == user_id))).all()}


async def _stamp_attempt(db: AsyncSession, user: Optional[User], at: Optional[datetime] = None) -> Optional[str]:
    """Record that an attempt begins, on a locked row, and return the request it belongs to."""
    if user is None:
        return None
    now = pending_deletion.stamp_time(at)
    was = pending_deletion.pending(user.data) or {}
    requested_at = was.get("requested_at") or now
    user.data = {**(user.data or {}), pending_deletion.KEY: {
        **was, "requested_at": requested_at, "attempts": int(was.get("attempts") or 0) + 1, "last_attempt_at": now}}
    await db.commit()
    return requested_at


async def _attempt(db: AsyncSession, user_id: int, request: str) -> None:
    try:
        await _erase_then_remove(db, user_id, request)
    except Exception as e:
        await db.rollback()
        known = isinstance(e, HTTPException)
        reason = str(e.detail) if known else type(e).__name__
        attempts = await _record_failure(db, user_id, request, reason)
        # A bot still in a meeting, or a withdrawal: expected, and over by itself.
        waits = known and e.status_code == status.HTTP_409_CONFLICT
        log_event("account_delete_failed", audience="system", level="warning" if waits else "error",
                  span="account.delete", user_id=user_id,
                  fields={"reason": reason, "status": e.status_code if known else None,
                          "attempts": attempts, "requested_at": request})
        if not known:
            raise
        detail = f"{reason}. {TRIED_AGAIN.format(user_id=user_id)}" if attempts is not None else reason
        raise HTTPException(e.status_code, detail=detail) from e
    log_event("account_deleted", audience="system", span="account.delete", user_id=user_id,
              fields={"requested_at": request})


async def _record_failure(db: AsyncSession, user_id: int, request: str, reason: str) -> Optional[int]:
    """Keep the reason where the operator reads the account. Returns how many attempts there were; None when
    the request is no longer pending, or the database cannot say."""
    try:
        user = await _user(db, user_id, lock=True)
        was = pending_deletion.pending(user.data) if user is not None else None
        if was is None or was.get("requested_at") != request:
            await db.rollback()
            return None
        user.data = {**user.data, pending_deletion.KEY: {**was, "last_error": reason}}
        await db.commit()
        return was.get("attempts")
    except Exception:  # noqa: BLE001, the stamp of the attempt is already kept, and that is what is retried
        await db.rollback()
        return None


async def _erase_then_remove(db: AsyncSession, user_id: int, request: str) -> None:
    """The Meeting API first, for the meeting rows are all that names the recording files. It is waited for
    with NO transaction open: an erase may take minutes, and a database that ends idle transactions (60 s
    on Compose and Helm) would fail the delete after it.

    The rows go explicitly and in the order of their references, because nothing cascades:
    `meetings.user_id` is a plain Integer with no ForeignKey to `users`.

    A legal hold is looked for before the Meeting API is asked, and again in the transaction that deletes:
    one may be placed in between."""
    await erasure.refuse_if_held(db, user_id)
    known = await _meeting_ids(db, user_id)
    await db.rollback()   # ends the read's transaction; nothing was written
    if erasure.meeting_api_to_ask(has_meetings=bool(known)):
        await erasure.erase_meetings(user_id)

    user = await _user(db, user_id, lock=True)
    if user is None:
        return   # another attempt at this request finished it
    if (pending_deletion.pending(user.data) or {}).get("requested_at") != request:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail="the deletion was withdrawn while it ran; the account was not deleted")
    await erasure.refuse_if_held(db, user_id)
    meeting_ids = await _meeting_ids(db, user_id)
    if meeting_ids - known:
        # Added while the Meeting API was erasing: deleting these rows would leave their files behind.
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail="something was added to this account while it was being erased; the "
                            "account was not deleted")
    if meeting_ids:
        await db.execute(delete(Transcription).where(Transcription.meeting_id.in_(meeting_ids)))
        await db.execute(delete(MeetingSession).where(MeetingSession.meeting_id.in_(meeting_ids)))
        await db.execute(delete(Meeting).where(Meeting.id.in_(meeting_ids)))
    await orgs_mod.remove_personal(db, user)
    await leave_everywhere(db, user)
    await db.execute(delete(APIToken).where(APIToken.user_id == user_id))
    await db.execute(delete(PersonPhoto).where(PersonPhoto.user_id == user_id))
    await db.delete(user)
    await db.commit()
    # Their photos' bytes live in the object store (`person/photo/storage.py`): removed with them.
    photos = photo_storage_mod.from_env()
    if photos is not None:
        try:
            photos.delete_person(user_id)
        except Exception as e:  # noqa: BLE001, the row is gone; the objects need a sweep
            log_event("account_photos_left", audience="system", level="error", span="account.delete",
                      user_id=user_id, fields={"error_type": type(e).__name__})
