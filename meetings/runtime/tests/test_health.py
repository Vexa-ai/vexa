"""/health returns 200 when backend + store (+ any extra probes) are
reachable, and 503 when any probe reports unreachable."""
from fastapi.testclient import TestClient

import pytest

from vexa_runtime import Runtime
from vexa_runtime.app import create_app
from vexa_runtime.backends import DockerBackend, K8sBackend, ProcessBackend
from vexa_runtime.backends.docker import container
from vexa_runtime.profiles.deployment import default_registry

from _caller import KEYS, caller_client


def test_health_ok_when_dependencies_reachable():
    app = create_app(Runtime(profiles={"test": ["sleep", "30"]}), **KEYS)
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["checks"]["backend"] is True
    assert body["checks"]["store"] is True


def test_health_503_when_a_probe_fails():
    # Wire an extra probe (e.g. scheduler liveness) that reports down.
    app = create_app(
        Runtime(profiles={"test": ["sleep", "30"]}),
        health_checks={"scheduler": lambda: False},
        **KEYS,
    )
    client = TestClient(app)
    r = client.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "degraded"
    assert body["checks"]["scheduler"] is False
    assert body["checks"]["backend"] is True  # other probes still reported


def test_health_503_when_store_unreachable():
    rt = Runtime(profiles={"test": ["sleep", "30"]})

    class BrokenStore:
        def list(self):
            raise ConnectionError("redis down")

        # the rest of the port is unused by the health probe
        def set(self, *a, **k): ...
        def get(self, *a, **k): ...
        def delete(self, *a, **k): ...
        def count_for_owner(self, *a, **k): return 0

    rt.store = BrokenStore()
    client = caller_client(create_app(rt, **KEYS))
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["checks"]["store"] is False


def test_health_503_when_the_backend_does_not_answer():
    class Substrate:
        name = "docker"
        answers = True

        def list_workload_containers(self, workload_id=None, running_only=False, timeout_s=None):
            self.waited = timeout_s
            return [] if self.answers else None

    backend = Substrate()
    client = caller_client(create_app(Runtime(backend=backend, profiles={"test": ["sleep", "30"]}), **KEYS))
    assert client.get("/health").json()["checks"]["backend"] is True
    assert backend.waited == 3.0                     # under the probes' 5 s
    backend.answers = False
    r = client.get("/health")
    assert r.status_code == 503
    assert r.json()["checks"]["backend"] is False
    live = client.get("/live")                       # liveness: a restart does not cure the backend
    assert live.status_code == 200 and "backend" not in live.json()["checks"]


class SaysNothing:
    name = "fake"


def _seccomp(monkeypatch, backend, profiles=None):
    """`bot_seccomp_profile` of /health, with the status, and the same from /live."""
    monkeypatch.setattr(type(backend), "list_workload_containers", lambda self, **kw: [], raising=False)
    client = TestClient(create_app(Runtime(backend=backend, profiles=profiles or default_registry()), **KEYS))
    r = client.get("/health")
    assert (r.status_code, r.json()["status"]) == (200, "ok")          # no value of it changes the status
    assert client.get("/live").json()["bot_seccomp_profile"] == r.json()["bot_seccomp_profile"]
    return r.json()["bot_seccomp_profile"]


def test_health_says_whether_docker_has_the_profile_to_give(monkeypatch):
    monkeypatch.setattr(container, "_PROFILE_CACHE", {})
    assert _seccomp(monkeypatch, DockerBackend()) == "configured"
    monkeypatch.setattr(container, "_PROFILE_CACHE", {})

    def missing():
        raise FileNotFoundError("seccomp-userns.json")
    monkeypatch.setattr(container, "container_profile", missing)
    assert _seccomp(monkeypatch, DockerBackend()) == "unreadable"
    # What it says is what a bot's container is created with.
    bot = default_registry().resolve("meeting-bot")
    assert container.create_body("mtg-1", bot, {})["HostConfig"]["SecurityOpt"] == ["no-new-privileges"]


def test_health_says_whether_bot_pods_name_a_profile(monkeypatch):
    monkeypatch.delenv("RUNTIME_K8S_BOT_SECCOMP_PROFILE", raising=False)
    assert _seccomp(monkeypatch, K8sBackend(namespace="vexa")) == "not configured"
    monkeypatch.setenv("RUNTIME_K8S_BOT_SECCOMP_PROFILE", "vexa/seccomp-userns.json")
    assert _seccomp(monkeypatch, K8sBackend(namespace="vexa")) == "configured"


def test_health_says_a_child_process_keeps_the_runtimes_own_profile(monkeypatch):
    assert _seccomp(monkeypatch, ProcessBackend()) == "inherited"


@pytest.mark.parametrize("backend,profiles", [(SaysNothing(), None), (ProcessBackend(), {"test": ["sleep", "30"]})])
def test_health_says_nothing_of_a_profile_it_does_not_know(monkeypatch, backend, profiles):
    assert _seccomp(monkeypatch, backend, profiles) is None
