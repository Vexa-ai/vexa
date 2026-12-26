"""The ``/mcp`` front door: an MCP client uses the same door and the same key as every other client.

The transport is one endpoint with two lifetimes. A POST is a message: short, forwarded buffered. The GET is
the server's event stream: it sends its headers and then idles until there is something to push, so it is
relayed; a buffered forward would time out on a healthy, silent stream.
"""
from __future__ import annotations

from typing import Optional

from fastapi import FastAPI, Request

from vexa_gateway.forward import Forwarder
from vexa_gateway.routing.paths import tail_path

MESSAGE_METHODS = ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

#: A message carries one tool call, which waits up to 35 s for its own forward through this gateway
#: (vexa_mcp.register.TOOL_TIMEOUT_S). This hop outlasts it, so the inner hop that was slow is the one named.
MCP_MESSAGE_TIMEOUT_S = 40.0


def register(app: FastAPI, forwarder: Forwarder, mcp_url: str) -> None:
    """Register the ``/mcp`` rows. Their manifest admits a worker's delegation token on each of them."""
    base = mcp_url.rstrip("/")

    @app.get("/mcp")
    async def mcp_stream(request: Request):
        return await forwarder.relay("GET", f"{base}/mcp", request, api_key=mcp_key(request))

    @app.get("/mcp/{path:path}")
    async def mcp_stream_path(path: str, request: Request):
        tail, refusal = tail_path(path, request)
        if refusal is not None:
            return refusal
        return await forwarder.relay("GET", f"{base}/mcp/{tail}", request, api_key=mcp_key(request))

    @app.api_route("/mcp", methods=MESSAGE_METHODS)
    async def mcp_message(request: Request):
        return await forwarder.buffered(request.method, f"{base}/mcp", request, api_key=mcp_key(request),
                                       timeout=MCP_MESSAGE_TIMEOUT_S)

    @app.api_route("/mcp/{path:path}", methods=MESSAGE_METHODS)
    async def mcp_message_path(path: str, request: Request):
        tail, refusal = tail_path(path, request)
        if refusal is not None:
            return refusal
        return await forwarder.buffered(request.method, f"{base}/mcp/{tail}", request, api_key=mcp_key(request),
                                       timeout=MCP_MESSAGE_TIMEOUT_S)


def mcp_key(request: Request) -> Optional[str]:
    """The caller's key, from whichever header the MCP client used.

    MCP clients send ``Authorization: Bearer <key>``. ``x-api-key`` wins when both are present; an
    ``Authorization`` value with no scheme is the key itself.
    """
    key = (request.headers.get("x-api-key") or "").strip()
    if key:
        return key
    authorization = (request.headers.get("authorization") or "").strip()
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer":
        return token.strip() or None
    return authorization or None
