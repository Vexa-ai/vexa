"""A workload outlives the Runtime that started it, so across an upgrade or a way back a Runtime of
one release finds, watches and ends what another release started. Both know a workload by what is
written here out in full: the container's name and labels, the Pod's name, labels and annotation, and
the record in Redis. A constant of the code used here instead would move with a rename and hide it.
"""
import json

import fakeredis

from test_readopt import FakeDockerSession, _backend, _Resp
from vexa_runtime import RedisStore, Runtime, WorkloadSpec
from vexa_runtime.profiles.runnable import Runnable

WORKLOAD = "mtg-2-d93eee39"
NAME = "vexa-mtg-2-d93eee39"
LABELS = {"runtime.managed": "true", "runtime.workload_id": WORKLOAD}
RECORD_KEY = "runtime:workload:mtg-2-d93eee39"
RECORD = {
    "spec": {"workloadId": WORKLOAD, "profile": "meeting-bot", "env": {"VEXA_OWNER": "7"},
             "callbackUrl": "http://meeting-api:8080/runtime/callback"},
    "status": {"workloadId": WORKLOAD, "profile": "meeting-bot", "state": "running", "backend": "docker",
               "startedAt": "2026-10-09T00:00:00+00:00"},
    "owner": "7",
}


class _StartingDocker(FakeDockerSession):
    """The fake Docker socket, which also creates and starts a container."""

    def request(self, method, url, **kw):
        if method == "POST" and "/containers/create" in url:
            name = url.rsplit("name=", 1)[1]
            self.containers[name] = {"labels": kw["json"]["Labels"], "running": False}
            return _Resp(201, {"Id": name})
        if method == "POST" and url.endswith("/start"):
            self.containers[url.split("/")[-2]]["running"] = True
            return _Resp(204)
        return super().request(method, url, **kw)


def test_a_container_is_started_under_the_name_and_labels_every_release_looks_for():
    backend, _ = _backend({})
    backend.engine.session = docker = _StartingDocker({})
    backend.start(WORKLOAD, Runnable(image="img"), {})
    assert list(docker.containers) == [NAME]
    assert docker.containers[NAME]["labels"].items() >= LABELS.items()


def test_a_pod_is_started_under_the_name_and_labels_every_release_looks_for(monkeypatch):
    from k8s_fake import FakeApi
    from vexa_runtime.backends.k8s.backend import K8sBackend

    api = FakeApi().install(monkeypatch)
    K8sBackend().start(WORKLOAD, Runnable(image="img"), {})
    (pod,) = api.submitted
    assert pod["metadata"]["name"] == NAME
    assert pod["metadata"]["labels"] == {**LABELS, "runtime.instance": "default"}
    assert pod["metadata"]["annotations"]["runtime.workload_id"] == WORKLOAD


def test_a_record_another_release_wrote_is_read_and_its_container_stopped_and_removed():
    redis = fakeredis.FakeStrictRedis(decode_responses=True)
    redis.set(RECORD_KEY, json.dumps(RECORD))
    backend, docker = _backend({NAME: {"labels": dict(LABELS), "running": True}})
    runtime = Runtime(backend=backend, store=RedisStore(redis), grace_sec=1.0)
    runtime.adopt()
    status = runtime.get(WORKLOAD)
    assert (status.state.value, status.profile, status.startedAt) == (
        "running", "meeting-bot", "2026-10-09T00:00:00+00:00")
    assert runtime.stop(WORKLOAD).state.value == "stopped"
    assert docker.containers[NAME]["running"] is False
    assert runtime.destroy(WORKLOAD).state.value == "destroyed"
    assert docker.containers == {}


def test_a_record_is_written_as_every_release_reads_it():
    redis = fakeredis.FakeStrictRedis(decode_responses=True)
    backend, _ = _backend({})
    backend.engine.session = _StartingDocker({})
    runtime = Runtime(backend=backend, profiles={"meeting-bot": Runnable(image="img")}, store=RedisStore(redis))
    runtime.create(WorkloadSpec(**RECORD["spec"]))
    assert redis.keys() == [RECORD_KEY]
    written = json.loads(redis.get(RECORD_KEY))
    assert written.pop("status").items() >= {k: v for k, v in RECORD["status"].items() if k != "startedAt"}.items()
    assert written == {"spec": RECORD["spec"], "owner": "7"}
