"""DockerBackend.cleanup when another removal of the same container is running — fake socket.

The daemon answers 409 "removal of container … is already in progress". That is success as soon as
the container is gone, and a failure if it never goes, whatever the daemon's words are (#1373).
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from vexa_runtime.backends.docker import backend as docker_backend
from vexa_runtime.backends.docker.backend import DockerBackend

IN_PROGRESS = '{"message":"removal of container vexa-w7 is already in progress"}'


class _Session:
    def __init__(self, conflict: str, inspects: list[int]) -> None:
        self.conflict, self.inspects, self.calls = conflict, inspects, []

    def request(self, method: str, url: str, **kw):
        self.calls.append(method)
        if method == "DELETE":
            return SimpleNamespace(status_code=409, text=self.conflict)
        status = self.inspects.pop(0) if len(self.inspects) > 1 else self.inspects[0]
        return SimpleNamespace(status_code=status, text="")


def _cleanup(monkeypatch, conflict: str, inspects: list[int], wait: float = 5.0) -> list[str]:
    monkeypatch.setattr(docker_backend, "_reclaim_confirm_sec", lambda: wait)
    monkeypatch.setattr(docker_backend, "_RECLAIM_POLL_SEC", 0.001)
    be = DockerBackend()
    be.engine.session = _Session(conflict, inspects)
    try:
        be.cleanup(SimpleNamespace(_impl="vexa-w7"))
    finally:
        calls = be.engine.session.calls
    return calls


def test_a_removal_already_running_counts_once_the_container_is_gone(monkeypatch):
    assert _cleanup(monkeypatch, IN_PROGRESS, [200, 200, 404]) == ["DELETE", "GET", "GET", "GET"]


def test_a_container_that_never_goes_is_still_a_failure(monkeypatch):
    with pytest.raises(RuntimeError, match=r"docker delete vexa-w7: .*still present"):
        _cleanup(monkeypatch, IN_PROGRESS, [200], wait=0.02)


def test_any_other_conflict_over_a_live_container_fails_with_the_daemons_words(monkeypatch):
    with pytest.raises(RuntimeError, match=r"still present .*paused"):
        _cleanup(monkeypatch, '{"message":"container is paused"}', [200], wait=0.02)
