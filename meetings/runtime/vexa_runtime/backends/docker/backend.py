"""DockerBackend: runs a workload as a container on the host's Docker daemon.

Host config (how the spawned container runs) comes from the runtime service's env and the workload's
profile, never from the workload env: a profile names the runtime setting that holds its network
(``Runnable.network_env``), and `DOCKER_NETWORK` is
the network of every workload whose profile names none (a meeting bot: meeting-api and redis). Each
kind of workload reaches only the services on its own network.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Optional
from urllib.parse import quote

from vexa_runtime.backends.docker.container import (
    MANAGED_LABEL,
    WORKLOAD_ID_LABEL,
    create_body,
    docker_name,
    userns_profile,
)
from vexa_runtime.backends.docker.engine import Engine, socket_url
from vexa_runtime.backends.docker.networks import in_stack_network, stack_networks
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.backends.stop_grace import stop_grace_sec
from vexa_runtime.profiles.deployment import BOT_SECRET_FILE_ENV
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.service.declared_settings import check as settings
from vexa_runtime.spec.shapes import Resources

_COMPOSE_LABEL = "com.docker.compose.project"
logger = logging.getLogger("vexa_runtime.backends.docker.backend")


def _reclaim_confirm_sec() -> float:
    """How long ``cleanup`` waits for a removal-in-progress (DELETE → 409) to actually finish
    before declaring the reclaim failed. Removal is normally sub-second, but unmounting a fat
    writable layer on slow storage takes seconds — tunable like the stop grace, clamped to
    1..120 (an unbounded window would hold a destroy threadpool slot forever)."""
    return min(120.0, max(1.0, settings.number("RUNTIME_RECLAIM_CONFIRM_SEC", 10.0)))


_RECLAIM_POLL_SEC = 0.2

#: Test seam: the reclaim poll's sleeper (patching the stdlib ``time`` module would be process-wide).
_reclaim_sleep = time.sleep


def _said(text: str, runnable: Runnable) -> str:
    """The daemon's own words, with the operator's file named by its setting: a missing one is refused
    with its host path, and this text reaches the caller of the spawn."""
    text = text.strip()
    return text.replace(runnable.secret_file.source, f"<{BOT_SECRET_FILE_ENV}>") if runnable.secret_file else text


def _refused(verb: str, name: str, r, done: tuple[int, ...]) -> None:
    """Raise when the daemon refused ``verb`` on the container: a stop must not be reported done over
    a container that may still run. ``done`` holds the answers after which it no longer runs."""
    if r.status_code not in done:
        raise RuntimeError(f"docker {verb} {name} failed ({r.status_code}): {r.text.strip()[:200]}")


class DockerBackend:
    name = "docker"

    def __init__(self, name_prefix: str = "vexa-", network_envs: tuple[str, ...] = ()) -> None:
        """``network_envs``: the runtime settings naming the networks its profiles' workloads join
        besides ``DOCKER_NETWORK`` (``profiles.network_envs``) — what discovery is scoped by."""
        self._prefix = name_prefix
        self._network_envs = tuple(network_envs)
        self.engine = Engine(socket_url())

    def _cname(self, workload_id: str) -> str:
        return docker_name(f"{self._prefix}{workload_id}")

    def start(
        self,
        workload_id: str,
        runnable: Runnable,
        env: dict[str, str],
        resources: Optional[Resources] = None,
        avoid_nodes: tuple[str, ...] = (),
        test_room: bool = False,
    ) -> WorkloadHandle:
        """``avoid_nodes`` and ``test_room`` are accepted and ignored: this substrate is one host.
        ``resources`` is accepted and NOT enforced here — the enforcement boundary is k8s-only, and this backend claims no parity with it. Compose/Lite have no admission controller
        demanding a declared request+limit, and translating the intent into ``HostConfig.Memory``
        would introduce an OOM-kill ceiling on live meeting bots that run unbounded today: a
        behaviour change on the most-used substrate, bought for no admission benefit. A deployment
        that wants Docker enforcement adds it as its own change, with its own live evidence."""
        if not runnable.image:
            raise ValueError("docker backend requires an image")
        name = self._cname(workload_id)

        payload = create_body(workload_id, runnable, env)
        r = self.engine.request("POST", f"/containers/create?name={name}", json=payload)
        if r.status_code == 409:  # the name is taken: this workload's live container, a stale one, or another's
            if self._still_running(name, workload_id):
                return WorkloadHandle(id=workload_id, impl=name)
            self.engine.request("DELETE", f"/containers/{name}?force=true")
            r = self.engine.request("POST", f"/containers/create?name={name}", json=payload)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"docker create {name} failed ({r.status_code}): {_said(r.text, runnable)}")
        cid = r.json().get("Id", name)

        s = self.engine.request("POST", f"/containers/{cid}/start")
        if s.status_code not in (204, 304):
            # The container was created a moment ago and will never run: remove it here, or every
            # failed start leaves a `Created` container behind (an environment of 12 MB fails this way).
            self.engine.request("DELETE", f"/containers/{cid}?force=true")
            raise RuntimeError(f"docker start {name} failed ({s.status_code}): {_said(s.text, runnable)}")
        return WorkloadHandle(id=workload_id, impl=name)

    def _still_running(self, name: str, workload_id: str) -> bool:
        """The container that holds ``name``: True when it is this workload's and still runs (that IS
        the workload), False when it is this workload's and has ended (it may be replaced). Raises when
        it cannot be read, belongs to another stack or another workload, or does not carry this runtime's
        labels (``runtime.managed`` and this workload's ``runtime.workload_id``)."""
        r = self.engine.request("GET", f"/containers/{name}/json")
        if r.status_code == 404:
            return False                                 # removed since the create: the name is free
        if r.status_code != 200:
            raise RuntimeError(f"docker create {name}: the name is taken and the container cannot be read "
                               f"({r.status_code}); not replacing it")
        body = r.json() or {}
        labels = (body.get("Config") or {}).get("Labels") or {}
        if (not in_stack_network(stack_networks(self._network_envs), body) or labels.get(MANAGED_LABEL) != "true"
                or labels.get(WORKLOAD_ID_LABEL) != workload_id):
            raise RuntimeError(f"container {name} exists and is not this runtime's workload {workload_id!r}; "
                               f"not replacing it")
        return bool((body.get("State") or {}).get("Running"))

    def seccomp_profile_state(self, runnable: Runnable) -> str:
        """Of a workload that may create user namespaces: whether ``create_body`` has the profile to give it."""
        if not runnable.user_namespaces:
            return "not configured"
        return "configured" if userns_profile() else "unreadable"

    def find(self, workload_id: str) -> Optional[WorkloadHandle]:
        """Re-derive a live handle for a workload whose in-process handle was lost (restart): the
        container name is deterministic (``prefix + leaf``), so an inspect proves it still exists.
        Returns ``None`` when the substrate has no such container (any state counts as found —
        an exited container still needs stop/destroy to observe/reclaim it truthfully).

        STACK-SCOPED: on a shared daemon a same-named container in ANOTHER stack's network must
        stay invisible — otherwise a re-derived handle would let this stack's stop/destroy reach a
        foreign stack's live bot."""
        name = self._cname(workload_id)
        r = self.engine.request("GET", f"/containers/{name}/json")
        if r.status_code != 200:
            return None
        if not in_stack_network(stack_networks(self._network_envs), r.json() or {}):
            return None  # exists, but it is ANOTHER stack's container — not ours to touch
        return WorkloadHandle(id=workload_id, impl=name)

    def list_workload_containers(self, workload_id: Optional[str] = None, running_only: bool = False,
                                 timeout_s: Optional[float] = None) -> Optional[list[dict]]:
        """Discover the workload containers THIS backend spawned — running or exited — for boot
        re-adoption (the orphaned-live-bot fix): every ``start()`` stamps ``runtime.managed=true`` +
        ``runtime.workload_id``, so a label filter recovers them after the runtime process was
        recreated and its in-memory registry lost. A name-prefix fallback catches label-less strays,
        guarded by the compose-project label so the stack's own services are never adopted.

        STACK-SCOPED (the shared-daemon fix): the labels and the name prefix are the SAME constants
        in every vexa stack, so on a shared daemon a label-only filter would adopt ANOTHER stack's
        live bots. When the stack network is configured, both passes additionally filter on it —
        only containers attached to THIS stack's compose network are ever adopted.

        Returns ``[{workload_id, name, running, exit_code, annotations}, …]``; never raises.

        ``running_only`` asks the daemon for running containers alone and inspects none, and returns
        None when the daemon did not answer, so an empty list means that none runs."""
        found: dict[str, dict] = {}
        networks = stack_networks(self._network_envs)
        every = "" if running_only else "all=1&"
        deadline = time.monotonic() + timeout_s if timeout_s else None

        def _wait() -> dict:
            if deadline is None:
                return {}
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("the listing ran out of its time")
            return {"timeout": left}

        try:
            def _filters(spec: dict) -> str:
                if networks:
                    spec = {**spec, "network": list(networks)}
                if running_only:
                    spec = {**spec, "status": ["running"]}
                return quote(json.dumps(spec), safe="")

            r = self.engine.request("GET", f"/containers/json?{every}filters={_filters({'label': [f'{MANAGED_LABEL}=true']})}", **_wait())
            if r.status_code == 200:
                for c in r.json():
                    wid = (c.get("Labels") or {}).get(WORKLOAD_ID_LABEL)
                    if wid:
                        found[wid] = self._adoptable(wid, c)
            elif running_only:
                return None
            # Fallback: prefix-named containers WITHOUT the labels (spawned before the labels
            # existed). Compose-owned services can share the prefix — exclude anything compose owns.
            fallback_qs = f"?{every}filters={_filters({})}" if networks or running_only else "?all=1"
            r = self.engine.request("GET", f"/containers/json{fallback_qs}", **_wait())
            if r.status_code != 200 and running_only:
                return None
            if r.status_code == 200:
                for c in r.json():
                    labels = c.get("Labels") or {}
                    if WORKLOAD_ID_LABEL in labels or _COMPOSE_LABEL in labels:
                        continue
                    for raw in c.get("Names") or []:
                        leaf = raw.lstrip("/")
                        if leaf.startswith(self._prefix):
                            wid = leaf[len(self._prefix):]
                            found.setdefault(wid, self._adoptable(wid, c))
                            break
        except Exception as e:  # noqa: BLE001 — discovery is a boot aid; it must never crash the boot
            logger.warning("workload container discovery failed: %s", e)
            if running_only:
                return None
        return [info for wid, info in found.items() if workload_id is None or wid == workload_id]

    def _adoptable(self, workload_id: str, c: dict) -> dict:
        """Shape one /containers/json entry as an adoption record for the Runtime."""
        name = self._cname(workload_id)
        running = c.get("State") == "running"
        return {
            "workload_id": workload_id,
            "name": name,
            "running": running,
            "annotations": c.get("Labels") or {},
            # /containers/json has no exit code — inspect only the exited ones.
            "exit_code": None if running else self._exit_from_inspect(name),
        }

    def exit_code(self, h: WorkloadHandle) -> Optional[int]:
        # A container removed with no exit seen (by hand or by a clean-up) no longer runs, and whether it
        # finished its work cannot be known, so it does not read as a clean exit.
        return self._exit_from_inspect(h._impl, gone=1)  # type: ignore[attr-defined]

    def _exit_from_inspect(self, name: str, gone: Optional[int] = None) -> Optional[int]:
        """The exit code of an ended container; None while it runs or cannot be read. ``gone`` is the
        answer for a container that is not there."""
        r = self.engine.request("GET", f"/containers/{name}/json")
        if r.status_code == 404 and gone is not None:
            logger.info("container %s is gone and its exit was never observed; it is taken as failed", name)
            return gone
        if r.status_code != 200:
            return None  # unknown → still-resolving
        state = r.json().get("State", {})
        if state.get("Running"):
            return None
        code = state.get("ExitCode")
        return int(code) if code is not None else None

    def terminate(self, h: WorkloadHandle) -> None:
        # SIGTERM + a real grace window (RUNTIME_STOP_GRACE_SEC, default 30): a live meeting bot
        # leaves the meeting / flushes / posts its terminal callback on SIGTERM within its 28s watchdog. The
        # daemon SIGKILLs after the grace, so termination is still guaranteed.
        grace = stop_grace_sec()
        r = self.engine.request("POST", f"/containers/{h._impl}/stop?t={grace}", timeout=grace + 30)  # type: ignore[attr-defined]
        _refused("stop", h._impl, r, done=(204, 304, 404))  # type: ignore[attr-defined]

    def kill(self, h: WorkloadHandle) -> None:
        r = self.engine.request("POST", f"/containers/{h._impl}/kill")  # type: ignore[attr-defined]
        # 409: it is not running.
        _refused("kill", h._impl, r, done=(204, 404, 409))  # type: ignore[attr-defined]

    def cleanup(self, h: WorkloadHandle) -> None:
        # Reclaim MUST be truthful: a failed force-delete while the container may still be running
        # would let `destroy` report `destroyed` over a live bot. 404 = already gone (fine).
        # 409 = another remover is finishing the reclaim (an operator's `rm -f`, a GC, another
        # deployment sharing the daemon): what truthfulness needs is the container GONE, not our
        # DELETE to be the one that won — so absence is confirmed within a bounded window, and a
        # container still present at the deadline raises exactly like any other failed reclaim.
        r = self.engine.request("DELETE", f"/containers/{h._impl}?force=true")  # type: ignore[attr-defined]
        if r.status_code in (204, 404):
            return
        if r.status_code == 409:
            confirm_sec = _reclaim_confirm_sec()
            logger.warning(
                "docker delete %s: removal already in progress (concurrent remover) — "
                "confirming absence for up to %.0fs", h._impl, confirm_sec,
            )
            started = time.monotonic()
            deadline = started + confirm_sec
            inspected = False
            # inspect-first, deadline-checked AFTER: the loop can never raise without a terminal
            # inspect, so a container that vanishes in the window's last moments is still
            # confirmed rather than misreported as a failed reclaim.
            while True:
                status = None
                try:
                    # short per-request timeout: the window is the deadline's business — one
                    # stalled inspect must not stretch the bound by the engine's default 30s.
                    status = self.engine.request(  # type: ignore[attr-defined]
                        "GET", f"/containers/{h._impl}/json", timeout=2
                    ).status_code
                except Exception:
                    # a daemon blip mid-poll is not a verdict either way — keep confirming
                    # until the deadline; the raises below stay the only failure paths
                    logger.debug(
                        "docker delete %s: inspect failed mid-confirm", h._impl, exc_info=True
                    )
                else:
                    # only a verdict-bearing answer counts as having observed the container:
                    # a stream of inspect-500s must end as "absence could not be confirmed",
                    # never as a claim that the container is still present
                    if status in (200, 404):
                        inspected = True
                if status == 404:
                    logger.info(
                        "docker delete %s: absence confirmed after %.1fs (another remover "
                        "finished the reclaim)", h._impl, time.monotonic() - started,
                    )
                    return
                if time.monotonic() >= deadline:
                    break
                _reclaim_sleep(_RECLAIM_POLL_SEC)
            elapsed = time.monotonic() - started
            if inspected:
                raise RuntimeError(
                    f"docker delete {h._impl}: daemon reports a removal in progress, but the "
                    f"container is still present after {elapsed:.1f}s ({r.text.strip()[:200]})"
                )
            raise RuntimeError(
                f"docker delete {h._impl}: removal in progress, and absence could not be "
                f"confirmed — every inspect failed for {elapsed:.1f}s (daemon unreachable?)"
            )
        raise RuntimeError(
            f"docker delete {h._impl} failed ({r.status_code}): {r.text.strip()[:200]}"
        )
