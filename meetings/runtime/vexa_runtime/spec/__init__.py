"""The caller's part of a workload: its shapes, which env keys it may carry, its mounts, and a name every
backend accepts. What only the Runtime decides never comes from a spec.
"""
from __future__ import annotations

from vexa_runtime.spec.env import child_environment, forwarded_env, workload_env
from vexa_runtime.spec.names import name_component
from vexa_runtime.spec.shapes import (
    BackendKind, Resources, RuntimeEvent, RuntimeState, StopReason, WorkloadSpec, WorkloadStatus,
)

__all__ = [
    "WorkloadSpec", "WorkloadStatus", "RuntimeEvent", "RuntimeState", "StopReason", "BackendKind", "Resources",
    "workload_env", "forwarded_env", "child_environment", "name_component",
]
