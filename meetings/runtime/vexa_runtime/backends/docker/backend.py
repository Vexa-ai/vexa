"""DockerBackend — runs a workload as a real Docker container via the Docker **socket API**
(`requests_unixsocket`), matching main's `services/runtime-api/runtime_api/backends/docker.py`.

The runtime talks to the mounted `/var/run/docker.sock` directly — there is **no `docker` CLI in the
image** (main's has none either). Implements the same sync `Backend` port as `ProcessBackend`, so the
kernel's lifecycle is identical regardless of substrate.

Host config (how the spawned container runs) comes from the runtime service's env and the workload's
profile, never from the workload env: a profile names the runtime setting that holds its network
(``Runnable.network_env`` — `DOCKER_WORKER_NETWORK` for the agent profile), and `DOCKER_NETWORK` is
the network of every workload whose profile names none (a meeting bot: meeting-api and redis). Each
kind of workload reaches only the services on its own network. `DOCKER_SHM_SIZE` gives chromium a
real `/dev/shm`.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Optional
from urllib.parse import quote

import requests_unixsocket

from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.service.declared_settings import check as settings
from vexa_runtime.spec.shapes import Resources
from vexa_runtime.spec.mounts import workspace_binds
from vexa_runtime.profiles.deployment import BOT_SECRET_FILE_ENV
from vexa_runtime.profiles.runnable import Runnable, hands_subscription
from vexa_runtime.backends.process.userns import container_profile
from vexa_runtime.spec.env import bot_invocation, forwarded_env
from vexa_runtime.spec.names import name_component

MANAGED_LABEL = "runtime.managed"
WORKLOAD_ID_LABEL = "runtime.workload_id"
_COMPOSE_LABEL = "com.docker.compose.project"

logger = logging.getLogger("vexa_runtime.backends.docker.backend")

_PROFILE_CACHE: dict[str, str] = {}


def _userns_profile() -> str:
    """The user-namespace seccomp profile (vexa_runtime/backends/process/seccomp-userns.json) for the Docker API, read
    once. Unreadable → empty, said loudly: the bot then starts under the daemon's default profile."""
    if "profile" not in _PROFILE_CACHE:
        try:
            _PROFILE_CACHE["profile"] = container_profile()
        except (OSError, ValueError) as e:
            logger.error("seccomp profile for meeting bots unreadable (%s): their browsers will run "
                         "without Chromium's sandbox", e)
            _PROFILE_CACHE["profile"] = ""
    return _PROFILE_CACHE["profile"]


def _stop_grace_sec() -> int:
    """How long ``terminate`` lets a workload leave gracefully before the daemon SIGKILLs it.

    A live meeting bot needs real time to honour SIGTERM (leave the meeting, flush the recording,
    POST its terminal lifecycle callback) — its own signal handler bounds that at <25s, so the old
    hard-coded ``t=5`` guaranteed every runtime-initiated stop of a live bot died 137 mid-leave."""
    return max(1, int(settings.number("RUNTIME_STOP_GRACE_SEC", 30.0)))


def _reclaim_confirm_sec() -> float:
    """How long ``cleanup`` waits for a removal-in-progress (DELETE → 409) to actually finish
    before declaring the reclaim failed. Removal is normally sub-second, but unmounting a fat
    writable layer on slow storage takes seconds — tunable like the stop grace, clamped to
    1..120 (an unbounded window would hold a destroy threadpool slot forever)."""
    return min(120.0, max(1.0, settings.number("RUNTIME_RECLAIM_CONFIRM_SEC", 10.0)))


_RECLAIM_POLL_SEC = 0.2
#: Test seam: the reclaim poll's sleeper (patching the stdlib ``time`` module would be process-wide).
_reclaim_sleep = time.sleep


