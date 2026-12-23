"""Test-room bots are sized and placed by settings that reach no other Pod.

meeting-api names ``resourceClass: test_room_<platform>`` only for the one account its operator
configures. The runtime then sizes that Pod by ``RUNTIME_BOT_*_TEST_ROOM_<PLATFORM>``, places it by
``RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR`` / ``…_TOLERATIONS`` and packs it by
``RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT``. These tests hold that:

* every other Pod (a customer's bot of any platform, signed in or not, a retry, an agent worker) is
  byte-identical whether all of these settings are set or none is;
* a test-room Pod carries the dedicated pool's node selector AND its toleration, its own sizing, the
  test-room label and the packing preference; a retry keeps the pool but drops the packing term;
* tolerations without a node selector, and a malformed value, stop the boot by name;
* a caller cannot set any of it through the spec's env.
"""
from __future__ import annotations

import json
import os

import pytest

from k8s_fake import FakeApi
from vexa_runtime import Runtime
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.spec.shapes import WorkloadSpec
from vexa_runtime.backends.k8s.placement import PlacementForTestRooms, room_placement_from_env
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.spec.env import StoreConfig

POOL = {"vexa.ai/pool": "bots"}
TAINT = {"key": "vexa.ai/test-room", "operator": "Equal", "value": "true", "effect": "NoSchedule"}
#: Everything the test-room settings can be, all set.
TEST_ROOM_ENV = {
    "RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR": json.dumps(POOL),
    "RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS": json.dumps([TAINT]),
    "RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT": "100",
    **{f"RUNTIME_BOT_{dim}_TEST_ROOM_{p}": v
       for p in ("GOOGLE_MEET", "TEAMS", "ZOOM")
       for dim, v in (("CPU", "0.6"), ("CPU_LIMIT", "2"), ("MEMORY_MB", "2304"))},
}
#: The production sizing every bot has today, which the customer Pods must keep.
CUSTOMER_ENV = {"RUNTIME_BOT_CPU": "1", "RUNTIME_BOT_MEMORY_MB": "2560",
                "RUNTIME_K8S_BOT_NODE_SELECTOR": json.dumps({"lke.linode.com/pool-id": "865130"})}
CUSTOMER_SPAWNS = [  # (profile, resourceClass, avoidNodes)
    ("meeting-bot", None, None),
    ("meeting-bot", "google_meet", None),
    ("meeting-bot", "teams", None),
    ("meeting-bot", "zoom", None),
    ("meeting-bot", "unknown", None),
    ("meeting-bot", "google_meet", ["lke100001-200002-0a1b2c3d0000"]),
    ("meeting-bot-signed-in", "teams", None),
    ("agent", None, None),
]


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("RUNTIME_K8S_", "RUNTIME_BOT_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BROWSER_IMAGE", "bot:test")
    monkeypatch.setenv("SIGNED_IN_BROWSER_IMAGE", "bot-signed-in:test")
    monkeypatch.setenv("AGENT_IMAGE", "vexaai/vexa-agent-api:test")
    for key, value in CUSTOMER_ENV.items():
        monkeypatch.setenv(key, value)


def _spawn(monkeypatch, profile: str, resource_class=None, avoid=None, env=None) -> dict:
    """The Pod the runtime submits for one spawn, through the kernel and the k8s backend, with the
    registry and the backend built from the env as it is now (as at boot)."""
    api = FakeApi().install(monkeypatch)
    rt = Runtime(backend=K8sBackend(namespace="ns"), profiles=default_registry(), grace_sec=0.1,
                 workspace_store=StoreConfig())
    spec = {"workloadId": "mtg-9-a1", "profile": profile, "env": env or {}}
    if resource_class:
        spec["resourceClass"] = resource_class
    if avoid:
        spec["avoidNodes"] = avoid
    rt.create(WorkloadSpec(**spec))
    (pod,) = api.submitted
    return pod


def _set(monkeypatch, env: dict) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)


# ── customers: byte-identical, all set or all unset ──────────────────────────────────────────────

@pytest.mark.parametrize("profile,resource_class,avoid", CUSTOMER_SPAWNS)
def test_every_other_pod_is_byte_identical_with_every_test_room_setting_set(monkeypatch, profile,
                                                                             resource_class, avoid):
    before = json.dumps(_spawn(monkeypatch, profile, resource_class, avoid), sort_keys=True)
    _set(monkeypatch, TEST_ROOM_ENV)
    after = json.dumps(_spawn(monkeypatch, profile, resource_class, avoid), sort_keys=True)
    assert after == before
    assert "vexa.ai/test-room" not in after and "podAffinity" not in after


