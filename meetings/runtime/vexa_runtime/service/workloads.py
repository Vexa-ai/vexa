"""The workload routes: a spec in, a status out. Each failure of the lifecycle has one HTTP answer.

    StartFailed    502   the backend could not start it; the status already says start_failed
    QuotaExceeded  429
    ValueError     400   the spec names an unknown profile or a malformed hint
    KeyError       404   "unknown workload"
"""
from __future__ import annotations

import time
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel

from vexa_runtime.service import metrics
from vexa_runtime.service.logs import log_event
from vexa_runtime.spec.shapes import StopReason, WorkloadSpec, WorkloadStatus
from vexa_runtime.workload.errors import QuotaExceeded, StartFailed
from vexa_runtime.workload.runtime import Runtime


class StopBody(BaseModel):
    """Why a caller stops a workload."""
    reason: Optional[StopReason] = None


class Handlers:
    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime

    def create(self, spec: WorkloadSpec):
        """Logs `workload_spawned`, `workload_spawn_failed` or `workload_quota_exceeded`, and counts the
        outcome. `workload_spawned` is logged only for a workload that did start; a create of a workload
        that is already starting or running is counted as `touched`."""
        labels = self._metric_labels(spec)
        began = time.monotonic()
        try:
            status, touched = self.runtime.create_or_touch(spec)
        except StartFailed as e:
            _log("workload_spawn_failed", spec, audience="system", level="error", error=str(e))
            metrics.workload_started(*labels, "start_failed")
            raise HTTPException(status_code=502, detail=str(e))
        except QuotaExceeded as e:
            metrics.workload_started(*labels, "quota_refused")
            _log("workload_quota_exceeded", spec, audience="user", level="warning", error=str(e))
            raise HTTPException(status_code=429, detail=str(e))
        except ValueError as e:
            metrics.workload_started(*labels, "invalid")
            raise HTTPException(status_code=400, detail=str(e))
        if touched:
            metrics.workload_started(*labels, "touched")
            return _answer(status)
        metrics.workload_started(*labels, "started", time.monotonic() - began)
        _log("workload_spawned", spec, audience="system")
        return _answer(status)

    def list_workloads(self):
        return [_answer(s) for s in self.runtime.list()]

    def get(self, workload_id: str):
        try:
            return _answer(self.runtime.get(workload_id))
        except KeyError:
            raise _unknown()

    def stop(self, workload_id: str, body: StopBody = StopBody()):
        """The body may give the reason; `stopped` when it gives none."""
        try:
            return _answer(self.runtime.stop(workload_id, body.reason or StopReason.stopped))
        except KeyError:
            raise _unknown()

    def destroy(self, workload_id: str):
        """May take seconds: a removal that races another one waits until the container is gone, at most
        `RUNTIME_RECLAIM_CONFIRM_SEC`. It holds a thread meanwhile, never the event loop."""
        try:
            return _answer(self.runtime.destroy(workload_id))
        except KeyError:
            raise _unknown()

    def _metric_labels(self, spec: WorkloadSpec) -> tuple:
        try:
            return metrics.labels_for(spec.profile, spec.resourceClass, self.runtime.profiles.names())
        except Exception:  # noqa: BLE001 — a metric never fails a create
            return ("other", "default")


def _answer(status: WorkloadStatus) -> dict:
    return status.model_dump(exclude_none=True)


def _unknown() -> HTTPException:
    return HTTPException(status_code=404, detail="unknown workload")


def _log(event: str, spec: WorkloadSpec, **said) -> None:
    error = said.pop("error", None)
    fields = {"workload_id": spec.workloadId, "profile": spec.profile}
    log_event(event, span="workloads.create", fields=fields if error is None else {**fields, "error": error}, **said)
