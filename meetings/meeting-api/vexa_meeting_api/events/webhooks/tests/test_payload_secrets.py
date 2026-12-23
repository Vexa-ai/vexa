"""A delivered webhook body carries no credential and no reader of the meeting: ``clean_meeting_data``
drops every key that a response to someone other than the owner drops."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.meeting.record.projection import RESPONSE_OMIT_KEYS
from vexa_meeting_api.events.webhooks.sink import DeliveryResult
from vexa_meeting_api.events.webhooks import WebhookSink, clean_meeting_data
from vexa_meeting_api.events.webhooks.envelope import build_envelope

URL = "https://hooks.example.com/vexa"
CONTENT = {"name": "Weekly sync", "notes": "kept", "completion_reason": "stopped"}
WITHHELD = {
    "webhook_secret": "whsec_LEAK",
    "share_grants": [{"secret_hash": "LEAK", "allow": ["LEAK@example.com"]}],
    "auth_userdata_path": "s3://sessions/LEAK/userdata.tar",
    "transcript_viewers": [{"user_id": 4242, "email": "LEAK@example.com"}],
    # Named like a credential and on no list.
    "zoom_api_key": "LEAK",
    "session_token": "LEAK",
}


def test_every_key_withheld_from_another_reader_is_withheld_from_a_webhook():
    logs = {"bot_logs": ["x"], "bot_logs_truncated": True}     # the owner's own, and so is the endpoint
    data = {**CONTENT, **{k: "x" for k in RESPONSE_OMIT_KEYS}, **WITHHELD, **logs}
    before = json.loads(json.dumps(data))
    assert clean_meeting_data(data) == {**CONTENT, **logs}
    assert data == before, "the stored row must keep its keys"


def test_a_name_that_only_contains_a_sensitive_word_is_kept():
    data = {"token_count": 41, "secret_santa_notes": "n", "tokenizer": "whisper"}
    assert clean_meeting_data(data) == data


def test_the_posted_bytes_carry_none_of_them():
    sent = []

    async def transport(url, body, headers):
        sent.append(body.decode())
        return SimpleNamespace(status_code=200)

    sink = WebhookSink(transport=transport, resolver=lambda host: ["93.184.216.34"])
    envelope = build_envelope("meeting.completed", {
        "meeting": {"id": 1, "data": clean_meeting_data({**CONTENT, **WITHHELD})}})
    result = asyncio.run(sink.deliver(URL, envelope, "whsec_signing",
                                      events_config={"meeting.completed": True}))
    assert result.status == "delivered"
    assert "Weekly sync" in sent[0]
    assert "LEAK" not in sent[0] and "whsec_signing" not in sent[0]


def test_the_lifecycle_callback_delivers_none_of_them(goldens):
    calls = []

    class Sink:
        async def deliver(self, url, envelope, webhook_secret=None, **_):
            calls.append((webhook_secret, envelope))
            return DeliveryResult(status="delivered", status_code=200)

    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=1, platform="google_meet", native_meeting_id="m1",
        data={**CONTENT, **WITHHELD, "webhook_url": URL,
              "webhook_events": {"meeting.status_change": True}}))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid="sess-uid"))
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo, webhook_sink=Sink()))
    for case in ("joining", "active", "completed-stopped"):
        assert client.post("/bots/internal/callback/lifecycle", json=goldens[case]).status_code == 200

    assert "meeting.completed" in [e.get("event_type") for _, e in calls]
    assert "LEAK" not in json.dumps([e for _, e in calls])
    # The signature still uses the secret stored on the row.
    assert calls[0][0] == WITHHELD["webhook_secret"]
