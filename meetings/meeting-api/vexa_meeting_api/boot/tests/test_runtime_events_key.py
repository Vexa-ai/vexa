"""The production wiring checks the runtime's events with RUNTIME_CALLBACK_SECRET and no other key."""
from __future__ import annotations

import time

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.boot import wiring
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.doors.inbound import identity_token, replay_guard

API_TOKEN = "runtime-caller-token-for-tests-0123456789abcdef"
CALLBACK = "runtime-callback-key-for-tests-0123456789abcdef"
EVENT = {"workloadId": "mtg-1-abcdef12", "state": "stopped", "at": "2026-10-09T00:00:00+00:00", "exitCode": 0}
DOOR = "http://testserver/runtime/callback"


@pytest.fixture
def started(monkeypatch, tmp_path):
    """The app as `build_production_app` makes it, its database and Redis replaced by stand-ins; the
    secret is the one the wiring hands over."""
    def start(*, api_token: str, callback_secret: str) -> TestClient:
        key = tmp_path / "gateway.pem"
        key.write_bytes(identity_token.public_key_pem(Ed25519PrivateKey.generate()))
        for name, value in {
            "MEETING_TOKEN_SECRET": "meeting-token-key-for-tests-0123456789abcdef",
            "BOT_REDIS_PASSWORD_SECRET": "bot-redis-key-for-tests-0123456789abcdef",
            "DB_PASSWORD": "db-password-for-tests-0123456789abcdef",
            "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE": str(key),
            "RUNTIME_API_TOKEN": api_token, "RUNTIME_CALLBACK_SECRET": callback_secret,
        }.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr("vexa_shared.settings_check.check.run_probe", lambda spec, env: {"ok": True})
        monkeypatch.setattr(wiring, "create_app", lambda **ports: create_app(
            meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(),
            runtime_callback_token=ports["runtime_callback_token"]))
        return TestClient(wiring.build_production_app())
    return start


def _sent(client: TestClient, key: str) -> int:
    signature = replay_guard.sign(key, EVENT, DOOR, int(time.time()))
    return client.post("/runtime/callback", json=EVENT, headers={replay_guard.HEADER: signature}).status_code


def test_the_callback_secret_signs_the_events_and_the_api_token_does_not(started):
    client = started(api_token=API_TOKEN, callback_secret=CALLBACK)
    assert _sent(client, CALLBACK) == 200
    assert _sent(client, API_TOKEN) == 401


def test_one_value_for_both_works(started):
    """A runtime of 0.14 signs with RUNTIME_API_TOKEN: with equal values either version is accepted."""
    assert _sent(started(api_token=API_TOKEN, callback_secret=API_TOKEN), API_TOKEN) == 200
