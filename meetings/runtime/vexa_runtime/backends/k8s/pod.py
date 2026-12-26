"""The complete Pod manifest for one workload. The Runtime owns the whole object, so the container can
carry the CPU and memory requests and limits a namespace quota admits on.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Mapping, Optional

from vexa_runtime.backends.k8s import affinity, placement as pod_scheduling
from vexa_runtime.backends.stop_grace import stop_grace_sec
from vexa_runtime.backends.k8s.secrets import (
    CRED_VOLUME_PREFIX,
    EXTRA_CA_ENV,
    SECRET_MOUNTS_ENV,
    apply_extra_ca,
    apply_secret_mount_check,
    extra_ca,
    refused_secret_mount,
    scheduling_json,
)
from vexa_runtime.profiles.runnable import MODEL_ROUTE_ENV, ROUTE_SUBSCRIPTION, Runnable
from vexa_runtime.profiles.sizing import ProfileResources
from vexa_runtime.spec.mounts import k8s_volume_mounts
from vexa_runtime.spec.shapes import Resources


MANAGED_LABEL = "runtime.managed"

#: Which runtime spawned the Pod (the Helm release); adoption selects on it, so two releases in one
#: namespace never adopt each other's Pods.
INSTANCE_LABEL = "runtime.instance"

#: The workload id rides both a label (selectable, so it must be a valid label value) and an
#: annotation of the same key (the id verbatim, whatever its shape). Adoption reads the annotation.
WORKLOAD_ID_LABEL = "runtime.workload_id"

#: Read by the Kubernetes cluster autoscaler: "false" keeps the Pod's node out of scale-down.
SAFE_TO_EVICT_ANNOTATION = "cluster-autoscaler.kubernetes.io/safe-to-evict"

#: A sign-in browser session (meeting-api's bot-accounts brick spawns it as ``bs-<session id>``) is the
#: one workload another service dials: meeting-api probes its noVNC on 6080 and relays the view. A bare
#: Pod name resolves to nothing in cluster DNS, so such a Pod gets ``hostname`` = its name and
#: ``subdomain`` = the chart's headless Service (``vexa-bs``), which publishes
#: ``<pod>.vexa-bs.<namespace>.svc.cluster.local``. ``SUBDOMAIN_LABEL`` is what that Service selects on.
#: No other workload gets an address.
BROWSER_SESSION_PREFIX = "bs-"
SUBDOMAIN_ENV = "RUNTIME_BROWSER_SESSION_SUBDOMAIN"
DEFAULT_SUBDOMAIN = "vexa-bs"
SUBDOMAIN_LABEL = "runtime.subdomain"


def browser_session_subdomain(workload_id: str, env: Optional[dict] = None) -> Optional[str]:
    """The headless Service a workload is published under, or None (every workload but a sign-in
    browser session). The name is operator configuration (the chart's Service), default ``vexa-bs``."""
    if not workload_id.startswith(BROWSER_SESSION_PREFIX):
        return None
    name = ((env if env is not None else os.environ).get(SUBDOMAIN_ENV) or "").strip() or DEFAULT_SUBDOMAIN
    return name


#: A browser workload's /dev/shm: Chromium keeps its renderer buffers there and runs without
#: --disable-dev-shm-usage, while a container's own /dev/shm is commonly 64Mi. The volume is
#: memory-backed, so what the browser writes to it counts against the container's memory limit.
#: The Docker backend's counterpart is DOCKER_SHM_SIZE.
BOT_SHM_SIZE_ENV = "RUNTIME_K8S_BOT_SHM_SIZE"
DEFAULT_BOT_SHM_SIZE = "2Gi"
SHM_VOLUME = "dshm"
_MEMORY_QUANTITY = re.compile(r"^[1-9][0-9]*(Ki|Mi|Gi|k|M|G)?$")


def bot_shm_size(env: Mapping[str, str]) -> Optional[str]:
    """The operator's size for a browser workload's ``/dev/shm``, or None when it is ``0`` (the
    container runtime's own /dev/shm). Raises :class:`ValueError` naming the setting."""
    raw = (env.get(BOT_SHM_SIZE_ENV) or "").strip() or DEFAULT_BOT_SHM_SIZE
    if raw == "0":
        return None
    if not _MEMORY_QUANTITY.match(raw):
        raise ValueError(f"{BOT_SHM_SIZE_ENV} must be a memory quantity such as 2Gi or 512Mi, or 0 for none")
    return raw


def apply_shm(spec: dict, container: dict, size: str) -> None:
    """Mount a memory-backed volume of at most ``size`` at the container's ``/dev/shm``."""
    spec["volumes"] = [*spec.get("volumes", []),
                       {"name": SHM_VOLUME, "emptyDir": {"medium": "Memory", "sizeLimit": size}}]
    container["volumeMounts"] = [*container.get("volumeMounts", []),
                                 {"name": SHM_VOLUME, "mountPath": "/dev/shm"}]


# A workload id is the caller's (capitals, `_`,
# past 63 characters), but a Pod name, a container name and a label value are not.
_DNS1123_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_LABEL_VALUE = re.compile(r"^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$")
_NAME_MAX = 63
_HASH_LEN = 10


def k8s_name(raw: str) -> str:
    """A Pod or container name for ``raw``: ``raw`` itself when it is already a DNS-1123 label of at
    most 63 characters (so bots and existing Pods keep their names), else lowercased, reduced to
    ``[a-z0-9-]``, cut to fit and suffixed with a hash of ``raw``, so two ids that differ only in case
    or in a dropped character never share a name. Deterministic: a restarted runtime re-derives it."""
    if len(raw) <= _NAME_MAX and _DNS1123_LABEL.match(raw):
        return raw
    base = re.sub(r"-+", "-", re.sub(r"[^a-z0-9-]", "-", raw.lower())).strip("-")
    digest = hashlib.sha256(raw.encode()).hexdigest()[:_HASH_LEN]
    base = base[: _NAME_MAX - _HASH_LEN - 1].rstrip("-")
    return f"{base}-{digest}" if base else digest


def k8s_label_value(raw: str) -> str:
    """A label value for ``raw``: ``raw`` itself when valid, else :func:`k8s_name` of it."""
    if raw == "" or (len(raw) <= _NAME_MAX and _LABEL_VALUE.match(raw)):
        return raw
    return k8s_name(raw)


# The extended-resource name a GPU request carries. Kubernetes requires extended resources on the
# LIMITS side; the request is set equal to the limit automatically, and a requests-side entry that
# differs is rejected — so runtime.v1's single `gpu` count maps to limits only.
GPU_RESOURCE = "nvidia.com/gpu"

# The runtime's OWN scheduling constraints, serialized as JSON by the chart from
# global.tolerations / global.nodeSelector (see runtime/deployment.yaml). A spawned workload is a bare
# Pod — NOT a Deployment child — so it inherits none of the runtime Deployment's
# scheduling directives; on an all-tainted pool it sits Pending forever and the meeting silently fails.
# These knobs let the spawn override carry the runtime's own constraints so the Pod schedules wherever
# the runtime itself is allowed to run.
TOLERATIONS_ENV = "RUNTIME_K8S_TOLERATIONS"      # JSON array of toleration objects
NODE_SELECTOR_ENV = "RUNTIME_K8S_NODE_SELECTOR"  # JSON object of node-label selectors


def runtime_scheduling_env() -> dict[str, str]:
    """The runtime's own scheduling knobs from its PROCESS env (set by the chart on the runtime
    Deployment). Overlaid onto the per-workload spawn env for ``pod_overrides`` — spec.env cannot
    carry these: it is built per-workload by its caller (meeting-api for a bot),
    whereas the scheduling constraints are a property of the runtime/backend."""
    return {k: os.environ[k] for k in (TOLERATIONS_ENV, NODE_SELECTOR_ENV, SECRET_MOUNTS_ENV, EXTRA_CA_ENV)
            if os.environ.get(k)}


#: The only Pod-level keys the env-derived overlay (``pod_overrides``) may set, and the only
#: container keys it may merge onto the generated container. Anything else it carried would be
#: dropped by ``build_pod``: the overlay can never set a Pod's service account, its token mount,
#: its service-link env or its pull secrets.
OVERLAY_SPEC_KEYS = ("volumes", "tolerations", "nodeSelector")
OVERLAY_CONTAINER_KEYS = ("volumeMounts",)


def pod_overrides(env: dict[str, str], *, container_name: str,
                  credential_mounts: bool = False) -> Optional[dict]:
    """The env-derived OVERLAY ``build_pod`` merges onto a spawned Pod's spec. It carries two
    independent seams:

      * the workspace store mount set: the store PVC (``VEXA_WORKSPACE_MOUNT_SOURCE`` = the
        claim name on k8s) exposes every in-store workspace via per-mount subPath volumeMounts;
      * the runtime's scheduling constraints (``RUNTIME_K8S_TOLERATIONS`` / ``RUNTIME_K8S_NODE_SELECTOR``)
        so the bare Pod — which inherits none of the runtime Deployment's scheduling —
        lands where the runtime itself is allowed to run instead of stranding Pending on a tainted pool.

    The overlay is built whenever EITHER seam is present; returns None only when neither is (nothing
    to merge). Building it for scheduling alone is load-bearing: a plain meeting bot has no workspace
    PVC, so a volumes-only early return would silently drop its tolerations and re-create the bug.
    ``credential_mounts`` (the profile's, never the spec's) decides whether the runtime's
    credential-file Secrets are mounted, and only into a workload whose model route is the
    subscription (``profiles.hands_subscription``). Pure/env-driven → unit-tested offline (no cluster)."""
    pvc = env.get("VEXA_WORKSPACE_MOUNT_SOURCE")
    root = env.get("VEXA_WORKSPACE_MOUNT_TARGET")
    volumes, volume_mounts = k8s_volume_mounts(env, pvc_name=pvc or "", store_target=root or "")
    tolerations = scheduling_json(env, TOLERATIONS_ENV, list)
    node_selector = scheduling_json(env, NODE_SELECTOR_ENV, dict)
    # credential files go only to a workload whose profile asks for them; a meeting bot never needs
    # a model credential and must not carry one
    secret_mounts = scheduling_json(env, SECRET_MOUNTS_ENV, list) if credential_mounts else None
    for i, sm in enumerate(secret_mounts or ()):
        why = refused_secret_mount(sm)
        if why:
            raise ValueError(f"{SECRET_MOUNTS_ENV}[{i}] refused: {why}")
    # the Secrets are subscription files: checked for every worker, mounted only into one whose
    # model route is the subscription (profiles.hands_subscription)
    if (env.get(MODEL_ROUTE_ENV) or "") != ROUTE_SUBSCRIPTION:
        secret_mounts = None
    for i, sm in enumerate(secret_mounts or ()):
        name = f"{CRED_VOLUME_PREFIX}{i}-{sm['secret']}"[:63].rstrip("-")
        # only the named key is projected into the volume, so nothing else of the Secret is there
        volumes.append({"name": name, "secret": {"secretName": sm["secret"],
                                                 "items": [{"key": sm["file"], "path": sm["file"]}]}})
        # single-FILE mount (subPath): the surrounding directory stays writable — required by
        # harnesses that treat their config dir as state (state kept beside the file); mountPath
        # is the file's full path and `file` is the Secret key
        volume_mounts.append({"name": name, "mountPath": sm["mountPath"], "readOnly": True,
                              "subPath": sm["file"]})
    if not volumes and not tolerations and not node_selector:
        return None
    # ``containers`` is emitted ONLY when volumeMounts force it (the workspace-store seam);
    # pod-level fields (tolerations/nodeSelector) shape the Pod without touching the list. Keeping
    # the overlay minimal is what lets ``build_pod`` merge it BY CONTAINER NAME onto the generated
    # container instead of replacing it.
    #
    # Why the merge has to be OURS (the failure this minimal shape is only safe against because
    # ``build_pod`` exists): ``kubectl run --overrides`` merges the containers LIST by replacement
    # (json-merge, not strategic), so a partial containers entry under that path wipes the generated
    # container — image, env, command — and the API server rejects the Pod
    # (`spec.containers[0].image: Required value`), killing the spawn instantly. Proven live
    # 2026-08-23: the volumeMounts-only entry here was rejected by the API server on the first real
    # spawn with mounts on k8s (bots never mount, so the M2 bot proof never exercised it). The
    # answer was briefly to emit the COMPLETE container here; owning the whole Pod object in
    # ``build_pod`` replaced that workaround and let the overlay go back to being minimal.
    spec: dict = {}
    if volume_mounts:
        spec["containers"] = [{"name": container_name, "volumeMounts": volume_mounts}]
    if volumes:
        spec["volumes"] = volumes
    if tolerations:
        spec["tolerations"] = tolerations
    if node_selector:
        spec["nodeSelector"] = node_selector
    return {"spec": spec}


def resource_requirements(resources: Optional[Resources]) -> Optional[dict]:
    """Map the effective ``Resources`` to a container's ``resources`` block.

    v1 carries ONE value per dimension, so cpu/memory set BOTH the request and the limit — the
    minimum non-breaking contract for a namespace whose ResourceQuota requires each container to
    declare both, and Guaranteed QoS for the workload. The sealed contract does not model separate
    request/limit semantics and this mapping does not invent them. The one exception is deployment
    config, not contract: a profile's ``ProfileResources.cpuLimit`` (``RUNTIME_BOT_CPU_LIMIT`` for
    the meeting bot) raises the CPU limit above the CPU request, which makes the Pod Burstable.

    ``0`` is schema-legal but meaningless as a Kubernetes quantity (a zero request is not "unset" to
    a quota), so it is treated as unset. All-unset ⇒ None: no ``resources`` key is emitted at all
    and the spawn is byte-identical to the pre-sizing behaviour."""
    if resources is None:
        return None
    requests: dict[str, str] = {}
    limits: dict[str, str] = {}
    if resources.cpu:
        # millicores: the canonical k8s CPU quantity, and exact for the fractional values v1 allows
        # (0.5 → "500m") where a bare float would serialize as an unstable "0.5".
        requests["cpu"] = f"{round(resources.cpu * 1000)}m"
        cpu_limit = resources.cpuLimit if isinstance(resources, ProfileResources) else None
        limits["cpu"] = f"{round((cpu_limit or resources.cpu) * 1000)}m"
    if resources.memoryMb:
        quantity = f"{resources.memoryMb}Mi"
        requests["memory"] = limits["memory"] = quantity
    if resources.gpu:
        limits[GPU_RESOURCE] = str(resources.gpu)          # extended resource: limits side only
    block: dict[str, dict[str, str]] = {}
    if requests:
        block["requests"] = requests
    if limits:
        block["limits"] = limits
    return block or None


def build_pod(
    *,
    name: str,
    workload_id: str,
    runnable: Runnable,
    env: dict[str, str],
    namespace: Optional[str],
    resources: Optional[Resources],
    overlay_env: Optional[dict[str, str]] = None,
    instance: str = "",
    secret_env: Optional[tuple[str, tuple[str, ...]]] = None,
    avoid_nodes: tuple[str, ...] = (),
    test_room: Optional[pod_scheduling.PlacementForTestRooms] = None,
    bot_placement: Optional[pod_scheduling.BotPlacement] = None,
    shm_size: Optional[str] = None,
) -> dict:
    """The COMPLETE Pod object a spawn submits — every field the workload needs, in one manifest.

    Why a whole object rather than ``kubectl run --overrides``: that flag merges the container LIST
    by REPLACEMENT (JSON merge patch), so any partial ``containers`` entry erases the generated
    container's image/env/command and the API server rejects the Pod outright. Owning the object
    makes the merge OURS and deterministic — the overlay's per-container fields are merged BY
    CONTAINER NAME onto the generated container, so resources, workspace volumeMounts, image,
    command, env, labels and scheduling all coexist instead of clobbering each other.

    ``env`` is the container's env VERBATIM; ``overlay_env`` (default: ``env``) is the wider env the
    pod-shaping overlay is derived from. The profile's ``runnable.scheduling`` is laid on last. They differ because the runtime's own scheduling knobs live
    in its process env, not in the workload's — and must shape the Pod without being injected into
    the workload's container as config.

    Pure and env-driven ⇒ the whole manifest is asserted offline, with no cluster and no kubectl.
    (``kubectl run --dry-run=client`` is NOT a viable generator here: v1.34 performs API discovery
    before generating and exits 1 with no output when no server is reachable.)"""
    hidden_keys = set(secret_env[1]) if secret_env else set()
    if runnable.credential_mounts:
        # Where the workload's harness finds the credential Secrets is profile data; a value the
        # spec already sets wins (also when that value rides the workload's Secret).
        env = {**{k: v for k, v in runnable.credential_env.items() if k not in hidden_keys}, **env}
    container: dict = {
        "name": name,
        "image": runnable.image,
        "env": [{"name": k, "value": v} for k, v in env.items()],
    }
    if secret_env:
        # ``(secret name, keys)``: values that are credentials reach the container by reference to
        # the workload's own Secret, never as literal values in the Pod spec.
        secret_name, keys = secret_env
        container["env"] += [{"name": k, "valueFrom": {"secretKeyRef": {"name": secret_name, "key": k}}}
                             for k in keys]
    if runnable.command:
        # Explicit argv REPLACES the image ENTRYPOINT. Absent ⇒ the image's own entrypoint boots,
        # which is what the shipped meeting-bot image requires (#675).
        container["command"] = list(runnable.command)
    requirements = resource_requirements(resources)
    if requirements:
        container["resources"] = requirements

    metadata: dict = {
        "name": name,
        # Adoption labels (the orphaned-live-bot fix): a recreated runtime re-discovers its
        # still-running Pods by this label pair and re-registers them (see the Runtime's adopt()).
        "labels": {MANAGED_LABEL: "true", WORKLOAD_ID_LABEL: k8s_label_value(workload_id),
                   **({INSTANCE_LABEL: k8s_label_value(instance)} if instance else {}),
                   **runnable.labels},
        # The id verbatim — the label above may be its safe form. The cluster autoscaler never
        # removes the node under a running workload (it is not restartable elsewhere).
        "annotations": {**runnable.annotations, WORKLOAD_ID_LABEL: workload_id, SAFE_TO_EVICT_ANNOTATION: "false"},
    }
    if namespace:
        metadata["namespace"] = namespace
    subdomain = browser_session_subdomain(workload_id)
    if subdomain:
        metadata["labels"][SUBDOMAIN_LABEL] = subdomain

    # restart=Never: the Runtime owns restart policy, so the Pod must not resurrect itself.
    # A workload is not a cluster client: it gets no ServiceAccount token, and no service-link env
    # enumerating every Service in the namespace.
    pod: dict = {
        "apiVersion": "v1",
        "kind": "Pod",
        "metadata": metadata,
        # The same stop grace for every Pod this builds, whoever deletes it gracefully (the runtime, a node drain, an
        # API eviction, a preemption): the workload plans its end inside it (a meeting bot's watchdog stands 2 s under
        # it). A kubelet eviction under node pressure does not wait for it.
        "spec": {"containers": [container], "restartPolicy": "Never",
                 "automountServiceAccountToken": False, "enableServiceLinks": False,
                 "terminationGracePeriodSeconds": stop_grace_sec()},
    }
    if subdomain:
        # ``name`` is already a DNS-1123 label (k8s_name), so it is a valid hostname as it stands.
        pod["spec"]["hostname"] = name
        pod["spec"]["subdomain"] = subdomain

    overlay_source = env if overlay_env is None else overlay_env
    overlay = (pod_overrides(overlay_source, container_name=name,
                             credential_mounts=runnable.credential_mounts) or {}).get("spec", {})
    # An explicit allow-list: only these overlay keys reach the Pod; any other is dropped.
    for key in OVERLAY_SPEC_KEYS:
        if overlay.get(key):
            pod["spec"][key] = overlay[key]
    for overlay_container in overlay.get("containers", []):
        if overlay_container.get("name") != name:
            continue                                       # merge BY NAME — never by position
        for key in OVERLAY_CONTAINER_KEYS:
            if key in overlay_container:
                container[key] = overlay_container[key]
    if shm_size:
        apply_shm(pod["spec"], container, shm_size)
    # The profile's own placement (operator configuration, validated at boot): its node selector
    # and tolerations, when set, replace the runtime-wide ones above; its priority class and pull
    # secrets have no runtime-wide counterpart. Nothing here comes from the workload's env.
    runnable.scheduling.apply(pod["spec"])
    # The one caller placement hint: a join retry's preferred anti-affinity to the nodes the
    # meeting's earlier attempts ran on (affinity.apply_avoid_nodes). Merged, never replacing.
    affinity.apply_avoid_nodes(pod["spec"], avoid_nodes)
    # A test-room bot (its spawn's resourceClass is test_room_*): its own node selector, tolerations
    # and packing preference, which no other Pod gets. None ⇒ not a test-room bot.
    if test_room is not None:
        test_room.apply(pod, runnable.labels, avoid_nodes)
    # A meeting bot: pack onto the busiest node with room and steer away from nodes marked as
    # draining (pod_scheduling.BotPlacement). Soft preferences only; both off unless configured.
    if bot_placement is not None:
        bot_placement.apply(pod["spec"], runnable.labels, avoid_nodes, test_room is not None)
    # The node this Pod lands on, for the workload to report (downward API). The runtime's value,
    # never the caller's: a literal of the same name in the spec env is dropped.
    if runnable.node_name_env:
        container["env"] = [e for e in container.get("env", []) if e.get("name") != runnable.node_name_env]
        container["env"].append({"name": runnable.node_name_env,
                                 "valueFrom": {"fieldRef": {"fieldPath": "spec.nodeName"}}})
    # Hardening, last so no overlay replaces it: every capability dropped but the ones the profile
    # keeps (the operator may narrow them per class, e.g. to none under OpenShift's restricted SCC),
    # no privilege escalation, the runtime's default seccomp profile unless the operator names the
    # class's own (meeting bots: the node-installed profile Chromium's sandbox needs), and non-root
    # where the image runs as one.
    keep = runnable.capabilities if runnable.scheduling.capabilities is None else runnable.scheduling.capabilities
    seccomp = ({"type": "Localhost", "localhostProfile": runnable.scheduling.seccomp_profile}
               if runnable.scheduling.seccomp_profile else {"type": "RuntimeDefault"})
    security: dict = {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]},
                      "seccompProfile": seccomp}
    if keep:
        security["capabilities"]["add"] = list(keep)
    if runnable.run_as_non_root:
        security["runAsNonRoot"] = True
    container["securityContext"] = security
    # The Pod's identity, last of the placement steps: no ServiceAccount token, no service-link env,
    # the namespace's default ServiceAccount, and no pull secret but the class's configured ones
    # (RUNTIME_K8S_<CLASS>_IMAGE_PULL_SECRETS), whatever any step above did.
    pin_pod_identity(pod["spec"], runnable.scheduling.image_pull_secrets)
    # The Secret-mounted keys' content, after hardening so the init container copies it.
    apply_secret_mount_check(pod["spec"], container)
    # Corporate TLS inspection: the operator's CA, after hardening so the init container copies it.
    ca = extra_ca(overlay_source)
    if ca:
        apply_extra_ca(pod["spec"], container, ca)
    return pod


def pin_pod_identity(pod_spec: dict, image_pull_secrets: tuple[str, ...]) -> None:
    """Hold a spawned Pod's ``spec`` (in place) to: ``automountServiceAccountToken`` false,
    ``enableServiceLinks`` false, no ``serviceAccountName`` / ``serviceAccount`` (the namespace's
    default, whose token is not mounted), and ``imagePullSecrets`` exactly the configured
    ``image_pull_secrets`` (absent when none is configured)."""
    pod_spec["automountServiceAccountToken"] = False
    pod_spec["enableServiceLinks"] = False
    pod_spec.pop("serviceAccountName", None)
    pod_spec.pop("serviceAccount", None)
    if image_pull_secrets:
        pod_spec["imagePullSecrets"] = [{"name": n} for n in image_pull_secrets]
    else:
        pod_spec.pop("imagePullSecrets", None)
