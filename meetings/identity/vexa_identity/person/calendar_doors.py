"""The person's routes over their calendar connections, and the one internal read that hands meeting-api's
calendar sync every connection with its feed address.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import attributes

from vexa_identity.callers.internal_secret import check_internal
from vexa_identity.callers.person_key import get_current_user, get_current_user_for_update
from vexa_identity.db import get_db
from vexa_identity.people import pending_deletion
from vexa_identity.person.calendars import (MAX_CALENDAR_CONNECTIONS, connections_from_data, decode_configs_cursor,
                                            encode_configs_cursor, internal_connections, masked_connection, new_connection,
                                            store_connections, validate_auto_join_block, validate_bot_name, validate_ics_url)
from vexa_identity.schema.models import User

router = APIRouter()


class CalendarUpdate(BaseModel):
    """The user's calendar-sync self-serve config: a secret ICS feed URL (``null`` disconnects)
    + the GLOBAL auto-join defaults used by imported meetings."""
    ics_url: Optional[str] = None
    auto_join: Optional[bool] = None
    bot_name: Optional[str] = None
    # Domains / addresses auto-join must never join (organiser, invitee or meeting-link host).
    # ``[]`` clears; absent leaves it as it is.
    auto_join_block: Optional[List[str]] = None


class CalendarCreate(BaseModel):
    name: str
    ics_url: str
    auto_join: bool = True
    bot_name: Optional[str] = None

    model_config = {"extra": "forbid"}


class CalendarPatch(BaseModel):
    name: Optional[str] = None
    ics_url: Optional[str] = None
    auto_join: Optional[bool] = None
    bot_name: Optional[str] = None
    enabled: Optional[bool] = None

    model_config = {"extra": "forbid"}


async def _save_calendar_connections(user: User, db: AsyncSession,
                                     connections: list[dict]) -> None:
    from sqlalchemy.orm import attributes
    user.data = store_connections(dict(user.data or {}), connections)
    attributes.flag_modified(user, "data")
    db.add(user)
    await db.commit()


@router.get("/user/calendars")
async def list_user_calendars(user: User = Depends(get_current_user)):
    connections = connections_from_data(dict(user.data or {}), user.id)
    return {"calendars": [masked_connection(c) for c in connections]}


@router.post("/user/calendars", status_code=status.HTTP_201_CREATED)
async def create_user_calendar(calendar: CalendarCreate,
                               user: User = Depends(get_current_user_for_update),
                               db: AsyncSession = Depends(get_db)):
    connections = connections_from_data(dict(user.data or {}), user.id,
                                        include_deleted=True)
    if len([c for c in connections if not c.get("deleted")]) >= MAX_CALENDAR_CONNECTIONS:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            detail=f"at most {MAX_CALENDAR_CONNECTIONS} calendars can be connected")
    data = dict(user.data or {})
    created = new_connection(
        name=calendar.name,
        ics_url=calendar.ics_url,
        auto_join=calendar.auto_join,
        bot_name=calendar.bot_name or data.get("calendar_bot_name") or "Vexa",
    )
    connections.append(created)
    await _save_calendar_connections(user, db, connections)
    return masked_connection(created)


@router.patch("/user/calendars/{calendar_id}")
async def update_user_calendar(calendar_id: str, patch: CalendarPatch,
                               user: User = Depends(get_current_user_for_update),
                               db: AsyncSession = Depends(get_db)):
    connections = connections_from_data(dict(user.data or {}), user.id,
                                        include_deleted=True)
    target = next((c for c in connections if c["id"] == calendar_id and not c.get("deleted")), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="calendar not found")
    if patch.name is not None:
        name = patch.name.strip()
        if not name or len(name) > 100:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="invalid name")
        target["name"] = name
    if patch.ics_url is not None:
        target["ics_url"] = validate_ics_url(patch.ics_url)
    if patch.auto_join is not None:
        target["auto_join"] = bool(patch.auto_join)
    if patch.bot_name is not None:
        target["bot_name"] = validate_bot_name(patch.bot_name)
    if patch.enabled is not None:
        target["enabled"] = bool(patch.enabled)
    await _save_calendar_connections(user, db, connections)
    return masked_connection(target)


@router.delete("/user/calendars/{calendar_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user_calendar(calendar_id: str,
                               user: User = Depends(get_current_user_for_update),
                               db: AsyncSession = Depends(get_db)):
    connections = connections_from_data(dict(user.data or {}), user.id,
                                        include_deleted=True)
    target = next((c for c in connections if c["id"] == calendar_id and not c.get("deleted")), None)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="calendar not found")
    target.pop("ics_url", None)
    target["enabled"] = False
    target["deleted"] = True
    await _save_calendar_connections(user, db, connections)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/user/calendar")
async def set_user_calendar(calendar_update: CalendarUpdate,
                            user: User = Depends(get_current_user_for_update),
                            db: AsyncSession = Depends(get_db)):
    """Set/clear the caller's secret ICS feed URL (+ the global auto-join default for
    imported meetings). ``ics_url: null`` disconnects the calendar. The URL is a SECRET
    (Google/Outlook secret-address feeds) — it is stored, never echoed in the clear."""
    data = dict(user.data or {})
    updated_bot_name = None
    if "bot_name" in calendar_update.model_fields_set:
        bot_name = (calendar_update.bot_name or "").strip()
        if not bot_name:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="bot_name is required")
        if len(bot_name) > 100:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                detail="bot_name too long")
        data["calendar_bot_name"] = bot_name
        updated_bot_name = bot_name
        from sqlalchemy.orm import attributes
        user.data = data
        attributes.flag_modified(user, "data")
    connections = connections_from_data(data, user.id, include_deleted=True)
    current = next((c for c in connections if not c.get("deleted")), None)
    if updated_bot_name is not None and current is not None:
        current["bot_name"] = updated_bot_name
    if "ics_url" in calendar_update.model_fields_set:
        url = (calendar_update.ics_url or "").strip()
        if url:
            if current is None:
                current = new_connection(name="Calendar", ics_url=url,
                                         auto_join=calendar_update.auto_join
                                         if calendar_update.auto_join is not None else True,
                                         bot_name=data.get("calendar_bot_name") or "Vexa")
                connections.append(current)
            else:
                url = validate_ics_url(url)
                # This door knows no pause: a NEW address saved onto the person's only connected
                # calendar connects it. The same address, or another calendar already active, keeps
                # the pause as it is.
                others_active = any(c is not current and not c.get("deleted") and c.get("enabled", True)
                                    for c in connections)
                if url != current.get("ics_url") and not others_active:
                    current["enabled"] = True
                current["ics_url"] = url
        else:
            if current is not None:
                current.pop("ics_url", None)
                current["enabled"] = False
                current["deleted"] = True
    if calendar_update.auto_join is not None and current is not None:
        current["auto_join"] = bool(calendar_update.auto_join)
    if "auto_join_block" in calendar_update.model_fields_set:
        data = dict(user.data or {})
        block = validate_auto_join_block(calendar_update.auto_join_block or [])
        if block:
            data["auto_join_block"] = block
        else:
            data.pop("auto_join_block", None)
        from sqlalchemy.orm import attributes
        user.data = data
        attributes.flag_modified(user, "data")
    await _save_calendar_connections(user, db, connections)
    return await get_user_calendar(user)  # the masked read-back shape


@router.get("/user/calendar")
async def get_user_calendar(user: User = Depends(get_current_user)):
    """Read back the caller's calendar config. The ICS URL is a secret — masked to its host
    + last 4 chars, enough to recognize WHICH feed is connected without disclosing it."""
    data = user.data if isinstance(user.data, dict) else {}
    current = next(iter(connections_from_data(data, user.id)), None)
    masked = masked_connection(current) if current else None
    return {
        "ics_url_set": bool(masked and masked["ics_url_set"]),
        "ics_url_masked": masked["ics_url_masked"] if masked else None,
        "auto_join": masked["auto_join"] if masked else True,
        "bot_name": data.get("calendar_bot_name") or "Vexa",
        "auto_join_block": list(data.get("auto_join_block") or []),
    }


# --- internal tier: calendar-sync configs — meeting-api's ICS poller discovers every user
#     with a connected feed over the same X-Internal-Secret edge as /internal/validate. The
#     secret URL crosses ONLY this internal hop (never a user-facing response). With `limit`
#     the answer is one page of that many users in id order, each with all their connections,
#     and `next_cursor` (null on the last page) asks for the next. Without `limit` it is every
#     user at once, as a caller that does not page expects. `user_id` asks for that one user. ---
@router.get("/internal/calendar-configs", include_in_schema=False)
async def list_calendar_configs(
    request: Request, db: AsyncSession = Depends(get_db),
    limit: Optional[int] = Query(default=None, ge=1, le=500),
    cursor: Optional[str] = Query(default=None, max_length=64),
    user_id: Optional[int] = Query(default=None, ge=1, le=2147483647),
):
    check_internal(request)
    from sqlalchemy import or_
    from vexa_identity.person.calendars import (decode_configs_cursor, encode_configs_cursor,
                                                internal_connections)
    query = select(User).where(or_(
        User.data["calendar_ics_url"].astext.isnot(None),
        User.data["calendar_connections"].astext.isnot(None),
    ), User.data[pending_deletion.KEY].astext.is_(None)).order_by(User.id)
    if user_id is not None:
        query = query.where(User.id == user_id)
    if cursor is not None:
        query = query.where(User.id > decode_configs_cursor(cursor))
    if limit is not None:
        query = query.limit(limit + 1)  # one more than asked, to know whether a page follows
    rows = (await db.execute(query)).scalars().all()
    next_cursor = None
    if limit is not None and len(rows) > limit:
        rows = rows[:limit]
        next_cursor = encode_configs_cursor(rows[-1].id)
    configs = []
    for u in rows:
        data = u.data if isinstance(u.data, dict) else {}
        configs.extend(internal_connections(data, u.id))
    return {"configs": configs, "next_cursor": next_cursor}
