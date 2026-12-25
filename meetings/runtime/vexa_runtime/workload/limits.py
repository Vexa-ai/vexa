"""Stops a workload that has been idle, or alive, longer than its spec or its profile allows, removes
finished ones after a while, and forgets destroyed ones after a day."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Collection, Optional

from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.clock import Clock

logger = logging.getLogger("vexa_runtime.limits")


class Enforcer:
    """A workload's age is counted from the start its record holds, its idle time from its last reported
    activity. Without a limit in the spec or the profile, or with 0, a workload is never stopped here."""

    def __init__(self, runtime, clock: Optional[Clock] = None) -> None:
        self.runtime = runtime
        self.clock = clock or runtime.clock
        self._touched: dict[str, float] = {}

    def touch(self, workload_id: str) -> None:
        """The workload was active now. An idle limit counts only from a reported activity, and no route
        calls this yet, so no workload is stopped as idle."""
        self._touched[workload_id] = self.clock.now()

    def sweep(self) -> list[str]:
        """Stop every running workload past a limit, with `max_lifetime` or `idle_timeout`; return their
        ids. One that cannot be stopped stays `stopping`, is logged and is tried again at the next sweep."""
        stopped: list[str] = []
        running: set[str] = set()
        for record in self.runtime.store.list():
            workload_id = record.spec.workloadId
            if record.status.state not in (RuntimeState.running, RuntimeState.stopping):
                continue
            running.add(workload_id)
            reason = self._passed(record.spec, record.status.startedAt)
            if reason is None:
                continue
            try:
                # One that ended by itself keeps its own exit code and reason.
                if self.runtime.get(workload_id).state not in (RuntimeState.running, RuntimeState.stopping):
                    continue
                self.runtime.stop(workload_id, reason=reason)
            except Exception as e:  # noqa: BLE001 — one that cannot be stopped holds up no other
                logger.warning("workload %s is past its %s and could not be stopped: %s",
                               workload_id, reason.value, e)
                continue
            stopped.append(workload_id)
        self._touched = {k: v for k, v in list(self._touched.items()) if k in running}
        try:
            self.runtime.forget_destroyed()
        except Exception as e:  # noqa: BLE001 — what is not removed now is removed at the next sweep
            logger.warning("destroyed workloads could not be removed: %s", e)
        return stopped

    def sweep_stopped(self, retention_sec: float, profiles: Collection[str]) -> list[str]:
        """Destroy the workloads of `profiles` that stopped at least `retention_sec` ago; return their ids.
        Until then the exit code and the logs stay readable. One that cannot be destroyed is logged and
        tried again at the next sweep."""
        destroyed: list[str] = []
        for record in self.runtime.store.list():
            if record.spec.profile not in profiles:
                continue
            workload_id = record.spec.workloadId
            try:
                status = self.runtime.get(workload_id)      # notices one that exited by itself
                if status.state is not RuntimeState.stopped or not status.stoppedAt:
                    continue
                if self.clock.now() - datetime.fromisoformat(status.stoppedAt).timestamp() < retention_sec:
                    continue
                self.runtime.destroy(workload_id)
            except Exception as e:  # noqa: BLE001 — one that cannot be removed holds up no other
                logger.warning("finished workload %s could not be removed: %s", workload_id, e)
                continue
            destroyed.append(workload_id)
        return destroyed

    def _passed(self, spec: WorkloadSpec, started_at: Optional[str]) -> Optional[StopReason]:
        """The limit the workload is past, or None. One whose start is not known is past none."""
        if not started_at:
            return None
        idle, lifetime = self._limits(spec)
        now = self.clock.now()
        started = datetime.fromisoformat(started_at).timestamp()
        if lifetime and now - started >= lifetime:
            return StopReason.max_lifetime
        last_active = self._touched.get(spec.workloadId)
        if idle and last_active is not None and now - last_active >= idle:
            return StopReason.idle_timeout
        return None

    def _limits(self, spec: WorkloadSpec) -> tuple[Optional[int], Optional[int]]:
        """(idle, lifetime) in seconds: the spec's own, else its profile's."""
        profile = self.runtime.profiles.get(spec.profile)
        idle, lifetime = spec.idleTimeoutSec, spec.maxLifetimeSec
        if profile is not None:
            idle = profile.idle_timeout_sec if idle is None else idle
            lifetime = profile.max_lifetime_sec if lifetime is None else lifetime
        return idle, lifetime
