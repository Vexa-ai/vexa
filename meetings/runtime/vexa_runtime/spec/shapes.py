"""runtime.v1 shapes as Pydantic models. The JSON Schema in contracts/runtime.v1 is the SOURCE OF
TRUTH (ADR-0001); these hand-written models are validated against it in tests (no codegen pipeline)."""
from __future__ import annotations

import re
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


# Kubernetes' own name rules (apimachinery validation): a DNS-1123 subdomain for object names, a
# qualified name for label and taint keys, a label value for selector and toleration values.
_DNS1123_SUBDOMAIN = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")

#: How many nodes one spec may ask to avoid: a meeting's join attempts are bounded far below this.
MAX_AVOID_NODES = 10

#: A spawn's ``resourceClass`` that makes it a test-room bot, and the label its Pod carries.
TEST_ROOM_CLASS_PREFIX = "test_room_"


def dns1123_subdomain(value: object) -> bool:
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
        if not dns1123_subdomain(node):
            raise ValueError(f"avoidNodes: {node!r} is not a Kubernetes node name "
                             f"(a lowercase DNS-1123 subdomain of at most 253 characters)")
        if node not in clean:
            clean.append(node)
    return clean


def is_test_room_class(resource_class: Optional[str]) -> bool:
    return bool(resource_class) and resource_class.startswith(TEST_ROOM_CLASS_PREFIX)


class RuntimeState(str, Enum):
    starting = "starting"
    running = "running"
    stopping = "stopping"
    stopped = "stopped"
    destroyed = "destroyed"


class StopReason(str, Enum):
    completed = "completed"
    stopped = "stopped"
    idle_timeout = "idle_timeout"
    failed = "failed"
    oom = "oom"
    start_failed = "start_failed"
    max_lifetime = "max_lifetime"


class BackendKind(str, Enum):
    docker = "docker"
    k8s = "k8s"
    process = "process"


class Resources(BaseModel):
    """The workload's resource intent. ONE value per dimension: on Kubernetes ``cpu``/``memoryMb``
    set BOTH the container's request and its limit (Guaranteed QoS) — sealed v1 models no separate
    request/limit semantics. A deployment may give a profile a CPU limit above its request
    (``profiles.ProfileResources``); that is kernel config and never part of this shape. The floors
    mirror the JSON Schema's ``minimum: 0``, so a negative value is rejected at parse time and
    never reaches a backend."""
    model_config = {"extra": "forbid"}
    cpu: Optional[float] = Field(default=None, ge=0)
    memoryMb: Optional[int] = Field(default=None, ge=0)
    gpu: Optional[int] = Field(default=None, ge=0)


class WorkloadSpec(BaseModel):
    """create() input — the kernel runs `profile` + `env` opaquely (P11)."""
    model_config = {"extra": "forbid"}
    workloadId: str
    profile: str
    env: dict[str, str]
    callbackUrl: Optional[str] = None
    resources: Optional[Resources] = None
    idleTimeoutSec: Optional[int] = None
    maxLifetimeSec: Optional[int] = None
    backend: Optional[BackendKind] = None
    #: A class within the profile that the deployment may size on its own (a meeting bot's platform:
    #: ``google_meet``, ``teams``, ``zoom``). A class the deployment does not size takes the profile's
    #: sizing; ``resources`` given here win over both.
    resourceClass: Optional[str] = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,39}$")
    #: Nodes the k8s backend should place this workload away from (a preferred anti-affinity): a
    #: meeting's next join attempt after Google Meet refused one on these nodes. Ignored by docker
    #: and process. At most 10, each a node name (pod_scheduling.validate_avoid_nodes).
    avoidNodes: Optional[list[str]] = None

    @field_validator("avoidNodes")
    @classmethod
    def _avoid_nodes(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        return None if value is None else validate_avoid_nodes(value)


class WorkloadStatus(BaseModel):
    model_config = {"extra": "forbid"}
    workloadId: str
    profile: str
    state: RuntimeState
    backend: BackendKind
    ports: Optional[dict[str, int]] = None
    startedAt: Optional[str] = None
    stoppedAt: Optional[str] = None
    exitCode: Optional[int] = None
    stopReason: Optional[StopReason] = None
    node: Optional[str] = None


class RuntimeEvent(BaseModel):
    """The lifecycle callback emitted on each transition."""
    model_config = {"extra": "forbid"}
    workloadId: str
    state: RuntimeState
    at: str
    ports: Optional[dict[str, int]] = None
    exitCode: Optional[int] = None
    stopReason: Optional[StopReason] = None
