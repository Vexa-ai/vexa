"""On account delete: the meetings domain erases what it stores for the person, before identity does.

Recordings, transcripts and their files belong to meeting-api, and the rows identity removes are the
only place that names those files. So meeting-api is asked first, through its own door
(``POST /internal/users/{id}/erase``), and nothing here is deleted until it has confirmed."""
from __future__ import annotations

import logging
import os

from fastapi import HTTPException, status

from vexa_identity.callers.internal_secret import internal_secret

logger = logging.getLogger("admin_api")

#: meeting-api's address (config.v1 capability ``meeting_data_erase``).
MEETING_API_URL_ENV = "MEETING_API_URL"
#: The header field an account delete answers with when the recording files stay. A 204 has no body to say it in.
FILES_KEPT = {"X-Vexa-Recording-Files": "kept"}
#: An account with many recordings takes a while; meetings already erased are skipped, so a retry goes on.
ERASE_TIMEOUT_S = 120.0

NOT_CONFIRMED = "the meetings service could not erase this person's meetings; the account was not deleted"


def _why(answer) -> str:
    """meeting-api's own reason for a refusal, or a plain one when it gave none."""
    try:
        detail = answer.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return detail if isinstance(detail, str) and detail else "meeting-api refused; try again"


async def erase_meetings(user_id: int, *, transport=None) -> bool:
    """True once meeting-api has confirmed the erasure; otherwise raise, and the caller deletes nothing.
    It can take minutes, so the caller holds no open transaction.

    409 with meeting-api's reason (a bot still in a meeting, or a meeting added meanwhile), 502 for every other failure. Without
    ``MEETING_API_URL`` nothing is asked and the answer is False: the files stay in the object store."""
    base = (os.environ.get(MEETING_API_URL_ENV) or "").strip().rstrip("/")
    if not base:
        logger.warning("account delete: %s is not set, so the recording files of user %s stay in the "
                       "object store", MEETING_API_URL_ENV, user_id)
        return False
    import httpx  # noqa: PLC0415

    try:
        async with httpx.AsyncClient(transport=transport, timeout=ERASE_TIMEOUT_S) as client:
            r = await client.post(f"{base}/internal/users/{user_id}/erase",
                                  headers={"X-Internal-Secret": internal_secret()})
    except httpx.HTTPError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=NOT_CONFIRMED) from exc
    if r.status_code == status.HTTP_409_CONFLICT:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"the account was not deleted: {_why(r)}")
    if r.status_code != status.HTTP_200_OK:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail=NOT_CONFIRMED)
    return True
