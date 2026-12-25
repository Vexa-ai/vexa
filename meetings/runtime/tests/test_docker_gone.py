"""A bot container removed with no exit seen (by hand, or by a clean-up script) ends its workload as failed,
so its stopped event goes out. Fake socket, no daemon."""
from __future__ import annotations

import json

from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.runtime import Runtime


class _Resp:
    def __init__(self, status_code: int, body=None):
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class _Daemon:
    """Creates and starts a container; an inspect answers it running until it is removed."""

    def __init__(self) -> None:
        self.removed = False

    def request(self, method: str, url: str, **kw):
        if method == "POST" and "/containers/create" in url:
            return _Resp(201, {"Id": "cid-1"})
        if method == "POST" and url.endswith("/start"):
            return _Resp(204)
        if method == "GET" and url.endswith("/json"):
            if self.removed:
                return _Resp(404, {"message": "No such container"})
            return _Resp(200, {"State": {"Running": True}})
        return _Resp(500, {"message": f"unhandled {method} {url}"})


def test_a_removed_container_ends_its_workload_as_failed():
    backend, daemon, events = DockerBackend(), _Daemon(), []
    backend.engine.session = daemon
    rt = Runtime(backend, {"bot": Runnable(image="img")}, on_event=events.append)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    assert rt.get("mtg-1").state is RuntimeState.running

    daemon.removed = True
    status = rt.get("mtg-1")
    assert (status.state, status.stopReason) == (RuntimeState.stopped, StopReason.failed)
    assert status.exitCode != 0
    assert events[-1].state is RuntimeState.stopped


def test_an_unreadable_container_still_runs():
    backend, daemon = DockerBackend(), _Daemon()
    backend.engine.session = daemon
    rt = Runtime(backend, {"bot": Runnable(image="img")})
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    daemon.request = lambda method, url, **kw: _Resp(500, {"message": "daemon busy"})
    assert rt.get("mtg-1").state is RuntimeState.running
