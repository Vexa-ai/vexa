"""How long a workload has to end by itself after it is asked to (`RUNTIME_STOP_GRACE_SEC`)."""
from __future__ import annotations

from vexa_runtime.service.declared_settings import check as settings


def stop_grace_sec() -> int:
    """Graceful-delete window (SIGTERM → SIGKILL). Same env knob as the Docker backend
    (RUNTIME_STOP_GRACE_SEC, default 30) so a live meeting bot can honour SIGTERM — leave the
    meeting, flush, POST its terminal callback (<25s by its own watchdog) — before the kubelet
    SIGKILLs it."""
    return max(1, int(settings.number("RUNTIME_STOP_GRACE_SEC", 30.0)))
