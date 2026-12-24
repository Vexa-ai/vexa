"""``RUNTIME_BACKEND`` selects the spawn backend in the production entrypoint (P5.1 helm wiring).

Pure unit test — no Docker daemon and no Kubernetes cluster needed: the backend constructors are
lazy (they don't connect at __init__), so we only assert the env→class mapping and the invariant
that the Docker-only worker-image ensure step is skipped for backends that lack ``ensure_worker_image``."""
from __future__ import annotations

import pytest

from vexa_runtime.__main__ import _build_backend
from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.backends.process.backend import ProcessBackend


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, DockerBackend),          # default → docker (compose/desktop)
        ("docker", DockerBackend),
        ("DOCKER", DockerBackend),      # case-insensitive
        ("k8s", K8sBackend),            # helm / real cluster
        ("process", ProcessBackend),    # no-container fallback
    ],
)
def test_runtime_backend_env_selects_backend(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("RUNTIME_BACKEND", raising=False)
    else:
        monkeypatch.setenv("RUNTIME_BACKEND", value)
    monkeypatch.setenv("POD_NAMESPACE", "vexa")              # k8s: the namespace is known at boot
    assert isinstance(_build_backend(), expected)


def test_k8s_backend_reads_pod_namespace(monkeypatch):
    monkeypatch.setenv("RUNTIME_BACKEND", "k8s")
    monkeypatch.setenv("POD_NAMESPACE", "vexa-prod")
    backend = _build_backend()
    assert isinstance(backend, K8sBackend)
    assert backend._ns == "vexa-prod"


def test_k8s_backend_with_no_namespace_refuses_to_boot(monkeypatch, tmp_path):
    from vexa_runtime.backends.k8s import api_server

    monkeypatch.setenv("RUNTIME_BACKEND", "k8s")
    monkeypatch.delenv("POD_NAMESPACE", raising=False)
    monkeypatch.setattr(api_server, "SA_DIR", str(tmp_path))      # no ServiceAccount namespace file
    with pytest.raises(RuntimeError, match="no namespace given"):
        _build_backend()
    (tmp_path / "namespace").write_text("vexa-sa\n")
    assert _build_backend()._ns == "vexa-sa"


# ── RUNTIME_STOP_GRACE_SEC → kernel stop-poll wiring ─────────────────────────────
# The backends' terminate() already honoured the env, but the kernel's stop() polled for its own
# grace_sec — stuck at the 5.0 constructor default because build_production_app never set it. On
# k8s (terminate returns immediately, pod phase stays Running during graceful deletion) that meant
# a force-kill at t≈5: the 30s grace was a dead letter. _kernel_grace_sec derives the kernel window
# from the SAME env + a margin so the kernel's force-kill lands strictly AFTER the substrate grace.

def test_kernel_grace_follows_runtime_stop_grace_env(monkeypatch):
    from vexa_runtime.__main__ import _kernel_grace_sec

    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "30")
    assert _kernel_grace_sec() == 35.0                      # backend grace + margin

    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "120")
    assert _kernel_grace_sec() == 125.0

    monkeypatch.delenv("RUNTIME_STOP_GRACE_SEC", raising=False)
    assert _kernel_grace_sec() == 35.0                      # default 30 + margin

    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "0")
    assert _kernel_grace_sec() == 6.0                       # never less than one second + margin


def test_production_runtime_gets_the_env_grace(monkeypatch):
    """The wiring itself: build_production_app constructs Runtime(grace_sec=_kernel_grace_sec()) —
    the kernel's stop-poll window reflects the env, not the 5.0 constructor default."""
    from vexa_runtime.__main__ import build_production_app

    monkeypatch.setenv("RUNTIME_BACKEND", "process")        # no docker daemon needed
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "42")
    monkeypatch.delenv("REDIS_URL", raising=False)          # no scheduler ticker
    monkeypatch.setenv("RUNTIME_API_TOKEN", "a-runtime-caller-token-of-sufficient-length-0123")
    monkeypatch.setenv("RUNTIME_CALLBACK_SECRET", "a-runtime-callback-secret-of-sufficient-length")
    app = build_production_app()
    assert app.state.runtime.grace_sec == 47.0


def test_the_door_gives_each_backend():
    from vexa_runtime import backends
    from vexa_runtime.backends import docker, k8s, process
    assert backends.DockerBackend is docker.DockerBackend and backends.K8sBackend is k8s.K8sBackend
    assert backends.ProcessBackend is process.ProcessBackend
    with pytest.raises(AttributeError):
        backends.NoSuchBackend


def _size_warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "size no workload" in r.getMessage()]


@pytest.mark.parametrize("value", ["docker", "process"])
def test_sizes_that_the_backend_does_not_enforce_are_named_at_start(monkeypatch, caplog, value):
    monkeypatch.setenv("RUNTIME_BACKEND", value)
    monkeypatch.setenv("RUNTIME_BOT_MEMORY_MB", "2560")
    monkeypatch.setenv("RUNTIME_BOT_CPU_LIMIT_TEAMS", "2")
    monkeypatch.setenv("RUNTIME_BOT_CPU", "")             # Compose hands an unset name on as an empty one
    _build_backend()
    [said] = _size_warnings(caplog)
    assert "RUNTIME_BOT_CPU_LIMIT_TEAMS, RUNTIME_BOT_MEMORY_MB size no workload" in said and value in said


def test_no_word_about_sizes_when_none_is_set_or_kubernetes_enforces_them(monkeypatch, caplog):
    monkeypatch.setenv("RUNTIME_BACKEND", "docker")
    _build_backend()
    monkeypatch.setenv("RUNTIME_BACKEND", "k8s")
    monkeypatch.setenv("POD_NAMESPACE", "vexa")
    monkeypatch.setenv("RUNTIME_BOT_MEMORY_MB", "2560")
    _build_backend()
    assert _size_warnings(caplog) == []
