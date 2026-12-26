"""A workload as a bare Kubernetes Pod, over the API server."""
from __future__ import annotations

from vexa_runtime.backends.k8s.api_server import ApiError
from vexa_runtime.backends.k8s.placement import PodScheduling

__all__ = ["K8sBackend", "ApiError", "PodScheduling"]


def __getattr__(name: str):
    """`K8sBackend` on first use: it reads the profiles, and they read the Pod placement from this folder."""
    if name == "K8sBackend":
        from vexa_runtime.backends.k8s.backend import K8sBackend

        return K8sBackend
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
