"""A one-use ticket that admits one socket to a session's screen without a key."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.platforms import SESSION_ID
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.bots.bot_accounts.session_watch import NO_SUCH_SESSION, owned_session, refresh_session

#: A ticket longer than this is refused before it is hashed.
MAX_TICKET_CHARS = 128


async def mint_ticket(ports: Ports, rec: dict) -> str:
    """A random ticket for this open session, kept only as its SHA-256 with `{session_id, user_id}`.
    It lives `TICKET_TTL_S` and never past the session's own expiry. Never logged."""
    ticket = records.new_token()
    ttl = min(records.TICKET_TTL_S, int(rec.get("expires_ts", ports.clock()) - ports.clock()))
    if ttl < 1:
        raise BotAccountRefused(404, NO_SUCH_SESSION)
    await ports.store.put_ticket(records.token_hash(ticket), {"session_id": rec["session_id"],
                                                       "user_id": int(rec["user_id"])}, ttl_s=ttl)
    return ticket


async def ticket_for(ports: Ports, user_id: int, session_id: str) -> dict:
    """A fresh ticket for the owner's own open session: a reconnect, a reload."""
    rec = await owned_session(ports, user_id, session_id)
    if rec.get("status") not in records.OPEN_STATUSES:
        raise BotAccountRefused(404, NO_SUCH_SESSION)
    return {"session_id": session_id, "view_ticket": await mint_ticket(ports, rec),
            "vnc_password": rec.get("vnc_password"), "expires_at": rec.get("expires_at")}


async def take_ticket(ports: Ports, session_id: str, ticket: str) -> Optional[dict]:
    """The open session a ticket admits, or None. The ticket is used up whatever the answer; the
    person is the ticket record's, never a header's; the session must be the one in the path."""
    if not ticket or not SESSION_ID.match(session_id or "") or len(ticket) > MAX_TICKET_CHARS:
        return None
    got = await ports.store.take_ticket(records.token_hash(ticket))
    if not got or got.get("session_id") != session_id:
        return None
    rec = await ports.store.load("session", session_id)
    if rec is None or int(rec.get("user_id") or -1) != int(got.get("user_id") or -2):
        return None
    rec = await refresh_session(ports, rec)
    return rec if rec.get("status") in records.OPEN_STATUSES else None
