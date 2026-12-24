"""`recording_fault` of the bot's last event: kept at `data.recording_fault` and shown with the meeting."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle.recording_fault import sanitize_recording_fault
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.meeting.record.projection import project_response_data

FAULT = {"kind": "start_failed", "detail": "Error: no recorder in the page"}
REASON = "recording_failed: the recorder could not start"


def _ended(status="completed", **event):
    """The row's `data` after a bot that was in the meeting ended with `event`."""
    repo = InMemoryMeetingRepo()
    repo._meetings[1] = {"id": 1, "user_id": 7, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
                         "status": "active", "data": {}, "bot_container_id": "mtg-1-x"}
    repo.sessions.append({"meeting_id": 1, "session_uid": "s-1"})
    client = TestClient(create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), open_callbacks=True))
    r = client.post("/bots/internal/callback/lifecycle", json={
        "connection_id": "s-1", "status": status, "exit_code": 0, "completion_reason": "stopped", **event})
    assert r.status_code == 200, r.text
    return repo._meetings[1]["data"]


@pytest.mark.parametrize("fault", [FAULT, {"kind": "nothing_recorded"}])
def test_the_fault_is_kept_and_reaches_the_owner(fault):
    data = _ended(recording_fault=fault, reason=REASON)
    assert data["recording_fault"] == fault and data["reason"] == REASON
    assert project_response_data(data, viewer_is_owner=True)["recording_fault"] == fault
    assert clean_meeting_data(data)["recording_fault"] == fault


def test_it_is_kept_when_a_transcription_fault_gave_the_reason():
    data = _ended(recording_fault=FAULT, reason="stt_degraded: unavailable×3",
                  stt_fault={"kinds": [{"kind": "unavailable", "count": 3}], "total": 3})
    assert data["recording_fault"] == FAULT and data["reason"].startswith("stt_degraded")


def test_a_meeting_that_was_recorded_has_no_such_key():
    assert "recording_fault" not in _ended()


def test_a_credential_in_the_detail_is_not_shown():
    data = _ended(recording_fault={**FAULT, "detail": "Authorization: Bearer abcdef0123456789abcdef"})
    assert "abcdef0123456789" not in str(project_response_data(data, viewer_is_owner=True)["recording_fault"])


@pytest.mark.parametrize("raw,kept", [
    (None, None), ("start_failed", None), ({}, None), ({"kind": 3}, None), ({"kind": "No kind: at all"}, None),
    ({"kind": "a_later_kind", "detail": 5, "extra": {"x": 1}}, {"kind": "a_later_kind"}),
    ({"kind": "start_failed", "detail": "x" * 900}, {"kind": "start_failed", "detail": "x" * 300})])
def test_only_a_bounded_kind_and_detail_are_kept(raw, kept):
    assert sanitize_recording_fault(raw) == kept
