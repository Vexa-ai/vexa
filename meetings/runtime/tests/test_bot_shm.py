"""A browser workload's Pod mounts a memory-backed /dev/shm; no other workload does.

Chromium keeps its renderer buffers in shared memory, and a container's own /dev/shm is commonly
64Mi. ``RUNTIME_K8S_BOT_SHM_SIZE`` sizes the volume, ``0`` turns it off.
"""
from __future__ import annotations

import os

import pytest

import _profiles
from k8s_fake import FakeApi
from vexa_runtime import Runtime
from vexa_runtime.backends.k8s.backend import K8sBackend
from vexa_runtime.backends.k8s.pod import apply_shm
from vexa_runtime.spec.shapes import WorkloadSpec
from vexa_runtime.profiles.deployment import default_registry
from vexa_runtime.spec.env import StoreConfig


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("RUNTIME_K8S_", "RUNTIME_BOT_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("BROWSER_IMAGE", "bot:test")
    monkeypatch.setenv("SIGNED_IN_BROWSER_IMAGE", "bot-signed-in:test")


def _spec(monkeypatch, profile="meeting-bot", workload_id="mtg-9-a1", profiles=None) -> dict:
    api = FakeApi().install(monkeypatch)
    rt = Runtime(backend=K8sBackend(namespace="ns"), profiles=profiles or default_registry(), grace_sec=0.1,
                 workspace_store=StoreConfig())
    rt.create(WorkloadSpec(workloadId=workload_id, profile=profile, env={}))
    (pod,) = api.submitted
    return pod["spec"]


def _shm(spec: dict) -> tuple[list, list]:
    mounts = [m for m in spec["containers"][0].get("volumeMounts", []) if m["mountPath"] == "/dev/shm"]
    names = {m["name"] for m in mounts}
    return mounts, [v for v in spec.get("volumes", []) if v["name"] in names]


@pytest.mark.parametrize("profile,workload_id", [
    ("meeting-bot", "mtg-9-a1"), ("meeting-bot-signed-in", "mtg-9-a1"), ("meeting-bot", "bs-0123")])
def test_a_browser_pod_mounts_two_gibibytes_of_shared_memory(monkeypatch, profile, workload_id):
    mounts, volumes = _shm(_spec(monkeypatch, profile, workload_id))
    assert len(mounts) == 1 and not mounts[0].get("readOnly")
    assert [v["emptyDir"] for v in volumes] == [{"medium": "Memory", "sizeLimit": "2Gi"}]


def test_the_size_is_the_operators_and_zero_mounts_none(monkeypatch):
    monkeypatch.setenv("RUNTIME_K8S_BOT_SHM_SIZE", "512Mi")
    assert _shm(_spec(monkeypatch))[1][0]["emptyDir"]["sizeLimit"] == "512Mi"
    monkeypatch.setenv("RUNTIME_K8S_BOT_SHM_SIZE", "0")
    spec = _spec(monkeypatch)
    assert _shm(spec) == ([], []) and "volumes" not in spec


def test_a_workload_that_is_no_bot_gets_none(monkeypatch):
    assert _shm(_spec(monkeypatch, "worker", "job-1", {"worker": _profiles.worker()}))[0] == []


@pytest.mark.parametrize("bad", ["2 Gi", "big", "-1", "2Gi;", "00"])
def test_a_malformed_size_stops_the_boot_by_name(monkeypatch, bad):
    monkeypatch.setenv("RUNTIME_K8S_BOT_SHM_SIZE", bad)
    with pytest.raises(ValueError, match="RUNTIME_K8S_BOT_SHM_SIZE"):
        K8sBackend(namespace="ns")


def test_it_joins_the_volumes_already_placed():
    spec = {"volumes": [{"name": "store"}]}
    container = {"volumeMounts": [{"name": "store", "mountPath": "/workspaces"}]}
    apply_shm(spec, container, "1Gi")
    assert [v["name"] for v in spec["volumes"]] == ["store", "dshm"]
    assert [m["mountPath"] for m in container["volumeMounts"]] == ["/workspaces", "/dev/shm"]
