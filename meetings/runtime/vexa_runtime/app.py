"""The runtime HTTP API — realizes runtime.v1's operations (create/get/list/stop/destroy) + delivers
RuntimeEvents to each workload's callbackUrl. A thin FastAPI surface over the kernel; the control plane
(meeting-api, agent-api) calls this to spawn workloads. The API IS runtime.v1's operation surface.

O-RT-2 additions:
  • /health — 200 when the backend + store are reachable and the scheduler (if wired) is live; 503 otherwise.
  • durable callback delivery — events go through a CallbackQueue (enqueue + retry-until-ack), replacing
    the old fire-once POST. A receiver that 500s is retried on the next sweep until it acks.

Every route except /health requires the runtime caller credential (caller_auth): the workload and
schedule surfaces start processes and fire requests on a caller's word, so only the control plane
may drive them."""
from __future__ import annotations

import time

from typing import Callable, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from vexa_runtime.service.caller_auth import SIGNATURE_HEADER, CallerTokenError, bearer_guard, sign_callback
from vexa_runtime.workload.events import CallbackQueue
from vexa_runtime.service import metrics as _metrics
from vexa_runtime.workload.errors import QuotaExceeded, StartFailed
from vexa_runtime.workload.runtime import Runtime
from vexa_runtime.spec.shapes import RuntimeEvent, StopReason, WorkloadSpec
from vexa_runtime.service.logs import TraceMiddleware, log_event
from vexa_runtime.version import VERSION
from vexa_runtime.scheduler import Scheduler

# A health probe returns True when its dependency is reachable. Probes must never raise.
HealthCheck = Callable[[], bool]


class StopBody(BaseModel):
    reason: Optional[StopReason] = None


def _queue_deliver(rt: Runtime, queue: CallbackQueue, callback_secret: str) -> Callable[[RuntimeEvent], None]:
    """Durable delivery: enqueue each event for the workload's callbackUrl, signed with the callback
    secret (``X-Runtime-Signature``) so the receiver can tell a runtime event from anyone else's POST.
    The queue posts immediately and keeps anything the receiver hasn't acked, so a later sweep()
    retries it."""
    queue.sign = lambda url, event: {SIGNATURE_HEADER: sign_callback(callback_secret, event, url, int(time.time()))}

    def deliver(ev: RuntimeEvent) -> None:
        record = rt.store.get(ev.workloadId)
        url = record.spec.callbackUrl if record else None
        if not url:
            return
        queue.enqueue(url, ev.model_dump(exclude_none=True))
    return deliver


def _default_health_checks(rt: Runtime) -> dict[str, HealthCheck]:
    def backend_ok() -> bool:
        return bool(getattr(rt.backend, "name", None))

    def store_ok() -> bool:
        try:
            rt.store.list()
            return True
        except Exception:
            return False

    return {"backend": backend_ok, "store": store_ok}