def _worker_naming(workload_id: str) -> tuple[str, dict[str, str]]:
    """Map an agent-dispatch workload id to its container leaf name + worker grouping labels.

    Agent workers carry an ``agent-…`` workload id (minted by ``agent_api.units.dispatch_id``). For
    Docker visibility we rename the *container* leaf from ``agent-*`` to ``worker-*`` (the workload id,
    Stream topics, and reaper keys are UNTOUCHED — only the cosmetic container name changes) and stamp
    ``vexa.role=worker`` plus a ``vexa.kind`` (meet | chat | event) so the ephemeral workers can be
    filtered/grouped apart from the compose-owned ``agent-api`` service. Non-agent workloads (e.g.
    ``meeting-bot``) pass through unchanged with no extra labels.
    """
    if not workload_id.startswith("agent-"):
        return workload_id, {}
    rest = workload_id[len("agent-"):]
    if rest.startswith("meet-"):
        kind = "meet"
    elif rest.endswith("-chat"):
        kind = "chat"
    else:
        kind = "event"
    return f"worker-{rest}", {"vexa.role": "worker", "vexa.kind": kind}


def docker_name(raw: str) -> str:
    """A container name for ``raw`` (``workload_env.name_component``: unchanged when Docker accepts
    it, else made valid with a hash of ``raw``). The id itself rides the ``runtime.workload_id``
    label, which takes any string. Docker has no 63-character limit, so long ids keep their names."""
    return name_component(raw)


def _workload_id_from_leaf(leaf: str) -> str:
    """Reverse ``_worker_naming`` for the label-less name-match fallback: a ``worker-*`` container
    leaf maps back to its ``agent-*`` workload id; anything else IS the workload id."""
    if leaf.startswith("worker-"):
        return f"agent-{leaf[len('worker-'):]}"
    return leaf


def _workload_network(network_env: Optional[str]) -> Optional[str]:
    """The network a spawned workload joins: the value of its profile's ``network_env`` setting,
    falling back to ``DOCKER_NETWORK``. Unset ⇒ docker's default."""
    if network_env and os.getenv(network_env):
        return os.getenv(network_env)
    return os.getenv("DOCKER_NETWORK") or None


