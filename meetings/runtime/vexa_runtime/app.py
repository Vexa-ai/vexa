"""The Runtime on one screen: every route it serves, and what each is handed. Every route but
`/health`, `/live` and `/metrics` requires the caller credential: these routes start processes and fire
requests on a caller's word.
"""
from __future__ import annotations

import time
from typing import Callable, Optional

from fastapi import APIRouter, Depends, FastAPI

from vexa_runtime.scheduler import Scheduler
from vexa_runtime.service import health, metrics, schedules, workloads
from vexa_runtime.service.caller_auth import SIGNATURE_HEADER, CallerTokenError, bearer_guard, sign_callback
from vexa_runtime.service.logs import TraceMiddleware
from vexa_runtime.spec.shapes import RuntimeEvent
from vexa_runtime.version import VERSION
from vexa_runtime.workload.events import CallbackQueue
from vexa_runtime.workload.runtime import Runtime


def create_app(
    runtime: Optional[Runtime] = None,
    deliver: Optional[Callable[[RuntimeEvent], None]] = None,
    callback_queue: Optional[CallbackQueue] = None,
    health_checks: Optional[dict[str, health.HealthCheck]] = None,
    scheduler: Optional[Scheduler] = None,
    *,
    caller_token: str,
    callback_secret: str,
) -> FastAPI:
    """The app over one Runtime. An empty `caller_token` or `callback_secret` raises before any route
    exists: there is no unauthenticated mode, and no event leaves unsigned."""
    guard = bearer_guard(caller_token)
    if not callback_secret:
        raise CallerTokenError("create_app needs a non-empty callback secret")
    runtime = runtime or Runtime()
    queue = callback_queue or CallbackQueue()
    sink = deliver or delivery(runtime, queue, callback_secret)
    before = runtime.on_event
    runtime.on_event = lambda event: (before(event), sink(event))   # a handler set earlier still runs

    app = FastAPI(title="vexa-runtime", version=VERSION)
    app.state.runtime = runtime
    app.state.callback_queue = queue
    app.state.scheduler = scheduler
    app.add_middleware(TraceMiddleware)               # the caller's trace id carries into this hop's logs

    app.get("/health")(health.route(runtime, scheduler, health_checks))
    app.get("/live")(health.route(runtime, scheduler, health_checks, backend=False))
    app.get("/metrics", include_in_schema=False)(metrics.route())

    guarded = APIRouter(dependencies=[Depends(guard)])
    w = workloads.Handlers(runtime)
    guarded.post("/workloads", status_code=201)(w.create)
    guarded.get("/workloads")(w.list_workloads)
    guarded.get("/workloads/{workload_id}")(w.get)
    guarded.post("/workloads/{workload_id}/stop")(w.stop)
    guarded.delete("/workloads/{workload_id}")(w.destroy)
    s = schedules.Handlers(scheduler)
    guarded.post("/schedule", status_code=201)(s.schedule_job)
    guarded.get("/schedule")(s.list_jobs)
    guarded.delete("/schedule/{job_id}")(s.cancel_job)
    app.include_router(guarded)
    return app


def delivery(runtime: Runtime, queue: CallbackQueue, callback_secret: str) -> Callable[[RuntimeEvent], None]:
    """The event handler: look up the workload's `callbackUrl` and hand the event to the queue, which
    sends it from its own thread, signs it at each attempt and retries until it is accepted. A workload
    with no `callbackUrl` has nobody to tell."""
    queue.sign = lambda url, event: {SIGNATURE_HEADER: sign_callback(callback_secret, event, url, int(time.time()))}

    def deliver(event: RuntimeEvent) -> None:
        record = runtime.store.get(event.workloadId)
        url = record.spec.callbackUrl if record else None
        if url:
            queue.post(url, event.model_dump(exclude_none=True))

    return deliver


def __getattr__(name: str):
    """`uvicorn vexa_runtime.app:app` finds `app` here. It is made when asked for, so that importing this
    module opens no Docker socket."""
    if name == "app":
        from vexa_runtime.__main__ import build_production_app

        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
