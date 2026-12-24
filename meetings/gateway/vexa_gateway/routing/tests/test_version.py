"""#1136 — ``GET /version``: the deployment says which release it runs, or that it does not know."""
from fastapi.testclient import TestClient

from conftest import FakeAuthorizer, FakeDownstream, FakeRedis
from vexa_gateway import create_app
from vexa_gateway.admission.address_guard import _GUARD_EXCLUDE_PATHS


def _client():
    return TestClient(create_app(FakeAuthorizer(), FakeDownstream(), FakeRedis()))


def test_version_names_the_release_without_a_key(monkeypatch):
    monkeypatch.setenv("VEXA_VERSION", "v0.13.4")
    monkeypatch.setenv("VEXA_REVISION", "0653de25")
    r = _client().get("/version")
    assert r.status_code == 200
    assert r.json() == {"service": "gateway", "version": "0.13.4", "revision": "0653de25"}
    assert r.headers["cache-control"] == "no-store"


def test_an_unnamed_release_is_unknown_never_a_constant(monkeypatch):
    monkeypatch.setenv("VEXA_VERSION", "")
    monkeypatch.delenv("VEXA_REVISION", raising=False)
    assert _client().get("/version").json() == {"service": "gateway", "version": "unknown", "revision": "unknown"}


def test_the_release_is_read_on_every_request(monkeypatch):
    client = _client()
    for tag in ("0.13.4", "0.15.0-rc.1", "vnext"):
        monkeypatch.setenv("VEXA_VERSION", tag)
        assert client.get("/version").json()["version"] == tag


def test_the_edge_guard_does_not_count_it():
    assert "/version" in _GUARD_EXCLUDE_PATHS
