"""Soft preferences written as preferred affinity terms. Each adds to whatever affinity the Pod spec
already has; none can keep a Pod from being scheduled.
"""
from __future__ import annotations

from typing import Mapping


#: The node label a preferred anti-affinity keys on (set by the kubelet on every node).
HOSTNAME_LABEL = "kubernetes.io/hostname"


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