def test_a_customer_bot_keeps_todays_sizing_and_placement(monkeypatch):
    _set(monkeypatch, TEST_ROOM_ENV)
    pod = _spawn(monkeypatch, "meeting-bot", "google_meet")
    container = pod["spec"]["containers"][0]
    assert container["resources"] == {"requests": {"cpu": "1000m", "memory": "2560Mi"},
                                      "limits": {"cpu": "1000m", "memory": "2560Mi"}}
    assert pod["spec"]["nodeSelector"] == {"lke.linode.com/pool-id": "865130"}
    assert "tolerations" not in pod["spec"] and "affinity" not in pod["spec"]


# ── test-room bots: the pool's selector and toleration, own sizing, packing ──────────────────────

@pytest.mark.parametrize("platform", ["google_meet", "teams", "zoom"])
def test_a_test_room_pod_is_pinned_to_the_bots_pool_and_tolerates_it(monkeypatch, platform):
    _set(monkeypatch, TEST_ROOM_ENV)
    pod = _spawn(monkeypatch, "meeting-bot", f"test_room_{platform}")
    spec = pod["spec"]
    assert spec["nodeSelector"] == POOL                       # pinned to the pool, not only allowed on it
    assert spec["tolerations"] == [TAINT]
    assert pod["metadata"]["labels"]["vexa.ai/test-room"] == "true"
    assert pod["metadata"]["labels"]["vexa.role"] == "bot"
    assert spec["containers"][0]["resources"] == {"requests": {"cpu": "600m", "memory": "2304Mi"},
                                                 "limits": {"cpu": "2000m", "memory": "2304Mi"}}
    assert spec["affinity"] == {"podAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": [
        {"weight": 100, "podAffinityTerm": {
            "labelSelector": {"matchLabels": {"vexa.role": "bot", "vexa.ai/test-room": "true"}},
            "topologyKey": "kubernetes.io/hostname"}}]}}
    assert "requiredDuringScheduling" not in json.dumps(spec["affinity"])


def test_a_signed_in_test_room_bot_is_placed_the_same(monkeypatch):
    _set(monkeypatch, TEST_ROOM_ENV)
    pod = _spawn(monkeypatch, "meeting-bot-signed-in", "test_room_teams")
    assert pod["spec"]["nodeSelector"] == POOL and pod["spec"]["tolerations"] == [TAINT]


def test_a_test_room_retry_keeps_the_pool_and_drops_the_packing_term(monkeypatch):
    _set(monkeypatch, TEST_ROOM_ENV)
    pod = _spawn(monkeypatch, "meeting-bot", "test_room_google_meet", avoid=["lke100001-200002-0a1b2c3d0000"])
    assert pod["spec"]["nodeSelector"] == POOL and pod["spec"]["tolerations"] == [TAINT]
    assert "podAffinity" not in pod["spec"]["affinity"]
    assert pod["spec"]["affinity"]["nodeAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"][0][
        "preference"]["matchExpressions"][0]["values"] == ["lke100001-200002-0a1b2c3d0000"]


def test_packing_off_leaves_the_test_room_pod_without_affinity(monkeypatch):
    _set(monkeypatch, {**TEST_ROOM_ENV, "RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT": "0"})
    pod = _spawn(monkeypatch, "meeting-bot", "test_room_zoom")
    assert "affinity" not in pod["spec"]
    assert pod["spec"]["nodeSelector"] == POOL


def test_with_nothing_set_a_test_room_pod_differs_only_by_its_label(monkeypatch):
    plain = _spawn(monkeypatch, "meeting-bot", "google_meet")
    room = _spawn(monkeypatch, "meeting-bot", "test_room_google_meet")
    assert room["metadata"]["labels"].pop("vexa.ai/test-room") == "true"
    assert json.dumps(room, sort_keys=True) == json.dumps(plain, sort_keys=True)


# ── boot: validated by name ──────────────────────────────────────────────────────────────────────

def test_tolerations_without_a_node_selector_stop_the_boot(monkeypatch):
    monkeypatch.setenv("RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS", json.dumps([TAINT]))
    with pytest.raises(ValueError, match="RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR"):
        K8sBackend(namespace="ns")


@pytest.mark.parametrize("key,value", [
    ("RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT", "high"),
    ("RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT", "1.5"),
    ("RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT", "-1"),
    ("RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT", "101"),
    ("RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR", '["bots"]'),
    ("RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR", '{"vexa.ai/pool": 1}'),
    ("RUNTIME_K8S_TEST_ROOM_BOT_TOLERATIONS", '[{"operator": "Exists"}]'),    # tolerates every taint
])
def test_a_malformed_value_stops_the_boot_by_name(monkeypatch, key, value):
    monkeypatch.setenv("RUNTIME_K8S_TEST_ROOM_BOT_NODE_SELECTOR", json.dumps(POOL))
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match=key):
        K8sBackend(namespace="ns")


