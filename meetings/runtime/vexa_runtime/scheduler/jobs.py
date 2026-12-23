"""Where jobs wait: a Redis sorted set scored by due time, a hash of jobs being executed, a
history, and one key per idempotency key. The key names are a wire format.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

from croniter import croniter

logger = logging.getLogger("vexa_runtime.scheduler")

JOBS_KEY = "scheduler:jobs"            # sorted set: score = due time, member = the job's JSON
EXECUTING_KEY = "scheduler:executing"  # hash: job_id → the JSON of a job being executed
HISTORY_KEY = "scheduler:history"      # hash: job_id → the JSON of a completed, failed or cancelled job
IDEMPOTENCY_PREFIX = "scheduler:idem:"
HISTORY_TTL = 86400 * 7

DEFAULT_RETRY = {"max_attempts": 3, "backoff": [30, 120, 300], "attempt": 0}


class JobStore:
    def __init__(self, redis) -> None:
        self._r = redis

    def add(self, job: dict[str, Any]) -> dict[str, Any]:
        """Queue a job at its due time. With an idempotency key already seen, returns the job queued then."""
        idem_key = job.get("idempotency_key")
        if idem_key:
            redis_key = f"{IDEMPOTENCY_PREFIX}{idem_key}"
            existing = self._r.get(redis_key)
            if existing:
                logger.info("duplicate idempotency_key=%s, returning existing job", idem_key)
                return json.loads(_text(existing))
            self._r.set(redis_key, json.dumps(job), ex=HISTORY_TTL)
        self._put(job, job["execute_at"])
        return job

    def due(self, now: float) -> list[str]:
        """The jobs due by `now`, still in the queue, each as the text `take` claims it by."""
        return [_text(raw) for raw in self._r.zrangebyscore(JOBS_KEY, "-inf", now)]

    def take(self, raw: str) -> Optional[dict[str, Any]]:
        """Claim one due job and mark it executing. None when another process has claimed it."""
        job = json.loads(raw)
        if not self._r.zrem(JOBS_KEY, raw):
            return None
        job["status"] = "executing"
        self._r.hset(EXECUTING_KEY, job["job_id"], json.dumps(job))
        return job

    def give_back(self, job: dict[str, Any], due: float) -> None:
        """Put an executing job back in the queue, to be tried again at `due`."""
        job["status"] = "pending"
        self._r.hdel(EXECUTING_KEY, job["job_id"])
        self._put(job, due)

    def finish(self, job: dict[str, Any], status: str) -> None:
        """Move an executing job to the history as completed or failed."""
        job["status"] = status
        self._r.hdel(EXECUTING_KEY, job["job_id"])
        self._r.hset(HISTORY_KEY, job["job_id"], json.dumps(job))

    def remove(self, job_id: str) -> Optional[dict[str, Any]]:
        """Take a waiting job out of the queue and into the history as cancelled."""
        for raw in self._r.zrange(JOBS_KEY, 0, -1):
            job = json.loads(_text(raw))
            if job.get("job_id") == job_id and self._r.zrem(JOBS_KEY, raw):
                job["status"] = "cancelled"
                self._r.hset(HISTORY_KEY, job_id, json.dumps(job))
                return job
        return None

    def get(self, job_id: str) -> Optional[dict[str, Any]]:
        for key in (EXECUTING_KEY, HISTORY_KEY):
            raw = self._r.hget(key, job_id)
            if raw:
                return json.loads(_text(raw))
        for job in self._waiting():
            if job.get("job_id") == job_id:
                return job
        return None

    def list(self, status: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
        """The waiting and the executing jobs, the earliest due first."""
        jobs: list[dict[str, Any]] = []
        if status in (None, "pending"):
            jobs += self._waiting()
        if status in (None, "executing"):
            jobs += [json.loads(_text(raw)) for raw in self._r.hgetall(EXECUTING_KEY).values()]
        jobs.sort(key=lambda job: job.get("execute_at", 0))
        return jobs[:limit]

    def requeue_executing(self, now: float) -> int:
        """Put back, due now, the jobs that were executing when the process died. Returns how many."""
        executing = self._r.hgetall(EXECUTING_KEY)
        for job_id, raw in executing.items():
            job = json.loads(_text(raw))
            job["status"] = "pending"
            self._put(job, now)
            self._r.hdel(EXECUTING_KEY, _text(job_id))
            logger.warning("recovered orphaned job %s", _text(job_id))
        return len(executing)

    def _put(self, job: dict[str, Any], due: float) -> None:
        self._r.zadd(JOBS_KEY, {json.dumps(job): due})

    def _waiting(self) -> list[dict[str, Any]]:
        return [json.loads(_text(raw)) for raw in self._r.zrange(JOBS_KEY, 0, -1)]


def new_job(spec: dict[str, Any], now: float) -> dict[str, Any]:
    """A schedule.v1 job from a caller's spec: an id, the due time (from `execute_at` or the next
    cron time), the retry policy. Raises ValueError when the request has no url or no time."""
    execute_at = spec.get("execute_at")
    cron = spec.get("cron")
    if execute_at is None and cron:
        execute_at = next_time(cron, now)
    if isinstance(execute_at, str):
        execute_at = datetime.fromisoformat(execute_at).timestamp()
    if execute_at is None:
        raise ValueError("execute_at or cron is required")

    request = spec.get("request")
    if not request or not request.get("url"):
        raise ValueError("request.url is required")

    return {
        "job_id": f"job_{uuid4().hex[:16]}",
        "execute_at": execute_at,
        "created_at": now,
        "status": "pending",
        "request": {
            "method": request.get("method", "POST"),
            "url": request["url"],
            "headers": request.get("headers", {}),
            "body": request.get("body"),
            "timeout": request.get("timeout", 30),
        },
        "retry": {**DEFAULT_RETRY, **(spec.get("retry") or {})},
        "metadata": spec.get("metadata", {}),
        "cron": cron,
        "idempotency_key": spec.get("idempotency_key"),
    }


def next_time(cron: str, now: float) -> float:
    """The first time after `now` that a cron expression names, in UTC."""
    return croniter(cron, datetime.fromtimestamp(now, tz=timezone.utc)).get_next(float)


def _text(value) -> str:
    return value.decode() if isinstance(value, (bytes, bytearray)) else value
