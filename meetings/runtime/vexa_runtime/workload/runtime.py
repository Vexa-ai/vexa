"""The Runtime — orchestrates a workload through the runtime.v1 lifecycle over a Backend,
emitting RuntimeEvents on every transition. `profile` is opaque: the Runtime maps it to a
runnable via a registry (policy/config), but the contract never sees the command.

Records are kept through the WorkloadStore port: the (spec, status) pair lives in the store. The
runtime service keeps them in memory, so a restart loses them, and `adopt` finds again on the substrate
what still runs (a Redis adapter exists, and the service does not use it). Live backend handles are NOT
serializable, so they live in a process-local map keyed by workloadId; on a fresh process they are
simply absent, and are found again through the backend's `find`.

Quotas: create() rejects the N+1th active workload for an owner via the store's
count_for_owner.

The environment a backend receives is built by workload_env: the caller's env minus the keys only
the runtime may set, its mount set checked against the runtime's own workspace store."""
from __future__ import annotations

import logging
import threading
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
from typing import Callable, Optional

from vexa_runtime.backends.port import Backend, FindsWorkloads, ListsWorkloads, TellsOomKill, WorkloadHandle
from vexa_runtime.backends.process.backend import ProcessBackend
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.profiles.registry import ProfileRegistry
from vexa_runtime.profiles.runnable import Profile, Runnable
from vexa_runtime.spec import shapes
from vexa_runtime.spec.env import StoreConfig, workload_env
from vexa_runtime.spec.shapes import RuntimeEvent, RuntimeState, StopReason, WorkloadSpec, WorkloadStatus
from vexa_runtime.workload.clock import Clock, SystemClock
from vexa_runtime.workload.errors import QuotaExceeded, StartFailed
from vexa_runtime.workload.launch_record import launch_annotation, read_launch
from vexa_runtime.workload.exit_reason import exit_reason
from vexa_runtime.workload.store import InMemoryStore, OwnerResolver, WorkloadRecord, WorkloadStore, default_owner

logger = logging.getLogger("vexa_runtime.workload")

#: How long a stop waits for the exit of a workload it has killed before it says that none was seen.
KILL_WAIT_SEC = 5.0
#: How long the record of a destroyed workload is kept, so that a destroy asked again still answers
#: `destroyed`: far longer than any caller goes on asking.
DESTROYED_KEEP_SEC = 24 * 3600.0


