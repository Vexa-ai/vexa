"""The operator's list of trusted bundle keys on Kubernetes: mounted for meeting bots, never needed for a
start, and out of reach of whoever asks for a bot."""
import json

import pytest

from _caller import KEYS, caller_client
from k8s_fake import FakeApi
import _profiles
from vexa_runtime.app import create_app
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.backends.k8s.bot_keys import BOT_KEYS_ENV, BOT_KEYS_FILE
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.workload.runtime import Runtime

LIST = {"keys": [{"id": "example", "ed25519_public_pem": "example"}], "bundle_urls": ["https://bundles.example.test/"]}


@pytest.fixture
def cluster(monkeypatch):
    monkeypatch.setenv("BROWSER_IMAGE", "example/bot:1")
    monkeypatch.delenv(BOT_KEYS_ENV, raising=False)
    api = FakeApi().install(monkeypatch)
    api.config_maps["bot-keys"] = {"data": {"keys.json": json.dumps(LIST)}}
    return api


def _launch(api, profile="meeting-bot", profiles=None, **spec) -> dict:
    client = caller_client(create_app(Runtime(backend=K8sBackend(namespace="ns"), profiles=profiles or default_registry()), **KEYS))
    answer = client.post("/workloads", json={"workloadId": "w1", "profile": profile, "env": {}, **spec})
    assert answer.status_code == 201
    assert "bot-keys" not in answer.text and "bot-keys" not in client.get("/workloads/w1").text
    return api.submitted[-1]


def _reads(api) -> list:
    return [path for method, path, _, _ in api.calls if "/configmaps/" in path]


def test_the_list_is_mounted_read_only_over_the_images_file(cluster, monkeypatch):
    monkeypatch.setenv(BOT_KEYS_ENV, "bot-keys")
    pod = _launch(cluster)
    (mount,) = [m for m in pod["spec"]["containers"][0]["volumeMounts"] if m["mountPath"] == BOT_KEYS_FILE]
    assert mount["readOnly"] is True and mount["subPath"] == "keys.json"
    (volume,) = [v for v in pod["spec"]["volumes"] if v["name"] == mount["name"]]
    assert volume["configMap"] == {"name": "bot-keys", "defaultMode": 0o444,
                                   "items": [{"key": "keys.json", "path": "keys.json"}]}
    assert BOT_KEYS_ENV not in json.dumps(pod)


def test_unset_leaves_the_pod_as_it_was_and_reads_nothing(cluster):
    assert BOT_KEYS_FILE not in json.dumps(_launch(cluster))
    assert _reads(cluster) == []


def test_a_workload_that_is_not_a_bot_never_gets_it(cluster, monkeypatch):
    monkeypatch.setenv(BOT_KEYS_ENV, "bot-keys")
    assert BOT_KEYS_FILE not in json.dumps(_launch(cluster, "worker", {"worker": _profiles.worker()}))
    assert _reads(cluster) == []


@pytest.mark.parametrize("data,why", [
    (None, "does not exist"),
    ({}, "holds 0"),
    ({"a.json": "{}", "b.json": "{}"}, "holds 2"),
    ({"keys.json": "not json"}, "not a JSON object"),
    ({"keys.json": "[]"}, "not a JSON object"),
])
def test_without_a_usable_list_the_bot_starts_and_the_reason_is_logged(cluster, monkeypatch, caplog, data, why):
    monkeypatch.setenv(BOT_KEYS_ENV, "bot-keys")
    cluster.config_maps = {} if data is None else {"bot-keys": {"data": data}}
    with caplog.at_level("WARNING"):
        pod = _launch(cluster)
    assert BOT_KEYS_FILE not in json.dumps(pod)
    assert why in caplog.text and BOT_KEYS_ENV in caplog.text


def test_a_role_that_may_not_read_it_costs_the_list_and_not_the_bot(cluster, monkeypatch, caplog):
    monkeypatch.setenv(BOT_KEYS_ENV, "bot-keys")
    cluster.fail[("GET", "configmaps")] = (403, "Forbidden")
    with caplog.at_level("WARNING"):
        assert BOT_KEYS_FILE not in json.dumps(_launch(cluster))
    assert "403" in caplog.text


def test_a_launch_request_cannot_set_it(cluster):
    pod = _launch(cluster, env={BOT_KEYS_ENV: "bot-keys"})
    assert BOT_KEYS_FILE not in json.dumps(pod) and BOT_KEYS_ENV not in json.dumps(pod)
    assert _reads(cluster) == []


def test_a_launch_request_cannot_change_it(cluster, monkeypatch):
    monkeypatch.setenv(BOT_KEYS_ENV, "bot-keys")
    cluster.config_maps["mine"] = {"data": {"keys.json": "{}"}}
    pod = _launch(cluster, env={BOT_KEYS_ENV: "mine"})
    assert '"mine"' not in json.dumps(pod)
    assert _reads(cluster) == ["/api/v1/namespaces/ns/configmaps/bot-keys"]


def test_a_malformed_name_stops_the_start(cluster, monkeypatch):
    monkeypatch.setenv(BOT_KEYS_ENV, "Not/A Name")
    with pytest.raises(ValueError, match=BOT_KEYS_ENV):
        K8sBackend(namespace="ns")
