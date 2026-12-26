"""Why a child was not started."""
from __future__ import annotations


class IsolationRefused(RuntimeError):
    """Isolation cannot be applied to this child, so the child must not start."""
