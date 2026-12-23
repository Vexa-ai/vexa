"""Meeting-bot packing and draining-node preferences.

``RUNTIME_K8S_BOT_PACKING_WEIGHT`` makes every meeting-bot Pod prefer the node already running the
most meeting bots (a preferred pod affinity), and ``RUNTIME_K8S_BOT_DRAIN_WEIGHT`` makes it prefer
nodes without the draining label (a preferred node affinity). These tests hold that:

* with neither set, every Pod is byte-identical to a runtime without them;
* agent workers never get either term, whatever is set;
* a join retry keeps its avoid-nodes term and the drain term, but gets no packing term;
* a test-room Pod packs only by its own setting;
* every term is preferred, never required, and a malformed value stops the boot by name.
"""
from __future__ import annotations

import json
import os

import pytest

from k8s_fake import FakeApi
from vexa_runtime import Runtime
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.spec.shapes import WorkloadSpec
from vexa_runtime.backends.k8s.placement import BotPlacement, bot_placement_from_env
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.spec.env import StoreConfig

BOT_ENV = {"RUNTIME_K8S_BOT_PACKING_WEIGHT": "100", "RUNTIME_K8S_BOT_DRAIN_WEIGHT": "50"}
PACK_TERM = {"weight": 100, "podAffinityTerm": {"labelSelector": {"matchLabels": {"vexa.role": "bot"}},
                                                "topologyKey": "kubernetes.io/hostname"}}
DRAIN_TERM = {"weight": 50, "preference": {"matchExpressions": [
    {"key": "vexa.ai/bot-drain", "operator": "DoesNotExist"}]}}
SPAWNS = [  # (profile, resourceClass, avoidNodes)
    ("meeting-bot", None, None),
    ("meeting-bot", "google_meet", None),
    ("meeting-bot", "teams", None),
    ("meeting-bot", "zoom", None),
    ("meeting-bot", "google_meet", ["lke-test-node-1"]),
    ("meeting-bot", "test_room_zoom", None),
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
    monkeypatch.setenv("RUNTIME_BOT_CPU", "1")
    monkeypatch.setenv("RUNTIME_BOT_MEMORY_MB", "2560")


def _spawn(monkeypatch, profile, resource_class=None, avoid=None, env=None) -> dict:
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


@pytest.mark.parametrize("profile,resource_class,avoid", SPAWNS)
def test_unset_or_zero_changes_no_pod(monkeypatch, profile, resource_class, avoid):
    before = json.dumps(_spawn(monkeypatch, profile, resource_class, avoid), sort_keys=True)
    _set(monkeypatch, {"RUNTIME_K8S_BOT_PACKING_WEIGHT": "0", "RUNTIME_K8S_BOT_DRAIN_WEIGHT": "0",
                       "RUNTIME_K8S_BOT_DRAIN_LABEL": "example.com/other"})
    after = json.dumps(_spawn(monkeypatch, profile, resource_class, avoid), sort_keys=True)
    assert after == before


@pytest.mark.parametrize("profile,platform", [("meeting-bot", "google_meet"), ("meeting-bot", "teams"),
                                              ("meeting-bot", "zoom"), ("meeting-bot", None),
                                              ("meeting-bot-signed-in", "teams")])
def test_a_bot_packs_and_avoids_draining_nodes(monkeypatch, profile, platform):
    _set(monkeypatch, BOT_ENV)
    affinity = _spawn(monkeypatch, profile, platform)["spec"]["affinity"]
    assert affinity == {
        "nodeAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": [DRAIN_TERM]},
        "podAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": [PACK_TERM]}}
    assert "requiredDuringScheduling" not in json.dumps(affinity)


def test_an_agent_worker_gets_neither_term(monkeypatch):
    _set(monkeypatch, BOT_ENV)
    assert "affinity" not in _spawn(monkeypatch, "agent")["spec"]


def test_a_retry_keeps_avoid_and_drain_but_does_not_pack(monkeypatch):
    _set(monkeypatch, BOT_ENV)
    affinity = _spawn(monkeypatch, "meeting-bot", "google_meet", ["lke-test-node-1"])["spec"]["affinity"]
    assert "podAffinity" not in affinity
    terms = affinity["nodeAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"]
    assert terms[0]["preference"]["matchExpressions"][0]["values"] == ["lke-test-node-1"]
    assert terms[1] == DRAIN_TERM


def test_a_test_room_bot_packs_only_by_its_own_setting(monkeypatch):
    _set(monkeypatch, {**BOT_ENV, "RUNTIME_K8S_TEST_ROOM_PACKING_WEIGHT": "80"})
    affinity = _spawn(monkeypatch, "meeting-bot", "test_room_google_meet")["spec"]["affinity"]
    assert affinity["nodeAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"] == [DRAIN_TERM]
    (term,) = affinity["podAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"]
    assert term["weight"] == 80
    assert term["podAffinityTerm"]["labelSelector"]["matchLabels"] == {"vexa.role": "bot", "vexa.ai/test-room": "true"}


def test_the_drain_label_key_is_configurable(monkeypatch):
    _set(monkeypatch, {"RUNTIME_K8S_BOT_DRAIN_WEIGHT": "10", "RUNTIME_K8S_BOT_DRAIN_LABEL": "example.com/drain"})
    (term,) = _spawn(monkeypatch, "meeting-bot")["spec"]["affinity"]["nodeAffinity"][
        "preferredDuringSchedulingIgnoredDuringExecution"]
    assert term == {"weight": 10, "preference": {"matchExpressions": [
        {"key": "example.com/drain", "operator": "DoesNotExist"}]}}


def test_a_spec_env_cannot_set_them(monkeypatch):
    assert "affinity" not in _spawn(monkeypatch, "meeting-bot", env=dict(BOT_ENV))["spec"]


@pytest.mark.parametrize("key,value", [
    ("RUNTIME_K8S_BOT_PACKING_WEIGHT", "high"),
    ("RUNTIME_K8S_BOT_PACKING_WEIGHT", "101"),
    ("RUNTIME_K8S_BOT_DRAIN_WEIGHT", "-1"),
    ("RUNTIME_K8S_BOT_DRAIN_LABEL", "not a label"),
])
def test_a_malformed_value_stops_the_boot_by_name(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match=key):
        K8sBackend(namespace="ns")


def test_unset_reads_as_off():
    assert bot_placement_from_env({}) == BotPlacement()
