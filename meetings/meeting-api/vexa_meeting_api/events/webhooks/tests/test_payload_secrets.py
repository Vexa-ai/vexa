"""A delivered webhook body carries no credential of the service and no reader of the meeting, and it
carries whole what the owner put on the meeting (``clean_meeting_data``)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.meeting.record.projection import (
    OWNER_ONLY_KEYS, RESPONSE_OMIT_KEYS, SENSITIVE_KEY_SUFFIXES,
)
from vexa_meeting_api.events.webhooks.sink import DeliveryResult
from vexa_meeting_api.events.webhooks import WebhookSink, clean_meeting_data
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.schedule.calendar_sync.ics import parse_ics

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


def test_the_callers_own_metadata_comes_back_as_it_was_sent():
    metadata = {"crm_token": "deal-7", "api_key": "k", "nested": {"client_secret": "s", "list": [{"password": "p"}]}}
    assert clean_meeting_data({"metadata": metadata, "session_token": "x"}) == {"metadata": metadata}


def test_a_recording_comes_whole_with_its_storage_path():
    recordings = [{"id": 1, "status": "completed", "media_files": [
        {"id": 2, "type": "audio", "storage_path": "recordings/7/1/s/audio/master.webm"}]}]
    assert clean_meeting_data({"recordings": recordings}) == {"recordings": recordings}


def test_a_calendar_source_comes_as_stored_with_its_raw_event():
    source = {"id": "c1", "name": "Work", "uid": "weekly@example.test", "auto_join": True, "bot_name": "Notes"}
    feed = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\nBEGIN:VEVENT\r\nUID:weekly@example.test\r\n"
            "DTSTART:20260618T100000Z\r\nSUMMARY:Weekly sync\r\nATTENDEE;CN=Ana:mailto:ana@example.test\r\n"
            "LOCATION:https://zoom.us/s/98765432101?zak=HOST_TOKEN\r\n"
            "X-FEED:https://calendar.example.test/private-FEED/basic.ics\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    (event,) = parse_ics(feed, now=datetime(2026, 6, 18, 9, tzinfo=timezone.utc),
                         redact_values=("https://calendar.example.test/private-FEED/basic.ics",))["events"]
    stored = {"calendar_sources": [{**source, "event": event["metadata"]}]}
    sent = clean_meeting_data(stored)
    assert sent == stored
    assert sent["calendar_sources"][0]["event"]["component"]["properties"]["SUMMARY"] == [{"value": "Weekly sync"}]
    # Taken out before the event is stored: a Zoom host's token and the calendar's secret address.
    assert "HOST_TOKEN" not in json.dumps(sent) and "private-FEED" not in json.dumps(sent)


def _contract():
    folder = Path("meetings") / "shared" / "contracts" / "webhook.v1"
    folder = next(up / folder for up in Path(__file__).resolve().parents if (up / folder).is_dir())
    schema = json.loads((folder / "webhook.schema.json").read_text())
    check = Draft202012Validator({"$ref": "#/$defs/MeetingData", "$defs": schema["$defs"]})
    return check, json.loads((folder / "golden" / "MeetingData.calendar-meeting.json").read_text())


def test_the_contracts_example_is_what_a_webhook_sends():
    check, example = _contract()
    stored = {**example, **WITHHELD, **{k: "x" for k in RESPONSE_OMIT_KEYS - {"bot_logs", "bot_logs_truncated"}}}
    assert not check.is_valid(stored)
    assert clean_meeting_data(stored) == example
    check.validate(example)


def test_every_key_the_contract_refuses_is_left_out():
    check, _ = _contract()
    named, _ = check.schema["$defs"]["MeetingData"]["propertyNames"]["not"]["anyOf"]
    for key in [*named["enum"], *SENSITIVE_KEY_SUFFIXES, *(f"a_{s}" for s in SENSITIVE_KEY_SUFFIXES),
                *(f"A_{s}".upper() for s in SENSITIVE_KEY_SUFFIXES), "Session_Token"]:
        assert not check.is_valid({key: "x"}), key
        assert clean_meeting_data({key: "x"}) == {}, key


def test_the_contract_names_every_key_that_only_some_readers_get():
    check, _ = _contract()
    sent = {"bot_logs", "bot_logs_truncated"}
    for key in OWNER_ONLY_KEYS - sent | {"transcript_gaps", "audio_levels", "retained_context"}:
        assert not check.is_valid({key: "x"}), key
    for key in sent:
        assert check.is_valid({key: "x"}), key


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
