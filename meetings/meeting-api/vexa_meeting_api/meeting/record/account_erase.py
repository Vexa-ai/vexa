"""Erase everything stored for one account: identity's account delete calls this before its own rows go.

``POST /internal/users/{user_id}/erase`` (``X-Internal-Secret``) → ``200 {"status": "erased", "meetings": n}``
only when all of it is gone. Each meeting goes through the erase ``DELETE /meetings/{id}`` runs
(``outputs/transcripts/app.py``): its files first, then its rows, so a failure leaves the rest addressable.
A meeting done with is marked (``mark_account_erased``) and a repeated call skips it, so every call moves on
however many meetings there are. Then whatever is still under the account's own object prefixes.

A bot still in a meeting refuses the whole erase, 409 and nothing deleted, as ``DELETE /meetings/{id}``
does. Under ``VEXA_MEETING_DELETE_LIVE=stop`` the bots are also asked to leave, so a later call succeeds.

The prefix sweep goes by the account's NUMBER alone: in a bucket two installs share, or one kept over a
database reset, that number is another person too and their files go with it. One bucket per install."""
from __future__ import annotations

import hmac
from typing import TYPE_CHECKING, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request

from vexa_meeting_api.meeting.record.delete import delete_live_mode
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_ROOT_PREFIX
from vexa_meeting_api.outputs.recordings.ports import Storage
from vexa_meeting_api.outputs.transcribe.previous import ROOT as PREVIOUS_ROOT

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

ERASABLE = ("idle", "scheduled", "completed", "failed")


def build_router(store: TranscriptStore, storage: Storage, *, erase_meeting: Callable[..., Awaitable[dict]],
                 meeting_stopper: Callable[..., Awaitable], internal_secret: str) -> APIRouter:
    router = APIRouter()

    async def _stop(user_id: int, rows: list[dict]) -> None:
        for platform, native in {(r["platform"], r["native_meeting_id"]) for r in rows}:
            try:
                await meeting_stopper(user_id, platform, native)
            except HTTPException as e:
                if e.status_code not in (404, 422):   # no bot left to ask (or already leaving); a platform with no stop
                    raise

    @router.post("/internal/users/{user_id}/erase", include_in_schema=False)
    async def erase_account(user_id: int, request: Request):
        presented = request.headers.get("x-internal-secret") or ""
        if not internal_secret or not hmac.compare_digest(presented.encode(), internal_secret.encode()):
            raise HTTPException(status_code=401, detail="internal secret required")

        rows = await store.account_meetings(user_id)
        running = [r for r in rows if r["status"] not in ERASABLE]
        if running:
            if delete_live_mode() == "stop":
                await _stop(user_id, running)
            raise HTTPException(status_code=409, detail="a bot of this account is still in a meeting; nothing was deleted")
        left = [r for r in rows if not r["erased"]]
        for row in left:
            try:
                await erase_meeting(user_id, row["id"], may_defer=False, account=True)
            except HTTPException as e:
                if e.status_code != 404:   # 404: the person deleted this one meanwhile
                    raise
            await store.mark_account_erased(user_id, row["id"])
        objects = 0
        for prefix in (f"recordings/{user_id}/", f"{SIGNAL_ROOT_PREFIX}{user_id}/", f"{PREVIOUS_ROOT}{user_id}/"):
            for key in await storage.list(prefix):
                if key.startswith(prefix):
                    await storage.delete(key)
                    objects += 1
        seen = {r["id"] for r in rows}
        if any(r["id"] not in seen for r in await store.account_meetings(user_id)):
            raise HTTPException(status_code=409, detail="a meeting was added meanwhile; call again")
        log_event("account_erased", audience="system", span="account.erase", user_id=user_id,
                  fields={"meetings": len(rows), "this_call": len(left), "left_over_objects": objects})
        return {"status": "erased", "meetings": len(rows)}

    return router
