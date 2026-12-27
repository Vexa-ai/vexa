"""K8sBackend — runs a workload as a real Kubernetes Pod (the cluster substrate). It calls the API
server itself, over HTTPS with the runtime Pod's ServiceAccount (token, CA, namespace), through
``requests`` — no client library and no kubectl binary in the image, as the DockerBackend speaks the
engine's socket API. Four calls, all core v1: create (a Pod, a Secret), get (a Pod), list (Pods by
label), delete (a Pod). Implements the same Backend port, so the Runtime's runtime.v1 lifecycle is
identical to process/docker. A workload is a bare Pod with restart=Never; the Runtime owns restart
policy, so the Pod must not resurrect itself.

The spawn submits a COMPLETE Pod manifest (``build_pod`` → ``POST …/pods``). Owning the whole
object is what lets a container carry CPU/memory requests and limits — the declaration a namespace
ResourceQuota admits on — WITHOUT a partial ``kubectl run --overrides`` containers entry, whose JSON
merge replaces the generated container wholesale and strips its image, env and command."""
from __future__ import annotations

import logging
import os
import secrets
import time
from datetime import datetime
from typing import Optional
from urllib.parse import quote

from vexa_runtime.backends.k8s import api_server, bot_keys, placement as pod_scheduling
from vexa_runtime.backends.k8s.api_server import ApiError
from vexa_runtime.backends.k8s.pod import (
    INSTANCE_LABEL,
    MANAGED_LABEL,
    WORKLOAD_ID_LABEL,
    bot_shm_size,
    build_pod,
    k8s_label_value,
    k8s_name,
    runtime_scheduling_env,
)
from vexa_runtime.backends.k8s.secrets import extra_ca, secret_class
from vexa_runtime.backends.port import WorkloadHandle
from vexa_runtime.backends.stop_grace import stop_grace_sec
from vexa_runtime.profiles.runnable import CLASS_LABEL, Runnable
from vexa_runtime.service.declared_settings import check as settings
from vexa_runtime.spec.env import forwarded_env
from vexa_runtime.spec.shapes import Resources


#: Adopt Pods that carry no ``runtime.instance`` label (spawned by a 0.12 runtime). Default on.
ADOPT_UNLABELLED_ENV = "RUNTIME_K8S_ADOPT_UNLABELLED"


def adopt_unlabelled() -> bool:
    return settings.boolean(ADOPT_UNLABELLED_ENV, True)


INSTANCE_ENV = "RUNTIME_K8S_INSTANCE"

#: Pod phases after which the workload will not run again.
TERMINAL_PHASES = ("Succeeded", "Failed")

#: How many observed exits are kept for later polls; the oldest go first.
EXITS_KEPT = 10_000

#: Seconds past its deletion deadline after which a Pod that is still there is taken as ended. Only the
#: kubelet of the Pod's node confirms an end, so a Pod on a node that stopped answering keeps its last
#: phase for ever; ``deletionTimestamp`` already holds the Pod's grace period. Whether the container still
#: runs on that node cannot be known from here.
OVERDUE_DELETION_S = 60.0
log = logging.getLogger("vexa_runtime.k8s")


def _is_oom(terminated: dict) -> bool:
    """Kubernetes says the memory limit ended this container. The kill may have hit a child process
    while the container itself finished, so a zero exit is not one."""
    return terminated.get("reason") == "OOMKilled" and int(terminated.get("exitCode") or 0) != 0


def _deletion_overdue(pod: dict) -> bool:
    """The Pod was deleted and is still there ``OVERDUE_DELETION_S`` after its deadline: its node has not
    confirmed the end, and the Runtime stops waiting for it. No exit was seen, and the container may still
    run on a node cut off from the cluster."""
    stamp = (pod.get("metadata") or {}).get("deletionTimestamp")
    if not isinstance(stamp, str):
        return False
    try:
        deadline = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return time.time() > deadline + OVERDUE_DELETION_S