def create_app(
    runtime: Optional[Runtime] = None,
    deliver: Optional[Callable[[RuntimeEvent], None]] = None,
    callback_queue: Optional[CallbackQueue] = None,
    health_checks: Optional[dict[str, HealthCheck]] = None,
    scheduler: Optional[Scheduler] = None,
    *,
    caller_token: str,
    callback_secret: str,
) -> FastAPI:
    """``caller_token`` is the bearer credential every route but ``/health`` and ``/metrics`` requires. There is no
    unauthenticated mode: an empty token raises before any route exists. ``callback_secret`` signs every event."""
    if not callback_secret:
        raise CallerTokenError("create_app needs a non-empty callback secret")
    guard = bearer_guard(caller_token)   # refuses an empty token before anything is built
    rt = runtime or Runtime()
    queue = callback_queue or CallbackQueue()
    sink = deliver or _queue_deliver(rt, queue, callback_secret)
    prior = rt.on_event
    rt.on_event = lambda ev: (prior(ev), sink(ev))  # chain: preserve any existing handler, then deliver

    checks: dict[str, HealthCheck] = dict(_default_health_checks(rt))
    if scheduler is not None:
        # The durable cron is live: probe by listing pending jobs (touches redis without firing).
        checks["scheduler"] = lambda: (scheduler.list(limit=1) is not None)
    if health_checks:
        checks.update(health_checks)

    app = FastAPI(title="vexa-runtime", version=VERSION)
    app.state.runtime = rt
    app.state.callback_queue = queue
    app.state.scheduler = scheduler
    # Reuse the control-plane caller's X-Trace-Id so workload-spawn logs (logevent.v1) join
    # the same trace as the meeting-api/agent-api request that asked for the workload.
    app.add_middleware(TraceMiddleware)
    dump = lambda s: s.model_dump(exclude_none=True)
    # The control-plane surface: every route registered on `guarded` requires the caller credential.
    guarded = APIRouter(dependencies=[Depends(guard)])

    @app.get("/health")
    def health():
        results = {}
        for name, probe in checks.items():
            try:
                results[name] = bool(probe())
            except Exception:
                results[name] = False
        healthy = all(results.values())
        # ADDITIVE config.v1 rows (ADR-0026): the declared capability tri-states (scheduler ·
        # bot_spawn · agent_spawn · model_inference, incl. the credentials-file probe). They never
        # affect `status`/`checks` or the status code — existing consumers keep working; an
        # unconfigured capability degrades a FEATURE, not the process.
        from vexa_runtime.service.declared_settings import capability_health

        body = {"status": "ok" if healthy else "degraded", "checks": results,
                "capabilities": capability_health()}
        return JSONResponse(body, status_code=200 if healthy else 503)

    @app.get("/metrics", include_in_schema=False)
    def metrics_text():
        # Counts only, by profile, lane and outcome (metrics.py); scraped inside the cluster, like /health.
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse(_metrics.render(), media_type=_metrics.CONTENT_TYPE)

    @guarded.post("/workloads", status_code=201)
    def create(spec: WorkloadSpec):
        labels = ("other", "default")
        began = time.monotonic()
        try:
            try:
                labels = _metrics.labels_for(spec.profile, spec.resourceClass, rt.profiles.names())
            except Exception:  # noqa: BLE001 — a metric never fails a create
                pass
            status = rt.create(spec)
            _metrics.workload_started(*labels, "started", time.monotonic() - began)
            # SYSTEM event: a workload was spawned for the calling control-plane request. Only logged
            # on the success path — a workload that failed to START raises StartFailed below, so
            # `workload_spawned` never fires over a dead workload (#718).
            log_event(
                "workload_spawned",
                audience="system",
                span="workloads.create",
                fields={"workload_id": spec.workloadId, "profile": spec.profile},
            )
            return dump(status)
        except StartFailed as e:
            # The backend could not start the workload (e.g. the image is absent). The kernel already
            # recorded the honest stopped/start_failed status + emitted its event; answer a non-201
            # that NAMES the cause (the existing {detail} error convention — no runtime.v1 shape is
            # sealed for errors, same as the 429/400 branches below) so no caller reads a false 201.
            log_event(
                "workload_spawn_failed",
                audience="system",
                level="error",
                span="workloads.create",
                fields={"workload_id": spec.workloadId, "profile": spec.profile, "error": str(e)},
            )
            _metrics.workload_started(*labels, "start_failed")
            raise HTTPException(status_code=502, detail=str(e))
        except QuotaExceeded as e:
            _metrics.workload_started(*labels, "quota_refused")
            log_event(
                "workload_quota_exceeded",
                audience="user",
                level="warning",
                span="workloads.create",
                fields={"workload_id": spec.workloadId, "profile": spec.profile, "error": str(e)},
            )
            raise HTTPException(status_code=429, detail=str(e))
        except ValueError as e:
            _metrics.workload_started(*labels, "invalid")
            raise HTTPException(status_code=400, detail=str(e))

    @guarded.get("/workloads")
    def list_workloads():
        return [dump(s) for s in rt.list()]

    @guarded.get("/workloads/{workload_id}")
    def get(workload_id: str):
        try:
            return dump(rt.get(workload_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown workload")

    @guarded.post("/workloads/{workload_id}/stop")
    def stop(workload_id: str, body: StopBody = StopBody()):
        try:
            return dump(rt.stop(workload_id, body.reason or StopReason.stopped))
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown workload")

    @guarded.delete("/workloads/{workload_id}")
    def destroy(workload_id: str):
        # Potentially multi-second: a reclaim that races a concurrent remover confirms the
        # container's absence (bounded by RUNTIME_RECLAIM_CONFIRM_SEC) before returning. Sync
        # route ⇒ it holds one threadpool slot, never the event loop.
        try:
            return dump(rt.destroy(workload_id))
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown workload")

    # ── schedule.v1 — the durable cron over HTTP (the control plane registers routine jobs here) ──
    def _require_scheduler() -> Scheduler:
        if scheduler is None:
            raise HTTPException(status_code=503, detail="scheduler not wired")
        return scheduler

    @guarded.post("/schedule", status_code=201)
    def schedule_job(spec: dict):
        """Register a schedule.v1 job (one-shot ``execute_at`` or re-arming ``cron``). The job's
        ``request`` is the HTTP call fired when due — for a routine, a unit.v1 Invocation POSTed to
        agent-api ``/invocations``. The runtime knows nothing about units (clean isolation)."""
        sched = _require_scheduler()
        try:
            return sched.schedule(spec)
        except ValueError as e:  # missing request.url / execute_at|cron — fail loud (P18)
            raise HTTPException(status_code=400, detail=str(e))

    @guarded.get("/schedule")
    def list_jobs(status: Optional[str] = None, limit: int = 50):
        return _require_scheduler().list(status=status, limit=limit)

    @guarded.delete("/schedule/{job_id}")
    def cancel_job(job_id: str):
        cancelled = _require_scheduler().cancel(job_id)
        if cancelled is None:
            raise HTTPException(status_code=404, detail="unknown job")
        return cancelled

    app.include_router(guarded)
    return app


# ── ASGI entrypoint (P4) ─────────────────────────────────────────────────────────────────────
# ``uvicorn vexa_runtime.app:app`` (the compose CMD) resolves this. Built LAZILY via PEP 562 so
# importing this module never wires a DockerBackend — the app is constructed only when uvicorn
# touches ``api.app`` at startup, with the real Docker backend + env-driven profile registry.
def __getattr__(name: str):
    if name == "app":
        from vexa_runtime.__main__ import build_production_app

        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
