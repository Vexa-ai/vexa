"""ProfileRegistry: profile name → Profile. The lifecycle resolves a spec's `profile` here and nowhere
else.
"""
from __future__ import annotations

from typing import Optional

from vexa_runtime.profiles.runnable import Profile, Runnable


class ProfileRegistry:
    """Resolves a profile name → Runnable (what the Runtime needs) and exposes the full Profile
    (for enforcement defaults). Unknown names resolve to None so the Runtime returns the 400 the
    contract expects."""

    def __init__(self, runnables_or_profiles) -> None:
        self._profiles: dict[str, Profile] = {}
        for name, value in runnables_or_profiles.items():
            if isinstance(value, Profile):
                self._profiles[name] = value
            elif isinstance(value, Runnable):
                self._profiles[name] = Profile(name=name, runnable=value)
            else:
                raise TypeError(f"profile {name!r}: expected Profile or Runnable, got {type(value)}")

    def resolve(self, name: str) -> Optional[Runnable]:
        profile = self._profiles.get(name)
        return profile.runnable if profile else None

    def get(self, name: str) -> Optional[Profile]:
        return self._profiles.get(name)

    def names(self) -> list[str]:
        return list(self._profiles)


def network_envs(registry: "ProfileRegistry") -> tuple[str, ...]:
    """The runtime settings naming the networks this registry's workloads join (besides
    ``DOCKER_NETWORK``) — what the docker backend scopes discovery by."""
    keys = (registry.get(n).runnable.network_env for n in registry.names())
    return tuple(dict.fromkeys(k for k in keys if k))
