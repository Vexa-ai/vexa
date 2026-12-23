"""The schedule routes. Without Redis there is no scheduler, and every one of them answers 503
"scheduler not wired".
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

from vexa_runtime.scheduler import Scheduler


class Handlers:
    def __init__(self, scheduler: Optional[Scheduler]) -> None:
        self._scheduler = scheduler

    @property
    def scheduler(self) -> Scheduler:
        if self._scheduler is None:
            raise HTTPException(status_code=503, detail="scheduler not wired")
        return self._scheduler

    def schedule_job(self, spec: dict):
        """Register a schedule.v1 job (one-shot ``execute_at`` or re-arming ``cron``). The job's
        ``request`` is the HTTP call fired when due. 400 when it has no url or no time."""
        try:
            return self.scheduler.schedule(spec)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    def list_jobs(self, status: Optional[str] = None, limit: int = 50):
        return self.scheduler.list(status=status, limit=limit)

    def cancel_job(self, job_id: str):
        cancelled = self.scheduler.cancel(job_id)
        if cancelled is None:
            raise HTTPException(status_code=404, detail="unknown job")
        return cancelled
