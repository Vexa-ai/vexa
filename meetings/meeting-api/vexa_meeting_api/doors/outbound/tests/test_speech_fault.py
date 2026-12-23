"""A meeting's transcription faults: the counts as they are, and a fixed sentence for every text."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.doors.outbound import stored_text as st
from vexa_meeting_api.doors.outbound import speech_fault
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.meeting.record.projection import project_list_data, project_response_data
from vexa_meeting_api.events.webhooks.sink import WebhookSink
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.events.webhooks.signing import verify_signature

AT = "2026-11-02T10:00:00.000Z"
MEETINGS = next(p for p in Path(__file__).resolve().parents if (p / "bot" / "src").is_dir())
UPSTREAM = json.dumps({"error": {"message": "speech-provider.test: POST https://api.speech-provider.test/v4/accounts/"
                                            "0123456789abcdef0123456789abcdef/run/planted answered 500", "code": 7003}})
DETAILS = [
    UPSTREAM, json.dumps(UPSTREAM), UPSTREAM.replace("/", "\\/"), UPSTREAM[:120],
    "Failed to parse URL from u:planted@h.test/v1", 'Headers.append: "Bearer planted\nplanted" is an invalid header value.',
    "planted words", "planted \u2014 transcription is failing; planted", "a\nplanted",
    # what the client of a person's own endpoint says
    "customer endpoint refused: transcription endpoint must not point to an internal or private address (planted.h.test)",
    "connect ECONNREFUSED 10.0.0.5:9000 planted", "getaddrinfo ENOTFOUND planted.h.test",
    'Invalid character in header content ["Authorization"] planted']


def _fault(detail, kind="unavailable", status=500):
    return {"kinds": [{"kind": kind, "count": 39, "status": status, "detail": detail, "first_at": AT}], "total": 39}


def _readers(data):
    return [project_response_data(data, viewer_is_owner=True), project_response_data(data, viewer_is_owner=False),
            project_list_data(data, viewer_is_owner=True), clean_meeting_data(data)]


def _none_of_it(text):
    for part in ("planted", "speech-provider", "0123456789abcdef", "h.test", "10.0.0.5"):
        assert part not in text, text


@pytest.mark.parametrize("detail", DETAILS)
def test_a_fault_is_a_fixed_sentence_with_its_status(detail):
    data = {"stt_fault": _fault(detail), "reason": "stt_degraded: unavailable\u00d739"}
    for shown in _readers(data):
        assert shown["stt_fault"] == _fault("The transcription service failed or could not be reached. (HTTP 500)")
        assert shown["reason"] == data["reason"]
    assert data["stt_fault"] == _fault(detail)                                   # the stored row is as it was


@pytest.mark.parametrize("detail", DETAILS)
def test_the_bots_log_line_has_the_sentence_too(detail):
    line = f"10:00 [bot] STT DEGRADED (unavailable HTTP 500): {detail} \u2014 transcription is failing; this meeting will be short"
    shown = clean_meeting_data({"bot_logs": ["joined", line, line[:150]], "error_details": line})
    _none_of_it(json.dumps(shown))
    head = "10:00 [bot] STT DEGRADED (unavailable HTTP 500): The transcription service failed or could not be reached."
    assert shown["bot_logs"][0] == "joined" and all(x == head for x in (*shown["bot_logs"][1:], shown["error_details"]))


@pytest.mark.parametrize("kind", list(speech_fault.SENTENCES))
def test_each_kind_has_its_sentence(kind):
    said = speech_fault.SENTENCES[kind]
    assert st.safe_row_data({"stt_fault": _fault("planted", kind)})["stt_fault"] == _fault(f"{said} (HTTP 500)", kind)
    assert st.safe_row_data({"stt_fault": _fault("planted", kind, None)})["stt_fault"]["kinds"][0]["detail"] == said
    assert st.safe_text(said) == said


def test_the_kinds_are_the_bots():
    client = (MEETINGS / "bot" / "modules" / "whisper" / "src" / "transcription-client.ts").read_text()
    union = re.search(r"type TranscriptionFaultKind =(.*?);", client, re.DOTALL)[1]
    named = set(re.findall(r"\| '([a-z_]+)'", union))
    for source in (MEETINGS / "bot" / "src").glob("*.ts"):
        if ".test." not in source.name:
            named |= set(re.findall(r"source: 'stt',\s*kind: '([a-z_]+)'", source.read_text()))
    assert "lane_deaf" in named and named == set(speech_fault.SENTENCES)


@pytest.mark.parametrize("held", [
    {"kinds": [{"kind": "planted.h.test", "count": 1, "detail": "planted"}]}, {"kinds": ["planted", None, ["planted"]]}, {"kinds": "planted"},
    {"kinds": [{"kind": "timeout", "status": "planted", "first_at": "planted", "count": "planted", "more": {"a": "planted"}}]},
    {"message": "planted", "planted.h.test": 1, "note": ["planted"]}, "planted", ["planted"], {"kinds": [{"kind": ["planted"]}]},
    {"kinds": [{"kind": "timeout", "status": 50000, "status_text": "planted"}] * 1000}])
def test_any_other_shape_shows_no_text_either(held):
    for shown in _readers({"stt_fault": held, "reason": "stt_degraded: planted.h.test\u00d71, planted"}):
        _none_of_it(json.dumps(shown))
        assert len(json.dumps(shown)) < 4000
        assert shown["reason"] == "stt_degraded: unknown, unknown"


def test_numbers_and_an_empty_report_stay():
    for held in (None, {}, {"total": 2}, {"total": 2, "kinds": []}, {"kinds": [{"kind": "timeout", "count": 1, "first_at": AT}], "total": 1}):
        data = {"stt_fault": held, "reason": "stt_degraded: timeout\u00d71, lane_deaf\u00d72"}
        assert st.safe_row_data(data) is data


@pytest.mark.parametrize("detail", DETAILS)
def test_the_customers_signed_webhook_holds_the_sentence(detail):
    """From the bot's report to the row, to the two events, to the bytes that are signed and sent."""
    sent = []

    async def receiver(url, body, headers):
        sent.append((body, headers))
        return SimpleNamespace(status_code=200)

    repo = InMemoryMeetingRepo()
    repo._meetings[1] = {"id": 1, "user_id": 7, "platform": "zoom", "native_meeting_id": "84000000051", "status": "active", "data": {
        "webhook_url": "https://hooks.example.test/in", "webhook_secret": "test-signing-secret",
        "webhook_events": {"meeting.status_change": True, "meeting.completed": True}}}
    repo.sessions.append({"meeting_id": 1, "session_uid": "sess-x"})
    client = TestClient(create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), open_callbacks=True,
                                   webhook_sink=WebhookSink(receiver, resolver=lambda host: ["93.184.216.34"])))
    r = client.post("/bots/internal/callback/lifecycle", json={
        "connection_id": "sess-x", "timestamp": AT, "status": "completed", "exit_code": 0, "completion_reason": "stopped",
        "reason": "stt_degraded: unavailable×39", "stt_fault": _fault(detail),
        "bot_logs": [f"[bot] STT DEGRADED (unavailable HTTP 500): {detail} — transcription is failing"]})
    assert r.status_code == 200, r.text
    assert repo._meetings[1]["data"]["stt_fault"] == _fault(detail)                                  # on the row
    assert {json.loads(body)["event_type"] for body, _ in sent} == {"meeting.status_change", "meeting.completed"}
    for body, headers in sent:
        assert verify_signature(body, headers, "test-signing-secret")
        _none_of_it(body.decode())
        data = json.loads(body)["data"]["meeting"]["data"]
        assert data["stt_fault"] == _fault("The transcription service failed or could not be reached. (HTTP 500)")
