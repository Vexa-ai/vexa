"""Health + info contract — the seam the nginx LB and the compose healthcheck depend on."""
from __future__ import annotations

import warnings
from datetime import datetime, timedelta, timezone


def test_health_503_when_model_unloaded(client):
    # The start has not run, so no model is loaded: the load balancer must see the worker as down.
    r = client.get("/health")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "unhealthy"
    assert "device" in body and "model" in body


def test_health_200_when_model_loaded(loaded):
    r = loaded.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_root_reports_service_info(client):
    r = client.get("/")
    assert r.status_code == 200
    body = r.json()
    assert body["service"] == "Vexa Transcription Service"
    assert body["endpoints"]["transcribe"] == "/v1/audio/transcriptions"
    assert body["endpoints"]["health"] == "/health"


def test_health_says_the_time_in_utc_without_a_deprecated_call(loaded):
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        said = loaded.get("/health").json()["timestamp"]
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs(datetime.fromisoformat(said) - utc_now) < timedelta(seconds=5)
