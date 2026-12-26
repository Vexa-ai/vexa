"""The sockets a self-hosted Jitsi server opens (meeting-api ``platforms/jitsi_bridge``), relayed as they are.

The caller is a server with a secret of its own, not a person with a key, so the edge admits nobody here: meeting-api
proves the secret. The edge passes on that one header and the two query values the door reads, and nothing else a
caller sent, so no socket can name a person. A caller without a bearer secret is refused before anything is dialled.
"""
from __future__ import annotations

import asyncio
import os
import re
from urllib.parse import urlencode

from fastapi import WebSocket
from starlette.exceptions import WebSocketException

from vexa_gateway.declared_settings import env_truthy
from vexa_gateway.forward.voice_relay import SocketDialer, _pump
from vexa_gateway.logs import TRACE_HEADER, get_trace_id, log_event

_SERVER = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_QUERY = ("room", "meeting")
MAX_SECRET_CHARS = 512
MAX_QUERY_CHARS = 2048


async def run_jitsi_relay(ws: WebSocket, server_id: str, door: str, *, dialer: SocketDialer,
                          upstream_base: str) -> None:
    """Relay one socket a declared Jitsi server opens to the Meeting API, which checks the server's secret."""
    if env_truthy(os.getenv("GUARD_WS_ENABLED")):
        from vexa_gateway.admission.address_guard import guard_ws  # noqa: PLC0415 - only the service has its library
        try:
            await guard_ws(ws)
        except WebSocketException as refused:
            return await ws.close(code=refused.code)
    query = {name: ws.query_params[name] for name in _QUERY if name in ws.query_params}
    ws.scope["query_string"] = b""      # the server's own access line would write the room's name down
    await ws.accept()
    secret = ws.headers.get("authorization") or ""
    if not (_SERVER.fullmatch(server_id) and secret.lower().startswith("bearer ") and len(secret) <= MAX_SECRET_CHARS
            and sum(map(len, query.values())) <= MAX_QUERY_CHARS):
        return await ws.close(code=4401)
    base = upstream_base.rstrip("/").replace("http://", "ws://", 1).replace("https://", "wss://", 1)
    url = f"{base}/jitsi-bridge/{server_id}/{door}?{urlencode(query)}"
    try:
        async with dialer.connect(url, {"authorization": secret, TRACE_HEADER: get_trace_id() or ""}) as upstream:
            await _pump(ws, upstream)
    except (OSError, asyncio.TimeoutError) as error:
        log_event("jitsi_bridge_upstream_unreachable", audience="system", level="error", span="jitsi-bridge",
                  fields={"error": type(error).__name__, "status": getattr(error, "status", None)})
        try:
            await ws.close(code=4502)
        except Exception:  # noqa: BLE001 - the caller may already be gone
            pass
