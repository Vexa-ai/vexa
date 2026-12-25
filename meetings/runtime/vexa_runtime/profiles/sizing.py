"""CPU and memory for a profile, and for a meeting bot per platform, read from the Runtime's settings."""
from __future__ import annotations

import math
import os
from typing import Optional

from pydantic import Field, model_validator

from vexa_runtime.spec.shapes import Resources


class ProfileResources(Resources):
    """A profile's deployment sizing: runtime.v1 ``Resources`` plus a CPU limit above the CPU
    request. Runtime config, never contract — a ``WorkloadSpec`` parses ``resources`` as plain
    ``Resources``, which forbids this field, so only the deployment can set it.

    The request stays the reservation the scheduler packs on; the limit lets the workload burst
    onto a node's idle cores. It needs a positive CPU request: a Kubernetes container that declares
    a CPU limit and no request is given a request equal to the limit."""

    cpuLimit: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _limit_covers_request(self) -> "ProfileResources":
        if self.cpuLimit is not None and not (self.cpu and self.cpu <= self.cpuLimit):
            raise ValueError(
                f"cpuLimit {self.cpuLimit} needs a positive cpu request no greater than it, "
                f"got {self.cpu}"
            )
        return self


# Per-profile spawned-workload sizing, read from the runtime's OWN env (the chart renders it from
# runtime.workloadResources.<class>).
_RESOURCE_ENV = {
    "meeting-bot": ("RUNTIME_BOT_CPU", "RUNTIME_BOT_MEMORY_MB"),
    "discord-bot": ("RUNTIME_DISCORD_BOT_CPU", "RUNTIME_DISCORD_BOT_MEMORY_MB"),
}

# A CPU limit above the class's CPU request. Unset ⇒ the limit equals the request. Only the meeting
# bot has one: a live browser's CPU demand comes in bursts above its average, so it reserves its
# average and bursts onto the node's idle cores.
_CPU_LIMIT_ENV = {
    "meeting-bot": "RUNTIME_BOT_CPU_LIMIT",
}


def _numeric_env(key: str, cast):
    """One resource knob from env. Unset/empty ⇒ None (unsized). A non-numeric value is FATAL:
    a resource constraint silently dropped is exactly the defect this seam closes — an unsized Pod
    that a quota-controlled namespace rejects, or admits without the bound the operator asked for."""
    raw = os.environ.get(key, "").strip()
    if not raw:
        return None
    try:
        return cast(raw)
    except ValueError:
        raise ValueError(f"{key} must be numeric") from None


#: The smallest CPU a Pod can declare: Kubernetes quantities are whole millicores.
MIN_CPU = 0.001

#: The meeting-bot classes (a spawn's platform) the deployment may size on their own:
#: ``RUNTIME_BOT_CPU_<CLASS>``, ``RUNTIME_BOT_CPU_LIMIT_<CLASS>`` and ``RUNTIME_BOT_MEMORY_MB_<CLASS>``,
#: each falling back to its key without the class. A class none of them names is sized as the profile.
#: A ``test_room_<platform>`` class is a test-room bot (meeting-api names it only for the one account
#: its operator configures): sized by its own keys (``RUNTIME_BOT_CPU_TEST_ROOM_GOOGLE_MEET`` …), with
#: the same fallback, and placed by ``pod_scheduling``'s test-room settings.
BOT_RESOURCE_CLASSES = ("google_meet", "teams", "zoom",
                        "test_room_google_meet", "test_room_teams", "test_room_zoom")


def _class_key(key: str, resource_class: Optional[str]) -> str:
    """``key`` for ``resource_class`` when the runtime's env sets it, else ``key`` itself."""
    if not resource_class:
        return key
    own = f"{key}_{resource_class.upper()}"
    return own if os.environ.get(own, "").strip() else key


def sizes_set() -> list[str]:
    """The sizing settings the runtime's env gives a value, by name."""
    bot = (*_RESOURCE_ENV["meeting-bot"], *_CPU_LIMIT_ENV.values())
    names = {*bot, *_RESOURCE_ENV["discord-bot"], *(f"{k}_{c.upper()}" for k in bot for c in BOT_RESOURCE_CLASSES)}
    return sorted(n for n in names if os.environ.get(n, "").strip())


def classes_sized(profile: str) -> dict[str, Optional[Resources]]:
    """The sizing of each class the runtime's env names a key of its own for (meeting bot only)."""
    if profile != "meeting-bot":
        return {}
    keys = (*_RESOURCE_ENV[profile], _CPU_LIMIT_ENV[profile])
    return {c: profile_resources(profile, c) for c in BOT_RESOURCE_CLASSES
            if any(_class_key(k, c) != k for k in keys)}


def profile_resources(profile: str, resource_class: Optional[str] = None) -> Optional[Resources]:
    cpu_key, mem_key = (_class_key(k, resource_class) for k in _RESOURCE_ENV[profile])
    cpu = _numeric_env(cpu_key, float)
    if cpu is not None and 0 < cpu < MIN_CPU:
        # it would be declared as "0m": a Pod that asks for no CPU, not the small one asked for
        raise ValueError(f"{cpu_key} must be 0 (unset) or at least {MIN_CPU} (1m)")
    memory_mb = _numeric_env(mem_key, int)
    limit_key = _class_key(_CPU_LIMIT_ENV[profile], resource_class) if profile in _CPU_LIMIT_ENV else None
    cpu_limit = _numeric_env(limit_key, float) if limit_key else None
    if cpu_limit is not None:
        # Fatal at boot, never at spawn: Kubernetes rejects a Pod whose CPU request exceeds its
        # limit, and silently requests the whole limit when no request is declared.
        if not math.isfinite(cpu_limit) or cpu_limit <= 0:
            raise ValueError(f"{limit_key} must be a positive number of cores")
        if not cpu or cpu <= 0:
            raise ValueError(f"{limit_key} needs a positive {cpu_key} request")
        if cpu_limit < cpu:
            raise ValueError(f"{limit_key} must be at least {cpu_key}")
        return ProfileResources(cpu=cpu, memoryMb=memory_mb, cpuLimit=cpu_limit)
    if cpu is None and memory_mb is None:
        return None
    return Resources(cpu=cpu, memoryMb=memory_mb)
