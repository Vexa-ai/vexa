"""The container-create call of the docker backend: the image, the mount set, the network and the
credentials of a spawned workload. The unix-socket session is faked, so no daemon is needed."""
from __future__ import annotations

import json

import pytest

from vexa_runtime import Runtime
from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.spec.env import MountRefused
from vexa_runtime.spec.shapes import WorkloadSpec

import _profiles


class FakeResp:
    def __init__(self, status_code: int, text: str = "", body: dict | None = None):
        self.status_code = status_code
        self.text = text
        self._body = body or {}

    def json(self):
        return self._body


class FakeSession:
    """Records requests and replies from a programmable map keyed by (METHOD, path-prefix)."""

    def __init__(self, routes):
        self.routes = routes
        self.calls: list[tuple[str, str]] = []

    def request(self, method, url, **kw):
        # url is http+unix://<sock>%2F...<path> — recover the API path after the encoded socket.
        path = "/" + url.split("%2F", 1)[1].split("/", 1)[1] if "%2F" in url else url
        self.calls.append((method, path))
        for (m, prefix), resp in self.routes.items():
            if method == m and path.startswith(prefix):
                return resp
        return FakeResp(500, "no route")


def _backend(routes) -> tuple[DockerBackend, FakeSession]:
    b = DockerBackend()
    sess = FakeSession(routes)
    b.engine.session = sess
    return b, sess


TARGET = "worker:1"


#: The route of a workload that runs on the deployment's subscription — the one
#: route a subscription file is handed to (``runnable.hands_subscription``).
_SUB = {"VEXA_MODEL_ROUTE": "subscription"}


def _create_payload(monkeypatch, runnable, workload_id, env=None):
    routes = {
        ("POST", "/containers/create"): FakeResp(201, body={"Id": "cid123"}),
        ("POST", "/containers/cid123/start"): FakeResp(204),
    }
    b, sess = _backend(routes)
    captured = {}
    orig = sess.request

    def spy(method, url, **kw):
        if method == "POST" and "/containers/create" in url:
            captured.update(kw.get("json", {}))
        return orig(method, url, **kw)

    sess.request = spy
    b.start(workload_id, runnable, env or {})
    return captured


def _spawn_with_mounts(monkeypatch, mounts):
    """Create a worker through the kernel, with the store configuration read from the
    runtime's environment, on a faked daemon that records each container's ``HostConfig``."""
    monkeypatch.setenv("VEXA_WORKSPACE_MOUNT_SOURCE", "agent-workspaces")
    monkeypatch.delenv("VEXA_WORKSPACE_MOUNT_TARGET", raising=False)
    b, sess = _backend({
        ("POST", "/containers/create"): FakeResp(201, body={"Id": "cid123"}),
        ("POST", "/containers/cid123/start"): FakeResp(204),
    })
    created = []
    orig = sess.request

    def spy(method, url, **kw):
        if method == "POST" and "/containers/create" in url:
            created.append(kw["json"]["HostConfig"])
        return orig(method, url, **kw)

    sess.request = spy
    rt = Runtime(backend=b, profiles={"worker": _profiles.worker(TARGET)})
    spec = WorkloadSpec(workloadId="job-foo", profile="worker",
                        env={"VEXA_MOUNTS": json.dumps(mounts)})
    return rt, spec, created


_NAMED = {"slug": "57", "path": "/workspaces/57", "write": True}
_HOST = {"slug": "_global", "path": "/workspaces/_global", "write": False, "source": "/srv/vexa-global"}


@pytest.mark.parametrize("allowed", [None, "", "/srv/other", "/srv"])
def test_a_host_path_the_operator_did_not_allow_is_never_bound(monkeypatch, allowed):
    """No host path is served by default, and the allow-list is exact. The error names the setting."""
    if allowed is None:
        monkeypatch.delenv("RUNTIME_EXTRA_MOUNT_SOURCES", raising=False)
    else:
        monkeypatch.setenv("RUNTIME_EXTRA_MOUNT_SOURCES", allowed)
    rt, spec, created = _spawn_with_mounts(monkeypatch, [_NAMED, _HOST])
    with pytest.raises(MountRefused, match="RUNTIME_EXTRA_MOUNT_SOURCES"):
        rt.create(spec)
    assert created == []


def test_an_allowed_host_path_is_bound_beside_the_named_volume(monkeypatch):
    monkeypatch.setenv("RUNTIME_EXTRA_MOUNT_SOURCES", "/srv/vexa-global")
    rt, spec, created = _spawn_with_mounts(monkeypatch, [_NAMED, _HOST])
    rt.create(spec)
    (host,) = created
    assert host["Binds"] == ["/srv/vexa-global:/workspaces/_global:ro"]
    assert [m["Source"] for m in host["Mounts"]] == ["agent-workspaces"]


def test_the_named_volume_store_needs_no_allowed_host_path(monkeypatch):
    monkeypatch.delenv("RUNTIME_EXTRA_MOUNT_SOURCES", raising=False)
    rt, spec, created = _spawn_with_mounts(monkeypatch, [_NAMED])
    rt.create(spec)
    (host,) = created
    assert "Binds" not in host
    assert host["Mounts"] == [{"Type": "volume", "Source": "agent-workspaces", "Target": "/workspaces/57",
                               "ReadOnly": False, "VolumeOptions": {"Subpath": "57"}}]


def test_each_workload_class_joins_its_own_network(monkeypatch):
    """A meeting bot joins DOCKER_NETWORK (meeting-api, redis); a workload whose
    profile names a network setting joins that one."""
    monkeypatch.setenv("DOCKER_NETWORK", "stack_bots")
    monkeypatch.setenv("TEST_WORKER_NETWORK", "stack_workers")
    worker = _create_payload(monkeypatch, _profiles.worker(TARGET), "job-foo")
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    assert worker["HostConfig"]["NetworkMode"] == "stack_workers"
    assert bot["HostConfig"]["NetworkMode"] == "stack_bots"
    # without a worker network the worker shares the bot network (single-network deployments)
    monkeypatch.delenv("TEST_WORKER_NETWORK")
    worker = _create_payload(monkeypatch, _profiles.worker(TARGET), "job-foo")
    assert worker["HostConfig"]["NetworkMode"] == "stack_bots"


def test_a_bot_receives_no_model_credential(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "model-key")
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    env = dict(item.split("=", 1) for item in bot["Env"])
    assert "ANTHROPIC_API_KEY" not in env
    assert not (bot["HostConfig"].get("Binds") or [])
    worker = _create_payload(monkeypatch, _profiles.worker(TARGET), "job-foo", _SUB)
    env = dict(item.split("=", 1) for item in worker["Env"])
    # no API key reaches a worker either; on the subscription route the subscription FILE
    # does
    assert "ANTHROPIC_API_KEY" not in env
    assert "/host/auth.json:/creds/auth.json:ro" in worker["HostConfig"]["Binds"]


@pytest.mark.parametrize("route", ["", "proxy", "subject"])
def test_a_worker_off_the_subscription_route_is_bound_no_subscription_file(monkeypatch, route):
    """A worker on any other route gets no subscription file."""
    worker = _create_payload(monkeypatch, _profiles.worker(TARGET), "job-foo",
                             {"VEXA_MODEL_ROUTE": route} if route else {})
    binds = worker["HostConfig"].get("Binds") or []
    assert not any("/host/auth.json" in b for b in binds)
