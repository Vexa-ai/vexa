"""Erase everything stored for one account: identity's account delete calls this before its own rows go.

``POST /internal/users/{user_id}/erase`` (``X-Internal-Secret``) → ``200 {"status": "erased", "meetings": n}``
only when all of it is gone, read back from the object store. Each meeting goes through the erase
``DELETE /meetings/{id}`` runs (``meeting/record/delete.py``): its files first, then its rows, so a failure leaves the rest addressable.
A meeting done with is marked (``mark_account_erased``) and a repeated call skips it, so every call moves on
however many meetings there are. Then their saved LiveKit server, and whatever is still under the account's own
object prefixes.

The saved sign-ins of the account's bots go before the meetings: while they stay, a bot can still join as the person. They are looked for again at the end,
as a sign-in browser opened meanwhile saves without asking who the person is. Last, what is noted of the calendar meetings
they deleted goes (``deleted_plans.py``), and the person leaves the sharing of other people's meetings
(``TranscriptStore.forget_viewer``).

Anything still listed after its delete, and any store fault, answers 502 and logs ``account_erase_failed``:
the caller keeps the account and asks again.

A bot still in a meeting refuses the whole erase, 409 and nothing deleted, as ``DELETE /meetings/{id}``
does. A legal hold on the account or on any meeting of it does the same, before any bot is asked to leave.
Under ``VEXA_MEETING_DELETE_LIVE=stop`` the bots are also asked to leave, so a later call succeeds.

The prefix sweep goes by the account's NUMBER. In a bucket kept over a database reset that number was
another person before, so the sweep leaves every object older than this account's first meeting
(``earlier_objects_kept`` in the log). In a bucket two installs share it is another person now, and their
files go with it, as do the files of a meeting whose own number is used again. One bucket per install."""
from __future__ import annotations

import hmac
from functools import partial
from typing import TYPE_CHECKING, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request

from vexa_meeting_api.meeting.record.delete import delete_live_mode
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.retention.hold import HeldStorage, HoldRefusal
from vexa_meeting_api.outputs.recordings.deletion import erase_objects
from vexa_meeting_api.outputs.recordings.errors import ObjectsLeft
from vexa_meeting_api.outputs.recordings.signal_tapes import SIGNAL_ROOT_PREFIX
from vexa_meeting_api.outputs.recordings.ports import Storage
from vexa_meeting_api.outputs.transcribe.previous import ROOT as PREVIOUS_ROOT

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

ERASABLE = ("idle", "scheduled", "completed", "failed")
#: How far the object store's clock may be behind the database's.
CLOCK_SLACK_S = 600.0
NOT_ERASED = "not everything could be erased"


async def sweep_prefix(storage: Storage, prefix: str, *, since: float) -> tuple[int, int]:
    """Delete what is under ``prefix`` and not older than ``since``, read back. Returns how many objects
    were deleted and how many older ones stay. An object the store gives no date counts as not older."""
    found = [o for o in await storage.list_detailed(prefix) if o["key"].startswith(prefix)]
    earlier = {o["key"] for o in found if o["last_modified"] and o["last_modified"] < since}
    own = await erase_objects(storage, [o["key"] for o in found if o["key"] not in earlier],
                              prefix=prefix, keep=earlier)
    return len(own), len(earlier)


def build_router(store: TranscriptStore, storage: Storage, *, erase_meeting: Callable[..., Awaitable[dict]],
                 meeting_stopper: Callable[..., Awaitable], forget_sign_ins: Callable[[int], Awaitable[int]],
                 forget_server: Callable[[int], Awaitable], internal_secret: str) -> APIRouter:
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

        try:
            return await _erase(user_id)
        except HoldRefusal:
            raise
        except HTTPException as e:
            if e.status_code >= 500:
                _failed(user_id, e, e.detail)
            raise
        except Exception as e:  # noqa: BLE001, whatever it was, the caller must not take it for done
            _failed(user_id, e, str(e) if isinstance(e, ObjectsLeft) else None)
            raise HTTPException(status_code=502, detail=NOT_ERASED) from e

    def _failed(user_id: int, error: Exception, reason) -> None:
        log_event("account_erase_failed", audience="system", level="error", span="account.erase", user_id=user_id,
                  fields={"error_type": type(error).__name__, "reason": reason})

    async def _erase(user_id: int) -> dict:
        await store.assert_not_held(user_id)
        rows = await store.account_meetings(user_id)
        running = [r for r in rows if r["status"] not in ERASABLE]
        if running:
            if delete_live_mode() == "stop":
                await _stop(user_id, running)
            raise HTTPException(status_code=409, detail="a bot of this account is still in a meeting; nothing was deleted")
        await forget_sign_ins(user_id)
        left = [r for r in rows if not r["erased"]]
        for row in left:
            try:
                await erase_meeting(user_id, row["id"], may_defer=False, account=True)
            except HTTPException as e:
                if e.status_code != 404:   # 404: the person deleted this one meanwhile
                    raise
            await store.mark_account_erased(user_id, row["id"])
        await forget_server(user_id)
        objects = earlier = 0
        held = HeldStorage(storage, partial(store.deleting, user_id))
        since = min((r["created_at"] for r in rows if r["created_at"] is not None), default=None)
        if since is not None:   # an account with no meeting has no file: what is there is an earlier account's
            for prefix in (f"recordings/{user_id}/", f"{SIGNAL_ROOT_PREFIX}{user_id}/", f"{PREVIOUS_ROOT}{user_id}/"):
                gone, kept = await sweep_prefix(held, prefix, since=since - CLOCK_SLACK_S)
                objects, earlier = objects + gone, earlier + kept
        await forget_sign_ins(user_id)
        await store.forget_deleted_plans(user_id)
        shared = await store.forget_viewer(user_id)
        seen = {r["id"] for r in rows}
        if any(r["id"] not in seen for r in await store.account_meetings(user_id)):
            raise HTTPException(status_code=409, detail="a meeting was added meanwhile; call again")
        log_event("account_erased", audience="system", span="account.erase", user_id=user_id,
                  fields={"meetings": len(rows), "this_call": len(left), "left_over_objects": objects,
                          "earlier_objects_kept": earlier, "shared_meetings_left": shared["left"],
                          "shared_meetings_held": shared["held"]})
        return {"status": "erased", "meetings": len(rows)}

    return router
