"""Watch and close an open sign-in session: its status follows the workload's."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.browser_admission import release_browser
from vexa_meeting_api.bots.bot_accounts.browser_workload import VNC_PORT, stop_browser
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.platforms import SESSION_ID
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event

NO_SUCH_SESSION = "no such browser session"
#: What the person who opened a session reads of it. The screen's password rides here, to them only.
SESSION_VIEW_FIELDS = ("session_id", "status", "platform", "owner", "account_id", "detail",
                       "expires_at", "vnc_password")


async def owned_session(ports: Ports, user_id: int, session_id: str, *, refresh: bool = True) -> dict:
    """The caller's session record, refreshed. Anybody else's is 404, as one that does not exist."""
    rec = await ports.store.load("session", session_id) if SESSION_ID.match(session_id or "") else None
    if rec is None or int(rec.get("user_id") or -1) != int(user_id):
        raise BotAccountRefused(404, NO_SUCH_SESSION)
    return await refresh_session(ports, rec) if refresh else rec


def session_view(rec: dict) -> dict:
    return {k: rec.get(k) for k in SESSION_VIEW_FIELDS}


async def close_session(ports: Ports, user_id: int, session_id: str) -> dict:
    """Stop the workload and close the session: `{session_id, status: "closed"}`. Logs `browser_session_closed`."""
    rec = await owned_session(ports, user_id, session_id, refresh=False)
    if rec.get("status") in records.OPEN_STATUSES:
        await stop_browser(ports, rec.get("workload_id"), why="closed")
        await finish_session(ports, rec, "closed", "closed by its owner")
    log_event("browser_session_closed", audience="user", span="bot_accounts", user_id=user_id,
              fields={"session_id": session_id})
    return {"session_id": session_id, "status": "closed"}


async def refresh_session(ports: Ports, rec: dict) -> dict:
    """Move an open session to what its workload shows now:
    past its expiry: stop the workload, `closed`;
    workload stopped or destroyed: `failed`;
    `starting`, workload running and its screen answering: `ready`.
    A runtime that cannot answer is not a verdict: the status stays."""
    status = rec.get("status")
    if status not in records.OPEN_STATUSES:
        return rec
    if rec.get("expires_ts", 0) <= ports.clock():
        await stop_browser(ports, rec.get("workload_id"), why="expired")
        return await finish_session(ports, rec, "closed", "the browser session expired")
    try:
        w = await ports.runtime.get_workload(rec["workload_id"])
    except Exception:  # noqa: BLE001 — unknown is not a verdict; keep the status
        return rec
    state = (w or {}).get("state")
    if state in ("stopped", "destroyed"):
        return await finish_session(ports, rec, "failed", "the browser workload stopped before the sign-in was saved")
    if status == "starting" and state == "running":
        if await ports.upstream.probe(f"http://{rec['host']}:{VNC_PORT}/"):
            rec["status"] = "ready"
            await save_session(ports, rec)
    return rec


async def finish_session(ports: Ports, rec: dict, status: str, detail: Optional[str]) -> dict:
    """Write the session's last status and give its place back."""
    rec.update(status=status, detail=detail)
    await save_session(ports, rec)
    await release_browser(ports, rec["user_id"], "session", rec["session_id"])
    return rec


async def save_session(ports: Ports, rec: dict) -> None:
    """Store the record for what is left of its life plus the reaper's margin."""
    ttl = max(1, int(rec.get("expires_ts", ports.clock()) - ports.clock()) + records.RECORD_MARGIN_S)
    await ports.store.save("session", rec["session_id"], rec, ttl_s=ttl)
