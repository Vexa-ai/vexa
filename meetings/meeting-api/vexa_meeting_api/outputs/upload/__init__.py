"""upload — a recording uploaded as a meeting (``POST /meetings/upload``)."""
from __future__ import annotations

from vexa_meeting_api.outputs.upload.router import build_router

__all__ = ["build_router"]
