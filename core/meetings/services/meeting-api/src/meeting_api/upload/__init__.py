"""upload — a recording uploaded as a meeting (``POST /meetings/upload``).

Front door (P6): import from here, never a deep module path.
"""
from __future__ import annotations

from .router import build_router

__all__ = ["build_router"]
