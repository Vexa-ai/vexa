"""Reading one placement setting: parse it, check it against Kubernetes' own rules, and name the setting
in the error. The cluster is not asked, so a bad value stops the boot, not a meeting.
"""
from __future__ import annotations

import json
import re
from typing import Mapping, Optional

from vexa_runtime.spec.shapes import dns1123_subdomain


#: The operator's explicit opt-in to tolerations that reach any node or the cluster's own nodes.
ALLOW_BROAD_TOLERATIONS = "RUNTIME_K8S_ALLOW_BROAD_TOLERATIONS"

#: Taints that keep ordinary workloads off control-plane and system nodes. A spawned bot or worker
#: tolerating them would land beside the cluster's own components.
_SYSTEM_TAINT_KEYS = frozenset({"node-role.kubernetes.io/control-plane", "node-role.kubernetes.io/master",
                                "CriticalAddonsOnly"})
_CAPABILITY = re.compile(r"^[A-Z][A-Z0-9_]*$")

#: A Localhost seccomp profile's path, relative to the kubelet's seccomp root: plain segments only.
_LOCALHOST_PROFILE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")
_QUALIFIED_NAME_PART = re.compile(r"^([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9]$")
_TOLERATION_FIELDS = frozenset({"key", "operator", "value", "effect", "tolerationSeconds"})
_TOLERATION_OPERATORS = frozenset({"Equal", "Exists"})
_TAINT_EFFECTS = frozenset({"", "NoSchedule", "PreferNoSchedule", "NoExecute"})

#: The range Kubernetes allows for a preferred scheduling term's weight.
MAX_PACKING_WEIGHT = 100

#: Kubernetes reserves this prefix for its own critical classes (system-node-critical,
#: system-cluster-critical). A spawned workload must never preempt those.
_RESERVED_PRIORITY_PREFIX = "system-"


def packing_weight(env: Mapping[str, str], key: str) -> int:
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


def qualified_name(value: object) -> bool:
    """A label or taint key: ``[prefix/]name``, prefix a DNS-1123 subdomain, name ≤ 63."""
    if not isinstance(value, str) or not value:
        return False
    prefix, slash, name = value.rpartition("/")
    if slash and not dns1123_subdomain(prefix):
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


def node_selector(env: Mapping[str, str], key: str) -> dict[str, str]:
    value = _json(env, key, dict) or {}
    for label, wanted in value.items():
        if not qualified_name(label):
            raise ValueError(f"{key}: a label key is not valid")
        if not _label_value(wanted):
            raise ValueError(f"{key}: a label value is not valid")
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
    elif not qualified_name(taint_key):
        raise ValueError(f"{where}.key is not a valid taint key")
    elif taint_key in _SYSTEM_TAINT_KEYS and not allow_broad:
        raise ValueError(f"{where}: this taint key keeps workloads off control-plane and system nodes; "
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


def broad_tolerations_allowed(env: Mapping[str, str]) -> bool:
    raw = (env.get(ALLOW_BROAD_TOLERATIONS) or "").strip().lower()
    if raw not in ("", "true", "false"):
        raise ValueError(f"{ALLOW_BROAD_TOLERATIONS} must be true or false")
    return raw == "true"


def tolerations(env: Mapping[str, str], key: str) -> tuple[dict, ...]:
    allow_broad = broad_tolerations_allowed(env)
    return tuple(_toleration(key, i, t, allow_broad) for i, t in enumerate(_json(env, key, list) or []))


def capabilities(env: Mapping[str, str], key: str) -> Optional[tuple[str, ...]]:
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


def seccomp_profile(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        return ""
    if len(value) > 253 or ".." in value.split("/") or not _LOCALHOST_PROFILE.match(value):
        raise ValueError(f"{key} must be a profile path relative to the kubelet's seccomp root "
                         f"(e.g. vexa/seccomp-userns.json)")
    return value


def priority_class(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        return ""
    if not dns1123_subdomain(value):
        raise ValueError(f"{key} is not a valid PriorityClass name")
    if value.startswith(_RESERVED_PRIORITY_PREFIX):
        raise ValueError(f"{key}: this is one of Kubernetes' own critical classes; "
                         f"a spawned workload must not preempt those")
    return value


def scheduler_name(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if value and not dns1123_subdomain(value):
        raise ValueError(f"{key} is not a valid scheduler name")
    return value


def pull_secrets(env: Mapping[str, str], key: str) -> tuple[str, ...]:
    names = []
    for i, item in enumerate(_json(env, key, list) or []):
        # A Secret name, or the Pod spec's own shape {"name": ...}.
        if isinstance(item, dict) and set(item) == {"name"}:
            item = item["name"]
        if not dns1123_subdomain(item):
            raise ValueError(f"{key}[{i}] must be a Secret name")
        names.append(item)
    return tuple(dict.fromkeys(names))