def _stack_networks(network_envs: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The stack-unique compose networks the workloads this runtime spawns join (``start()`` sets
    ``HostConfig.NetworkMode`` from the same env). On a SHARED daemon (two vexa stacks on one host —
    the release-host layout) the managed label and the name prefix are IDENTICAL across stacks, so
    the networks are THE discriminator that scopes discovery and ``find`` to THIS stack's containers —
    and they work retroactively for label-less incident-era containers too. Empty ⇒ single-stack
    deployment, no scoping (docker's default bridge)."""
    nets = [n for n in (_workload_network(None), *(_workload_network(k) for k in network_envs)) if n]
    return tuple(dict.fromkeys(nets))


def _in_stack_network(networks: tuple[str, ...], inspect_body: dict) -> bool:
    """Whether an INSPECTED container is attached to one of the stack networks (no scoping when
    none is configured). Checks both ``HostConfig.NetworkMode`` (what ``start()`` sets) and the live
    ``NetworkSettings.Networks`` map (covers containers attached by name after create)."""
    if not networks:
        return True
    if (inspect_body.get("HostConfig") or {}).get("NetworkMode") in networks:
        return True
    attached = (inspect_body.get("NetworkSettings") or {}).get("Networks") or {}
    return any(n in attached for n in networks)


def _socket_url() -> str:
    """Encode DOCKER_HOST (unix:///var/run/docker.sock) as a requests_unixsocket http+unix URL."""
    raw = os.getenv("DOCKER_HOST", "unix:///var/run/docker.sock")
    path = raw.split("//", 1)[1] if "//" in raw else "/var/run/docker.sock"
    if not path.startswith("/"):
        path = f"/{path}"
    return f"http+unix://{path.replace('/', '%2F')}"


def _shm_bytes() -> Optional[int]:
    raw = os.getenv("DOCKER_SHM_SIZE", "2g").strip().lower()
    if not raw:
        return None
    mult = {"k": 1024, "m": 1024**2, "g": 1024**3}.get(raw[-1])
    try:
        return int(raw[:-1]) * mult if mult else int(raw)
    except ValueError:
        logger.warning("DOCKER_SHM_SIZE must be a whole number of bytes, or one followed by k, m or g; "
                       "containers get Docker's own 64 MB")
        return None


def _said(text: str, runnable: Runnable) -> str:
    """The daemon's own words, with the operator's file named by its setting: a missing one is refused
    with its host path, and this text reaches the caller of the spawn."""
    text = text.strip()
    return text.replace(runnable.secret_file.source, f"<{BOT_SECRET_FILE_ENV}>") if runnable.secret_file else text


class DockerBackend:
    name = "docker"

    def __init__(self, name_prefix: str = "vexa-", network_envs: tuple[str, ...] = ()) -> None:
        """``network_envs``: the runtime settings naming the networks its profiles' workloads join
        besides ``DOCKER_NETWORK`` (``profiles.network_envs``) — what discovery is scoped by."""
        self._prefix = name_prefix
        self._network_envs = tuple(network_envs)
        self._url = _socket_url()
        self._session = requests_unixsocket.Session()

    def _cname(self, workload_id: str) -> str:
        leaf, _labels = _worker_naming(workload_id)
        return docker_name(f"{self._prefix}{leaf}")

    def _req(self, method: str, path: str, *, timeout: int = 30, **kw):
        return self._session.request(method, f"{self._url}{path}", timeout=timeout, **kw)

    def _image_exists(self, ref: str) -> bool:
        r = self._req("GET", f"/images/{ref}/json")
        return r.status_code == 200

    def ensure_worker_image(self, target: str) -> str:
        """Ensure ``target`` (the agent-worker image) is PRESENT on the daemon, PULLING it from its
        registry when absent. The daemon's create API never implicit-pulls, and the compose
        ``agent-worker`` service is a build-only profile that ``up``/``pull`` skip — so on a
        published-images deployment nothing else ever fetches this image.

        This REPLACES the pre-0.12.0 tag ALIAS that re-tagged the agent-api image under this name:
        the worker is a DIFFERENT build (claude-code + node + the ``worker`` package —
        core/agent/worker/Dockerfile), so aliasing agent-api bytes made every dispatch die with
        ``No module named worker`` and left an impostor local tag masquerading as the published image.

        Idempotent (no-op when ``target`` is already local — the compose-built ``:dev`` path).
        FAIL-VISIBLE: if the pull fails, ``target`` is still returned so the spawn fails loudly with
        ``No such image: <target>`` — never silently running the wrong bytes. Never raises."""
        if not target:
            return target
        try:
            if self._image_exists(target):
                return target  # already local (built or previously pulled) — no-op
            repo, _, tag = target.partition(":")
            logger.info("worker image %s not present locally; pulling", target)
            r = self._req(
                "POST",
                f"/images/create?fromImage={quote(repo, safe='')}&tag={quote(tag or 'latest', safe='')}",
                timeout=600,
            )
            # /images/create streams pull progress and can report errors mid-stream with a 200 —
            # only a re-check of the local store proves the pull landed.
            if r.status_code == 200 and self._image_exists(target):
                logger.info("worker image pulled: %s", target)
                return target
            logger.error(
                "worker image %s could not be pulled (%s): %s — agent dispatch will fail with "
                "'No such image' until it is pulled or built (docker compose build agent-worker)",
                target, r.status_code, r.text.strip()[:300],
            )
        except Exception as e:  # noqa: BLE001 — image ensure must NEVER break the boot
            logger.error(
                "worker image %s pull errored: %s — agent dispatch will fail until it is present",
                target, e,
            )
        return target

    def start(
        self,
        workload_id: str,
        runnable: Runnable,
        env: dict[str, str],
        resources: Optional[Resources] = None,
        avoid_nodes: tuple[str, ...] = (),
        test_room: bool = False,
    ) -> WorkloadHandle:
        """``avoid_nodes`` and ``test_room`` are accepted and ignored: this substrate is one host. ``resources`` is accepted and NOT enforced here — the enforcement boundary is k8s-only,
        and this backend claims no parity with it. Compose/Lite have no admission controller
        demanding a declared request+limit, and translating the intent into ``HostConfig.Memory``
        would introduce an OOM-kill ceiling on live meeting bots that run unbounded today: a
        behaviour change on the most-used substrate, bought for no admission benefit. A deployment
        that wants Docker enforcement adds it as its own change, with its own live evidence."""
        if not runnable.image:
            raise ValueError("docker backend requires an image")
        name = self._cname(workload_id)
        _leaf, worker_labels = _worker_naming(workload_id)

        # Hardening: every capability dropped but the ones the profile keeps, and no privilege a
        # set-uid program could add (a meeting bot keeps none; an agent worker the few its tools
        # user needs — profiles.WORKER_CAPABILITIES).
        host_config: dict[str, Any] = {"CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"]}
        if runnable.capabilities:
            host_config["CapAdd"] = list(runnable.capabilities)
        # A workload whose profile may create user namespaces (a meeting bot: Chromium's sandbox is
        # built on one) runs under the profile that allows it, in its own container only. Without
        # the file the bot still starts; its browser then says it runs unsandboxed.
        if runnable.user_namespaces:
            profile = _userns_profile()
            if profile:
                host_config["SecurityOpt"].append(f"seccomp={profile}")
        network = _workload_network(runnable.network_env)
        if network:
            host_config["NetworkMode"] = network
        shm = _shm_bytes()
        if shm:
            host_config["ShmSize"] = shm

        # Workspace mount set (Workspace primitive + WP-A1.1): the dispatch's granted git folders are
        # PORTED IN, not cloned. The mount plumbing is SHARED across all three backends
        # (vexa_runtime.spec.mounts.workspace_binds): one bind PER MOUNT, so the container physically
        # contains ONLY this dispatch's workspaces — a named-volume store rides the Mounts API's
        # VolumeOptions.Subpath (REQUIRES engine ≥ v26; older engines fail the create loudly).
        # Read-only roles are enforced by the bind itself, not just the commit token.
        binds: list[str] = []
        api_mounts: list[dict[str, Any]] = []
        for b in workspace_binds(env):
            if b.volume_subpath:
                api_mounts.append({
                    "Type": "volume", "Source": b.source, "Target": b.target, "ReadOnly": b.read_only,
                    "VolumeOptions": {"Subpath": b.volume_subpath},
                })
            else:
                binds.append(f"{b.source}:{b.target}:ro" if b.read_only else f"{b.source}:{b.target}")
        if api_mounts:
            host_config["Mounts"] = api_mounts

        # The Runtime BROKERS model credentials into the workloads whose profile asks for them: the
        # profile's credential files are mounted read-only where it says, into a worker whose model
        # route is the subscription (profiles.hands_subscription). API-style provider env
        # rides the profile's forward list below. A profile that asks for none (a meeting bot) is
        # given none.
        if hands_subscription(runnable, env):
            for cred in runnable.credential_files:
                binds.append(f"{cred.source}:{cred.target}:ro")
        # The operator's own file for this profile (RUNTIME_BOT_SECRET_FILE for a meeting bot); unset ⇒
        # no bind. A long-form mount, so a missing file fails the create: the short form would make a
        # directory in its place.
        # Only a Zoom bot has a use for it.
        if runnable.secret_file and bot_invocation(env).get("platform") == "zoom":
            host_config.setdefault("Mounts", []).append({
                "Type": "bind", "Source": runnable.secret_file.source,
                "Target": runnable.secret_file.target, "ReadOnly": True})
        # DEV hot-mount (parallels the dev.yml service hot-reload): bind a HOST source tree over the
        # image's baked copy so a SPAWNED workload runs the latest code with NO image rebuild — the
        # next spawn picks up the change. Host path (daemon-resolved); set only in dev.
        source_mount = runnable.source_mount
        dev_src = os.getenv(source_mount.env) if source_mount else None
        if dev_src:
            binds.append(f"{dev_src}:{source_mount.target}:ro")
        if binds:
            host_config["Binds"] = binds

        spawn_env = dict(env)
        if dev_src:
            # The image normally imports its baked packages from /app. Put the whole hot source tree
            # first or the bind above is decorative: `python -m worker` otherwise resolves
            # /app/worker and silently runs stale code.
            spawn_env["PYTHONPATH"] = source_mount.pythonpath
        # The profile's forward list: model credentials and dials from the runtime's own
        # environment. A dispatch-stamped value wins.
        spawn_env.update(forwarded_env(runnable.forward_env, os.environ, spawn_env))
        if runnable.credential_mounts:
            for key, value in runnable.credential_env.items():
                spawn_env.setdefault(key, value)

        payload: dict[str, Any] = {
            "Image": runnable.image,
            "Env": [f"{k}={v}" for k, v in spawn_env.items()],
            "Labels": {MANAGED_LABEL: "true", WORKLOAD_ID_LABEL: workload_id, **worker_labels,
                       **runnable.labels},
            "HostConfig": host_config,
        }
        if dev_src:
            # `python -m worker` prepends its cwd to sys.path ahead of PYTHONPATH. Start inside the
            # mounted tree as well, or /app/worker still wins despite the PYTHONPATH above.
            payload["WorkingDir"] = source_mount.target
        if runnable.command:
            payload["Cmd"] = list(runnable.command)

        r = self._req("POST", f"/containers/create?name={name}", json=payload)
        if r.status_code == 409:  # stale container with this name — replace it
            self._req("DELETE", f"/containers/{name}?force=true")
            r = self._req("POST", f"/containers/create?name={name}", json=payload)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"docker create {name} failed ({r.status_code}): {_said(r.text, runnable)}")
        cid = r.json().get("Id", name)

        s = self._req("POST", f"/containers/{cid}/start")
        if s.status_code not in (204, 304):
            # The container was created a moment ago and will never run: remove it here, or every
            # failed start leaves a `Created` container behind (a 12 MB env failed this way, F2).
            self._req("DELETE", f"/containers/{cid}?force=true")
            raise RuntimeError(f"docker start {name} failed ({s.status_code}): {_said(s.text, runnable)}")
        return WorkloadHandle(id=workload_id, impl=name)

    def find(self, workload_id: str) -> Optional[WorkloadHandle]:
        """Re-derive a live handle for a workload whose in-process handle was lost (restart): the
        container name is deterministic (``prefix + leaf``), so an inspect proves it still exists.
        Returns ``None`` when the substrate has no such container (any state counts as found —
        an exited container still needs stop/destroy to observe/reclaim it truthfully).

        STACK-SCOPED: on a shared daemon a same-named container in ANOTHER stack's network must
        stay invisible — otherwise a re-derived handle would let this stack's stop/destroy reach a
        foreign stack's live bot."""
        name = self._cname(workload_id)
        r = self._req("GET", f"/containers/{name}/json")
        if r.status_code != 200:
            return None
        if not _in_stack_network(_stack_networks(self._network_envs), r.json() or {}):
            return None  # exists, but it is ANOTHER stack's container — not ours to touch
        return WorkloadHandle(id=workload_id, impl=name)

    def list_workload_containers(self, workload_id: Optional[str] = None) -> list[dict]:
        """Discover the workload containers THIS backend spawned — running or exited — for boot
        re-adoption (the orphaned-live-bot fix): every ``start()`` stamps ``runtime.managed=true`` +
        ``runtime.workload_id``, so a label filter recovers them after the runtime process was
        recreated and its in-memory registry lost. A name-prefix fallback catches label-less strays,
        guarded by the compose-project label so the stack's own services are never adopted.

        STACK-SCOPED (the shared-daemon fix): the labels and the name prefix are the SAME constants
        in every vexa stack, so on a shared daemon a label-only filter would adopt ANOTHER stack's
        live bots. When the stack network is configured, both passes additionally filter on it —
        only containers attached to THIS stack's compose network are ever adopted.

        Returns ``[{workload_id, name, running, exit_code, started_at}, …]``; never raises."""
        found: dict[str, dict] = {}
        networks = _stack_networks(self._network_envs)
        try:
            import json as _json

            def _filters(spec: dict) -> str:
                if networks:
                    spec = {**spec, "network": list(networks)}
                return quote(_json.dumps(spec), safe="")

            r = self._req("GET", f"/containers/json?all=1&filters={_filters({'label': [f'{MANAGED_LABEL}=true']})}")
            if r.status_code == 200:
                for c in r.json():
                    wid = (c.get("Labels") or {}).get(WORKLOAD_ID_LABEL)
                    if wid:
                        found[wid] = self._adoptable(wid, c)
            # Fallback: prefix-named containers WITHOUT the labels (spawned before the labels
            # existed). Compose-owned services can share the prefix — exclude anything compose owns.
            fallback_qs = f"?all=1&filters={_filters({})}" if networks else "?all=1"
            r = self._req("GET", f"/containers/json{fallback_qs}")
            if r.status_code == 200:
                for c in r.json():
                    labels = c.get("Labels") or {}
                    if WORKLOAD_ID_LABEL in labels or _COMPOSE_LABEL in labels:
                        continue
                    for raw in c.get("Names") or []:
                        leaf = raw.lstrip("/")
                        if leaf.startswith(self._prefix):
                            wid = _workload_id_from_leaf(leaf[len(self._prefix):])
                            found.setdefault(wid, self._adoptable(wid, c))
                            break
        except Exception as e:  # noqa: BLE001 — discovery is a boot aid; it must never crash the boot
            logger.warning("workload container discovery failed: %s", e)
        return [info for wid, info in found.items() if workload_id is None or wid == workload_id]

    def _adoptable(self, workload_id: str, c: dict) -> dict:
        """Shape one /containers/json entry as an adoption record for the kernel."""
        name = self._cname(workload_id)
        running = c.get("State") == "running"
        return {
            "workload_id": workload_id,
            "name": name,
            "running": running,
            # /containers/json has no exit code — inspect only the exited ones.
            "exit_code": None if running else self._exit_from_inspect(name),
        }

    def exit_code(self, h: WorkloadHandle) -> Optional[int]:
        return self._exit_from_inspect(h._impl)  # type: ignore[attr-defined]

    def _exit_from_inspect(self, name: str) -> Optional[int]:
        r = self._req("GET", f"/containers/{name}/json")
        if r.status_code != 200:
            return None  # gone/unknown → still-resolving
        state = r.json().get("State", {})
        if state.get("Running"):
            return None
        code = state.get("ExitCode")
        return int(code) if code is not None else None

    def terminate(self, h: WorkloadHandle) -> None:
        # SIGTERM + a real grace window (RUNTIME_STOP_GRACE_SEC, default 30): a live meeting bot
        # leaves the meeting / flushes / posts its terminal callback on SIGTERM within <25s. The
        # daemon SIGKILLs after the grace, so termination is still guaranteed.
        grace = _stop_grace_sec()
        self._req("POST", f"/containers/{h._impl}/stop?t={grace}", timeout=grace + 30)  # type: ignore[attr-defined]

    def kill(self, h: WorkloadHandle) -> None:
        self._req("POST", f"/containers/{h._impl}/kill")  # type: ignore[attr-defined]

    def cleanup(self, h: WorkloadHandle) -> None:
        # Reclaim MUST be truthful: a failed force-delete while the container may still be running
        # would let `destroy` report `destroyed` over a live bot. 404 = already gone (fine).
        # 409 = another remover is finishing the reclaim (an operator's `rm -f`, a GC, another
        # deployment sharing the daemon): what truthfulness needs is the container GONE, not our
        # DELETE to be the one that won — so absence is confirmed within a bounded window, and a
        # container still present at the deadline raises exactly like any other failed reclaim.
        r = self._req("DELETE", f"/containers/{h._impl}?force=true")  # type: ignore[attr-defined]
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
                    # stalled inspect must not stretch the bound by _req's default 30s.
                    status = self._req(  # type: ignore[attr-defined]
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