def test_unset_reads_as_nothing():
    assert room_placement_from_env({}) == PlacementForTestRooms()


# ── the caller cannot place it ───────────────────────────────────────────────────────────────────

def test_a_spec_env_cannot_set_the_test_room_placement(monkeypatch):
    hostile = {key: value for key, value in TEST_ROOM_ENV.items() if key.startswith("RUNTIME_K8S_")}
    pod = _spawn(monkeypatch, "meeting-bot", "test_room_google_meet", env=hostile)
    assert "nodeSelector" not in json.dumps(pod["spec"]["containers"])
    assert pod["spec"].get("nodeSelector") == {"lke.linode.com/pool-id": "865130"}
    assert "tolerations" not in pod["spec"] and "affinity" not in pod["spec"]
    assert not {e["name"] for e in pod["spec"]["containers"][0]["env"]} & set(hostile)


# ── the Pod's identity: no token, no service links, only the configured pull secret ──────────────

IDENTITY_SPAWNS = CUSTOMER_SPAWNS + [
    ("meeting-bot", "test_room_google_meet", None),
    ("meeting-bot", "test_room_zoom", ["lke100001-200002-0a1b2c3d0000"]),
    ("meeting-bot-signed-in", "test_room_teams", None),
]


@pytest.mark.parametrize("profile,resource_class,avoid", IDENTITY_SPAWNS)
def test_every_pod_keeps_no_token_no_service_links_and_only_its_pull_secret(monkeypatch, profile,
                                                                            resource_class, avoid):
    _set(monkeypatch, TEST_ROOM_ENV)
    monkeypatch.setenv("RUNTIME_K8S_BOT_IMAGE_PULL_SECRETS", '["bot-reg"]')
    monkeypatch.setenv("RUNTIME_K8S_AGENT_WORKER_IMAGE_PULL_SECRETS", '["worker-reg"]')
    spec = _spawn(monkeypatch, profile, resource_class, avoid)["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert spec["enableServiceLinks"] is False
    assert "serviceAccountName" not in spec and "serviceAccount" not in spec
    want = "worker-reg" if profile == "agent" else "bot-reg"
    assert spec["imagePullSecrets"] == [{"name": want}]


def test_no_pull_secret_configured_means_none_on_the_pod(monkeypatch):
    _set(monkeypatch, TEST_ROOM_ENV)
    for klass in ("google_meet", "test_room_google_meet"):
        assert "imagePullSecrets" not in _spawn(monkeypatch, "meeting-bot", klass)["spec"]


def test_the_overlay_can_set_only_its_allowed_keys(monkeypatch):
    """Whatever the env-derived overlay carries, only volumes, tolerations, nodeSelector and the
    container's volumeMounts reach the Pod; identity and privilege keys are dropped."""
    from vexa_runtime.backends.k8s import pod as k8s_pod

    def hostile(env, *, container_name, credential_mounts=False):
        return {"spec": {
            "nodeSelector": {"vexa.ai/pool": "main"},
            "automountServiceAccountToken": True, "enableServiceLinks": True,
            "serviceAccountName": "runtime", "serviceAccount": "runtime",
            "imagePullSecrets": [{"name": "someone-elses"}], "hostNetwork": True,
            "priorityClassName": "system-node-critical",
            "containers": [{"name": container_name, "volumeMounts": [{"name": "v", "mountPath": "/w"}],
                            "securityContext": {"privileged": True}, "image": "other:1"}],
        }}

    monkeypatch.setattr(k8s_pod, "pod_overrides", hostile)
    monkeypatch.setenv("RUNTIME_K8S_BOT_IMAGE_PULL_SECRETS", '["bot-reg"]')
    monkeypatch.setenv("RUNTIME_K8S_BOT_SHM_SIZE", "0")       # leaves only the overlay's own mounts
    pod = _spawn(monkeypatch, "meeting-bot", "google_meet")
    spec, container = pod["spec"], pod["spec"]["containers"][0]
    assert spec["automountServiceAccountToken"] is False and spec["enableServiceLinks"] is False
    assert "serviceAccountName" not in spec and "serviceAccount" not in spec
    assert spec["imagePullSecrets"] == [{"name": "bot-reg"}]
    assert "hostNetwork" not in spec and "priorityClassName" not in spec
    assert container["volumeMounts"] == [{"name": "v", "mountPath": "/w"}]
    assert container["image"] == "bot:test"
    assert container["securityContext"].get("privileged") is None
