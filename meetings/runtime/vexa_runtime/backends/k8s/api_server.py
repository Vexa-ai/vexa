"""The Kubernetes API server, as the Runtime uses it: core v1 over HTTPS with the Runtime Pod's
ServiceAccount. The only file that speaks to the cluster; the image carries no client library and no
kubectl.
"""
from __future__ import annotations

import os
from typing import Optional


#: The runtime Pod's ServiceAccount, as the kubelet mounts it: the bearer token (rotated by the
#: kubelet, so it is read for every call), the cluster CA the API server's certificate is checked
#: against, and the Pod's namespace.
SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"

#: One API call never waits longer than this (connect + read).
API_TIMEOUT_S = 30.0


class ApiError(RuntimeError):
    """The API server answered a call with an error status (its Status object's reason and message)."""

    def __init__(self, method: str, path: str, status: int, obj: dict) -> None:
        self.status = status
        self.reason = str(obj.get("reason") or "")
        super().__init__(f"k8s API {method} {path}: {status} {self.reason}: {obj.get('message') or ''}".rstrip(": "))


def _api_base() -> str:
    """The API server inside the cluster: the kubernetes Service the kubelet names in every Pod's env."""
    host = (os.environ.get("KUBERNETES_SERVICE_HOST") or "").strip()
    if not host:
        raise RuntimeError("k8s backend: KUBERNETES_SERVICE_HOST is unset; the runtime reaches the API "
                           "server only from inside the cluster, under its ServiceAccount")
    port = (os.environ.get("KUBERNETES_SERVICE_PORT") or "443").strip()
    return f"https://[{host}]:{port}" if ":" in host else f"https://{host}:{port}"


def namespace() -> str:
    """The runtime Pod's own namespace, from its ServiceAccount. Missing or empty refuses by name:
    a runtime that guessed `default` would spawn, list and delete Pods in a namespace not its own."""
    path = os.path.join(SA_DIR, "namespace")
    try:
        with open(path) as f:
            ns = f.read().strip()
    except OSError as exc:
        raise RuntimeError(f"k8s backend: no namespace given (POD_NAMESPACE) and none in {path}: {exc}") from exc
    if not ns:
        raise RuntimeError(f"k8s backend: no namespace given (POD_NAMESPACE) and {path} is empty")
    return ns


def call(method: str, path: str, *, body: Optional[object] = None,
         params: Optional[dict] = None, content_type: Optional[str] = None,
         timeout: float = API_TIMEOUT_S) -> tuple[int, dict]:
    """One call to the API server: (HTTP status, the decoded JSON body, {} when there is none). An
    error status is returned, not raised: each caller decides what it means. A call that never got an
    answer (connection, TLS, timeout) raises. ``content_type`` names a PATCH's kind (merge or JSON
    patch); the body is JSON either way. ``timeout`` bounds the call (connect + read)."""
    import requests                                      # the image's HTTP client (uv.lock)

    with open(os.path.join(SA_DIR, "token")) as f:
        token = f.read().strip()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if content_type:
        headers["Content-Type"] = content_type
    # trust_env=False: no HTTPS_PROXY/NO_PROXY, no ~/.netrc (which would replace the bearer token)
    # and no REQUESTS_CA_BUNDLE from the environment; the API server is reached directly, under this
    # ServiceAccount, checked against the cluster CA.
    with requests.Session() as session:
        session.trust_env = False
        try:
            r = session.request(method, _api_base() + path, json=body, params=params, timeout=timeout,
                                verify=os.path.join(SA_DIR, "ca.crt"), headers=headers)
        except requests.RequestException as exc:
            raise RuntimeError(f"k8s API {method} {path}: {exc}") from exc
    try:
        obj = r.json()
    except ValueError:
        obj = {}
    return r.status_code, obj if isinstance(obj, dict) else {}
