"""The streaming patch refuses to start when the library no longer has a seam it replaces or calls.

Setting `handle_fastapi_request` on a transport whose library calls something else would succeed and
change nothing, and a sessioned GET /mcp would hang with no error, so each seam is checked at start-up."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi_mcp import FastApiMCP

from vexa_mcp.streamable_http import install_streaming_http_transport

SEAMS = ("handle_fastapi_request", "_ensure_session_manager_started", "_session_manager")


def _mounted() -> FastApiMCP:
    app = FastAPI()
    mcp = FastApiMCP(app)
    mcp.mount_http()
    return mcp


class _Without:
    """A transport that lacks one attribute of the real one and has all its others."""

    def __init__(self, real, missing: str) -> None:
        self._real, self._missing = real, missing

    def __getattr__(self, name: str):
        if name == self._missing:
            raise AttributeError(name)
        return getattr(self._real, name)


def test_the_real_transport_carries_every_seam():
    install_streaming_http_transport(_mounted())


def test_a_missing_seam_refuses_to_start_and_names_it():
    for seam in SEAMS:
        mcp = _mounted()
        mcp._http_transport = _Without(mcp._http_transport, seam)
        try:
            install_streaming_http_transport(mcp)
        except RuntimeError as exc:
            assert seam in str(exc), exc
        else:
            raise AssertionError(f"started without {seam}")
