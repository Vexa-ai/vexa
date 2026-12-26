"""Runtime events reach their receiver in the order they were made, without the create or the stop waiting
for it, and a stop of a workload that had already failed keeps why it failed."""
from __future__ import annotations

import threading

from k8s_fake import FakeApi

from vexa_runtime import CallbackQueue, Runtime
from vexa_runtime.app import create_app
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec

from _caller import KEYS, caller_client


def test_a_retried_event_is_not_overtaken_and_the_create_does_not_wait(monkeypatch):
    FakeApi().install(monkeypatch)
    received, refused_once, release = [], set(), threading.Event()

    def poster(url, event, headers):
        release.wait(10)                                # the receiver is slow until the create has answered
        if event["state"] == "running" and "running" not in refused_once:
            refused_once.add("running")
            return 503
        received.append(event["state"])
        return 200

    queue = CallbackQueue(poster=poster)
    rt = Runtime(K8sBackend(instance="rel"), {"bot": Runnable(image="img")}, grace_sec=0.1)
    client = caller_client(create_app(rt, callback_queue=queue, **KEYS))

    r = client.post("/workloads", json={"workloadId": "w1", "profile": "bot", "env": {},
                                        "callbackUrl": "http://receiver/cb"})
    assert r.status_code == 201 and received == []      # answered before any event was sent
    release.set()
    client.post("/workloads/w1/stop")
    assert queue.wait_sent()
    for _ in range(5):
        if queue.sweep() == 0:
            break
    assert received == ["starting", "running", "stopping", "stopped"]


def test_a_stop_of_a_workload_that_had_failed_keeps_its_reason(monkeypatch):
    api, events = FakeApi().install(monkeypatch), []
    rt = Runtime(K8sBackend(instance="rel"), {"bot": Runnable(image="img")}, on_event=events.append, grace_sec=0.1)
    rt.create(WorkloadSpec(workloadId="w1", profile="bot", env={}))
    (pod,) = api.pods.values()
    pod["status"] = {"phase": "Failed", "containerStatuses": [
        {"state": {"terminated": {"exitCode": 137, "reason": "OOMKilled"}}}]}
    status = rt.stop("w1")
    assert (status.state, status.exitCode, status.stopReason) == (RuntimeState.stopped, 137, StopReason.oom)
    assert events[-1].stopReason is StopReason.oom


def test_a_slow_receiver_for_one_workload_does_not_hold_up_another():
    import zlib

    release, sent = threading.Event(), []

    def poster(url, event, headers):
        if event["workloadId"] == "slow":
            release.wait(10)
        sent.append(event["workloadId"])
        return 200

    queue = CallbackQueue(poster=poster)
    other = next(f"w{n}" for n in range(100)                # a workload on another sender thread
                 if zlib.crc32(f"w{n}".encode()) % 4 != zlib.crc32(b"slow") % 4)
    queue.post("http://receiver/cb", {"workloadId": "slow", "state": "stopped"})
    queue.post("http://receiver/cb", {"workloadId": other, "state": "stopped"})
    for _ in range(200):
        if other in sent:
            break
        threading.Event().wait(0.01)
    assert sent == [other]
    release.set()
    assert queue.wait_sent()
    assert sorted(sent) == sorted([other, "slow"])


def test_a_sweep_beside_a_refused_try_does_not_let_a_later_event_overtake_it():
    sent = []
    queue = CallbackQueue(poster=lambda url, event, h: 503 if event["state"] == "stopping"
                          else sent.append(event["state"]) or 200)
    release, fired = queue._sent, []

    def sweep_in_the_window(key):
        # A sweep runs after the refused try of `stopping` and before the try lets its key go.
        if not fired:
            fired.append(key)
            queue.sweep()
        release(key)

    queue._sent = sweep_in_the_window
    queue.enqueue("http://receiver/cb", {"workloadId": "w1", "state": "stopping"})   # refused
    queue.enqueue("http://receiver/cb", {"workloadId": "w1", "state": "stopped"})
    assert "stopped" not in sent                         # it waits behind the refused `stopping`
