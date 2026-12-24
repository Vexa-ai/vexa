"""A streamed answer closes its upstream stream however it ends.

A client that leaves before the first piece is sent ends the answer before its body is read, so the upstream
stream must be closed by the answer itself, not by reading the body to its end.
"""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

from vexa_gateway.forward.http import _Opened


class _Upstream:
    status_code = 200
    headers = {"content-type": "text/event-stream"}

    async def aiter_bytes(self):
        yield b"data: one\n\n"


async def _closed_after_answer(*, client_gone: bool) -> list:
    """Open an upstream, serve its answer, and say right then whether the upstream was closed."""
    closed: list = []

    @asynccontextmanager
    async def upstream():
        try:
            yield _Upstream()
        finally:
            closed.append(True)

    stack = AsyncExitStack()
    response = _Opened(await stack.enter_async_context(upstream()), stack).relayed("application/json", ())

    async def receive():
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message):
        if client_gone:
            raise OSError("client went away")

    scope = {"type": "http", "asgi": {"spec_version": "2.4"}}
    try:
        await response(scope, receive, send)
    except Exception:  # noqa: BLE001 — the server's answer to a client that left is not under test
        pass
    return list(closed)


def test_a_client_that_leaves_before_the_first_piece_closes_the_upstream():
    assert asyncio.run(_closed_after_answer(client_gone=True)) == [True]


def test_an_answer_sent_to_its_end_closes_the_upstream_once():
    assert asyncio.run(_closed_after_answer(client_gone=False)) == [True]
