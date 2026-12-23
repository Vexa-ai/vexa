"""Scheduler: holds jobs and fires the due ones.

schedule  →  a job waits, scored by the time it is due; the same idempotency key returns the same job
tick      →  each due job is dispatched: success records it (a cron job is armed again);
             a failure retries with backoff, and after the last attempt the job is failed
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from vexa_runtime.scheduler.dispatch import Dispatch
from vexa_runtime.scheduler.jobs import DEFAULT_RETRY, JobStore, new_job, next_time
from vexa_runtime.workload.clock import Clock, SystemClock

logger = logging.getLogger("vexa_runtime.scheduler")


class Scheduler:
    """Synchronous, and behind the Clock port, so a test advances time by hand."""

    def __init__(self, redis, dispatch: Dispatch, clock: Optional[Clock] = None) -> None:
        self._jobs = JobStore(redis)
        self._dispatch = dispatch
        self.clock: Clock = clock or SystemClock()

    def schedule(self, spec: dict[str, Any]) -> dict[str, Any]:
        return self._jobs.add(new_job(spec, self.clock.now()))

    def cancel(self, job_id: str) -> Optional[dict[str, Any]]:
        return self._jobs.remove(job_id)

    def get(self, job_id: str) -> Optional[dict[str, Any]]:
        return self._jobs.get(job_id)

    def list(self, status: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._jobs.list(status, limit)

    def recover_orphans(self) -> int:
        """Re-queue jobs that were executing when the process died (run on startup)."""
        return self._jobs.requeue_executing(self.clock.now())

    def tick(self) -> int:
        """Fire every job due at the current Clock time. Returns the count processed."""
        due = self._jobs.due(self.clock.now())
        for raw in due:
            job = self._jobs.take(raw)
            if job is not None:
                self._run(job)
        return len(due)

    def _run(self, job: dict[str, Any]) -> None:
        try:
            job["result"] = self._dispatch(job["request"])
        except Exception as e:  # noqa: BLE001 — whatever stopped the dispatch, the job is tried again
            self._failed(job, e)
            return
        job["completed_at"] = self.clock.now()
        self._jobs.finish(job, "completed")
        self._arm_again(job)

    def _failed(self, job: dict[str, Any], error: Exception) -> None:
        retry = job.setdefault("retry", {})
        attempt = retry.get("attempt", 0) + 1
        max_attempts = retry.get("max_attempts", DEFAULT_RETRY["max_attempts"])
        backoff = retry.get("backoff", DEFAULT_RETRY["backoff"])
        if attempt < max_attempts:
            delay = backoff[min(attempt - 1, len(backoff) - 1)]
            retry["attempt"] = attempt
            self._jobs.give_back(job, self.clock.now() + delay)
            logger.warning("job %s attempt %d/%d failed (%s), retry in %ss",
                           job["job_id"], attempt, max_attempts, error, delay)
            return
        job["error"] = str(error)
        job["failed_at"] = self.clock.now()
        self._jobs.finish(job, "failed")
        logger.error("job %s permanently failed after %d attempts: %s", job["job_id"], max_attempts, error)

    def _arm_again(self, job: dict[str, Any]) -> None:
        """Schedule the next run of a cron job."""
        if job.get("cron"):
            self.schedule({
                "execute_at": next_time(job["cron"], self.clock.now()),
                "request": job["request"],
                "metadata": job.get("metadata", {}),
                "cron": job["cron"],
            })