class K8sBackend:
    name = "k8s"

    def __init__(self, name_prefix: str = "vexa-", namespace: Optional[str] = None,
                 instance: Optional[str] = None) -> None:
        self._prefix = name_prefix
        self._ns = namespace
        # Exit codes of Pods this backend removed once their exit was observed (name → code).
        self._exited: dict[str, int] = {}
        # Those of them the kernel killed over their memory limit.
        self._oom: set[str] = set()
        # Pods this backend deleted to stop them, whose exit is not observed yet: their going is the stop.
        self._stopping: set[str] = set()
        # Which runtime this is (the Helm release). Every Pod it spawns carries it, and adoption
        # selects on it.
        self._instance = (instance if instance is not None else os.environ.get(INSTANCE_ENV, "")).strip() or "default"
        # The runtime-wide placement every spawned Pod carries is held to the profiles' rules here,
        # at boot, so a bad value stops the runtime by name instead of placing Pods.
        pod_scheduling.validate_runtime_wide(os.environ)
        # Test-room bots' own placement (RUNTIME_K8S_TEST_ROOM_*), validated here at boot too.
        self._test_room = pod_scheduling.room_placement_from_env(os.environ)
        # Meeting bots' packing and draining-node preferences (RUNTIME_K8S_BOT_PACKING_WEIGHT, …).
        self._bot_placement = pod_scheduling.bot_placement_from_env(os.environ)
        # A browser workload's /dev/shm size, validated here at boot too.
        self._bot_shm_size = bot_shm_size(os.environ)
        # The operator's list of trusted bundle keys for meeting bots, from this process's settings only.
        self._bot_keys = bot_keys.config_map_name(os.environ)
        extra_ca(dict(os.environ))                       # a malformed extra CA stops the boot by name

    def _pname(self, workload_id: str) -> str:
        return k8s_name(f"{self._prefix}{workload_id}")  # always a DNS-1123 label (the container's too)

    def _path(self, resource: str, name: Optional[str] = None) -> str:
        """``/api/v1/namespaces/<ns>/<resource>[/<name>]``: the namespace given, else the Pod's own."""
        ns = self._ns or api_server.namespace()
        return f"/api/v1/namespaces/{quote(ns, safe='')}/{resource}" + (f"/{quote(name, safe='')}" if name else "")

    def _post(self, resource: str, obj: dict) -> dict:
        """Create one object (verb create); any error status raises ApiError (409 AlreadyExists too)."""
        path = self._path(resource)
        status, out = api_server.call("POST", path, body=obj)
        if status not in (200, 201, 202):
            raise ApiError("POST", path, status, out)
        return out

    def _delete_pod(self, name: str, grace_sec: Optional[int] = None, *, refused_raises: bool = False) -> None:
        """Delete a Pod (verb delete) without waiting for it to go; gone already is fine. ``grace_sec``
        0 is the forced delete; None is the Pod's own grace period. A delete the API server refuses or
        does not answer is logged, and raised when ``refused_raises``: a stop or a removal must not be
        reported done over a Pod that is still there."""
        path = self._path("pods", name)
        try:
            status, out = api_server.call("DELETE", path, body=None if grace_sec is None else
                               {"apiVersion": "v1", "kind": "DeleteOptions", "gracePeriodSeconds": int(grace_sec)})
        except Exception as exc:  # noqa: BLE001
            log.warning("delete pod %s: %s", name, exc)
            if refused_raises:
                raise
            return
        if status not in (200, 202, 404):
            log.warning("%s", ApiError("DELETE", path, status, out))
            if refused_raises:
                raise ApiError("DELETE", path, status, out)

    def start(
        self,
        workload_id: str,
        runnable: Runnable,
        env: dict[str, str],
        resources: Optional[Resources] = None,
        avoid_nodes: tuple[str, ...] = (),
        test_room: bool = False,
    ) -> WorkloadHandle:
        """Submit the workload's complete Pod manifest. ``avoid_nodes`` becomes a preferred
        anti-affinity to those nodes (a join retry placed away from the earlier attempts).
        ``test_room`` (a test-room bot's spawn) lays on the test-room placement. ``resources`` (the Runtime's effective sizing:
        the spec's own, else the profile's chart-configured default) becomes the container's
        requests+limits, which is what a namespace ResourceQuota admits on."""
        if not runnable.image:
            raise ValueError("k8s backend requires an image")
        name = self._pname(workload_id)
        # The profile's forward list (the worker's model, its dials and caps), from the runtime's own
        # environment, exactly as the docker and process backends forward it: a key the spec
        # already carries is never refilled. A key the runtime's config contract marks secret goes
        # into a Secret of this Pod's own (created once the Pod exists, owned by it, so it is
        # collected with it) and reaches the container by secretKeyRef; the rest stays plain env.
        # The split covers the WHOLE container env — what the spec stamps (a catalog dispatch carries
        # its credentials and the unit's tokens itself) as well as what the runtime forwards.
        full = {**env, **forwarded_env(runnable.forward_env, os.environ, env)}
        secret_keys = secret_class(full)
        hidden = {k: v for k, v in full.items() if k in secret_keys}
        env = {k: v for k, v in full.items() if k not in secret_keys}
        secret_name = f"{name[:240]}-env-{secrets.token_hex(4)}" if hidden else None
        # The workspace mount set and the runtime's OWN scheduling constraints both shape the Pod.
        # The latter live in the runtime's PROCESS env (the chart sets them on the runtime
        # Deployment), not in the per-workload spec.env — which is built per-workload by its
        # caller (meeting-api for a bot) — so they ride overlay_env: they
        # shape the Pod without becoming container config the workload never asked for.
        pod = build_pod(
            name=name,
            workload_id=workload_id,
            runnable=runnable,
            env=env,
            namespace=self._ns,
            resources=resources,
            overlay_env={**full, **runtime_scheduling_env()},
            instance=self._instance,
            secret_env=(secret_name, tuple(sorted(hidden))) if hidden else None,
            avoid_nodes=tuple(avoid_nodes),
            test_room=self._test_room if test_room else None,
            bot_placement=(self._bot_placement if runnable.labels.get(CLASS_LABEL) == "bot" else None),
            shm_size=(self._bot_shm_size if runnable.labels.get(CLASS_LABEL) == "bot" else None),
        )
        if self._bot_keys and runnable.labels.get(CLASS_LABEL) == "bot":
            self._mount_bot_keys(pod)
        self._exited.pop(name, None)
        self._oom.discard(name)
        self._stopping.discard(name)
        try:
            self._create(name, workload_id, pod, secret_name, hidden)
            return WorkloadHandle(id=workload_id, impl=name)
        except ApiError as exc:
            if exc.status != 409:                        # 409 AlreadyExists: the name is taken
                raise
        # The name is deterministic, so a workload id that ran before (a chat's next turn) finds its
        # previous Pod still there. Ours and finished: remove it and start again. Ours and still
        # running: that IS the workload — no duplicate. Not ours: never touched.
        existing = self._pod(name)
        if existing is not None:
            if not self._ours(existing, workload_id):
                raise RuntimeError(f"pod {name} exists and is not this runtime's workload {workload_id!r}; "
                                   f"not replacing it")
            if (existing.get("status") or {}).get("phase") not in TERMINAL_PHASES:
                return WorkloadHandle(id=workload_id, impl=name)
            self._delete_and_wait(name)
        self._create(name, workload_id, pod, secret_name, hidden)
        return WorkloadHandle(id=workload_id, impl=name)

    def _create(self, name: str, workload_id: str, pod: dict, secret_name: Optional[str],
                hidden: dict[str, str]) -> None:
        """Create the Pod, then (when it has secret-class env) its Secret, owned by the Pod so the
        cluster deletes it with the Pod. The Pod's container waits for the Secret it references; a
        Secret that cannot be created takes the Pod down with it. The Secret is named per
        incarnation, so the runtime only ever creates Secrets: it never reads or deletes one."""
        created = self._post("pods", pod)
        if not secret_name:
            return
        try:
            uid = ((created.get("metadata") or {}).get("uid")
                   or ((self._pod(name) or {}).get("metadata") or {}).get("uid"))
            if not uid:
                raise RuntimeError(f"pod {name} has no uid to own its env Secret")
            secret = {
                "apiVersion": "v1", "kind": "Secret", "type": "Opaque",
                "metadata": {
                    "name": secret_name,
                    "labels": {MANAGED_LABEL: "true", WORKLOAD_ID_LABEL: k8s_label_value(workload_id),
                               INSTANCE_LABEL: k8s_label_value(self._instance)},
                    "ownerReferences": [{"apiVersion": "v1", "kind": "Pod", "name": name, "uid": uid}],
                },
                "stringData": dict(hidden),
            }
            self._post("secrets", secret)
        except Exception:
            self._delete_pod(name)
            raise

    def _mount_bot_keys(self, pod: dict) -> None:
        """Mount the operator's key list, when it is there. Without it the bot starts and refuses bundles."""
        try:
            key = bot_keys.list_key(*api_server.call("GET", self._path("configmaps", self._bot_keys)))
        except Exception as exc:  # noqa: BLE001 — no answer costs the bot its bundles, never its start
            log.warning("%s %s gives no bundle keys, so bots start with their image's own list: %s",
                        bot_keys.BOT_KEYS_ENV, self._bot_keys, exc)
            return
        bot_keys.mount(pod, self._bot_keys, key)

    def _pod(self, name: str) -> Optional[dict]:
        """The Pod object (verb get), or None when the API server does not answer it with one."""
        path = self._path("pods", name)
        try:
            status, obj = api_server.call("GET", path)
        except Exception as exc:  # noqa: BLE001
            log.warning("get pod %s: %s", name, exc)
            return None
        if status not in (200, 404):
            log.warning("%s", ApiError("GET", path, status, obj))
        return obj if status == 200 and obj else None

    def _ours(self, pod: dict, workload_id: str) -> bool:
        """Spawned by this runtime for this workload: the managed label, this workload id (the
        annotation, else the label a pre-annotation Pod carries), and this instance (or none, a Pod
        from before the instance label)."""
        meta = pod.get("metadata") or {}
        labels, notes = meta.get("labels") or {}, meta.get("annotations") or {}
        if labels.get(MANAGED_LABEL) != "true":
            return False
        if (notes.get(WORKLOAD_ID_LABEL) or labels.get(WORKLOAD_ID_LABEL)) not in (
                workload_id, k8s_label_value(workload_id)):
            return False
        return labels.get(INSTANCE_LABEL) in (None, k8s_label_value(self._instance))

    def _delete_and_wait(self, name: str, timeout: float = 60.0) -> None:
        self._delete_pod(name)
        deadline = time.time() + timeout
        while self._pod(name) is not None:
            if time.time() > deadline:
                raise RuntimeError(f"pod {name} did not go away within {int(timeout)}s")
            time.sleep(0.5)

    def seccomp_profile_state(self, runnable: Runnable) -> str:
        """Whether the Pod names a Localhost profile. The file is on the node, where the runtime cannot look."""
        return "configured" if runnable.scheduling.seccomp_profile else "not configured"

    def find(self, workload_id: str) -> Optional[WorkloadHandle]:
        """Re-derive a handle for a workload whose in-process handle was lost (restart): the Pod
        name is deterministic (``prefix + workload_id``); an existing Pod of this runtime's for this
        workload (any phase) is found. A Pod of that name that is not ours is never reached."""
        name = self._pname(workload_id)
        pod = self._pod(name)
        if pod is None or not self._ours(pod, workload_id):
            return None
        return WorkloadHandle(id=workload_id, impl=name)

    def list_workload_containers(self, workload_id: Optional[str] = None, running_only: bool = False,
                                 timeout_s: Optional[float] = None) -> Optional[list[dict]]:
        """Discover the workload Pods THIS backend spawned — for boot re-adoption. Label-selected
        only (``runtime.managed=true`` and this runtime's ``runtime.instance``): a name-prefix
        fallback is unsafe in a shared namespace (the chart's own service Pods can share the prefix),
        and another release's Pods are not ours. Never raises.

        Pods with NO ``runtime.instance`` label were spawned by a runtime from before the label
        (0.12): a bot still in its meeting across the upgrade. ``_owns`` already treats such a Pod
        as this runtime's (find/stop reach it), so adoption takes it too — otherwise meeting-api
        sees the live bot as untracked and, after its escalation window, fails the meeting under it.
        ``RUNTIME_K8S_ADOPT_UNLABELLED=false`` leaves them out (two releases sharing a namespace
        across an upgrade). ``workload_id`` narrows both selectors to that workload's label.
        ``running_only`` keeps the Pods that may still run, and returns None when the API server did
        not answer, so an empty list means that none runs."""
        selectors = [f"{MANAGED_LABEL}=true,{INSTANCE_LABEL}={k8s_label_value(self._instance)}"]
        if adopt_unlabelled():
            selectors.append(f"{MANAGED_LABEL}=true,!{INSTANCE_LABEL}")
        if workload_id is not None:
            selectors = [f"{s},{WORKLOAD_ID_LABEL}={k8s_label_value(workload_id)}" for s in selectors]
        out: list[dict] = []
        seen: set[str] = set()
        deadline = time.monotonic() + timeout_s if timeout_s else None
        for selector in selectors:
            left = None if deadline is None else deadline - time.monotonic()
            listed = None if left is not None and left <= 0 else self._list_by_selector(selector, left)
            if listed is None:
                if running_only:
                    return None
                continue
            for item in listed:
                if item["name"] not in seen and (item["running"] or not running_only):
                    seen.add(item["name"])
                    out.append(item)
        return out

    def _list_by_selector(self, selector: str, timeout_s: Optional[float] = None) -> Optional[list[dict]]:
        """The Pods the selector names; None when the API server did not answer."""
        wait = {"timeout": timeout_s} if timeout_s else {}
        try:
            status, listed = api_server.call("GET", self._path("pods"), params={"labelSelector": selector}, **wait)
            if status != 200:
                return None
            out = []
            for pod in listed.get("items") or []:
                meta = pod.get("metadata", {})
                # The annotation carries the id verbatim; the label may be its safe form (and a Pod
                # from before the annotation carries only the label, which was then the id itself).
                wid = ((meta.get("annotations") or {}).get(WORKLOAD_ID_LABEL)
                       or (meta.get("labels") or {}).get(WORKLOAD_ID_LABEL))
                if not wid:
                    continue
                phase = pod.get("status", {}).get("phase")
                running = phase in ("Pending", "Running") and not _deletion_overdue(pod)
                exit_code: Optional[int] = None
                oom = False
                if not running:
                    exit_code = 0 if phase == "Succeeded" else 1
                    for cs in pod.get("status", {}).get("containerStatuses", []):
                        term = cs.get("state", {}).get("terminated")
                        if term and "exitCode" in term:
                            exit_code = int(term["exitCode"])
                            oom = _is_oom(term)
                out.append({
                    "workload_id": wid,
                    "name": meta.get("name", self._pname(wid)),
                    "running": running,
                    "annotations": meta.get("annotations") or {},
                    "exit_code": exit_code,
                    "oom": oom,
                })
            return out
        except Exception:  # noqa: BLE001 — discovery is a boot aid; it must never crash the boot
            return None

    def exit_code(self, h: WorkloadHandle) -> Optional[int]:
        name = h._impl  # type: ignore[attr-defined]
        if name in self._exited:
            return self._exited[name]
        path = self._path("pods", name)
        try:
            code_http, pod = api_server.call("GET", path)
        except Exception as exc:  # noqa: BLE001 — no answer: unknown, not gone
            log.warning("get pod %s: %s; its state is unknown, asked again on the next poll", name, exc)
            return None
        if code_http == 404:
            if name in self._stopping:
                # This backend deleted it to stop it: its going is the stop it was asked for.
                self._stopping.discard(name)
                self._keep_exit(name, 0)
                return 0
            # Gone with no exit seen: a lost node, or a delete by someone else (another runtime instance
            # during a rollout too). Whether it finished its work cannot be known, so it does not read as
            # a clean exit.
            log.info("pod %s is gone and its exit was never observed; it is taken as failed", name)
            self._keep_exit(name, 1)
            return 1
        if code_http != 200:
            # A 5xx or a refusal says nothing about the Pod: reporting it gone (exit 0) would end a
            # live workload's record during a short API outage. Unknown is "still running".
            log.warning("%s; the pod's state is unknown, asked again on the next poll", ApiError("GET", path, code_http, pod))
            return None
        status = pod.get("status", {})
        phase = status.get("phase")
        if phase not in TERMINAL_PHASES:
            if not _deletion_overdue(pod):
                return None                              # still scheduling / running
            log.warning("pod %s, deletion deadline %s, is still there at %s; its node has not confirmed "
                        "the end, and it is taken as ended", name, pod["metadata"]["deletionTimestamp"],
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            self._keep_exit(name, 1)
            return 1
        code = 0
        if phase == "Failed":
            code = 1
            for cs in status.get("containerStatuses", []):
                term = cs.get("state", {}).get("terminated")
                if term and "exitCode" in term:
                    code = int(term["exitCode"])
                    if _is_oom(term):
                        self._oom.add(name)
                    break
        # The exit is now observed (the Runtime records it from this answer): the finished Pod is
        # removed so finished workloads do not pile up, and its code is kept for later polls.
        self._keep_exit(name, code)
        self._stopping.discard(name)
        self._delete_pod(name)
        return code

    def _keep_exit(self, name: str, code: int) -> None:
        """Keep an observed exit for later polls, at most ``EXITS_KEPT`` of them."""
        self._exited.pop(name, None)
        self._exited[name] = code
        while len(self._exited) > EXITS_KEPT:
            oldest = next(iter(self._exited))
            del self._exited[oldest]
            self._oom.discard(oldest)

    def oom_killed(self, h: WorkloadHandle) -> bool:
        """The exit that ``exit_code`` observed was the kernel killing the container over its memory limit."""
        return h._impl in self._oom  # type: ignore[attr-defined]

    def terminate(self, h: WorkloadHandle) -> None:      # graceful: SIGTERM + grace, then SIGKILL
        self._delete_pod(h._impl, grace_sec=stop_grace_sec(), refused_raises=True)  # type: ignore[attr-defined]
        self._stopping.add(h._impl)  # type: ignore[attr-defined]

    def kill(self, h: WorkloadHandle) -> None:           # force: immediate SIGKILL + drop the object
        self._delete_pod(h._impl, grace_sec=0, refused_raises=True)  # type: ignore[attr-defined]
        self._stopping.add(h._impl)  # type: ignore[attr-defined]

    def cleanup(self, h: WorkloadHandle) -> None:
        self._stopping.discard(h._impl)  # type: ignore[attr-defined]
        self._delete_pod(h._impl, grace_sec=0, refused_raises=True)  # type: ignore[attr-defined]
        self._exited.pop(h._impl, None)  # type: ignore[attr-defined]
        self._oom.discard(h._impl)  # type: ignore[attr-defined]
