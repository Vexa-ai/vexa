"""How a workload actually runs: three backends behind one port. Each backend is imported here when its name
is first asked for; the Runtime (`workload.runtime`) imports the process backend itself, as its default.
"""
from __future__ import annotations

from importlib import import_module

from vexa_runtime.backends.port import Backend, WorkloadHandle

_BACKENDS = {"DockerBackend": "docker", "K8sBackend": "k8s", "ProcessBackend": "process"}

__all__ = ["Backend", "WorkloadHandle", "DockerBackend", "K8sBackend", "ProcessBackend"]


def __getattr__(name: str):
    if name in _BACKENDS:
        return getattr(import_module(f"{__name__}.{_BACKENDS[name]}"), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
