"""/health: 200 when the backend and the store answer and the scheduler, when there is one, is
alive; 503 otherwise. Capabilities that are not configured are reported and never change the status.
/live: the same without the backend, for a liveness probe: a Docker daemon or API server that does not
answer is not cured by restarting the runtime.
"""
from __future__ import annotations

from typing import Callable, Optional

from fastapi.responses import JSONResponse

from vexa_runtime.backends.port import ListsWorkloads
from vexa_runtime.scheduler import Scheduler
from vexa_runtime.service.declared_settings import capability_health
from vexa_runtime.workload.runtime import Runtime

HealthCheck = Callable[[], bool]

#: How long the backend's check waits for its whole listing, every call in it: under the probes' own 5 s.
BACKEND_TIMEOUT_S = 3.0


def route(runtime: Runtime, scheduler: Optional[Scheduler], extra: Optional[dict[str, HealthCheck]] = None,
          *, backend: bool = True):
    """The handler: `{"status": "ok" | "degraded", "checks": {...}, "capabilities": {...}}`;
    ``backend=False`` leaves the backend's check out."""
    checks = {**default_checks(runtime, scheduler), **(extra or {})}
    if not backend:
        del checks["backend"]

    def health():
        results = {name: _passes(check) for name, check in checks.items()}
        healthy = all(results.values())
        body = {"status": "ok" if healthy else "degraded", "checks": results,
                "capabilities": capability_health()}
        return JSONResponse(body, status_code=200 if healthy else 503)

    return health


def default_checks(runtime: Runtime, scheduler: Optional[Scheduler]) -> dict[str, HealthCheck]:
    """`backend`: it lists its running workloads (docker, k8s), or has a name (one that cannot list).
    `store`: it lists. `scheduler`: it lists one job."""
    checks: dict[str, HealthCheck] = {
        "backend": lambda: _backend_answers(runtime.backend),
        "store": lambda: runtime.store.list() is not None,
    }
    if scheduler is not None:
        checks["scheduler"] = lambda: scheduler.list(limit=1) is not None   # reads Redis, fires nothing
    return checks


def _backend_answers(backend) -> bool:
    """A Docker daemon or Kubernetes API server that does not answer is a failed check."""
    if isinstance(backend, ListsWorkloads):
        return backend.list_workload_containers(running_only=True, timeout_s=BACKEND_TIMEOUT_S) is not None
    return bool(getattr(backend, "name", None))


def _passes(check: HealthCheck) -> bool:
    """A check that raises is a failed check."""
    try:
        return bool(check())
    except Exception:  # noqa: BLE001
        return False
