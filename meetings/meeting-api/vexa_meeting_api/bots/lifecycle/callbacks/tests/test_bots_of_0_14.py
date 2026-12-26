"""A bot of release 0.14 is still in its call when the services become 0.15: its callbacks are accepted.

Its token and the runtime's signature are made here by hand, the way 0.14 makes them, and its bodies are 0.14's own.
None of it goes through this release's signing code, so a change there cannot make the test agree with itself.
0.14 has one key value for each side (ADMIN_TOKEN, RUNTIME_API_TOKEN); the upgrade gives those values to
MEETING_TOKEN_SECRET and RUNTIME_CALLBACK_SECRET, which is what the app is built with here.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

ADMIN_TOKEN_OF_0_14 = "admin-value-of-the-old-release"
RUNTIME_API_TOKEN_OF_0_14 = "runtime-value-of-the-old-release"
SESSION = "sess-uid"
WORKLOAD = "mtg-abc123-bot"
LIFECYCLE = "/bots/internal/callback/lifecycle"
RUNTIME = "/runtime/callback"

JOINING = {"connection_id": SESSION, "container_id": WORKLOAD, "status": "joining",
           "timestamp": "2026-07-28T10:00:00.000Z"}
ACTIVE = {"connection_id": SESSION, "status": "active", "timestamp": "2026-07-28T10:05:00.000Z"}
COMPLETED = {"connection_id": SESSION, "status": "completed", "timestamp": "2026-07-28T10:30:00.000Z",
             "exit_code": 0, "completion_reason": "stopped",
             "bot_logs": ["[JOIN-STATE] admitted", "[ACT] leave received"]}
FAILED = {"connection_id": SESSION, "status": "failed", "timestamp": "2026-07-28T10:10:00.000Z",
          "exit_code": 1, "failure_stage": "awaiting_admission",
          "completion_reason": "awaiting_admission_rejected", "reason": "host denied admission"}


def _token_of_0_14(meeting: dict, *, session: str = SESSION, secret: str = ADMIN_TOKEN_OF_0_14) -> str:
    def part(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"meeting_id": meeting["id"], "user_id": 1, "platform": "google_meet", "native_meeting_id": "m1",
              "session_uid": session, "scope": "transcribe:write", "iss": "meeting-api",
              "aud": "transcription-collector", "iat": now - 3600, "exp": now + 3600, "jti": "j-1"}
    head = part(b'{"alg":"HS256","typ":"JWT"}') + "." + part(json.dumps(claims, separators=(",", ":")).encode())
    key = hmac.new(secret.encode(), b"vexa/meeting-token/v1", hashlib.sha256).digest()
    return head + "." + part(hmac.new(key, head.encode(), hashlib.sha256).digest())


def _signature_of_0_14(event: dict, url: str) -> str:
    at = int(time.time())
    key = hmac.new(RUNTIME_API_TOKEN_OF_0_14.encode(), b"vexa-runtime-callback.v2", hashlib.sha256).digest()
    body = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f"t={at},v2=" + hmac.new(key, f"{at}\n{url}\n{body}".encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def upgraded():
    """The new app over a row the old release made: (client, the stored row, the bot's own headers)."""
    repo = InMemoryMeetingRepo()

    async def row_of_0_14():
        meeting = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="m1", data={})
        await repo.create_session(meeting_id=meeting["id"], session_uid=SESSION)
        await repo.set_bot_container(meeting_id=meeting["id"], bot_container_id=WORKLOAD)
        return meeting

    meeting = asyncio.run(row_of_0_14())
    client = TestClient(create_app(
        meeting_repo=repo, runtime=FakeRuntimeClient(),
        token_secret=ADMIN_TOKEN_OF_0_14, runtime_callback_token=RUNTIME_API_TOKEN_OF_0_14))
    bearer = {"Authorization": f"Bearer {_token_of_0_14(meeting)}"}
    return client, repo._meetings[meeting["id"]], bearer


@pytest.mark.parametrize("end, stage", [(COMPLETED, None), (FAILED, "joining")])
def test_a_whole_run_of_a_0_14_bot(upgraded, end, stage):
    client, row, bearer = upgraded
    for event in (JOINING, ACTIVE, end) if end is COMPLETED else (JOINING, end):
        answer = client.post(LIFECYCLE, json=event, headers=bearer)
        assert answer.status_code == 200, answer.text
        assert answer.json()["status"] == "accepted"
        assert row["status"] == event["status"]
    assert row["data"]["completion_reason"] == end["completion_reason"]
    assert row["data"].get("failure_stage") == stage


def test_a_0_14_bot_that_was_in_the_call_when_the_services_changed(upgraded):
    """The new process has never seen the bot: what it knows comes from the row."""
    client, row, bearer = upgraded
    row["status"] = "active"
    answer = client.post(LIFECYCLE, json=COMPLETED, headers=bearer)
    assert answer.status_code == 200, answer.text
    assert row["status"] == "completed"


def test_a_runtime_of_0_14_ends_the_meeting_of_a_bot_that_is_gone(upgraded):
    client, row, _ = upgraded
    row["status"] = "active"
    event = {"workloadId": WORKLOAD, "state": "destroyed", "at": "2026-07-28T10:31:00.000Z"}
    signed = {"X-Runtime-Signature": _signature_of_0_14(event, f"http://testserver{RUNTIME}")}
    answer = client.post(RUNTIME, json=event, headers=signed)
    assert answer.status_code == 200, answer.text
    assert row["status"] == "completed"


def test_the_old_token_opens_no_more_than_it_did(upgraded):
    client, row, _ = upgraded
    for refused in (_token_of_0_14(row, session="another-session"), _token_of_0_14(row, secret="another-key")):
        answer = client.post(LIFECYCLE, json=JOINING, headers={"Authorization": f"Bearer {refused}"})
        assert answer.status_code == 401
    assert row["status"] == "requested"
