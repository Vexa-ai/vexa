"""Unit tests for DockerBackend.ensure_worker_image — the startup PULL that guarantees the dedicated
agent-worker image (core/agent/worker/Dockerfile) is present before any dispatch.

This replaced the pre-0.12.0 tag ALIAS that re-tagged agent-api bytes under the worker name: the
worker is a different build, so the alias made every published-images dispatch die with
``No module named worker``. The contract now: no-op when the image is local (compose-built :dev),
PULL when absent, and on pull failure return the worker name UNCHANGED so the spawn fails loudly
with 'No such image' — never silently running agent-api bytes.

These never touch a real daemon: the unix-socket session is faked so we can assert the exact
/images/create pull call. Also exercises the worker create spec using the worker image name."""
from __future__ import annotations

import json

import pytest

from vexa_runtime import Runtime
from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.spec.shapes import WorkloadSpec
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.env import MountRefused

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


TARGET = "vexaai/vexa-agent-worker:dev"


class PullingSession(FakeSession):
    """Stateful fake: the target image 404s until a /images/create pull is seen, then 200s —
    the shape of a real daemon around a successful pull."""

    def __init__(self, pull_status: int = 200):
        super().__init__({})
        self.pulled = False
        self.pull_status = pull_status

    def request(self, method, url, **kw):
        path = "/" + url.split("%2F", 1)[1].split("/", 1)[1] if "%2F" in url else url
        self.calls.append((method, path))
        if method == "POST" and path.startswith("/images/create"):
            if self.pull_status == 200:
                self.pulled = True
            return FakeResp(self.pull_status, "pull says no" if self.pull_status != 200 else "")
        if method == "GET" and path.startswith(f"/images/{TARGET}/json"):
            return FakeResp(200 if self.pulled else 404)
        return FakeResp(500, "no route")


def test_noop_when_worker_image_present():
    routes = {("GET", f"/images/{TARGET}/json"): FakeResp(200)}  # locally built (:dev path)
    b, sess = _backend(routes)
    assert b.ensure_worker_image(TARGET) == TARGET
    assert not any("/images/create" in p for (_m, p) in sess.calls)  # never pulls


def test_pulls_when_worker_image_missing():
    b = DockerBackend()
    sess = PullingSession()
    b.engine.session = sess
    assert b.ensure_worker_image(TARGET) == TARGET
    pulls = [p for (m, p) in sess.calls if m == "POST" and p.startswith("/images/create")]
    # exactly one pull, of the WORKER repo+tag (percent-encoded query values)
    assert pulls == ["/images/create?fromImage=vexaai%2Fvexa-agent-worker&tag=dev"]
    # never creates a tag alias of anything — the impostor-alias regression guard
    assert not any("/tag" in p for (_m, p) in sess.calls)


def test_pull_failure_keeps_worker_name_fail_visible():
    b = DockerBackend()
    b.engine.session = PullingSession(pull_status=500)
    # the WORKER name comes back even though the pull failed: dispatch must fail with
    # 'No such image: …agent-worker…', NOT silently run agent-api bytes under the wrong name.
    assert b.ensure_worker_image(TARGET) == TARGET


def test_no_daemon_calls_for_empty_target():
    b, sess = _backend({})
    assert b.ensure_worker_image("") == ""
    assert sess.calls == []


def test_returns_target_on_exception():
    class Boom(FakeSession):
        def request(self, *a, **k):
            raise RuntimeError("socket gone")

    b = DockerBackend()
    b.engine.session = Boom({})
    assert b.ensure_worker_image(TARGET) == TARGET  # never raises, keeps the truthful name


def test_worker_create_spec_uses_worker_image():
    """The create payload's Image field is whatever Runnable.image carries (the worker image name),
    and the worker keeps its vexa-worker-* name + role/kind labels."""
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
    h = b.start(
        "agent-foo-chat",
        _profiles.agent(TARGET),
        {"VEXA_X": "y"},
    )
    assert captured["Image"] == TARGET
    assert captured["Labels"]["vexa.role"] == "worker"
    assert captured["Labels"]["vexa.kind"] == "chat"
    assert captured["Labels"]["runtime.workload_id"] == "agent-foo-chat"  # workload id unchanged
    assert h._impl == "vexa-worker-foo-chat"  # cosmetic container name preserved


