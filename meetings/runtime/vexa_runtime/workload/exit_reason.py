"""Why a workload that ended by itself ended."""
from __future__ import annotations

from typing import Optional

from vexa_runtime.spec.shapes import StopReason


def exit_reason(code: Optional[int], oom: bool) -> StopReason:
    if oom:
        return StopReason.oom
    return StopReason.completed if code == 0 else StopReason.failed
