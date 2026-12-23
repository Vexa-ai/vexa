"""/health: 200 when the backend and the store answer and the scheduler, when there is one, is
alive; 503 otherwise. Capabilities that are not configured are reported and never change the status.
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi.responses import JSONResponse

from vexa_runtime.scheduler import Scheduler
from vexa_runtime.service.declared_settings import capability_health
from vexa_runtime.workload.runtime import Runtime

HealthCheck = Callable[[], bool]


def route(runtime: Runtime, scheduler: Optional[Scheduler], extra: Optional[dict[str, HealthCheck]] = None):
    """The handler: `{"status": "ok" | "degraded", "checks": {...}, "capabilities": {...}}`."""
    checks = {**default_checks(runtime, scheduler), **(extra or {})}

    def health():
        results = {name: _passes(check) for name, check in checks.items()}
        healthy = all(results.values())
        body = {"status": "ok" if healthy else "degraded", "checks": results,
                "capabilities": capability_health()}
        return JSONResponse(body, status_code=200 if healthy else 503)

    return health


def default_checks(runtime: Runtime, scheduler: Optional[Scheduler]) -> dict[str, HealthCheck]:
    """`backend`: it has a name. `store`: it lists. `scheduler`: it lists one job."""
    checks: dict[str, HealthCheck] = {
        "backend": lambda: bool(getattr(runtime.backend, "name", None)),
        "store": lambda: runtime.store.list() is not None,
    }
    if scheduler is not None:
        checks["scheduler"] = lambda: scheduler.list(limit=1) is not None   # reads Redis, fires nothing
    return checks


def _passes(check: HealthCheck) -> bool:
    """A check that raises is a failed check."""
    try:
        return bool(check())
    except Exception:  # noqa: BLE001
        return False
