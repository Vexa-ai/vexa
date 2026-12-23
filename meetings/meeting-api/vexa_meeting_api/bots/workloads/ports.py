"""The runtime that starts, probes and removes a bot's workload (runtime.v1)."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class RuntimeClient(Protocol):
    """The runtime.v1 spawn hop. ``create_workload`` POSTs a ``WorkloadSpec`` to the kernel's
    ``POST /workloads`` and returns ``{"workloadId": ..., "state": ...}`` (the parent's
    ``_spawn_via_runtime_api`` over ``POST /containers``). Raises ``QuotaExceeded`` on 429."""

    async def create_workload(self, spec: dict) -> dict:
        ...

    async def delete_workload(self, workload_id: str) -> None:
        """Tear down a previously-spawned workload (``DELETE /workloads/{id}`` on the kernel).

        The COMPENSATION for a partial spawn (ROB3) and the reconcile sweeps' orphan-kill. A clean
        return means the kernel CONFIRMED the teardown (workload destroyed). Raises
        ``WorkloadUnknown`` on a 404 — the kernel does not know the workload, so termination is
        UNCONFIRMED: a container may still be live (a recreated runtime that lost its registry).
        Callers must treat that as failure-to-confirm and fail loud, never as "already gone"."""
        ...

    async def get_workload(self, workload_id: str) -> Optional[dict]:
        """The bot LIVENESS probe (``GET /workloads/{id}`` on the kernel). Returns the workload status
        ``{"workloadId": ..., "state": ...}`` while the kernel still tracks it, or ``None`` when the
        workload is GONE (404 — destroyed and reaped from the store). The reconcile sweep keys the
        active-reap on this, NOT on transcript-segment staleness: a quiet-but-live bot keeps a
        ``running`` workload, so it is never reaped on silence alone."""
        ...
