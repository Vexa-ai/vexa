"""On account delete: the meetings domain erases what it stores for the person, before identity does.

Recordings, transcripts and their files belong to meeting-api, and the rows identity removes are the
only place that names those files. So meeting-api is asked first, through its own door
(``POST /internal/users/{id}/erase``), and nothing here is deleted until it has confirmed. Before that, and
again beside the deletion of the rows, a legal hold on the account or on any meeting of it refuses."""
from __future__ import annotations

import asyncio
import os

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from vexa_identity.callers.internal_secret import internal_secret
from vexa_identity.declared_settings import settings
from vexa_identity.logs import log_event

#: meeting-api's address (config.v1 capability ``meeting_data_erase``).
MEETING_API_URL_ENV = "MEETING_API_URL"
#: An account with many recordings takes a while; meetings already erased are skipped, so a retry goes on.
ERASE_TIMEOUT_S = 120.0

#: How often admin-api looks whether it reaches meeting-api.
REACH_EVERY_S = 60.0

#: The operator's word that this deployment has no Meeting API (config.v1), off unless set.
WITHOUT_MEETINGS_ENV = "VEXA_WITHOUT_MEETINGS"
ADDRESS_MISSING = (f"{MEETING_API_URL_ENV} is not set, so the recordings of this account cannot be erased; the account was "
                   "not deleted. Set it to the address of the Meeting API and ask again. Only a deployment that has no "
                   f"Meeting API sets {WITHOUT_MEETINGS_ENV}=true instead")
HAS_MEETINGS = (f"{WITHOUT_MEETINGS_ENV} is on, but this account has meetings, so a Meeting API has recorded for it; the "
                f"account was not deleted. Set {MEETING_API_URL_ENV} to its address and ask again")
NOT_CONFIRMED = "the meetings service could not erase this person's meetings; the account was not deleted"

HELD = "the account was not deleted: it, or a meeting of it, is under a legal hold"
HOLD_UNREADABLE = "the account was not deleted: whether it is under a legal hold could not be read; try again"


async def refuse_if_held(db, user_id: int) -> None:
    """409 while a legal hold covers the account or a meeting of it, 503 when that cannot be read. Placing a
    hold waits for the transaction of ``db``, so what it deletes after this is not held."""
    try:
        held = (await db.execute(select(func.account_held(user_id)))).scalar_one()
    except SQLAlchemyError as exc:
        log_event("legal_hold_unreadable", audience="operator", level="error", span="account.delete", user_id=user_id,
                  fields={"error_type": type(exc).__name__})
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=HOLD_UNREADABLE) from exc
    if held:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=HELD)


def meeting_api_url() -> str:
    return (os.environ.get(MEETING_API_URL_ENV) or "").strip().rstrip("/")


def meeting_api_to_ask(*, has_meetings: bool) -> bool:
    """Whether a Meeting API must confirm this deletion. 503 when nothing says how to reach one: the files of
    an account are never left behind in silence. False only where the operator states that the deployment has
    none and the account agrees, having no meetings."""
    if meeting_api_url():
        return True
    if not settings.boolean(WITHOUT_MEETINGS_ENV, False):
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=ADDRESS_MISSING)
    if has_meetings:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=HAS_MEETINGS)
    return False


async def _unreachable(transport=None) -> str:
    """Why meeting-api's `/health` gave no answer, or "" when it gave one, whatever it said."""
    import httpx  # noqa: PLC0415

    try:
        async with httpx.AsyncClient(transport=transport, timeout=5.0) as client:
            await client.get(f"{meeting_api_url()}/health")
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return type(exc).__name__
    return ""


async def watch_meeting_api(*, transport=None, sleep=asyncio.sleep) -> None:
    """Log ``meeting_api_reachable`` or ``meeting_api_unreachable`` at the start and at every change. A
    network that refuses this way is then seen before an account's deletion fails on it."""
    was = None
    while meeting_api_url():
        reason = await _unreachable(transport)
        if (reason == "") != was:
            was = reason == ""
            log_event("meeting_api_reachable" if was else "meeting_api_unreachable", audience="system",
                      level="info" if was else "error", span="account.delete",
                      fields={} if was else {"error_type": reason})
        await sleep(REACH_EVERY_S)


def _why(answer) -> str:
    """meeting-api's own reason for a refusal, or a plain one when it gave none."""
    try:
        detail = answer.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) and detail else "meeting-api refused"


async def erase_meetings(user_id: int, *, transport=None) -> None:
    """Returns once meeting-api has confirmed the erasure; otherwise raises, and the caller deletes nothing.
    It can take minutes, so the caller holds no open transaction.

    409 with meeting-api's reason (a bot still in a meeting, or a meeting added meanwhile), 502 for every
    other failure, with meeting-api's reason when it gave one."""
    import httpx  # noqa: PLC0415

    try:
        async with httpx.AsyncClient(transport=transport, timeout=ERASE_TIMEOUT_S) as client:
            r = await client.post(f"{meeting_api_url()}/internal/users/{user_id}/erase",
                                  headers={"X-Internal-Secret": internal_secret()})
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"{NOT_CONFIRMED}: it did not answer") from exc
    if r.status_code == status.HTTP_409_CONFLICT:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"the account was not deleted: {_why(r)}")
    if r.status_code != status.HTTP_200_OK:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=f"{NOT_CONFIRMED}: {_why(r)}")
