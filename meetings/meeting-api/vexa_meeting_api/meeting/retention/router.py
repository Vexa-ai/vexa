"""The routes over holds and ages, and the answer a deletion gives under a hold.

An instance admin sets both for anybody. The owner of a workspace sets them for that workspace, and may lift
the holds that owners placed, never one an admin placed.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable, WorkspaceRoles
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.retention.hold import HoldRefusal
from vexa_meeting_api.meeting.retention.policy import MAX_DAYS

#: A row's own number is a 32-bit integer.
LARGEST_ID = 2**31 - 1
AgeScope = Literal["account", "workspace"]
HoldScope = Literal["meeting", "account", "workspace"]


class NewHold(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scope: HoldScope
    target: str = Field(min_length=1, max_length=255)
    reason: str = Field(min_length=1, max_length=2000)


class Age(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: StrictInt = Field(ge=1, le=MAX_DAYS)


def answer_held(app: FastAPI) -> None:
    """Every route of ``app`` answers a deletion refused by a hold the same way: 409, or 503 when the hold
    could not be read."""

    @app.exception_handler(HoldRefusal)
    async def refused(_request: Request, exc: HoldRefusal) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"detail": str(exc), "code": exc.code})


def build_router(store, *, is_admin: Callable[[int], Awaitable[bool]], roles: WorkspaceRoles,
                 default_days: Optional[int]) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_person)])

    async def acts_as(user_id: int, scope: Optional[str], target: Optional[str]) -> str:
        """``operator`` or ``owner``: what lets this person decide about ``target``. 403 otherwise."""
        if await is_admin(user_id):
            return "operator"
        if scope == "workspace" and target:
            try:
                if await roles.role_of(user_id, target) == "owner":
                    return "owner"
            except RoleUnavailable:
                raise HTTPException(status_code=503, detail="Your role in this workspace could not be read; try again")
        raise HTTPException(status_code=403, detail="Only an instance admin, or the owner of the workspace, may do this")

    def known(scope: str, target: str) -> str:
        """The target as it is stored: a number without signs or leading zeros, or a workspace's id."""
        if scope == "workspace":
            return target
        if not (target.isascii() and target.isdigit() and 0 < int(target) <= LARGEST_ID):
            raise HTTPException(status_code=422, detail=f"'target' must be the number of the {scope}")
        return str(int(target))

    @router.get("/legal-holds")
    async def list_holds(scope: Optional[HoldScope] = None, target: Optional[str] = None,
                         x_user_id: Optional[str] = Header(default=None)):
        """Every hold placed on the target, lifted ones too. An admin may leave out the scope and target."""
        await acts_as(resolve_user_id(x_user_id), scope, target)
        if scope and target:
            target = known(scope, target)
        return {"legal_holds": await store.holds(scope=scope, target=target)}

    @router.post("/legal-holds", status_code=201)
    async def place_hold(body: NewHold, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        placed_as = await acts_as(user_id, body.scope, body.target)
        target = known(body.scope, body.target)
        if body.scope == "meeting" and not await store.meeting_exists(int(target)):
            raise HTTPException(status_code=404, detail="Meeting not found")
        hold = await store.place_hold(body.scope, target, reason=body.reason, placed_by=user_id, placed_as=placed_as)
        log_event("legal_hold_placed", audience="operator", span="meetings.legal_hold", user_id=user_id,
                  fields={"hold": hold["id"], "scope": body.scope, "target": target, "as": placed_as})
        return hold

    @router.delete("/legal-holds/{hold_id}", status_code=204)
    async def lift_hold(hold_id: int = Path(ge=1, le=LARGEST_ID), x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        hold = next(iter(await store.holds(hold_id=hold_id)), None)
        if hold is None:
            await acts_as(user_id, None, None)      # only an admin learns that there is no such hold
            raise HTTPException(status_code=404, detail="Legal hold not found")
        lifts_as = await acts_as(user_id, hold["scope"], hold["target"])
        if lifts_as == "owner" and hold["placed_as"] != "owner":
            raise HTTPException(status_code=403, detail="An instance admin placed this hold; only an admin may lift it")
        if await store.lift_hold(hold_id, lifted_by=user_id):
            log_event("legal_hold_lifted", audience="operator", span="meetings.legal_hold", user_id=user_id,
                      fields={"hold": hold_id, "scope": hold["scope"], "target": hold["target"], "as": lifts_as})

    @router.get("/retention-policies")
    async def list_ages(scope: Optional[AgeScope] = None, target: Optional[str] = None,
                        x_user_id: Optional[str] = Header(default=None)):
        """The ages that are set, and the install's own, which applies where neither is."""
        await acts_as(resolve_user_id(x_user_id), scope, target)
        if scope and target:
            target = known(scope, target)
        return {"default_days": default_days, "retention_policies": [
            {"scope": s, "target": t, "days": days} for (s, t), days in sorted((await store.ages()).items())
            if scope in (None, s) and target in (None, t)]}

    async def _set(scope: str, target: str, days: Optional[int], x_user_id: Optional[str]) -> str:
        user_id = resolve_user_id(x_user_id)
        set_as = await acts_as(user_id, scope, target)
        target = known(scope, target)
        await store.set_age(scope, target, days, set_by=user_id)
        log_event("retention_age_set", audience="operator", span="meetings.retention", user_id=user_id,
                  fields={"scope": scope, "target": target, "days": days, "as": set_as})
        return target

    @router.put("/retention-policies/{scope}/{target}")
    async def set_age(scope: AgeScope, target: str, body: Age, x_user_id: Optional[str] = Header(default=None)):
        """Meetings that ended more than ``days`` days ago are erased by the next pass, those already past too."""
        return {"scope": scope, "target": await _set(scope, target, body.days, x_user_id), "days": body.days}

    @router.delete("/retention-policies/{scope}/{target}", status_code=204)
    async def remove_age(scope: AgeScope, target: str, x_user_id: Optional[str] = Header(default=None)):
        await _set(scope, target, None, x_user_id)

    return router
