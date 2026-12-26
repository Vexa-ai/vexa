"""Close every sign-in session and check past its expiry, and stop its browser."""
from __future__ import annotations

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.browser_workload import stop_browser
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.bots.bot_accounts.session_watch import finish_session


async def reap(ports: Ports) -> int:
    """One pass over the index of open browsers; returns how many were closed. An index entry
    whose record is gone or already finished is only removed."""
    reaped = 0
    for member in await ports.store.expired(ports.clock()):
        kind, _, rid = (member or "").partition(":")
        if kind not in ("session", "check"):
            await ports.store.unindex(member)
            continue
        rec = await ports.store.load(kind, rid)
        if rec is not None and rec.get("status") in (records.OPEN_STATUSES + records.CHECK_OPEN):
            await stop_browser(ports, rec.get("workload_id"), why="expired")
            if kind == "session":
                await finish_session(ports, rec, "closed", "the browser session expired")
            else:
                rec.update(status="closed", detail="the check expired")
                await ports.store.save(kind, rid, rec, ttl_s=records.RECORD_MARGIN_S)
                await ports.store.release_user(rec["user_id"], rid)
            reaped += 1
        await ports.store.unindex(member)
    return reaped
