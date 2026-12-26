"""How long a workload has to end by itself after it is asked to (`RUNTIME_STOP_GRACE_SEC`)."""
from __future__ import annotations

from vexa_runtime.service.declared_settings import check as settings


def stop_grace_sec() -> int:
    """The seconds between SIGTERM and SIGKILL, for Docker and Kubernetes alike; 30 when unset, never less
    than 1. A live meeting bot needs them to leave the meeting, flush its recording and send its last
    lifecycle callback, which its own watchdog bounds at 28 s, or 2 s under this grace when the bot is given it."""
    return max(1, int(settings.number("RUNTIME_STOP_GRACE_SEC", 30.0)))
