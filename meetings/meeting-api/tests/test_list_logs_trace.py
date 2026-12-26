"""A meetings list request's log line carries this service's name and the request's trace id."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

TRACE = "0123456789abcdef0123456789abcdef"


def test_a_list_logs_under_meeting_api_with_the_request_trace(capsys):
    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij")
    client = TestClient(create_app(transcript_store=store))
    capsys.readouterr()

    assert client.get("/meetings", headers={"x-user-id": "7", "x-trace-id": TRACE}).status_code == 200

    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    listed = [line for line in lines if line.get("event") == "meetings_listed"]
    assert len(listed) == 1
    assert listed[0]["service"] == "meeting-api"
    assert listed[0]["trace_id"] == TRACE
