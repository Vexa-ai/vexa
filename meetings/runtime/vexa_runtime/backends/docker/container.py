"""The create body of one workload's container: what the engine is asked to make, and under which name.
`DOCKER_SHM_SIZE` gives a browser a real `/dev/shm`.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Mapping, Optional

from vexa_runtime.backends.docker.networks import workload_network
from vexa_runtime.backends.process.userns import container_profile
from vexa_runtime.profiles.runnable import Runnable, hands_subscription
from vexa_runtime.spec.env import bot_invocation, forwarded_env
from vexa_runtime.spec.mounts import workspace_binds
from vexa_runtime.spec.names import name_component

MANAGED_LABEL = "runtime.managed"
WORKLOAD_ID_LABEL = "runtime.workload_id"

logger = logging.getLogger("vexa_runtime.backends.docker.container")
_PROFILE_CACHE: dict[str, str] = {}


def create_body(workload_id: str, runnable: Runnable, env: Mapping[str, str], worker_labels: Mapping[str, str]) -> dict:
    """The whole body. Host settings come from the runtime's own settings and the profile, never from the
    workload's env."""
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
        profile = userns_profile()
        if profile:
            host_config["SecurityOpt"].append(f"seccomp={profile}")
    network = workload_network(runnable.network_env)
    if network:
        host_config["NetworkMode"] = network
    shm = shm_bytes()
    if shm:
        host_config["ShmSize"] = shm

    # Workspace mount set: the dispatch's granted git folders are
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
    return payload


def userns_profile() -> str:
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


def worker_naming(workload_id: str) -> tuple[str, dict[str, str]]:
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
    """A container name for ``raw`` (``spec.names.name_component``: unchanged when Docker accepts
    it, else made valid with a hash of ``raw``). The id itself rides the ``runtime.workload_id``
    label, which takes any string. Docker has no 63-character limit, so long ids keep their names."""
    return name_component(raw)


def workload_id_from_leaf(leaf: str) -> str:
    """Reverse ``worker_naming`` for the label-less name-match fallback: a ``worker-*`` container
    leaf maps back to its ``agent-*`` workload id; anything else IS the workload id."""
    if leaf.startswith("worker-"):
        return f"agent-{leaf[len('worker-'):]}"
    return leaf


def shm_bytes() -> Optional[int]:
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
