"""RuntimeClient, the stand-in side: it records what it was asked and answers as a runtime would."""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.workloads.errors import QuotaExceeded, SpawnFailed, WorkloadUnknown


class FakeRuntimeClient:
    """A ``RuntimeClient`` that records the spec and returns a synthetic ``workloadId``."""

    def __init__(self, *, quota_exceeded: bool = False, fail: bool = False,
                 dead_on_arrival: bool = False,
                 workloads: Optional[dict[str, dict]] = None):
        self._quota_exceeded = quota_exceeded
        self._fail = fail
        # dead_on_arrival models a kernel that (against #718 C1) still answers 201 but with a workload
        # that never started (state=stopped/start_failed). The HTTP adapter's body-state check (C2)
        # must catch it, so the FAKE returns that shape verbatim rather than raising — the belt of the
        # belt-and-suspenders defense the adapter owns.
        self._dead_on_arrival = dead_on_arrival
        self.specs: list[dict] = []  # every spawned spec, for assertions
        self.deleted: list[str] = []  # workload ids torn down (ROB3 compensation), for assertions
        # Liveness map for the reconcile sweep: workload_id -> status dict ({"state": ...}). A workload
        # ABSENT from this map is treated as GONE (404 → None) by ``get_workload``. ``None`` defaults to
        # "every workload is alive and running" (back-compat for tests that don't care about liveness).
        self._workloads: Optional[dict[str, dict]] = workloads

    async def create_workload(self, spec: dict) -> dict[str, Any]:
        self.specs.append(spec)
        if self._quota_exceeded:
            raise QuotaExceeded("owner quota exceeded")
        if self._fail:
            raise SpawnFailed()
        if self._dead_on_arrival:
            return {"workloadId": spec["workloadId"], "state": "stopped", "stopReason": "start_failed"}
        return {"workloadId": spec["workloadId"], "state": "starting"}

    async def delete_workload(self, workload_id: str) -> None:
        # Mirrors the HTTP adapter: an id the kernel doesn't track raises WorkloadUnknown (404).
        # Absence is NOT evidence the underlying workload stopped; every caller must preserve that
        # distinction until it has a positive destroyed/teardown observation.
        if self._workloads is not None and workload_id not in self._workloads:
            raise WorkloadUnknown(workload_id)
        # Record the teardown so the partial-spawn test asserts the orphaned workload was torn down.
        self.deleted.append(workload_id)
        if self._workloads is not None:
            self._workloads.pop(workload_id, None)

    async def get_workload(self, workload_id: str) -> Optional[dict[str, Any]]:
        # Default (no map injected): every workload reports alive+running, so liveness gating defers to
        # the time window only when there is NO container id. A test exercising the liveness gate injects
        # ``workloads={...}`` — a workload absent from the map is GONE (None), present is alive.
        if self._workloads is None:
            return {"workloadId": workload_id, "state": "running"}
        return self._workloads.get(workload_id)
