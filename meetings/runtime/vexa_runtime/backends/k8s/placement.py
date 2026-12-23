"""pod_scheduling.py — where the k8s backend places one kind of workload's Pods, as profile data.

An operator running bots and agent workers on their own node pool (a dedicated, tainted pool; a
pull secret for a private registry; a priority class below the customer's) sets these per profile.
They are the runtime's own configuration, never the caller's:

* read from the runtime's process environment, ``RUNTIME_K8S_<CLASS>_*``, once, when the profile
  registry is built at boot (``profiles.default_registry``);
* validated there, so a malformed value stops the boot by name instead of stranding a meeting's Pod
  at spawn time;
* carried on the profile's ``Runnable``. A spec cannot reach them: ``WorkloadSpec`` has no such
  field, and a spec env key under ``RUNTIME_K8S_`` is dropped (``workload_env``).

A toleration with no key (it tolerates every taint) or for a control-plane or system taint
(``node-role.kubernetes.io/control-plane``, ``…/master``, ``CriticalAddonsOnly``) is refused unless
the operator sets ``RUNTIME_K8S_ALLOW_BROAD_TOLERATIONS=true``; the runtime-wide settings are held to
the same rules at boot (:func:`validate_runtime_wide`).

``<prefix>SCHEDULER_NAME`` hands the class's Pods to another scheduler (``spec.schedulerName``), e.g.
an operator's own bin-packing scheduler; unset keeps the cluster's ``default-scheduler``.

Empty is the default for every field and means "nothing of this profile's own": the Pod carries
the runtime-wide ``RUNTIME_K8S_NODE_SELECTOR`` / ``RUNTIME_K8S_TOLERATIONS`` exactly as before. A
profile's own node selector or tolerations, when set, replace the runtime-wide value for that field.

Only the k8s backend applies this; the docker and process backends have no scheduler to tell.

ONE caller hint is the exception: ``WorkloadSpec.avoidNodes``, the nodes a meeting's earlier join
attempts ran on. When Google Meet refuses a bot's knock, meeting-api spawns the next attempt and asks
the runtime to place it elsewhere, so a join is retried from different nodes before the user is told
it failed. It is narrow by construction: at most :data:`MAX_AVOID_NODES` node names,
each validated as a node name, rendered as a PREFERRED node anti-affinity (:func:`apply_avoid_nodes`),
never a required one. A required rule with every node tried would leave the Pod unschedulable, and
the cluster autoscaler would buy a node for it. Every other placement field stays the operator's.

Test-room bots: a meeting-bot spawn whose ``resourceClass`` starts with ``test_room_`` (meeting-api
names it only for the one account its operator configures) is placed by settings of its own, which
reach no other Pod (:class:`PlacementForTestRooms`, read and validated at boot):

* ``RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR`` / ``RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS`` replace the
  profile's and the runtime-wide node selector / tolerations, for test-room Pods only. Tolerations
  without a node selector are refused at boot: a Pod that tolerates a dedicated pool's taint is
  always pinned to that pool too;
* ``RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT`` (1-100; unset or 0 is off) gives a test-room Pod a
  preferred pod affinity to the other test-room bot Pods on a node (topology
  ``kubernetes.io/hostname``), so busy nodes fill before empty ones (:func:`apply_pack`). A Pod that
  carries ``avoidNodes`` gets no such term, so a join retry is never pulled back to a node it leaves.

A test-room Pod carries the label ``vexa.ai/test-room: "true"``. Every other Pod is built exactly as
without these settings.

Meeting-bot packing and draining nodes (:class:`BotPlacement`, read and validated at boot). Both are
soft scheduler preferences, never required terms, so a Pod always schedules wherever it fits; a Pod
already running is never moved. Unset is off, and a bot Pod is then built exactly as without them:

* ``RUNTIME_K8S_BOT_PACKING_WEIGHT`` (1-100; unset or 0 is off) gives every meeting-bot Pod a
  preferred pod affinity to the other meeting-bot Pods on a node (topology ``kubernetes.io/hostname``),
  so the busiest node that still has room is chosen and emptier nodes are left to empty out. A Pod
  that carries ``avoidNodes`` gets no such term, and a test-room Pod keeps only its own packing term;
* ``RUNTIME_K8S_BOT_DRAIN_WEIGHT`` (1-100; unset or 0 is off) gives every meeting-bot Pod a preferred
  node affinity to nodes WITHOUT the node label ``RUNTIME_K8S_BOT_DRAIN_LABEL`` (default
  ``vexa.ai/bot-drain``). Whatever marks the emptiest nodes with that label (an external drain
  controller) thereby steers new bots elsewhere; with every node marked, the preference is a no-op.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Mapping, Optional

#: Suffixes of the settings, after the profile's prefix (``RUNTIME_K8S_BOT_`` …).
NODE_SELECTOR = "NODE_SELECTOR"
TOLERATIONS = "TOLERATIONS"
PRIORITY_CLASS_NAME = "PRIORITY_CLASS_NAME"
IMAGE_PULL_SECRETS = "IMAGE_PULL_SECRETS"
CAPABILITIES = "CAPABILITIES"
SECCOMP_PROFILE = "SECCOMP_PROFILE"
SCHEDULER_NAME = "SCHEDULER_NAME"
SUFFIXES = (NODE_SELECTOR, TOLERATIONS, PRIORITY_CLASS_NAME, IMAGE_PULL_SECRETS, CAPABILITIES, SECCOMP_PROFILE,
            SCHEDULER_NAME)
#: The runtime-wide settings, validated at boot by the same rules as a profile's own.
RUNTIME_WIDE_PREFIX = "RUNTIME_K8S_"
#: The operator's explicit opt-in to tolerations that reach any node or the cluster's own nodes.
ALLOW_BROAD_TOLERATIONS = "RUNTIME_K8S_ALLOW_BROAD_TOLERATIONS"
#: Taints that keep ordinary workloads off control-plane and system nodes. A spawned bot or worker
#: tolerating them would land beside the cluster's own components.
_SYSTEM_TAINT_KEYS = frozenset({"node-role.kubernetes.io/control-plane", "node-role.kubernetes.io/master",
                                "CriticalAddonsOnly"})
_CAPABILITY = re.compile(r"^[A-Z][A-Z0-9_]*$")
#: A Localhost seccomp profile's path, relative to the kubelet's seccomp root: plain segments only.
_LOCALHOST_PROFILE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")

# Kubernetes' own name rules (apimachinery validation): a DNS-1123 subdomain for object names, a
# qualified name for label and taint keys, a label value for selector and toleration values.
_DNS1123_SUBDOMAIN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")
_QUALIFIED_NAME_PART = re.compile(r"^([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9]$")
_TOLERATION_FIELDS = frozenset({"key", "operator", "value", "effect", "tolerationSeconds"})
_TOLERATION_OPERATORS = frozenset({"Equal", "Exists"})
_TAINT_EFFECTS = frozenset({"", "NoSchedule", "PreferNoSchedule", "NoExecute"})
#: How many nodes one spec may ask to avoid: a meeting's join attempts are bounded far below this.
MAX_AVOID_NODES = 10
#: The node label a preferred anti-affinity keys on (set by the kubelet on every node).
HOSTNAME_LABEL = "kubernetes.io/hostname"
#: A spawn's ``resourceClass`` that makes it a test-room bot, and the label its Pod carries.
TEST_ROOM_CLASS_PREFIX = "test_room_"
TEST_ROOM_LABEL = "vexa.ai/test-room"
TEST_ROOM_NODE_SELECTOR = "RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR"
TEST_ROOM_TOLERATIONS = "RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS"
TEST_ROOM_PACKING_WEIGHT = "RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT"
BOT_PACKING_WEIGHT = "RUNTIME_K8S_BOT_PACKING_WEIGHT"
BOT_DRAIN_WEIGHT = "RUNTIME_K8S_BOT_DRAIN_WEIGHT"
BOT_DRAIN_LABEL = "RUNTIME_K8S_BOT_DRAIN_LABEL"
#: The node label that marks a node new meeting bots should avoid, unless the operator names another.
DEFAULT_DRAIN_LABEL = "vexa.ai/bot-drain"
#: The range Kubernetes allows for a preferred scheduling term's weight.
MAX_PACKING_WEIGHT = 100
#: Kubernetes reserves this prefix for its own critical classes (system-node-critical,
#: system-cluster-critical). A spawned workload must never preempt those.
_RESERVED_PRIORITY_PREFIX = "system-"


@dataclass(frozen=True)
class PodScheduling:
    """One profile's Pod placement. Every field empty ⇒ the profile adds nothing to its Pods."""

    node_selector: Mapping[str, str] = field(default_factory=dict)
    tolerations: tuple[Mapping[str, object], ...] = ()
    priority_class_name: str = ""
    image_pull_secrets: tuple[str, ...] = ()
    #: The Linux capabilities the class's containers keep (all others dropped), when the operator
    #: overrides the profile's own list — ``None`` keeps the profile's. OpenShift's restricted SCC
    #: admits no added capability: set ``[]`` there.
    capabilities: Optional[tuple[str, ...]] = None
    #: A Localhost seccomp profile the class's containers run under instead of the runtime's default
    #: (a path relative to the kubelet's seccomp root, the file present on the node). The chart sets
    #: it for meeting bots: the profile that lets Chromium build its sandbox. Empty ⇒ RuntimeDefault.
    seccomp_profile: str = ""
    #: The scheduler that places the class's Pods (``spec.schedulerName``), e.g. an operator's own
    #: bin-packing scheduler. Empty ⇒ the cluster's ``default-scheduler``.
    scheduler_name: str = ""

    def apply(self, pod_spec: dict) -> None:
        """Lay this profile's placement onto a Pod ``spec`` (in place). A set node selector or
        toleration list replaces whatever the runtime-wide setting put there; empty fields leave
        the spec as it is."""
        if self.node_selector:
            pod_spec["nodeSelector"] = dict(self.node_selector)
        if self.tolerations:
            pod_spec["tolerations"] = [dict(t) for t in self.tolerations]
        if self.priority_class_name:
            pod_spec["priorityClassName"] = self.priority_class_name
        if self.image_pull_secrets:
            pod_spec["imagePullSecrets"] = [{"name": n} for n in self.image_pull_secrets]
        if self.scheduler_name:
            pod_spec["schedulerName"] = self.scheduler_name


