"""The edge refuses an over-size request body with a 413 before anything downstream sees it."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from vexa_gateway import create_app
from vexa_gateway.admission.body_limit import MAX_BODY_BYTES
from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis

AUTH = {"x-api-key": VALID_KEY, "content-type": "application/json"}


def _client():
    downstream = FakeDownstream(status_code=201, body={"id": 1})
    return TestClient(create_app(FakeAuthorizer(), downstream, FakeRedis())), downstream


def test_oversize_body_is_413_and_never_forwarded():
    c, downstream = _client()
    body = json.dumps({"platform": "google_meet", "bot_name": "x" * (MAX_BODY_BYTES + 1)})
    r = c.post("/bots", headers=AUTH, content=body)
    assert r.status_code == 413
    assert "larger than" in r.json()["detail"]
    assert downstream.last is None


def test_oversize_chunked_body_is_413():
    c, downstream = _client()

    def chunks():
        for _ in range(3):
            yield b"x" * (MAX_BODY_BYTES // 2)

    r = c.post("/bots", headers=AUTH, content=chunks())
    assert r.status_code == 413
    assert downstream.last is None


def test_normal_body_is_forwarded():
    c, downstream = _client()
    r = c.post("/bots", headers=AUTH, json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201
    assert downstream.last is not None


@pytest.mark.parametrize("content_type", [
    "application/octet-stream", "application/zip", "audio/wav", "multipart/form-data; boundary=x"])
@pytest.mark.parametrize("method,path", [
    ("POST", "/bots"), ("PUT", "/user/settings"), ("POST", "/mcp"), ("POST", "/meetings/7/transcript-import"),
    ("PUT", "/meetings/7/export")])
def test_oversize_body_of_any_type_is_413(method, path, content_type):
    c, downstream = _client()
    r = c.request(method, path, headers={"x-api-key": VALID_KEY, "content-type": content_type},
                  content=b"x" * (MAX_BODY_BYTES + 1))
    assert r.status_code == 413
    assert downstream.last is None


def test_oversize_chunked_body_of_a_file_type_is_413():
    c, downstream = _client()

    def chunks():
        for _ in range(3):
            yield b"x" * (MAX_BODY_BYTES // 2)

    r = c.post("/bots", headers={"x-api-key": VALID_KEY, "content-type": "application/octet-stream"},
               content=chunks())
    assert r.status_code == 413
    assert downstream.last is None


@pytest.mark.parametrize("path", ["/meetings/import", "/meetings/upload", "/meetings/7/export"])
def test_a_file_is_not_capped_on_a_row_that_relays_it(path):
    c, downstream = _client()
    r = c.post(path, headers={"x-api-key": VALID_KEY, "content-type": "application/zip"},
               content=b"x" * (MAX_BODY_BYTES + 1))
    assert r.status_code != 413


def test_oversize_body_without_content_type_is_413():
    c, downstream = _client()
    r = c.post("/bots", headers={"x-api-key": VALID_KEY}, content=b"x" * (MAX_BODY_BYTES + 1))
    assert r.status_code == 413
