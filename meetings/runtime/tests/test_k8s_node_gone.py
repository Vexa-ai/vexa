"""A Pod whose node stopped answering ends its workload once its deletion is overdue.

Kubernetes marks such a Pod for deletion (``deletionTimestamp``), but only the node's kubelet can confirm the end,
so the Pod keeps its last phase. A minute past its deadline the workload is stopped, with no exit seen.
"""
from datetime import datetime, timedelta, timezone

from k8s_fake import FakeApi

from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.profiles.runnable import Runnable
from vexa_runtime.spec.shapes import RuntimeState, StopReason, WorkloadSpec
from vexa_runtime.workload.runtime import Runtime


def _runtime(events=None):
    return Runtime(K8sBackend(instance="rel"), {"bot": Runnable(image="img")},
                   on_event=(events.append if events is not None else lambda e: None))


def _stuck(api, seconds_past_deadline: float) -> None:
    """The Pod runs on a node that went silent; the cluster deleted it ``seconds_past_deadline`` ago."""
    (pod,) = api.pods.values()
    at = datetime.now(timezone.utc) - timedelta(seconds=seconds_past_deadline)
    pod["status"] = {"phase": "Running"}
    pod["metadata"]["deletionTimestamp"] = at.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_pod_overdue_past_its_deletion_ends_its_workload(monkeypatch):
    api, events = FakeApi().install(monkeypatch), []
    rt = _runtime(events)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _stuck(api, 120)
    status = rt.get("mtg-1")
    assert (status.state, status.exitCode, status.stopReason) == (RuntimeState.stopped, 1, StopReason.failed)
    assert events[-1].state == RuntimeState.stopped


def test_a_pod_inside_the_margin_still_runs(monkeypatch):
    api = FakeApi().install(monkeypatch)
    rt = _runtime()
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _stuck(api, 30)
    assert rt.get("mtg-1").state == RuntimeState.running


def test_the_sweep_of_ended_workloads_finds_it(monkeypatch):
    api = FakeApi().install(monkeypatch)
    rt = _runtime()
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _stuck(api, 120)
    assert rt.notice_ended() == ["mtg-1"]


def test_a_restarted_runtime_adopts_it_as_ended(monkeypatch):
    api = FakeApi().install(monkeypatch)
    _runtime().create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _stuck(api, 120)
    restarted = _runtime()
    restarted.adopt()
    assert restarted.get("mtg-1").state == RuntimeState.stopped
