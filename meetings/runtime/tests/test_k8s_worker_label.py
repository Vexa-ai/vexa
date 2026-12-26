"""A spawned Pod says which class of workload it is — the label the chart's NetworkPolicies key on.

Runtime-managed pods may reach meeting-api for their lifecycle callbacks and recording uploads. The policies
can tell them apart only by a label, so the k8s backend stamps `vexa.role` from the PROFILE that runs
the workload. The caller's workload id plays no part: a worker is a worker whatever it is called, and a bot
is a bot even when its id starts with `worker-`.
"""
import _profiles
from vexa_runtime import default_registry
from vexa_runtime.backends.k8s.pod import build_pod
from vexa_runtime.profiles.runnable import CLASS_LABEL as ROLE_LABEL, Runnable


def _labels(workload_id: str, runnable: Runnable) -> dict:
    pod = build_pod(name=f"vexa-{workload_id}", workload_id=workload_id,
                    runnable=runnable, env={}, namespace=None, resources=None)
    return pod["metadata"]["labels"]


def _profile(name: str) -> Runnable:
    return _profiles.worker() if name == "worker" else default_registry().get(name).runnable


def test_a_worker_pod_carries_the_worker_role():
    labels = _labels("worker-58", _profile("worker"))
    assert labels[ROLE_LABEL] == "worker"
    assert labels["runtime.managed"] == "true"


def test_a_meeting_bot_pod_carries_the_bot_role():
    labels = _labels("meeting-bot-1234", _profile("meeting-bot"))
    assert labels[ROLE_LABEL] == "bot"
    assert labels["runtime.managed"] == "true"


def test_the_role_follows_the_profile_not_the_workload_id():
    assert _labels("mtg-1-abcdef12", _profile("worker"))[ROLE_LABEL] == "worker"
    assert _labels("worker-58", _profile("meeting-bot"))[ROLE_LABEL] == "bot"


def test_a_classless_runnable_carries_no_role():
    assert ROLE_LABEL not in _labels("worker-58", Runnable(image="img"))


def test_a_spawned_pod_is_not_a_cluster_client():
    for profile in ("worker", "meeting-bot"):
        pod = build_pod(name="vexa-w", workload_id="w", runnable=_profile(profile), env={},
                        namespace=None, resources=None)
        assert pod["spec"]["automountServiceAccountToken"] is False
        assert pod["spec"]["enableServiceLinks"] is False


def test_a_pod_ended_by_the_cluster_gets_the_runtime_s_stop_grace(monkeypatch):
    monkeypatch.setenv("RUNTIME_STOP_GRACE_SEC", "60")
    pod = build_pod(name="vexa-b", workload_id="b", runnable=_profile("meeting-bot"), env={},
                    namespace=None, resources=None)
    assert pod["spec"]["terminationGracePeriodSeconds"] == 60
