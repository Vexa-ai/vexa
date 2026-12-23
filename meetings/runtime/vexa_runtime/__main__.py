"""``python -m vexa_runtime`` — the production runtime API (P4 compose CMD).

Serves ``vexa_runtime.app.create_app(Runtime(backend=<env-selected>, profiles=default_registry()))``
— the runtime.v1 operation surface that spawns bot/agent workloads. The backend is chosen by
``RUNTIME_BACKEND`` (default ``docker``): ``docker`` talks to the host socket API (compose mounts
``/var/run/docker.sock``), ``k8s`` spawns Pods through the API server under the runtime's ServiceAccount/RBAC
(meetings/shared/deploy/helm), ``process`` runs child processes. Images come from env (BROWSER_IMAGE / AGENT_IMAGE).

Exposed via ``app`` (PEP 562, built on first access) so ``uvicorn vexa_runtime.app:app`` /
``python -m vexa_runtime`` both resolve it without constructing the app at mere import time.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable, Optional

from vexa_runtime.service.declared_settings import check as settings
from vexa_runtime.workload.clock import Clock, SystemClock

logger = logging.getLogger("vexa_runtime.dispatch")


SWEEP_SEC = 5.0   # how often undelivered events are retried and limits are checked


def _redis():
    """The Redis client, or None when `REDIS_URL` is unset. Socket timeouts, keepalive and health checks
    make an outage raise instead of hanging a thread."""
    url = os.getenv("REDIS_URL")
    if not url:
        return None
    import redis as redis_lib

    return redis_lib.from_url(
        url, decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )


def _build_scheduler(redis, clock):
    """The scheduler over Redis, or None without one: the schedule routes then answer 503."""
    if redis is None:
        return None
    from vexa_runtime.scheduler import Scheduler, http_dispatch

    return Scheduler(redis, dispatch=http_dispatch, clock=clock)


def _start_ticker(scheduler) -> None:
    """Take back the jobs that were mid-flight when the process died, then tick every `SCHED_TICK_SEC`."""
    try:
        recovered = scheduler.recover_orphans()
        if recovered:
            logger.info("scheduler recovered %d orphaned job(s)", recovered)
    except Exception as e:  # noqa: BLE001 — never let startup recovery crash the boot
        logger.warning("scheduler orphan recovery failed: %s", e)
    repeat("schedule", scheduler.tick, every_sec=settings.number("SCHED_TICK_SEC", 5.0))


def repeat(name: str, step: Callable[[], object], *, every_sec: float) -> threading.Thread:
    """Run `step` again and again in a daemon thread of its own, so a slow one holds up no other. A
    failure is logged under `name` and the next round runs."""
    def loop() -> None:
        while True:
            try:
                step()
            except Exception as e:  # noqa: BLE001 — a bad round must not end the loop
                logger.warning("%s round failed: %s", name, e)
            time.sleep(every_sec)

    thread = threading.Thread(target=loop, name=name, daemon=True)
    thread.start()
    return thread


def _start_reaper(runtime) -> bool:
    """Remove the containers of finished meeting bots, when the operator asks for it.

    ``RUNTIME_STOPPED_RETENTION_SEC`` is how long an exited bot keeps its container; unset or 0 leaves
    exited containers in place, with their logs, and starts no loop. ``RUNTIME_REAP_SEC`` is the time
    between rounds. Returns whether the loop was started."""
    retention = settings.number("RUNTIME_STOPPED_RETENTION_SEC", 0.0)
    interval = settings.number("RUNTIME_REAP_SEC", 60.0)
    if retention <= 0:
        return False
    from vexa_runtime.profiles.deployment import MEETING_BOT_PROFILES
    from vexa_runtime.workload.limits import Enforcer

    enforcer = Enforcer(runtime)

    def sweep() -> None:
        removed = enforcer.sweep_stopped(retention, profiles=MEETING_BOT_PROFILES)
        if removed:
            logger.info("removed %d finished workload(s): %s", len(removed), removed)

    repeat("finished bots", sweep, every_sec=max(1.0, interval))
    return True


def _build_backend(network_envs: tuple[str, ...] = ()):
    """Select the spawn backend from ``RUNTIME_BACKEND`` (default ``docker``). compose/desktop run
    ``docker`` (host socket API); a k8s deployment runs ``k8s`` (spawns Pods through the API server under the
    runtime's ServiceAccount/RBAC — see meetings/shared/deploy/helm runtime RBAC). ``process`` is the no-container
    fallback. Same Backend port across all three, so the runtime.v1 lifecycle is identical."""
    kind = os.getenv("RUNTIME_BACKEND", "docker").strip().lower()
    if kind == "k8s":
        from vexa_runtime.backends.k8s.backend import K8sBackend

        from vexa_runtime.backends.k8s.backend import _sa_namespace

        # Namespace: the downward API's POD_NAMESPACE, else the Pod's own (its ServiceAccount's),
        # resolved at boot so a runtime with neither refuses to start instead of guessing.
        return K8sBackend(namespace=os.getenv("POD_NAMESPACE") or _sa_namespace())
    if kind == "process":
        from vexa_runtime.backends.process.backend import ProcessBackend

        return ProcessBackend()
    from vexa_runtime.backends.docker.backend import DockerBackend

    return DockerBackend(network_envs=network_envs)


def _kernel_grace_sec() -> float:
    """The kernel's stop-poll window, derived from the SAME env the backends' SIGTERM grace reads
    (RUNTIME_STOP_GRACE_SEC, default 30) plus a small margin. Without this wiring the kernel kept
    its 5.0 constructor default: on k8s, ``terminate`` returns immediately (``--wait=false``), the
    pod phase stays Running through the graceful deletion, so ``Runtime.stop()`` force-killed at
    t≈5 — the 30s grace and the bot's leave watchdog were dead letters. The margin keeps the
    kernel's force-kill strictly AFTER the substrate's own grace elapses."""
    try:
        backend_grace = max(1.0, float(os.getenv("RUNTIME_STOP_GRACE_SEC", "30")))
    except ValueError:
        backend_grace = 30.0
    return backend_grace + 5.0


def build_production_app(clock: Optional[Clock] = None):
    """Wire the runtime API with the env-selected spawn backend + the env-driven profile registry,
    plus the durable cron scheduler (REDIS_URL) with a background tick loop."""
    from vexa_runtime.app import create_app
    from vexa_runtime.service.caller_auth import load_callback_secret, load_caller_token
    from vexa_runtime.service.declared_settings import preflight
    from vexa_runtime.workload.events import CallbackQueue, RedisPendingStore
    from vexa_runtime.workload.limits import Enforcer
    from vexa_runtime.workload.runtime import Runtime
    from vexa_runtime.profiles.deployment import apply_command_overrides, default_registry, network_envs, worker_image_for
    from vexa_runtime.spec.env import StoreConfig

    # config.v1 boot preflight (ADR-0026): RUNTIME_API_TOKEN is required-explicit and must not hold a
    # published placeholder, so a runtime nobody gave a caller credential refuses to boot instead of
    # serving its workload API open. The run also logs the capability tri-states (scheduler ·
    # bot_spawn · agent_spawn · model_inference, incl. the credentials-file probe that catches a SET
    # HOST_CLAUDE_CREDENTIALS whose host file is absent) so a deploy's config completeness is visible
    # in the boot log and on /health BEFORE any workload runs. Capabilities never block boot.
    preflight()
    caller_token = load_caller_token()
    callback_secret = load_callback_secret()
    # The workspace store as this runtime serves it — from its own env, never from a spec.
    workspace_store = StoreConfig.from_env()

    # The networks the profiles' workloads join scope docker discovery; they are profile data and do
    # not depend on the images resolved below.
    backend = _build_backend(network_envs(default_registry()))
    # The agent worker is its OWN image (core/agent/worker/Dockerfile — claude-code + node + the
    # `worker` package), NOT a rename of the agent-api image. With the Docker backend we ensure that
    # image is present up front — pulling it when absent, since the socket create API never
    # implicit-pulls and the compose agent-worker service is a build-only profile `up` skips. On
    # failure the worker name is still pinned so a dispatch fails loudly with 'No such image' rather
    # than silently spawning agent-api bytes that die with 'No module named worker'. Other backends
    # (k8s/process) pull by full ref themselves, so we just derive AGENT_WORKER_IMAGE.
    agent_image = os.getenv("AGENT_IMAGE", "")
    if agent_image:
        target = worker_image_for(agent_image)
        if hasattr(backend, "ensure_worker_image"):
            try:
                target = backend.ensure_worker_image(target)
            except Exception as e:  # noqa: BLE001 — startup image ensure must never crash the boot
                logger.warning("worker image ensure failed: %s; keeping %s", e, target)
        os.environ["AGENT_WORKER_IMAGE"] = target

    redis = _redis()
    clock = clock or SystemClock()
    scheduler = _build_scheduler(redis, clock)
    if scheduler is not None:
        _start_ticker(scheduler)
    # apply_command_overrides is a no-op unless BOT_COMMAND / AGENT_WORKER_COMMAND are set (the
    # process-backend / `lite` case) — docker/k8s keep the image entrypoints unchanged.
    profiles = apply_command_overrides(default_registry())
    runtime = Runtime(backend=backend, profiles=profiles, grace_sec=_kernel_grace_sec(),
                      workspace_store=workspace_store, clock=clock)
    # Re-adopt the workloads this runtime spawned that are STILL on the substrate (containers/pods
    # survive a runtime recreate untouched): without this, the fresh in-memory registry 404s over a
    # live bot, and the control plane misreads that 404 as "bot gone" — the orphaned-live-bot
    # incident. Runs BEFORE uvicorn serves, so the first GET /workloads answer is already truthful.
    try:
        adopted = runtime.adopt()
        if adopted:
            logger.info(
                "re-adopted %d workload(s) found on the %s substrate after restart",
                adopted, backend.name,
            )
    except Exception as e:  # noqa: BLE001 — adoption is a boot aid; it must never block the boot
        logger.warning("workload re-adoption failed: %s", e)
    # With Redis an event that waits for its receiver outlives this process.
    events = CallbackQueue(store=RedisPendingStore(redis) if redis is not None else None, clock=clock)
    app = create_app(runtime, scheduler=scheduler, callback_queue=events, caller_token=caller_token,
                     callback_secret=callback_secret)     # from here on every event is signed
    repeat("event retries", events.sweep, every_sec=SWEEP_SEC)
    repeat("limits", Enforcer(runtime).sweep, every_sec=SWEEP_SEC)
    _start_reaper(runtime)
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(
        build_production_app(),
        host=os.getenv("HOST", "0.0.0.0"),
        port=settings.integer("PORT", 8090),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )


if __name__ == "__main__":
    main()