def test_worker_dev_mount_is_first_on_pythonpath(monkeypatch):
    """The dev bind must be executable, not merely present beside the baked /app packages."""
    routes = {
        ("POST", "/containers/create"): FakeResp(201, body={"Id": "cid123"}),
        ("POST", "/containers/cid123/start"): FakeResp(204),
    }
    monkeypatch.setenv("VEXA_AGENT_SRC_MOUNT", "/host/core/agent")
    b, sess = _backend(routes)
    captured = {}
    orig = sess.request

    def spy(method, url, **kw):
        if method == "POST" and "/containers/create" in url:
            captured.update(kw.get("json", {}))
        return orig(method, url, **kw)

    sess.request = spy
    b.start("agent-hot-chat", _profiles.agent(TARGET), {})

    assert "/host/core/agent:/app/src/agent_api:ro" in captured["HostConfig"]["Binds"]
    env = dict(item.split("=", 1) for item in captured["Env"])
    assert env["PYTHONPATH"] == "/app/src/agent_api:/app"
    assert captured["WorkingDir"] == "/app/src/agent_api"


def test_worker_create_spec_carries_the_dispatchs_model_route_and_nothing_of_the_runtimes(monkeypatch):
    """H5/W1: the model route is the dispatch's (agent-api stamps the proxy and the turn's token); the
    runtime's own environment contributes no model key and no model route."""
    routes = {
        ("POST", "/containers/create"): FakeResp(201, body={"Id": "cid123"}),
        ("POST", "/containers/cid123/start"): FakeResp(204),
    }
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "runtime-token")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://openrouter.ai/api")
    monkeypatch.setenv("ANTHROPIC_MODEL", "deepseek/deepseek-v4-pro")
    b, sess = _backend(routes)
    captured = {}
    orig = sess.request

    def spy(method, url, **kw):
        if method == "POST" and "/containers/create" in url:
            captured.update(kw.get("json", {}))
        return orig(method, url, **kw)

    sess.request = spy
    b.start(
        "agent-foo-chat",
        _profiles.agent(TARGET),
        {"ANTHROPIC_BASE_URL": "http://model-proxy:8102/llm", "VEXA_MODEL_PROXY_TOKEN": "vxm_turn"},
    )
    env = dict(item.split("=", 1) for item in captured["Env"])
    assert env["ANTHROPIC_BASE_URL"] == "http://model-proxy:8102/llm"
    assert env["VEXA_MODEL_PROXY_TOKEN"] == "vxm_turn"
    assert "ANTHROPIC_AUTH_TOKEN" not in env and "ANTHROPIC_MODEL" not in env


