"""A runtime that restarts goes on with the workloads it finds: it tells the same address about them and holds
them to the same limits, counted from when they started."""
from __future__ import annotations

import json

import pytest

from vexa_runtime.app import create_app
from vexa_runtime.backends.docker.container import create_body
from vexa_runtime.backends.k8s import backend as k8s_backend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.events import CallbackQueue
from vexa_runtime.workload.launch_record import LAUNCH_ANNOTATION, launch_annotation, read_launch
from vexa_runtime.workload.limits import Enforcer
from vexa_runtime.workload.runtime import Runtime

from _caller import KEYS
from k8s_fake import FakeApi
from test_readopt import _backend

CB = "http://meeting-api:8080/runtime/callback"
START = "2026-01-01T00:00:00+00:00"


class _Clock:
    def __init__(self) -> None:
        self.at = 1_000_000.0

    def now(self) -> float:
        return self.at


def _spec(**fields) -> WorkloadSpec:
    return WorkloadSpec(**{"workloadId": "mtg-1", "profile": "meeting-bot", "env": {"VEXA_BOT_CONFIG": "s3cret"},
                           "callbackUrl": CB, **fields})


def _start(backend, clock, posted) -> Runtime:
    """A runtime process as it comes up: nothing in memory, then what it finds."""
    runtime = Runtime(backend=backend, profiles={"meeting-bot": Runnable(image="bot")}, grace_sec=0.05, clock=clock)
    queue = CallbackQueue(poster=lambda url, event, _h: posted.append((url, event)) or 200)
    create_app(runtime, callback_queue=queue, **KEYS)
    runtime.adopt()
    runtime.events_sent = queue.wait_sent          # the events go out from the queue's own thread
    return runtime


@pytest.fixture
def cluster(monkeypatch):
    return FakeApi().install(monkeypatch)


def test_a_restarted_runtime_tells_the_same_address_and_keeps_profile_and_start(cluster):
    posted, clock = [], _Clock()
    started = _start(k8s_backend.K8sBackend(), clock, []).create(_spec())
    clock.at += 600

    again = _start(k8s_backend.K8sBackend(), clock, posted)
    assert posted == []                       # finding a workload is no event
    found = again.get("mtg-1")
    assert (found.profile, found.state, found.startedAt) == ("meeting-bot", RuntimeState.running, started.startedAt)

    cluster.pods["vexa-mtg-1"]["status"] = {
        "phase": "Failed", "containerStatuses": [{"state": {"terminated": {"exitCode": 5}}}]}
    again.get("mtg-1")
    assert again.events_sent()
    ((url, event),) = posted
    assert (url, event["state"], event["exitCode"]) == (CB, "stopped", 5)


def test_a_restarted_runtime_stops_a_workload_at_its_own_limit_counted_from_its_start(cluster):
    posted, clock = [], _Clock()
    _start(k8s_backend.K8sBackend(), clock, []).create(_spec(maxLifetimeSec=3600))
    clock.at += 3000
    again = _start(k8s_backend.K8sBackend(), clock, posted)
    assert Enforcer(again).sweep() == []
    clock.at += 600
    assert Enforcer(again).sweep() == ["mtg-1"]
    assert again.events_sent()
    assert posted[-1][1]["stopReason"] == StopReason.max_lifetime.value


def test_docker_keeps_the_record_in_a_label_and_reads_it_back():
    spec = _spec(maxLifetimeSec=60)
    labels = create_body("mtg-1", Runnable(image="bot", annotations=launch_annotation(spec, START)), {})["Labels"]
    backend, _ = _backend({"vexa-mtg-1": {"labels": labels, "running": True}})
    runtime = _start(backend, _Clock(), [])
    record = runtime.store.get("mtg-1")
    assert (record.spec.callbackUrl, record.spec.maxLifetimeSec, record.status.startedAt) == (CB, 60, START)


def test_the_record_holds_no_env_and_no_address_with_a_credential():
    assert "s3cret" not in str(launch_annotation(_spec(), START))
    for url in ("http://user:s3cret@host/cb", "http://host/cb?token=s3cret", "http://host/cb#s3cret"):
        kept = launch_annotation(_spec(callbackUrl=url), START)
        assert "s3cret" not in str(kept)
        assert read_launch("mtg-1", kept)[0].callbackUrl is None


@pytest.mark.parametrize("raw", [
    None, "", "{", "[]", "{}", json.dumps({"spec": [], "startedAt": START}),
    json.dumps({"spec": {"profile": 7}, "startedAt": START}), json.dumps({"spec": {"profile": "p"}, "startedAt": 1}),
    json.dumps({"spec": {"profile": "p"}, "startedAt": "2026-01-01T00:00:00"}),
])
def test_a_workload_without_a_readable_record_is_still_taken_over(raw):
    spec, started_at = read_launch("mtg-1", {LAUNCH_ANNOTATION: raw} if raw is not None else {})
    assert (spec.workloadId, spec.profile, spec.callbackUrl, started_at) == ("mtg-1", "adopted", None, None)