class Runtime:
    def __init__(
        self,
        backend: Optional[Backend] = None,
        profiles: Optional[dict | ProfileRegistry] = None,
        on_event: Optional[Callable[[RuntimeEvent], None]] = None,
        grace_sec: float = 5.0,
        store: Optional[WorkloadStore] = None,
        clock: Optional[Clock] = None,
        owner_resolver: OwnerResolver = default_owner,
        owner_quota: Optional[int] = None,
        workspace_store: Optional[StoreConfig] = None,
    ) -> None:
        self.backend: Backend = backend or ProcessBackend()
        # The workspace store as THIS runtime is configured to serve it (never as a spec describes it).
        self.workspace_store: StoreConfig = workspace_store or StoreConfig.from_env()
        # `profiles` accepts a ProfileRegistry, a plain {name: Runnable|command} dict (legacy/tests),
        # or None (the real default registry). We normalize to a ProfileRegistry.
        self.profiles: ProfileRegistry = _coerce_registry(profiles)
        self.on_event = on_event or (lambda e: None)
        self.grace_sec = grace_sec
        self.store: WorkloadStore = store if store is not None else InMemoryStore()
        self.clock: Clock = clock or SystemClock()
        self.owner_resolver = owner_resolver
        self.owner_quota = owner_quota
        # Live, non-serializable backend handles. Empty on a fresh process (post-restart).
        self._handles: dict[str, WorkloadHandle] = {}
        # Why each workload in `stopping` is being stopped, for when its end is seen later.
        self._stop_reasons: dict[str, StopReason] = {}
        # One create at a time for each workload id: workloadId → [lock, creates holding or waiting].
        self._creating: dict[str, list] = {}
        self._creating_guard = threading.Lock()
        # When each destroyed workload was seen destroyed by this process (workloadId → clock time).
        self._destroyed_at: dict[str, float] = {}

    def _now(self) -> str:
        return datetime.fromtimestamp(self.clock.now(), timezone.utc).isoformat()

    def _emit(self, workload_id: str, state: RuntimeState, **kw) -> RuntimeEvent:
        ev = RuntimeEvent(workloadId=workload_id, state=state, at=self._now(), **kw)
        self.on_event(ev)
        return ev

    def _persist(self, spec: WorkloadSpec, status: WorkloadStatus) -> None:
        self.store.set(WorkloadRecord(spec=spec, status=status, owner=self.owner_resolver(spec)))

    def _record(self, workload_id: str) -> WorkloadRecord:
        """The workload's record. One this process holds none of is looked for on the substrate
        first: during a rollout two runtime instances serve at once (maxSurge 1), so a bot the old
        instance spawned after the new one booted, or a keep-alive create the Service routes to the
        other instance, is a Pod this process never saw. Adopting it here, instead of answering 404
        or creating a second record over it, leaves the new instance accounting for it once the old
        one is gone. While both serve, both may report its end: a receiver of runtime events takes
        the same end twice (`events.py`)."""
        record = self.store.get(workload_id)
        if record is None and self.adopt(workload_id):
            record = self.store.get(workload_id)
        if record is None:
            raise KeyError(workload_id)
        return record

    def _handle_for(self, workload_id: str) -> Optional[WorkloadHandle]:
        """The live handle for a workload — re-derived from the substrate via the backend's
        optional ``find`` when the in-process map lost it (a restarted runtime). Without this, a
        post-restart ``stop``/``destroy`` would report success while the real container kept
        running (the orphaned-live-bot defect)."""
        h = self._handles.get(workload_id)
        if h is None:
            if isinstance(self.backend, FindsWorkloads):
                try:
                    h = self.backend.find(workload_id)
                except Exception:  # noqa: BLE001 — a failed lookup means "no handle", never a crash
                    h = None
                if h is not None:
                    self._handles[workload_id] = h
        return h

    def adopt(self, workload_id: Optional[str] = None) -> int:
        """Boot-time re-adoption (the orphaned-live-bot fix): ask the backend for the workload
        containers it spawned that still exist on the substrate, re-attach live handles, and
        re-register any record the (in-memory) store lost across the restart — so
        ``GET /workloads/{id}`` answers truthfully after a runtime recreate instead of 404ing over
        a still-running bot, and stop/destroy reach the real container again.

        A still-running container re-registers as ``running``; an exited one as ``stopped`` with
        its real exit code (EVIDENCE the control plane's lifecycle decisions can act on). Records
        a durable store kept only get their handle re-attached. The profile, the callback address,
        the limits and the start come from the launch record the workload carries; its env does not
        come back. No event is sent for what is found. Returns the number of records
        re-registered. Never raises — adoption must not block the boot.

        ``workload_id`` narrows it to that one workload (the lookup of an id this process holds no
        record of, see ``_record``). A record the store already holds is never replaced."""
        if not isinstance(self.backend, ListsWorkloads):
            return 0
        lister = self.backend.list_workload_containers
        try:
            discovered = lister() if workload_id is None else lister(workload_id=workload_id)
        except Exception:  # noqa: BLE001 — discovery failure must not block the boot
            return 0
        adopted = 0
        for info in discovered:
            wid = info.get("workload_id")
            name = info.get("name")
            if not wid or not name or (workload_id is not None and wid != workload_id):
                continue
            self._handles.setdefault(wid, WorkloadHandle(id=wid, impl=name))
            if self.store.get(wid) is not None:
                continue                       # durable store kept the record — handle was the gap
            spec, started_at = read_launch(wid, info.get("annotations"))
            status = WorkloadStatus(
                workloadId=wid, profile=spec.profile,
                state=RuntimeState.running, backend=self.backend.name, startedAt=started_at,
            )
            if not info.get("running"):
                code = info.get("exit_code")
                status.state = RuntimeState.stopped
                status.exitCode = code
                status.stoppedAt = self._now()
                status.stopReason = exit_reason(code, bool(info.get("oom")))
            self._persist(spec, status)
            adopted += 1
        return adopted

    @contextmanager
    def _one_create(self, workload_id: str):
        """Hold the workload id's create lock: a second create of the same id waits, then finds the first."""
        with self._creating_guard:
            entry = self._creating.setdefault(workload_id, [threading.Lock(), 0])
            entry[1] += 1
        try:
            with entry[0]:
                yield
        finally:
            with self._creating_guard:
                entry[1] -= 1
                if entry[1] == 0:
                    del self._creating[workload_id]

    # ── runtime.v1 operations ────────────────────────────────────────────────
    def create(self, spec: WorkloadSpec) -> WorkloadStatus:
        return self.create_or_touch(spec)[0]

    def create_or_touch(self, spec: WorkloadSpec) -> tuple[WorkloadStatus, bool]:
        """`create`, and whether the workload was already starting or running (a touch: nothing started)."""
        with self._one_create(spec.workloadId):
            return self._create(spec)

    def _create(self, spec: WorkloadSpec) -> tuple[WorkloadStatus, bool]:
        # runtime.v1: workloadId is the caller-assigned IDEMPOTENCY KEY (ADR 0027). A create for a
        # workload that is still starting/running is a TOUCH — return the live status unchanged: no
        # respawn (the docker backend's name-conflict path would force-delete the RUNNING container,
        # the copilot-churn defect), no spec overwrite, no quota charge. This check runs BEFORE the
        # profile resolve and the quota gate so a keep-alive touch can never 400/429 an owner at cap.
        # get() reflects a self-exited workload to stopped (and re-derives the handle across a
        # runtime restart via backend.find), so a stale "running" record falls through to the spawn
        # path, where the backend's stale-name replace reclaims the exited container. `starting` is
        # touched too: in this process a create of the same id waits for the one before it, so a
        # record still `starting` here is a create running on another runtime instance, or one that
        # crashed mid-spawn, which stop or destroy clears.
        try:
            existing = self.get(spec.workloadId)
        except KeyError:
            existing = None
        if existing is not None and existing.state in (RuntimeState.starting, RuntimeState.running):
            return existing, True

        profile = self.profiles.get(spec.profile)
        if profile is None:
            raise ValueError(f"unknown profile: {spec.profile!r}")
        runnable = profile.runnable
        # The profile's base_env is the deployment-wide floor (e.g. meeting-bot's BOT_SPEAKER_*
        # tuning, rendered onto the runtime pod by the chart); the per-workload spec.env is layered
        # on top so an explicit spec value always wins (issue #771), except the profile's locked_env,
        # which is layered last. Keys only the runtime may set are dropped and the mount set is
        # checked here — a refused mount is a 400 that never reaches the substrate or the store.
        effective_env = workload_env(
            {**profile.base_env, **spec.env, **profile.locked_env}, self.workspace_store,
        )

        # Quota check: reject the N+1th active workload for this owner.
        if self.owner_quota is not None:
            owner = self.owner_resolver(spec)
            if self.store.count_for_owner(owner) >= self.owner_quota:
                raise QuotaExceeded(owner, self.owner_quota)

        status = WorkloadStatus(
            workloadId=spec.workloadId, profile=spec.profile,
            state=RuntimeState.starting, backend=self.backend.name,
        )
        self._persist(spec, status)
        self._emit(spec.workloadId, RuntimeState.starting)
        try:
            # Resource intent must cross the Backend port or it is dead contract: the schema accepts
            # `resources`, and a quota-controlled namespace rejects every container that declares
            # none. The spec's own sizing wins; otherwise the profile's deployment default (the
            # chart's per-class sizing) applies; neither ⇒ None, today's unsized spawn.
            effective_resources = spec.resources or profile.resources_for(spec.resourceClass)
            # A join retry's placement hint rides the port only when the spec sets it, so a backend
            # that predates it (and every test double) is called exactly as before.
            placement = {"avoid_nodes": tuple(spec.avoidNodes)} if spec.avoidNodes else {}
            # A test-room bot's own placement, likewise only when the spec is one.
            if shapes.is_test_room_class(spec.resourceClass):
                placement["test_room"] = True
            self._handles[spec.workloadId] = self.backend.start(
                spec.workloadId, replace(runnable, annotations=launch_annotation(spec, self._now())),
                effective_env, effective_resources, **placement,
            )
        except Exception as exc:
            # Record the honest terminal state (persist + emit) FIRST — GET /workloads and the
            # callback stream must still see stopped/start_failed — THEN raise so the API answers a
            # non-201 naming the cause. A caught-and-returned status here is a false "spawned" 201
            # over a workload that never came up (#718): the create response must not read as success.
            status.state = RuntimeState.stopped
            status.stopReason = StopReason.start_failed
            status.stoppedAt = self._now()
            self._persist(spec, status)
            self._emit(spec.workloadId, RuntimeState.stopped, stopReason=StopReason.start_failed)
            raise StartFailed(spec.workloadId, str(exc)) from exc
        status.state = RuntimeState.running
        status.startedAt = self._now()
        status.ports = {}
        self._persist(spec, status)
        self._emit(spec.workloadId, RuntimeState.running, ports={})
        return status, False

    def get(self, workload_id: str) -> WorkloadStatus:
        record = self._record(workload_id)
        status = record.status
        # A running record with NO in-process handle (restart) re-derives one from the substrate,
        # so the exit-reflection below stays truthful across a runtime recreate.
        live = status.state in (RuntimeState.running, RuntimeState.stopping)
        handle = self._handle_for(workload_id) if live else self._handles.get(workload_id)
        # reflect a workload that exited on its own, or whose stop was not confirmed when it was asked
        # (only observable while we hold a live handle)
        if live and handle is not None:
            code = self.backend.exit_code(handle)
            if code is not None:
                asked = self._stop_reasons.pop(workload_id, None) if status.state is RuntimeState.stopping else None
                status.state = RuntimeState.stopped
                status.exitCode = code
                status.stoppedAt = self._now()
                status.stopReason = asked or exit_reason(
                    code, isinstance(self.backend, TellsOomKill) and self.backend.oom_killed(handle))
                self._persist(record.spec, status)
                self._emit(workload_id, RuntimeState.stopped, exitCode=code, stopReason=status.stopReason)
        return status

    def list(self) -> list[WorkloadStatus]:
        # Workloads another instance spawned since this one booted (a rollout overlap) are listed too.
        self.adopt()
        return [self.get(r.spec.workloadId) for r in self.store.list()]

    def notice_ended(self) -> list[str]:
        """Look for running workloads that have ended by themselves, and stopping ones whose stop was not
        confirmed when it was asked, so that their event goes out without anyone asking for them; return
        their ids. One listing of the running workloads on the substrate names the few to look at, and `get`
        decides about each. A substrate that did not answer names none; one that answered that none runs
        names them all."""
        live = (RuntimeState.running, RuntimeState.stopping)
        running = [r.spec.workloadId for r in self.store.list() if r.status.state in live]
        if isinstance(self.backend, ListsWorkloads) and running:
            listed = self.backend.list_workload_containers(running_only=True)
            alive = {info.get("workload_id") for info in listed or ()}
            running = [workload_id for workload_id in running if workload_id not in alive] if listed is not None else []
        ended = []
        for workload_id in running:
            try:
                if self.get(workload_id).state not in live:
                    ended.append(workload_id)
            except Exception as e:  # noqa: BLE001 — one that cannot be read holds up no other
                logger.warning("workload %s could not be looked at: %s", workload_id, e)
        return ended

    def stop(self, workload_id: str, reason: StopReason = StopReason.stopped) -> WorkloadStatus:
        record = self._record(workload_id)
        status = record.status
        if status.state in (RuntimeState.stopped, RuntimeState.destroyed):
            return status
        if status.state is not RuntimeState.stopping:              # a stop asked again says it once
            status.state = RuntimeState.stopping
            self._persist(record.spec, status)
            self._emit(workload_id, RuntimeState.stopping)
        self._stop_reasons[workload_id] = reason
        h = self._handle_for(workload_id)                           # re-derives post-restart handles
        ended = self.backend.exit_code(h) if h is not None else None
        if ended is not None:
            # It had ended by itself before this stop: why it ended stands.
            code = ended
            reason = exit_reason(code, isinstance(self.backend, TellsOomKill) and self.backend.oom_killed(h))
        elif h is not None:
            self.backend.terminate(h)                               # graceful SIGTERM + grace window
            deadline = time.time() + self.grace_sec
            while self.backend.exit_code(h) is None and time.time() < deadline:
                time.sleep(0.02)
            if self.backend.exit_code(h) is None:
                self.backend.kill(h)                                # force after grace
                deadline = time.time() + KILL_WAIT_SEC
                while self.backend.exit_code(h) is None and time.time() < deadline:
                    time.sleep(0.02)
            code = self.backend.exit_code(h)
            if code is None:
                # No exit was seen: the workload may still run. It stays `stopping`: `get` and the
                # ended-workload round report it once its end is seen, and a stop asked again tries again.
                raise RuntimeError(f"workload {workload_id}: no exit was seen after its stop")
        else:
            code = None                                             # no live handle (post-restart stop)
        self._stop_reasons.pop(workload_id, None)
        if status.state is RuntimeState.stopped:
            return status                    # a `get` beside this stop saw the end and reported it
        status.state = RuntimeState.stopped
        status.exitCode = code
        status.stoppedAt = self._now()
        status.stopReason = reason
        self._persist(record.spec, status)
        self._emit(workload_id, RuntimeState.stopped, exitCode=code, stopReason=reason)
        return status

    def destroy(self, workload_id: str) -> WorkloadStatus:
        record = self._record(workload_id)
        h = self._handle_for(workload_id)                           # re-derives post-restart handles
        if h is not None:
            self.backend.cleanup(h)   # raises on an unconfirmed reclaim — destroyed is never a lie
        status = record.status
        status.state = RuntimeState.destroyed
        self._persist(record.spec, status)
        self._destroyed_at.setdefault(workload_id, self.clock.now())
        self._emit(workload_id, RuntimeState.destroyed)
        return status

    def forget_destroyed(self, keep_sec: float = DESTROYED_KEEP_SEC) -> list[str]:
        """Remove the records, and the handles, of workloads destroyed at least ``keep_sec`` ago; return
        their ids. A destroyed record this process did not see destroyed is kept ``keep_sec`` from now."""
        now, forgotten = self.clock.now(), []
        destroyed = {r.spec.workloadId for r in self.store.list() if r.status.state is RuntimeState.destroyed}
        for workload_id in destroyed:
            if now - self._destroyed_at.setdefault(workload_id, now) < keep_sec:
                continue
            self.store.delete(workload_id)
            self._handles.pop(workload_id, None)
            forgotten.append(workload_id)
        self._destroyed_at = {k: v for k, v in self._destroyed_at.items() if k in destroyed and k not in forgotten}
        return forgotten


def _coerce_registry(profiles) -> ProfileRegistry:
    """Normalize the `profiles` arg into a ProfileRegistry.

    None → the real default registry (the meeting-bot profiles).
    ProfileRegistry → used as-is.
    dict → a registry where each value is a Runnable (a bare command list is wrapped)."""
    if profiles is None:
        return default_registry()
    if isinstance(profiles, ProfileRegistry):
        return profiles
    resolved: dict[str, object] = {}
    for name, value in profiles.items():
        # A full Profile carries the deployment defaults (timeouts, base env, per-class sizing); a
        # bare Runnable or command list is the shorthand for "how to run it, nothing configured".
        if isinstance(value, (Profile, Runnable)):
            resolved[name] = value
        elif isinstance(value, list):
            resolved[name] = Runnable(command=value)
        else:
            raise TypeError(
                f"profile {name!r}: expected Profile, Runnable or command list, got {type(value)}"
            )
    return ProfileRegistry(resolved)
