"""A stop or a removal the substrate refuses is not reported done: the call fails, no stopped or destroyed
event goes out, and the workload is still there to be stopped again."""
from __future__ import annotations

import json

import pytest
from k8s_fake import FakeApi

from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.runtime import Runtime


def _runtime(backend, events):
    return Runtime(backend, {"bot": Runnable(image="img")}, on_event=events.append, grace_sec=0.1)


def test_a_refused_pod_delete_neither_stops_nor_destroys(monkeypatch):
    api, events = FakeApi().install(monkeypatch), []
    rt = _runtime(K8sBackend(instance="rel"), events)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    api.fail[("DELETE", "pods")] = (500, "InternalError")

    with pytest.raises(Exception):
        rt.stop("mtg-1")
    with pytest.raises(Exception):
        rt.destroy("mtg-1")

    assert not {RuntimeState.stopped, RuntimeState.destroyed} & {e.state for e in events}
    assert rt.store.get("mtg-1").status.state is RuntimeState.stopping
    assert len(api.pods) == 1


class _Resp:
    def __init__(self, status_code: int, body=None):
        self.status_code = status_code
        self.text = json.dumps(body or {})

    def json(self):
        return json.loads(self.text)


class _Daemon:
    """A running container whose stop and kill the daemon refuses."""

    def request(self, method: str, url: str, **kw):
        if method == "POST" and "/containers/create" in url:
            return _Resp(201, {"Id": "cid-1"})
        if method == "POST" and url.endswith("/start"):
            return _Resp(204)
        if method == "GET" and url.endswith("/json"):
            return _Resp(200, {"State": {"Running": True}})
        return _Resp(500, {"message": "daemon refused"})


def test_a_refused_docker_stop_is_not_reported_stopped():
    backend, events = DockerBackend(), []
    backend.engine.session = _Daemon()
    rt = _runtime(backend, events)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))

    with pytest.raises(RuntimeError, match="stop"):
        rt.stop("mtg-1")

    assert RuntimeState.stopped not in {e.state for e in events}
    assert rt.store.get("mtg-1").status.state is RuntimeState.stopping


def test_a_child_that_ignores_its_stop_is_killed_and_reported_stopped(monkeypatch, tmp_path):
    import sys

    from vexa_runtime.backends.process.backend import ProcessBackend

    monkeypatch.setenv("PROCESS_LOG_DIR", str(tmp_path / "logs"))
    events: list = []
    rt = Runtime(ProcessBackend(), {"w": Runnable(command=[sys.executable, "-c",
                 "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(600)"])},
                 on_event=events.append, grace_sec=0.3)
    rt.create(WorkloadSpec(workloadId="w-1", profile="w", env={}))
    assert rt.stop("w-1").state is RuntimeState.stopped
    assert events[-1].state is RuntimeState.stopped


def test_a_refused_stop_is_reported_once_its_end_is_seen(monkeypatch):
    api, events = FakeApi().install(monkeypatch), []
    rt = _runtime(K8sBackend(instance="rel"), events)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    api.fail[("DELETE", "pods")] = (500, "InternalError")
    with pytest.raises(Exception):
        rt.stop("mtg-1")

    (pod,) = api.pods.values()
    pod["status"] = {"phase": "Succeeded"}               # the bot ended later
    del api.fail[("DELETE", "pods")]
    assert rt.notice_ended() == ["mtg-1"]
    status = rt.get("mtg-1")
    assert (status.state, status.stopReason) == (RuntimeState.stopped, StopReason.stopped)
    assert [e.state for e in events].count(RuntimeState.stopped) == 1


def test_a_limit_stop_that_was_refused_is_tried_again_at_the_next_round(monkeypatch):
    from vexa_runtime import FakeClock
    from vexa_runtime.workload.limits import Enforcer

    api, events, clock = FakeApi().install(monkeypatch), [], FakeClock(start=1_000_000.0)
    rt = Runtime(K8sBackend(instance="rel"), {"bot": Runnable(image="img")}, on_event=events.append,
                 grace_sec=0.1, clock=clock)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}, maxLifetimeSec=60))
    clock.advance(61)
    api.fail[("DELETE", "pods")] = (500, "InternalError")
    assert Enforcer(rt).sweep() == []
    assert rt.store.get("mtg-1").status.state is RuntimeState.stopping
    del api.fail[("DELETE", "pods")]
    assert Enforcer(rt).sweep() == ["mtg-1"]
    status = rt.get("mtg-1")
    assert (status.state, status.stopReason) == (RuntimeState.stopped, StopReason.max_lifetime)
    assert [e.state for e in events].count(RuntimeState.stopping) == 1