#: The route agent-api stamps on a worker whose turn runs on the deployment's subscription — the one
#: route a subscription file is handed to (``profiles.hands_subscription``).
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
    """Create an agent workload through the kernel, with the store configuration read from the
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
    rt = Runtime(backend=b, profiles={"agent": _profiles.agent(TARGET)})
    spec = WorkloadSpec(workloadId="agent-foo-chat", profile="agent",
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
    """A meeting bot joins DOCKER_NETWORK (meeting-api, redis); an agent worker joins
    DOCKER_WORKER_NETWORK (gateway, redis, flows-api) — the class comes from the profile."""
    monkeypatch.setenv("DOCKER_NETWORK", "stack_bots")
    monkeypatch.setenv("DOCKER_WORKER_NETWORK", "stack_workers")
    worker = _create_payload(monkeypatch, _profiles.agent(TARGET), "agent-foo-chat")
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    assert worker["HostConfig"]["NetworkMode"] == "stack_workers"
    assert bot["HostConfig"]["NetworkMode"] == "stack_bots"
    # without a worker network the worker shares the bot network (single-network deployments)
    monkeypatch.delenv("DOCKER_WORKER_NETWORK")
    worker = _create_payload(monkeypatch, _profiles.agent(TARGET), "agent-foo-chat")
    assert worker["HostConfig"]["NetworkMode"] == "stack_bots"


def test_a_bot_receives_no_model_credential(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "model-key")
    monkeypatch.setenv("HOST_CLAUDE_CREDENTIALS", "/host/.claude/.credentials.json")
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    env = dict(item.split("=", 1) for item in bot["Env"])
    assert "ANTHROPIC_API_KEY" not in env
    assert not (bot["HostConfig"].get("Binds") or [])
    worker = _create_payload(monkeypatch, _profiles.agent(TARGET), "agent-foo-chat", _SUB)
    env = dict(item.split("=", 1) for item in worker["Env"])
    # no API key reaches a worker either (H5/W1); on the subscription route the subscription FILE
    # does, for the official CLI
    assert "ANTHROPIC_API_KEY" not in env
    assert "/host/.claude/.credentials.json:/root/.claude/.credentials.json:ro" in worker["HostConfig"]["Binds"]


def test_the_codex_credential_lands_where_the_worker_looks(monkeypatch):
    """One Codex home: the credential is bound to <WORKER_CODEX_HOME>/auth.json and the worker is
    told CODEX_HOME=<WORKER_CODEX_HOME> — the variable the harness and the Codex CLI read — on both
    container backends; the worker image creates that directory writable by any UID."""
    import pathlib
    import re

    from vexa_runtime.backends.k8s.pod import build_pod
    from vexa_runtime.spec.env import CODEX_HOME_ENV, WORKER_CODEX_HOME

    monkeypatch.setenv("HOST_CODEX_CREDENTIALS", "/host/.codex/auth.json")
    worker = _create_payload(monkeypatch, _profiles.agent(TARGET), "agent-foo-chat", _SUB)
    env = dict(item.split("=", 1) for item in worker["Env"])
    assert env[CODEX_HOME_ENV] == WORKER_CODEX_HOME
    assert f"/host/.codex/auth.json:{WORKER_CODEX_HOME}/auth.json:ro" in worker["HostConfig"]["Binds"]
    bot = _create_payload(monkeypatch, _profiles.bot("bot:1"), "mtg-1-abcdef12")
    assert CODEX_HOME_ENV not in dict(item.split("=", 1) for item in bot["Env"])

    pod = build_pod(name="vexa-agent-x", workload_id="agent-x", namespace=None, resources=None,
                    runnable=_profiles.agent("img"), env={})
    pod_env = {e["name"]: e["value"] for e in pod["spec"]["containers"][0]["env"]}
    assert pod_env[CODEX_HOME_ENV] == WORKER_CODEX_HOME

    dockerfile = (pathlib.Path(__file__).resolve().parents[3] / "core" / "agent" / "worker" / "Dockerfile").read_text()
    assert re.search(rf"mkdir -p -m 1777 {re.escape(WORKER_CODEX_HOME)}\b", dockerfile)


@pytest.mark.parametrize("route", ["", "proxy", "subject"])
def test_a_worker_off_the_subscription_route_is_bound_no_subscription_file(monkeypatch, route):
    """The company's ``subscription_token_proxy`` policy is deny by default, so agent-api stamps no
    worker with the subscription route; a worker on any other route gets neither file."""
    monkeypatch.setenv("HOST_CLAUDE_CREDENTIALS", "/host/.claude/.credentials.json")
    monkeypatch.setenv("HOST_CODEX_CREDENTIALS", "/host/.codex/auth.json")
    worker = _create_payload(monkeypatch, _profiles.agent(TARGET), "agent-foo-chat",
                             {"VEXA_MODEL_ROUTE": route} if route else {})
    binds = worker["HostConfig"].get("Binds") or []
    assert not any("/host/.claude" in b or "/host/.codex" in b for b in binds)
