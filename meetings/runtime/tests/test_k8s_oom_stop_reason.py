"""A container killed over its memory limit ends ``oom`` on Kubernetes; every other exit is unchanged."""
import pytest
from k8s_fake import FakeApi

from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.workload.runtime import Runtime
from vexa_runtime.spec.shapes import StopReason, WorkloadSpec
from vexa_runtime.profiles.deployment import Runnable

CASES = [
    ({"exitCode": 137, "reason": "OOMKilled"}, StopReason.oom),
    ({"exitCode": 137, "reason": "Error"}, StopReason.failed),
    ({"exitCode": 1}, StopReason.failed),
    ({"exitCode": 0, "reason": "OOMKilled"}, StopReason.completed),   # a child died, the container finished
]


def _finish(api, terminated):
    (pod,) = api.pods.values()
    pod["status"] = {"phase": "Failed" if terminated["exitCode"] else "Succeeded",
                     "containerStatuses": [{"state": {"terminated": terminated}}]}


def _runtime(events=None):
    return Runtime(K8sBackend(instance="rel"), {"bot": Runnable(image="img")},
                   on_event=(events.append if events is not None else lambda e: None))


@pytest.mark.parametrize("terminated, reason", CASES)
def test_the_poll_that_sees_the_exit_names_the_reason(monkeypatch, terminated, reason):
    api, events = FakeApi().install(monkeypatch), []
    rt = _runtime(events)
    rt.create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _finish(api, terminated)
    status = rt.get("mtg-1")
    assert (status.stopReason, status.exitCode) == (reason, terminated["exitCode"])
    assert events[-1].stopReason == reason


@pytest.mark.parametrize("terminated, reason", CASES)
def test_a_finished_pod_adopted_at_boot_names_the_reason(monkeypatch, terminated, reason):
    api = FakeApi().install(monkeypatch)
    _runtime().create(WorkloadSpec(workloadId="mtg-1", profile="bot", env={}))
    _finish(api, terminated)
    restarted = _runtime()
    restarted.adopt()
    assert restarted.get("mtg-1").stopReason == reason
