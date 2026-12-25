"""DockerBackend.start name-conflict path (409) — fake socket, no daemon.

Under kernel-level idempotent create (ADR 0027) a RUNNING workload is touched before the backend is
ever reached, so a 409 here means a STALE (exited / crashed-runtime) container squatting on the
deterministic name. The contract of this branch: force-remove the stale container, re-create, start.
This was the force-delete that killed live copilots when dispatch reached it for a running workload —
pinned here so the branch keeps its (now safe) replace semantics and finally has fake-backed coverage.
"""
from __future__ import annotations

import json
from urllib.parse import unquote, urlparse

from vexa_runtime.backends.docker.backend import DockerBackend
from vexa_runtime.profiles.runnable import Runnable


class _Resp:
    def __init__(self, status_code: int, body=None):
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class _ConflictThenCreateSession:
    """First create → 409 (name taken by a stale container); expects a force DELETE, then a clean
    create + start. Records the call sequence for the assertion."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self._conflicted = False
        #: what an inspect of the container holding the name answers
        self.inspected = {"State": {"Running": False, "ExitCode": 0},
                          "Config": {"Labels": {"runtime.managed": "true", "runtime.workload_id": "w9"}}}

    def request(self, method: str, url: str, **kw):
        parsed = urlparse(url)
        path = unquote(parsed.path)
        path = path[path.index("/containers"):] if "/containers" in path else path
        q = f"?{parsed.query}" if parsed.query else ""
        self.calls.append(f"{method} {path}{q}")
        if method == "POST" and path == "/containers/create":
            if not self._conflicted:
                self._conflicted = True
                return _Resp(409, {"message": "Conflict. The container name is already in use"})
            return _Resp(201, {"Id": "cid-123"})
        if method == "GET" and path == "/containers/vexa-w9/json":
            return _Resp(200, self.inspected)
        if method == "DELETE" and path.startswith("/containers/"):
            return _Resp(204)
        if method == "POST" and path.endswith("/start"):
            return _Resp(204)
        return _Resp(500, {"message": f"unhandled {method} {path}"})


def test_start_replaces_stale_named_container_on_409():
    be = DockerBackend()
    fake = _ConflictThenCreateSession()
    be.engine.session = fake  # inject the fake socket

    h = be.start("w9", Runnable(image="alpine", command=["true"]), env={})

    assert h.id == "w9" and h._impl == "vexa-w9"
    assert fake.calls == [
        "POST /containers/create?name=vexa-w9",       # taken by a stale container → 409
        "GET /containers/vexa-w9/json",               # it has exited and is this workload's
        "DELETE /containers/vexa-w9?force=true",      # reclaim the name
        "POST /containers/create?name=vexa-w9",       # clean re-create
        "POST /containers/cid-123/start",
    ]


def test_a_running_container_of_this_workload_is_returned_not_deleted():
    be = DockerBackend()
    fake = _ConflictThenCreateSession()
    fake.inspected["State"] = {"Running": True}
    be.engine.session = fake

    h = be.start("w9", Runnable(image="alpine", command=["true"]), env={})

    assert h.id == "w9" and h._impl == "vexa-w9"
    assert fake.calls == ["POST /containers/create?name=vexa-w9", "GET /containers/vexa-w9/json"]


def test_a_container_of_another_workload_or_stack_is_never_replaced(monkeypatch):
    import pytest

    be = DockerBackend()
    fake = _ConflictThenCreateSession()
    fake.inspected["Config"]["Labels"]["runtime.workload_id"] = "w8"
    be.engine.session = fake
    with pytest.raises(RuntimeError, match="not replacing it"):
        be.start("w9", Runnable(image="alpine", command=["true"]), env={})

    monkeypatch.setenv("DOCKER_NETWORK", "stack-a")
    be = DockerBackend()
    fake = _ConflictThenCreateSession()
    fake.inspected["HostConfig"] = {"NetworkMode": "stack-b"}
    be.engine.session = fake
    with pytest.raises(RuntimeError, match="not replacing it"):
        be.start("w9", Runnable(image="alpine", command=["true"]), env={})
    assert not any(c.startswith("DELETE") for c in fake.calls)


def test_a_container_without_the_runtimes_labels_is_never_replaced():
    import pytest

    be = DockerBackend()
    fake = _ConflictThenCreateSession()
    fake.inspected["Config"]["Labels"] = {}
    be.engine.session = fake
    with pytest.raises(RuntimeError, match="not replacing it"):
        be.start("w9", Runnable(image="alpine", command=["true"]), env={})
    assert not any(c.startswith("DELETE") for c in fake.calls)
