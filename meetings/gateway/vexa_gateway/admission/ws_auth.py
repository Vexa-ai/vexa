"""Where a websocket's key comes from: a header, a subprotocol entry for browsers, or the deprecated
query parameter (ws.v1 § Connect).

A browser's ``WebSocket`` cannot set a header, so it names the key in the subprotocol list:

    new WebSocket("wss://<host>/ws", ["vexa.v1", "vexa.key." + key])

The key then travels in a request header, never in the URL, so no access log, proxy log or browser
history holds it. The answer names ``vexa.v1``, never the key's own entry. A key whose characters
cannot form a subprotocol token uses the ``x-api-key`` header.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple, Optional

#: What a client names to speak ws.v1 with the key in the subprotocol list, and what the edge answers.
SUBPROTOCOL = "vexa.v1"
#: The subprotocol entry that carries the key.
KEY_SUBPROTOCOL_PREFIX = "vexa.key."


class WsCredential(NamedTuple):
    """The key a websocket presented, the subprotocol to accept with, and where the key was found."""
    key: Optional[str]
    #: the subprotocol the edge accepts with (`vexa.v1` when the client offered it), or None
    subprotocol: Optional[str]
    #: "header" | "subprotocol" | "query" (a key in the URL: deprecated) | None
    source: Optional[str]


def offered(scope_subprotocols: Optional[Iterable[str]]) -> list:
    """The subprotocols an upgrade offered, trimmed, empties dropped."""
    return [str(p).strip() for p in (scope_subprotocols or []) if str(p).strip()]


def without_vexa(protocols: Iterable[str]) -> list:
    """The client's subprotocols minus ws.v1's own (what a relay may pass on upstream)."""
    return [p for p in protocols if p != SUBPROTOCOL and not p.startswith(KEY_SUBPROTOCOL_PREFIX)]


async def accept(ws, subprotocol: Optional[str]) -> None:
    """Accept, answering `subprotocol` when there is one."""
    if subprotocol:
        await ws.accept(subprotocol=subprotocol)
    else:
        await ws.accept()


def requested_subprotocols(ws) -> list:
    """The subprotocols this socket's upgrade offered."""
    scope = getattr(ws, "scope", None)
    return offered(scope.get("subprotocols") if isinstance(scope, dict) else None)


def ws_credential(ws) -> WsCredential:
    """The key this socket presented: the x-api-key header first, then a subprotocol entry, then the
    deprecated ``api_key`` query parameter, which ``/ws`` takes until ``removed_forms.COMPAT_REMOVED_IN``
    and whose every use is logged without its value."""
    protocols = requested_subprotocols(ws)
    answer = SUBPROTOCOL if SUBPROTOCOL in protocols else None
    header = ws.headers.get("x-api-key")
    if header:
        return WsCredential(header, answer, "header")
    for p in protocols:
        if p.startswith(KEY_SUBPROTOCOL_PREFIX) and len(p) > len(KEY_SUBPROTOCOL_PREFIX):
            return WsCredential(p[len(KEY_SUBPROTOCOL_PREFIX):], answer, "subprotocol")
    query = ws.query_params.get("api_key")
    if query:
        return WsCredential(query, answer, "query")
    return WsCredential(None, answer, None)
