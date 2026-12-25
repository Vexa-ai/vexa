"""The screen of an open sign-in session, relayed to the person who opened it: page files and the stream."""
from __future__ import annotations

import re
from typing import Optional

import anyio
from fastapi import WebSocket

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.browser_workload import VNC_PORT
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.ports import Ports, UpstreamSocket
from vexa_meeting_api.bots.bot_accounts.session_watch import NO_SUCH_SESSION, owned_session, refresh_session
from vexa_meeting_api.bots.bot_accounts.view_ticket import take_ticket
from vexa_meeting_api.machinery.infra.logs import log_event

#: The header the gateway forwards a view ticket in; never logged.
VIEW_TICKET_HEADER = "x-vexa-view-ticket"
#: The web client's own directories; a file outside them or the top level is never forwarded.
VIEW_DIRS = ("app", "core", "vendor", "include", "utils")
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_TOP_LEVEL = re.compile(r"^[A-Za-z0-9_-]+\.(html|json|ico|png|svg)$")

#: Socket close codes: no identity, not this person's open session, the workload not answering.
CLOSE_NO_IDENTITY = 4401
CLOSE_NO_SESSION = 4404
CLOSE_UPSTREAM_FAILED = 1011


def view_path_refusal(path: str) -> Optional[str]:
    """Why the view will not forward `path`, or None. A relative path of plain segments (no `..`,
    `.`, empty segment, backslash, `%`, query or control character): a top-level page or a file under
    `VIEW_DIRS`."""
    if not isinstance(path, str) or not path:
        return "names no file"
    if len(path) > 512:
        return "is too long"
    if path.startswith("/") or "\\" in path or "%" in path or "?" in path or "#" in path:
        return "is not a plain relative path"
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "has an empty, '.' or '..' segment"
    if not all(_SEGMENT.match(p) for p in parts):
        return "has a segment outside [A-Za-z0-9._-]"
    if len(parts) == 1:
        return None if _TOP_LEVEL.match(parts[0]) else "is not a noVNC page"
    return None if parts[0] in VIEW_DIRS else "is outside the noVNC client's directories"


async def view_file(ports: Ports, rec: dict, path: str) -> tuple[str, bytes]:
    """One file of the session's screen client as `(content_type, body)`, from the record as it is
    stored: a page load asks the runtime nothing while the workload answers. 404 for a session that is not
    open or past its expiry, a refused path or a missing file; when the workload does not answer, the session
    is refreshed once: 404 when that ends it, else 503. 502 for any other answer."""
    if rec.get("status") not in records.OPEN_STATUSES or rec.get("expires_ts", 0) <= ports.clock():
        raise BotAccountRefused(404, NO_SUCH_SESSION)
    why = view_path_refusal(path)
    if why is not None:
        raise BotAccountRefused(404, f"the path {why}")
    try:
        status, ctype, body = await ports.upstream.fetch(f"http://{rec['host']}:{VNC_PORT}/{path}")
    except Exception:  # noqa: BLE001 — the workload not answering yet, or gone
        if (await refresh_session(ports, rec)).get("status") not in records.OPEN_STATUSES:
            raise BotAccountRefused(404, NO_SUCH_SESSION) from None
        raise BotAccountRefused(503, "the browser session is not answering yet") from None
    if status == 404:
        raise BotAccountRefused(404, "no such file")
    if status != 200:
        raise BotAccountRefused(502, "the browser session answered unusably")
    return ctype, body


async def relay_screen(ports: Ports, websocket: WebSocket, session_id: str) -> None:
    """Carry the screen's stream between the person's socket and the workload until either side ends."""
    rec = await _admitted_session(ports, websocket, session_id)
    if rec is None:
        return
    upstream = await _connect(ports, websocket, rec)
    if upstream is None:
        return
    await _pump_both_ways(websocket, upstream)


async def _admitted_session(ports: Ports, websocket: WebSocket, session_id: str) -> Optional[dict]:
    """The open session this socket may watch, else the socket is closed and None returned.
    With a ticket, the person is the ticket's alone and identity headers are ignored; without one,
    the person is the signed identity's `x-user-id`."""
    ticket = websocket.headers.get(VIEW_TICKET_HEADER)
    if ticket is not None:
        rec = await take_ticket(ports, session_id, ticket)
    else:
        try:
            user_id = int(websocket.headers.get("x-user-id") or "")
        except ValueError:
            await websocket.close(code=CLOSE_NO_IDENTITY)
            return None
        try:
            rec = await owned_session(ports, user_id, session_id)
        except BotAccountRefused:
            rec = None
    if rec is None or rec.get("status") not in records.OPEN_STATUSES:
        await websocket.close(code=CLOSE_NO_SESSION)
        return None
    return rec


async def _connect(ports: Ports, websocket: WebSocket, rec: dict) -> Optional[UpstreamSocket]:
    """Open the workload's stream, offering `binary` only when the person's socket did, then accept
    the person's socket. Logs `browser_session_relay_failed`."""
    offered = list(websocket.scope.get("subprotocols") or [])
    want = ["binary"] if "binary" in offered else []
    try:
        upstream, agreed = await ports.upstream.connect(
            f"ws://{rec['host']}:{VNC_PORT}/websockify", subprotocols=want)
    except Exception as e:  # noqa: BLE001 — the workload not answering yet
        log_event("browser_session_relay_failed", audience="system", level="warning", span="bot_accounts",
                  fields={"session_id": rec["session_id"], "error": type(e).__name__})
        await websocket.close(code=CLOSE_UPSTREAM_FAILED)
        return None
    await websocket.accept(subprotocol=agreed if agreed in offered else None)
    return upstream


async def _pump_both_ways(websocket: WebSocket, upstream: UpstreamSocket) -> None:
    """Either direction ending ends both; both sockets are closed even when the task is cancelled."""
    async def downstream_to_upstream():
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                return
            data = msg.get("bytes")
            if data is None and msg.get("text") is not None:
                data = msg["text"]
            if data is not None:
                await upstream.send(data)

    async def upstream_to_downstream():
        while True:
            data = await upstream.recv()
            if isinstance(data, (bytes, bytearray)):
                await websocket.send_bytes(bytes(data))
            else:
                await websocket.send_text(str(data))

    try:
        async with anyio.create_task_group() as tg:
            async def pump(direction):
                try:
                    await direction()
                except Exception:  # noqa: BLE001 — a closed side is the end of the relay
                    pass
                tg.cancel_scope.cancel()

            tg.start_soon(pump, downstream_to_upstream)
            tg.start_soon(pump, upstream_to_downstream)
    finally:
        with anyio.CancelScope(shield=True):
            await upstream.close()
            try:
                await websocket.close()
            except Exception:  # noqa: BLE001 — already closed by the client
                pass