def _dns1123_subdomain(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 253 and bool(_DNS1123_SUBDOMAIN.match(value))


def validate_avoid_nodes(nodes: object) -> list[str]:
    """``WorkloadSpec.avoidNodes`` as a clean list, or ``ValueError`` naming what is wrong. A Node's
    name is a DNS-1123 subdomain (at most 253 characters); duplicates are dropped, order kept."""
    if not isinstance(nodes, list):
        raise ValueError("avoidNodes must be a list of Kubernetes node names")
    if len(nodes) > MAX_AVOID_NODES:
        raise ValueError(f"avoidNodes names {len(nodes)} nodes; at most {MAX_AVOID_NODES} are allowed")
    clean: list[str] = []
    for node in nodes:
        if not _dns1123_subdomain(node):
            raise ValueError(f"avoidNodes: {node!r} is not a Kubernetes node name "
                             f"(a lowercase DNS-1123 subdomain of at most 253 characters)")
        if node not in clean:
            clean.append(node)
    return clean


def apply_avoid_nodes(pod_spec: dict, nodes) -> None:
    """Lay a PREFERRED anti-affinity to ``nodes`` onto a Pod ``spec`` (in place). Merges with any
    affinity already there: required terms, pod (anti-)affinity and other preferred terms are kept,
    this term is appended. No nodes ⇒ the spec is left as it is."""
    if not nodes:
        return
    term = {"weight": 100, "preference": {"matchExpressions": [
        {"key": HOSTNAME_LABEL, "operator": "NotIn", "values": list(nodes)}]}}
    affinity = pod_spec.setdefault("affinity", {})
    node_affinity = affinity.setdefault("nodeAffinity", {})
    node_affinity.setdefault("preferredDuringSchedulingIgnoredDuringExecution", []).append(term)


def apply_pack(pod_spec: dict, weight: int, match_labels: Mapping[str, str]) -> None:
    """Lay a PREFERRED pod affinity onto a Pod ``spec`` (in place): the scheduler favours nodes that
    already run Pods carrying ``match_labels``, so busy nodes fill first. Merges with any affinity
    already there; this term is appended. ``weight`` 0, or no labels to match (an empty selector
    would match every Pod), ⇒ the spec is left as it is."""
    if not weight or not match_labels:
        return
    term = {"weight": int(weight), "podAffinityTerm": {
        "labelSelector": {"matchLabels": dict(match_labels)}, "topologyKey": HOSTNAME_LABEL}}
    affinity = pod_spec.setdefault("affinity", {})
    pod_affinity = affinity.setdefault("podAffinity", {})
    pod_affinity.setdefault("preferredDuringSchedulingIgnoredDuringExecution", []).append(term)


def is_test_room_class(resource_class: Optional[str]) -> bool:
    return bool(resource_class) and resource_class.startswith(TEST_ROOM_CLASS_PREFIX)


@dataclass(frozen=True)
class PlacementForTestRooms:
    """Where test-room bot Pods land. Every field empty ⇒ only the test-room label is added."""

    node_selector: Mapping[str, str] = field(default_factory=dict)
    tolerations: tuple[Mapping[str, object], ...] = ()
    packing_weight: int = 0

    def apply(self, pod: dict, class_labels: Mapping[str, str], avoid_nodes=()) -> None:
        """Lay the test-room placement onto a whole Pod manifest (in place), after every other
        placement, so its node selector and tolerations replace any set before."""
        pod["metadata"].setdefault("labels", {})[TEST_ROOM_LABEL] = "true"
        spec = pod["spec"]
        if self.node_selector:
            spec["nodeSelector"] = dict(self.node_selector)
        if self.tolerations:
            spec["tolerations"] = [dict(t) for t in self.tolerations]
        if not avoid_nodes and class_labels:
            apply_pack(spec, self.packing_weight, {**class_labels, TEST_ROOM_LABEL: "true"})


def apply_avoid_label(pod_spec: dict, weight: int, label_key: str) -> None:
    """Lay a PREFERRED node affinity to nodes that do NOT carry ``label_key`` onto a Pod ``spec`` (in
    place). Merges with any affinity already there; this term is appended. ``weight`` 0 or no key ⇒
    the spec is left as it is."""
    if not weight or not label_key:
        return
    term = {"weight": int(weight), "preference": {"matchExpressions": [
        {"key": label_key, "operator": "DoesNotExist"}]}}
    affinity = pod_spec.setdefault("affinity", {})
    node_affinity = affinity.setdefault("nodeAffinity", {})
    node_affinity.setdefault("preferredDuringSchedulingIgnoredDuringExecution", []).append(term)


@dataclass(frozen=True)
class BotPlacement:
    """Packing and draining-node preferences for meeting-bot Pods. Both weights 0 ⇒ nothing added."""

    packing_weight: int = 0
    drain_weight: int = 0
    drain_label: str = DEFAULT_DRAIN_LABEL

    def apply(self, pod_spec: dict, class_labels: Mapping[str, str], avoid_nodes=(),
              test_room: bool = False) -> None:
        """Lay the preferences onto a meeting-bot Pod ``spec`` (in place). The packing term is
        skipped for a join retry (it must not be pulled back to a node it leaves) and for a
        test-room Pod (which packs by its own setting)."""
        apply_avoid_label(pod_spec, self.drain_weight, self.drain_label)
        if not avoid_nodes and not test_room and class_labels:
            apply_pack(pod_spec, self.packing_weight, class_labels)


def bot_placement_from_env(env: Mapping[str, str]) -> BotPlacement:
    """The meeting-bot packing and draining settings in ``env``, validated. Raises
    :class:`ValueError` naming the setting."""
    label = (env.get(BOT_DRAIN_LABEL) or "").strip() or DEFAULT_DRAIN_LABEL
    if not _qualified_name(label):
        raise ValueError(f"{BOT_DRAIN_LABEL} is not a valid node label key")
    return BotPlacement(packing_weight=_packing_weight(env, BOT_PACKING_WEIGHT),
                        drain_weight=_packing_weight(env, BOT_DRAIN_WEIGHT),
                        drain_label=label)


def _packing_weight(env: Mapping[str, str], key: str) -> int:
    raw = (env.get(key) or "").strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{key} must be an integer from 0 (off) to {MAX_PACKING_WEIGHT}") from exc
    if not 0 <= value <= MAX_PACKING_WEIGHT:
        raise ValueError(f"{key} must be an integer from 0 (off) to {MAX_PACKING_WEIGHT}")
    return value


def room_placement_from_env(env: Mapping[str, str]) -> PlacementForTestRooms:
    """The test-room placement ``env`` describes, validated by the profiles' rules. Raises
    :class:`ValueError` naming the setting."""
    placement = PlacementForTestRooms(
        node_selector=_node_selector(env, TEST_ROOM_NODE_SELECTOR),
        tolerations=_tolerations(env, TEST_ROOM_TOLERATIONS),
        packing_weight=_packing_weight(env, TEST_ROOM_PACKING_WEIGHT),
    )
    if placement.tolerations and not placement.node_selector:
        raise ValueError(f"{TEST_ROOM_TOLERATIONS} needs {TEST_ROOM_NODE_SELECTOR}: a test-room Pod that "
                         f"tolerates a pool's taint is pinned to that pool")
    return placement


def _qualified_name(value: object) -> bool:
    """A label or taint key: ``[prefix/]name``, prefix a DNS-1123 subdomain, name ≤ 63."""
    if not isinstance(value, str) or not value:
        return False
    prefix, slash, name = value.rpartition("/")
    if slash and not _dns1123_subdomain(prefix):
        return False
    return len(name) <= 63 and bool(_QUALIFIED_NAME_PART.match(name))


def _label_value(value: object) -> bool:
    return isinstance(value, str) and (value == "" or (len(value) <= 63 and bool(_QUALIFIED_NAME_PART.match(value))))


def _json(env: Mapping[str, str], key: str, expected: type) -> Optional[object]:
    raw = (env.get(key) or "").strip()
    if not raw:
        return None
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise ValueError(f"{key} is not valid JSON") from exc
    if not isinstance(value, expected):
        raise ValueError(f"{key} must be a JSON {expected.__name__}, got {type(value).__name__}")
    return value


def _node_selector(env: Mapping[str, str], key: str) -> dict[str, str]:
    value = _json(env, key, dict) or {}
    for label, wanted in value.items():
        if not _qualified_name(label):
            raise ValueError(f"{key}: {label!r} is not a valid label key")
        if not _label_value(wanted):
            raise ValueError(f"{key}: the value for {label!r} is not a valid label value")
    return dict(value)


def _toleration(key: str, i: int, t: object, allow_broad: bool = False) -> dict:
    where = f"{key}[{i}]"
    if not isinstance(t, dict):
        raise ValueError(f"{where} must be a toleration object")
    unknown = sorted(set(t) - _TOLERATION_FIELDS)
    if unknown:
        raise ValueError(f"{where} has unknown field(s) {unknown}")
    operator = t.get("operator", "Equal")
    if operator not in _TOLERATION_OPERATORS:
        raise ValueError(f"{where}.operator must be Equal or Exists")
    taint_key = t.get("key", "")
    if taint_key == "":
        if operator != "Exists":
            raise ValueError(f"{where}: a toleration without a key must use operator Exists")
        if not allow_broad:
            raise ValueError(f"{where}: a toleration with no key tolerates every taint; set "
                             f"{ALLOW_BROAD_TOLERATIONS}=true to allow it")
    elif not _qualified_name(taint_key):
        raise ValueError(f"{where}.key is not a valid taint key")
    elif taint_key in _SYSTEM_TAINT_KEYS and not allow_broad:
        raise ValueError(f"{where}: {taint_key!r} keeps workloads off control-plane and system nodes; "
                         f"set {ALLOW_BROAD_TOLERATIONS}=true to allow it")
    value = t.get("value", "")
    if operator == "Exists" and value not in ("", None):
        raise ValueError(f"{where}: operator Exists takes no value")
    if operator == "Equal" and not _label_value(value):
        raise ValueError(f"{where}.value is not a valid taint value")
    effect = t.get("effect", "")
    if effect not in _TAINT_EFFECTS:
        raise ValueError(f"{where}.effect must be one of NoSchedule, PreferNoSchedule, NoExecute")
    if "tolerationSeconds" in t:
        seconds = t["tolerationSeconds"]
        if isinstance(seconds, bool) or not isinstance(seconds, int):
            raise ValueError(f"{where}.tolerationSeconds must be an integer")
        if effect != "NoExecute":
            raise ValueError(f"{where}.tolerationSeconds is only valid with effect NoExecute")
    return dict(t)


def _allow_broad(env: Mapping[str, str]) -> bool:
    raw = (env.get(ALLOW_BROAD_TOLERATIONS) or "").strip().lower()
    if raw not in ("", "true", "false"):
        raise ValueError(f"{ALLOW_BROAD_TOLERATIONS} must be true or false")
    return raw == "true"


def _tolerations(env: Mapping[str, str], key: str) -> tuple[dict, ...]:
    allow_broad = _allow_broad(env)
    return tuple(_toleration(key, i, t, allow_broad) for i, t in enumerate(_json(env, key, list) or []))


def _capabilities(env: Mapping[str, str], key: str) -> Optional[tuple[str, ...]]:
    if not (env.get(key) or "").strip():
        return None
    names = []
    for i, item in enumerate(_json(env, key, list) or []):
        name = item[4:] if isinstance(item, str) and item.startswith("CAP_") else item
        if not isinstance(name, str) or not _CAPABILITY.match(name):
            raise ValueError(f"{key}[{i}] must be a capability name (e.g. CHOWN)")
        if name in ("ALL", "SYS_ADMIN", "SYS_PTRACE", "SYS_MODULE", "NET_ADMIN", "SYS_RAWIO", "BPF"):
            raise ValueError(f"{key}[{i}]: {name} is not a capability a spawned workload may keep")
        names.append(name)
    return tuple(dict.fromkeys(names))


def _seccomp_profile(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        return ""
    if len(value) > 253 or ".." in value.split("/") or not _LOCALHOST_PROFILE.match(value):
        raise ValueError(f"{key} must be a profile path relative to the kubelet's seccomp root "
                         f"(e.g. vexa/seccomp-userns.json)")
    return value


def _priority_class(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        return ""
    if not _dns1123_subdomain(value):
        raise ValueError(f"{key} is not a valid PriorityClass name")
    if value.startswith(_RESERVED_PRIORITY_PREFIX):
        raise ValueError(f"{key}: {value!r} is one of Kubernetes' own critical classes; "
                         f"a spawned workload must not preempt those")
    return value


def _scheduler_name(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if value and not _dns1123_subdomain(value):
        raise ValueError(f"{key} is not a valid scheduler name")
    return value


def _pull_secrets(env: Mapping[str, str], key: str) -> tuple[str, ...]:
    names = []
    for i, item in enumerate(_json(env, key, list) or []):
        # A Secret name, or the Pod spec's own shape {"name": ...}.
        if isinstance(item, dict) and set(item) == {"name"}:
            item = item["name"]
        if not _dns1123_subdomain(item):
            raise ValueError(f"{key}[{i}] must be a Secret name")
        names.append(item)
    return tuple(dict.fromkeys(names))


def from_env(prefix: str, env: Mapping[str, str]) -> PodScheduling:
    """The placement the settings ``<prefix>NODE_SELECTOR`` … ``<prefix>IMAGE_PULL_SECRETS`` in
    ``env`` describe. Unset or empty ⇒ that field is empty. Anything malformed raises
    :class:`ValueError` naming the setting (and never echoing a whole value back)."""
    return PodScheduling(
        node_selector=_node_selector(env, prefix + NODE_SELECTOR),
        tolerations=_tolerations(env, prefix + TOLERATIONS),
        priority_class_name=_priority_class(env, prefix + PRIORITY_CLASS_NAME),
        image_pull_secrets=_pull_secrets(env, prefix + IMAGE_PULL_SECRETS),
        capabilities=_capabilities(env, prefix + CAPABILITIES),
        seccomp_profile=_seccomp_profile(env, prefix + SECCOMP_PROFILE),
        scheduler_name=_scheduler_name(env, prefix + SCHEDULER_NAME),
    )


def validate_runtime_wide(env: Mapping[str, str]) -> None:
    """Validate the runtime-wide ``RUNTIME_K8S_NODE_SELECTOR`` / ``RUNTIME_K8S_TOLERATIONS`` (every
    spawned Pod carries them unless its profile sets its own) by the same rules, at boot. Raises
    :class:`ValueError` naming the setting."""
    _allow_broad(env)
    _node_selector(env, RUNTIME_WIDE_PREFIX + NODE_SELECTOR)
    _tolerations(env, RUNTIME_WIDE_PREFIX + TOLERATIONS)
