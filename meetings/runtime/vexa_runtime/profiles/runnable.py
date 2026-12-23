"""Runnable and Profile: the data a backend applies to run one kind of workload."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional

from vexa_runtime.backends.k8s.placement import PodScheduling
from vexa_runtime.spec.shapes import Resources


#: The label a workload's class rides on, on every substrate (container labels, Pod labels). The
#: chart's NetworkPolicies select on it. Its values are profile data (``default_registry``) — never
#: taken from the caller's spec or workload id.
CLASS_LABEL = "vexa.role"


@dataclass(frozen=True)
class SourceMount:
    """A development hot-mount: the host path in the runtime setting ``env`` is bound read-only at
    ``target`` (container backends), which becomes the working directory and heads ``pythonpath``."""

    env: str
    target: str
    pythonpath: str


@dataclass(frozen=True)
class CredentialFile:
    """A credential file the runtime hands to a workload whose profile asks for credentials.

    ``source`` is the file as the runtime's substrate sees it (a docker-host path the daemon binds;
    a path the process backend reads). ``target`` is where a container workload finds it (absolute).
    ``home_path`` is where a process-backend child finds it, relative to its private HOME; empty means
    the file is for containers only."""

    source: str
    target: str
    home_path: str = ""


@dataclass(frozen=True)
class Runnable:
    """How to run one kind of workload, and what the runtime gives it beyond its spec.

    Everything past ``image``/``command`` is profile data that every backend applies the same way, so
    no backend knows what kind of workload it is starting: which labels it carries, which network it
    joins, which of the runtime's own settings are forwarded into it, whether the runtime's
    credential files are mounted into it, and (on Kubernetes) where its Pods are placed."""

    image: Optional[str] = None
    command: Optional[list[str]] = None
    #: Labels the workload carries on its substrate.
    labels: Mapping[str, str] = field(default_factory=dict)
    #: The runtime setting naming the container network this workload joins. Unset, or empty in the
    #: runtime's environment ⇒ ``DOCKER_NETWORK``.
    network_env: Optional[str] = None
    #: Settings forwarded from the runtime's own environment into the workload, unless the spec
    #: already sets them.
    forward_env: tuple[str, ...] = ()
    #: The workload receives the runtime's configured credentials: ``credential_files`` and
    #: ``credential_env`` below, and on k8s the ``RUNTIME_K8S_SECRET_MOUNTS`` Secrets. A profile
    #: without it (a meeting bot) is given none.
    credential_mounts: bool = False
    #: A development hot-mount the docker backend applies when its runtime setting is set.
    source_mount: Optional[SourceMount] = None
    #: Where the k8s backend places this workload's Pods (node selector, tolerations, priority
    #: class, image pull secrets) — operator configuration read at boot, never from a spec.
    scheduling: PodScheduling = field(default_factory=PodScheduling)
    #: The env var the k8s backend fills with the node the Pod runs on (downward API
    #: ``spec.nodeName``), so the workload can report it; ``None`` ⇒ none. A meeting bot reports it on
    #: a join failure, and meeting-api places the next attempt on another node.
    node_name_env: Optional[str] = None
    #: The credential files the runtime hands this workload (see :class:`CredentialFile`).
    credential_files: tuple[CredentialFile, ...] = ()
    #: One file of the operator's own, bound read-only into this workload by the docker backend. It is
    #: apart from the runtime's credentials above: a profile with it still receives none of those.
    secret_file: Optional[CredentialFile] = None
    #: Settings a container workload that receives credentials is given, unless its spec sets them
    #: (where its harness finds the files). A process-backend child has a private HOME instead.
    credential_env: Mapping[str, str] = field(default_factory=dict)
    #: The host groups a process-backend child joins besides its own (by name; one the host lacks is
    #: skipped). Container backends ignore it.
    process_groups: tuple[str, ...] = ()
    #: A process-backend child may create user namespaces (a meeting bot: Chromium's sandbox is built
    #: on one). Every other child of a root process backend loses that ability before it runs
    #: (vexa_runtime.backends.process.userns). Container backends leave it to the container's seccomp profile.
    user_namespaces: bool = False
    #: The Linux capabilities a container workload keeps; every other one is dropped, and it can gain
    #: none (docker ``no-new-privileges``, k8s ``allowPrivilegeEscalation: false``, seccomp
    #: ``RuntimeDefault``). A process-backend child keeps none: it is not root.
    capabilities: tuple[str, ...] = ()
    #: The image runs as a non-root user, so k8s may require it (``runAsNonRoot``).
    run_as_non_root: bool = False


@dataclass(frozen=True)
class Profile:
    """An opaque workload kind: how to run it (Runnable) plus deployment defaults."""

    name: str
    runnable: Runnable
    idle_timeout_sec: Optional[int] = None
    max_lifetime_sec: Optional[int] = None
    # Base env the profile always sets; the spec's env is layered on top at create() time.
    base_env: dict[str, str] = field(default_factory=dict)
    # Env the spec can never override (a deployment credential).
    locked_env: dict[str, str] = field(default_factory=dict)
    # Deployment-wide sizing for THIS workload class, independent of every other class (the chart
    # renders it per profile). Applied at create() when the caller emits no resources of its own;
    # an explicit spec.resources always wins. None ⇒ unsized (the optional contract preserved).
    resources: Optional[Resources] = None
    # The sizing of a spec's ``resourceClass``, for the classes the deployment sizes on their own; any
    # other class, or none, takes ``resources``.
    resources_by_class: dict[str, Optional[Resources]] = field(default_factory=dict)

    def resources_for(self, resource_class: Optional[str]) -> Optional[Resources]:
        """The deployment's sizing for a spawn of ``resource_class``."""
        if resource_class and resource_class in self.resources_by_class:
            return self.resources_by_class[resource_class]
        return self.resources


#: The route agent-api stamps on every worker it dispatches (``VEXA_MODEL_ROUTE``:
#: ``control_plane.model_proxy.confine``), and the one value of it that is the deployment's
#: SUBSCRIPTION. agent-api decides that route once, under the company's ``subscription_token_proxy``
#: policy (deny unless the admin allows it), so a worker whose spec does not name the subscription
#: route is handed no subscription file: a route that never runs on it never carries it.
MODEL_ROUTE_ENV = "VEXA_MODEL_ROUTE"
ROUTE_SUBSCRIPTION = "subscription"


def hands_subscription(runnable: "Runnable", env: Mapping[str, str]) -> bool:
    """Whether this workload receives the runtime's subscription credentials — its profile's files
    and, on k8s, the ``RUNTIME_K8S_SECRET_MOUNTS`` Secrets: a profile that asks for credentials, on
    a spec whose model route is the subscription. A spec can only withhold them; the files
    themselves are the operator's."""
    return runnable.credential_mounts and (env.get(MODEL_ROUTE_ENV) or "") == ROUTE_SUBSCRIPTION
