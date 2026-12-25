"""ASGI passthrough for the MCP streamable-HTTP mount (#921).

``fastapi-mcp`` 0.4.x's ``FastApiHttpSessionManager.handle_fastapi_request`` captures
the upstream ASGI ``send`` into an in-memory buffer and only returns a FastAPI
``Response`` after ``handle_request`` completes. That works for short JSON answers
(initialize, sessionless 400) but deadlocks a sessioned ``GET /mcp``: the MCP SDK
builds an open ``EventSourceResponse`` that never finishes, so headers never leave
the buffer — uvicorn never sees ``http.response.start``, and sse-starlette's keep-alive
ping never fires.

Fix at the point of introduction: relay the real ASGI ``send`` so the stream can
start immediately. We keep ``FastApiMCP`` for tool derivation; only the HTTP
request adapter is replaced.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi_mcp.transport.http import FastApiHttpSessionManager
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.types import Receive, Scope, Send

from .tool_errors import require_library_seam

logger = logging.getLogger(__name__)

#: How long a request waits for the session manager to run before it is told to try again.
MANAGER_START_S = 10.0


class _ASGIPassthroughResponse(Response):
    """A Response whose body is the ASGI app itself (not a buffered byte string)."""

    def __init__(self, asgi_call: Any, scope: Scope, receive: Receive) -> None:
        # status/headers are owned by the upstream ASGI callable — placeholders only.
        super().__init__(content=b"", status_code=200)
        self._asgi_call = asgi_call
        self._scope = scope
        self._receive = receive

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Use Starlette's real ``send`` so ``http.response.start`` reaches the server.
        await self._asgi_call(self._scope, self._receive, send)


async def _manager_running(transport: FastApiHttpSessionManager) -> bool:
    """Start the session manager and wait until it takes requests. The library starts it on the first
    request, marks it started before it runs and waits a fixed 0.1 s, so on its own the first requests of a
    busy process, or two that arrive together, are answered 500 ("Task group is not initialized")."""
    await transport._ensure_session_manager_started()
    deadline = time.monotonic() + MANAGER_START_S
    while transport._session_manager._task_group is None:
        if transport._manager_task is None or transport._manager_task.done() or time.monotonic() > deadline:
            return False
        await asyncio.sleep(0.01)
    return True


async def handle_fastapi_request_streaming(
    transport: FastApiHttpSessionManager, request: Request
) -> Response:
    """Drop-in replacement for ``FastApiHttpSessionManager.handle_fastapi_request``."""
    if not await _manager_running(transport):
        raise HTTPException(status_code=503, detail="The MCP service is starting; try again",
                            headers={"Retry-After": "2"})

    logger.debug("Handling MCP streamable-HTTP (ASGI passthrough): %s %s",
                 request.method, request.url.path)
    return _ASGIPassthroughResponse(
        transport._session_manager.handle_request,
        request.scope,
        request.receive,
    )


#: What this service reads or replaces on fastapi-mcp's HTTP transport.
TRANSPORT_SEAMS = ("handle_fastapi_request", "_ensure_session_manager_started", "_session_manager", "_manager_task",
                   "mcp_server")


def install_streaming_http_transport(mcp: Any) -> None:
    """Patch the mounted FastApiMCP HTTP transport so sessioned GET SSE can start (#921)."""
    http_transport = getattr(mcp, "_http_transport", None)
    if http_transport is None:
        raise RuntimeError("FastApiMCP has no _http_transport — call mount_http() first")
    # Setting an attribute the library no longer calls would succeed and change nothing: sessioned
    # GET /mcp would hang again with no error. Refuse to start instead.
    for seam in TRANSPORT_SEAMS:
        require_library_seam(http_transport, seam,
                             "this service replaces the request handler so a sessioned GET /mcp can stream")
    # The session manager is made on the first request; one made here, never run, shows that the SDK
    # still names the task group that tells a running manager.
    require_library_seam(StreamableHTTPSessionManager(app=http_transport.mcp_server), "_task_group",
                         "this service waits for the session manager to run before it hands it a request")

    async def _handle(request: Request) -> Response:
        return await handle_fastapi_request_streaming(http_transport, request)

    http_transport.handle_fastapi_request = _handle  # type: ignore[method-assign]
