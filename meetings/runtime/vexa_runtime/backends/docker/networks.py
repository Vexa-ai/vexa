"""Which network a workload's container joins, and which containers belong to this stack."""
from __future__ import annotations

import os
from typing import Optional


def workload_network(network_env: Optional[str]) -> Optional[str]:
    """The network a spawned workload joins: the value of its profile's ``network_env`` setting,
    falling back to ``DOCKER_NETWORK``. Unset ⇒ docker's default."""
    if network_env and os.getenv(network_env):
        return os.getenv(network_env)
    return os.getenv("DOCKER_NETWORK") or None


def stack_networks(network_envs: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The stack-unique compose networks the workloads this runtime spawns join (``start()`` sets
    ``HostConfig.NetworkMode`` from the same env). On a SHARED daemon (two vexa stacks on one host —
    the release-host layout) the managed label and the name prefix are IDENTICAL across stacks, so
    the networks are THE discriminator that scopes discovery and ``find`` to THIS stack's containers —
    and they work retroactively for label-less incident-era containers too. Empty ⇒ single-stack
    deployment, no scoping (docker's default bridge)."""
    nets = [n for n in (workload_network(None), *(workload_network(k) for k in network_envs)) if n]
    return tuple(dict.fromkeys(nets))


def in_stack_network(networks: tuple[str, ...], inspect_body: dict) -> bool:
    """Whether an INSPECTED container is attached to one of the stack networks (no scoping when
    none is configured). Checks both ``HostConfig.NetworkMode`` (what ``start()`` sets) and the live
    ``NetworkSettings.Networks`` map (covers containers attached by name after create)."""
    if not networks:
        return True
    if (inspect_body.get("HostConfig") or {}).get("NetworkMode") in networks:
        return True
    attached = (inspect_body.get("NetworkSettings") or {}).get("Networks") or {}
    return any(n in attached for n in networks)
