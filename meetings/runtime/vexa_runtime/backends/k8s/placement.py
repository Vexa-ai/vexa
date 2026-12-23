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

from dataclasses import dataclass, field
from typing import Mapping, Optional

from vexa_runtime.backends.k8s.affinity import apply_avoid_label, apply_pack
from vexa_runtime.backends.k8s.placement_settings import (
    broad_tolerations_allowed,
    capabilities,
    node_selector,
    packing_weight,
    priority_class,
    pull_secrets,
    qualified_name,
    scheduler_name,
    seccomp_profile,
    tolerations,
)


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
TEST_ROOM_LABEL = "vexa.ai/test-room"
TEST_ROOM_NODE_SELECTOR = "RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR"
TEST_ROOM_TOLERATIONS = "RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS"
TEST_ROOM_PACKING_WEIGHT = "RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT"
BOT_PACKING_WEIGHT = "RUNTIME_K8S_BOT_PACKING_WEIGHT"
BOT_DRAIN_WEIGHT = "RUNTIME_K8S_BOT_DRAIN_WEIGHT"
BOT_DRAIN_LABEL = "RUNTIME_K8S_BOT_DRAIN_LABEL"

#: The node label that marks a node new meeting bots should avoid, unless the operator names another.
DEFAULT_DRAIN_LABEL = "vexa.ai/bot-drain"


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
    if not qualified_name(label):
        raise ValueError(f"{BOT_DRAIN_LABEL} is not a valid node label key")
    return BotPlacement(packing_weight=packing_weight(env, BOT_PACKING_WEIGHT),
                        drain_weight=packing_weight(env, BOT_DRAIN_WEIGHT),
                        drain_label=label)


def room_placement_from_env(env: Mapping[str, str]) -> PlacementForTestRooms:
    """The test-room placement ``env`` describes, validated by the profiles' rules. Raises
    :class:`ValueError` naming the setting."""
    placement = PlacementForTestRooms(
        node_selector=node_selector(env, TEST_ROOM_NODE_SELECTOR),
        tolerations=tolerations(env, TEST_ROOM_TOLERATIONS),
        packing_weight=packing_weight(env, TEST_ROOM_PACKING_WEIGHT),
    )
    if placement.tolerations and not placement.node_selector:
        raise ValueError(f"{TEST_ROOM_TOLERATIONS} needs {TEST_ROOM_NODE_SELECTOR}: a test-room Pod that "
                         f"tolerates a pool's taint is pinned to that pool")
    return placement


def from_env(prefix: str, env: Mapping[str, str]) -> PodScheduling:
    """The placement the settings ``<prefix>NODE_SELECTOR`` … ``<prefix>IMAGE_PULL_SECRETS`` in
    ``env`` describe. Unset or empty ⇒ that field is empty. Anything malformed raises
    :class:`ValueError` naming the setting (and never echoing a whole value back)."""
    return PodScheduling(
        node_selector=node_selector(env, prefix + NODE_SELECTOR),
        tolerations=tolerations(env, prefix + TOLERATIONS),
        priority_class_name=priority_class(env, prefix + PRIORITY_CLASS_NAME),
        image_pull_secrets=pull_secrets(env, prefix + IMAGE_PULL_SECRETS),
        capabilities=capabilities(env, prefix + CAPABILITIES),
        seccomp_profile=seccomp_profile(env, prefix + SECCOMP_PROFILE),
        scheduler_name=scheduler_name(env, prefix + SCHEDULER_NAME),
    )


def validate_runtime_wide(env: Mapping[str, str]) -> None:
    """Validate the runtime-wide ``RUNTIME_K8S_NODE_SELECTOR`` / ``RUNTIME_K8S_TOLERATIONS`` (every
    spawned Pod carries them unless its profile sets its own) by the same rules, at boot. Raises
    :class:`ValueError` naming the setting."""
    broad_tolerations_allowed(env)
    node_selector(env, RUNTIME_WIDE_PREFIX + NODE_SELECTOR)
    tolerations(env, RUNTIME_WIDE_PREFIX + TOLERATIONS)
