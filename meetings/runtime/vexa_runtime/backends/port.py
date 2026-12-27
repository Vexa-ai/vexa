"""The Backend port — the Runtime's one dependency on HOW a workload runs. The Runtime orchestrates the
lifecycle; a backend just starts/observes/stops a workload. docker/k8s implement this same Protocol."""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

from vexa_runtime.spec.shapes import Resources
from vexa_runtime.profiles.runnable import Runnable


class WorkloadHandle:
    """An opaque, backend-specific handle to a started workload."""
    __slots__ = ("id", "_impl")

    def __init__(self, id: str, impl: object) -> None:
        self.id = id
        self._impl = impl


class Backend(Protocol):
    name: str

    def start(
        self,
        workload_id: str,
        runnable: Runnable,
        env: dict[str, str],
        resources: Optional[Resources] = None,
        avoid_nodes: tuple[str, ...] = (),
        test_room: bool = False,
    ) -> WorkloadHandle:
        """Start the workload. ``avoid_nodes`` (``WorkloadSpec.avoidNodes``) asks the k8s backend for a
        preferred anti-affinity to those nodes; the Runtime passes it only when the spec sets it, and
        docker/process accept and ignore it (one host, nothing to avoid). ``test_room`` (a spec whose
        ``resourceClass`` is ``test_room_*``) asks the k8s backend for the test-room placement; passed
        likewise only when true.

        ``resources`` is the effective sizing the Runtime resolved (the spec's
        own, else the profile's deployment default); ``None`` means unsized — today's behaviour.

        ENFORCEMENT IS PER-SUBSTRATE and deliberately NOT claimed at parity: only the k8s backend
        acts on it (a namespace ResourceQuota can require every container to declare requests and
        limits). docker/process accept it and do not enforce — there is no quota admission on those
        substrates, and a silently-introduced memory limit would OOM-kill live workloads that run
        unbounded today."""
        ...
    def exit_code(self, h: WorkloadHandle) -> Optional[int]:
        """None while running; the exit code once exited."""
        ...
    def terminate(self, h: WorkloadHandle) -> None:
        """Graceful stop (SIGTERM)."""
        ...
    def kill(self, h: WorkloadHandle) -> None:
        """Force stop (SIGKILL)."""
        ...
    def cleanup(self, h: WorkloadHandle) -> None:
        """Reclaim resources (destroy)."""
        ...


@runtime_checkable
class TellsOomKill(Protocol):
    """What a backend adds when it can tell a kill over the memory limit from another exit (k8s)."""

    def oom_killed(self, h: WorkloadHandle) -> bool:
        """The exit that ``exit_code`` observed was the kernel killing the workload over its memory."""
        ...


@runtime_checkable
class TellsSeccompProfile(Protocol):
    """What a backend adds to say which seccomp profile a workload is started with, as far as the runtime knows it."""

    def seccomp_profile_state(self, runnable: Runnable) -> str:
        """``configured``: the start names a profile. ``unreadable``: the runtime's own profile file could
        not be read, and the start names none. ``not configured``: no profile is set. ``inherited``: the
        workload keeps whatever the runtime's own process runs under."""
        ...


@runtime_checkable
class FindsWorkloads(Protocol):
    """What a backend adds when it can find a workload it spawned by its id alone (docker, k8s)."""

    def find(self, workload_id: str) -> Optional[WorkloadHandle]:
        """A handle for the workload, or None when the substrate has no such workload."""
        ...


@runtime_checkable
class ListsWorkloads(Protocol):
    """What a backend adds when it can list the workloads it spawned (docker, k8s)."""

    def list_workload_containers(self, workload_id: Optional[str] = None, running_only: bool = False,
                                 timeout_s: Optional[float] = None) -> Optional[list[dict]]:
        """``[{workload_id, name, running, exit_code, annotations}, …]`` of this backend's workloads.
        ``running_only`` lists only those that may still run, asks nothing of each, and answers None
        when the substrate did not answer, so that an empty list means that none runs. ``timeout_s``
        bounds the whole listing, every call to the substrate within it (each call's own default when
        None); a listing that runs out of it did not answer."""
        ...
