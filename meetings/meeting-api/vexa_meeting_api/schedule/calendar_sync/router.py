"""A person syncs their calendars now, and reads how the last sync went."""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Header

from vexa_meeting_api.doors.inbound.caller import resolve_user_id


def build_router(calendar_sync_now: Optional[Callable], calendar_sync_status: Optional[Callable], *, log_event: Callable[..., dict]) -> APIRouter:
    """The routes; without a calendar service they answer as before a first sync."""
    router = APIRouter()

    # ── calendar sync, user-facing: immediate feedback for the "Connect your calendar" panel.
    #    GET  → the last sweep's stamp {last_sync, last_error, counts?} (or {} before any run).
    #    POST → run THIS user's fetch→parse→sync NOW and return the fresh stamp — pasting a feed
    #    answers in seconds ("imported N" / the actual failure), not "wait for the next tick".
    #    Both 503 when the composition root didn't wire the edges (standalone/test app). ──────────
    @router.get("/user/calendar/sync")
    async def calendar_sync_state(x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if calendar_sync_status is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await calendar_sync_status(user_id)
        return stamp or {}

    async def _calendar_sync(user_id: int, *calendar_id: str):
        """Sync now, or 503 when identity cannot say which feeds are connected: that is not the 404
        of a person with no feed."""
        from vexa_meeting_api.schedule.calendar_sync import CalendarConfigsUnavailable
        try:
            return await calendar_sync_now(user_id, *calendar_id)
        except CalendarConfigsUnavailable as exc:
            log_event("calendar_configs_unavailable", audience="system", level="warning",
                      span="calendar.sync", fields={"reason": exc.reason})
            raise HTTPException(status_code=503, headers={"Retry-After": "5"},
                                detail="calendar configuration is temporarily unavailable") from None

    @router.post("/user/calendar/sync")
    async def calendar_sync_run(x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if calendar_sync_now is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await _calendar_sync(user_id)
        if stamp is None:
            raise HTTPException(status_code=404, detail="no calendar feed connected")
        return stamp

    @router.get("/user/calendars/{calendar_id}/sync")
    async def calendar_connection_sync_state(calendar_id: str,
                                             x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if calendar_sync_status is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await calendar_sync_status(user_id, calendar_id)
        return stamp or {}

    @router.post("/user/calendars/{calendar_id}/sync")
    async def calendar_connection_sync_run(calendar_id: str,
                                           x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if calendar_sync_now is None:
            raise HTTPException(status_code=503, detail="calendar sync is not available")
        stamp = await _calendar_sync(user_id, calendar_id)
        if stamp is None:
            raise HTTPException(status_code=404, detail="calendar not found")
        return stamp

    return router
