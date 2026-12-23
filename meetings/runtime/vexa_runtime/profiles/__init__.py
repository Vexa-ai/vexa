"""What a kind of workload is given beyond its spec: an image or a command, labels, forwarded settings,
sizing, placement. All of it is data that every backend applies the same way.
"""
from __future__ import annotations

from vexa_runtime.profiles.deployment import apply_command_overrides, default_registry
from vexa_runtime.profiles.registry import ProfileRegistry
from vexa_runtime.profiles.runnable import Profile, Runnable

__all__ = ["Runnable", "Profile", "ProfileRegistry", "default_registry", "apply_command_overrides"]
