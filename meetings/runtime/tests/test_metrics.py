"""GET /metrics: workload starts by profile, lane and outcome; open like /health; no workload id in it."""
from __future__ import annotations

from fastapi.testclient import TestClient

from vexa_runtime import Runtime
from vexa_runtime.service import metrics
from vexa_runtime.app import create_app

from _caller import TOKEN, caller_client


def _app():
    return create_app(Runtime(profiles={"test": ["sleep", "30"]}, grace_sec=1.0), caller_token=TOKEN)


def test_starts_are_counted_and_served_without_ids():
    app = _app()
    started = metrics.starts("test", "default", "started")
    invalid = metrics.starts("other", "default", "invalid")
    client = caller_client(app)
    assert client.post("/workloads", json={"workloadId": "w-secret-1", "profile": "test", "env": {}}).status_code == 201
    assert client.post("/workloads", json={"workloadId": "w-secret-2", "profile": "nope", "env": {}}).status_code == 400
    client.delete("/workloads/w-secret-1")
    assert metrics.starts("test", "default", "started") == started + 1
    assert metrics.starts("other", "default", "invalid") == invalid + 1
    r = TestClient(app).get("/metrics")                  # no credential: open, like /health
    assert r.status_code == 200
    assert "vexa_runtime_workload_starts_total" in r.text
    assert "w-secret" not in r.text and "nope" not in r.text


def test_test_room_lane():
    assert metrics.labels_for("test", "test_room_meet", ["test"]) == ("test", "test_room")
    assert metrics.labels_for("x", None, ["test"]) == ("other", "default")
