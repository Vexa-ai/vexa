"""A deleted meeting keeps the named fields only: nobody's name, address or words stay on its row."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle.occurrence import may_dispatch_again
from vexa_meeting_api.bots.lifecycle.provenance import transcription_outcome_of
from vexa_meeting_api.bots.spawn.run_facts import with_run_facts
from vexa_meeting_api.doors.outbound.stored_text import TEXT_KEYS
from vexa_meeting_api.events.webhooks.system.events import DEFAULT_TARGET_EVENTS
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcripts import ports
from vexa_meeting_api.outputs.transcripts.ports import GONE_FIELDS, KEPT_FIELDS, KEPT_WITHIN, without_erased_fields
from vexa_meeting_api.schedule.calendar_sync.past_runs import finished_row
from vexa_meeting_api.schedule.calendar_sync.sources import attach_live_source, calendar_sources

OWNER, MID = 7, 41
ALICE, MAIL = "Alice Example", "alice@example.test"
H = {"x-user-id": str(OWNER)}
EVENT = {"component": {"properties": {"SUMMARY": [{"value": f"1:1 with {ALICE}"}],
                                      "ORGANIZER": [{"value": f"mailto:{MAIL}"}]}}}
KEPT = {
    "scheduled_at": "2026-10-01T10:00:00Z", "constructed_meeting_url": "https://meet.google.com/abc-defg-hij",
    "workspace_id": "ws-1", "calendar_uid": "uid-1", "calendar_managed": True, "auto_join": True,
    "completion_reason": "stopped", "segments_captured": 3, "transcribe_enabled": True,
}


def _data() -> dict:
    return {
        **KEPT,
        "title": f"1:1 with {ALICE}", "name": f"1:1 with {ALICE}", "agenda": f"ask {ALICE}", "notes": ALICE,
        "attendees": [{"name": ALICE, "email": MAIL}], "participants": [{"name": ALICE}],
        "share_viewers": [{"user_id": 8, "email": MAIL}], "share_removed": [{"user_id": 9, "at": "2026-10-01"}],
        "share_grants": [{"id": "g", "emails": [MAIL]}], "transcript_viewers": [8],
        "share_settings": {"recording": True, "note": MAIL},
        "chat_messages": [{"sender": ALICE, "text": "hello"}], "metadata": {"client": ALICE},
        "docs": [{"path": "a.md", "title": ALICE}], "failure_reason": f"page said {ALICE}",
        "last_error": {"message": ALICE}, "a_field_nobody_listed": ALICE,
        "calendar_sources": [{"id": "cal-1", "name": "Work", "uid": "uid-1", "auto_join": True,
                              "bot_name": "Vexa", "event": EVENT}],
        "status_transition": [{"from": "active", "to": "completed", "timestamp": "2026-10-01T10:30:00Z",
                               "source": "bot", "reason": f"{ALICE} removed the bot"}],
        "join_evidence": {"reason": "denied", "page_text": ALICE,
                          "platform_response": {"status": 403, "codes": ["E1"], "body": ALICE}},
        "transcript_gaps": [{"start": 1.0, "end": 2.0, "speaker": ALICE, "reason": f"refused {ALICE}"}],
        "gap_fill": {"done": True, "segments": 1},
        "stt_fault": {"total": 1, "kinds": [{"kind": "http", "count": 1, "detail": ALICE}]},
    }


def _world():
    store = InMemoryTranscriptStore()
    store.seed_meeting(meeting_id=MID, user_id=OWNER, platform="google_meet", native_meeting_id="abc-defg-hij",
                       status="completed", data=_data(),
                       segments=[{"segment_id": "s1", "start": 0, "end": 1, "text": "said", "language": "en"}])
    client = TestClient(create_app(transcript_store=store, storage=InMemoryStorage()), raise_server_exceptions=False)
    return store, client


def _deleted():
    store, client = _world()
    assert client.delete(f"/meetings/{MID}", headers=H).status_code == 204
    return store, client


def test_no_name_address_or_text_stays_and_what_others_read_does():
    store, _ = _deleted()
    data = store._meetings[MID]["data"]
    left = json.dumps(data)
    assert ALICE not in left and MAIL not in left
    assert set(data) <= KEPT_FIELDS
    assert {k: data.get(k) for k in KEPT} == KEPT
    assert data["share_settings"] == {"recording": True}
    assert data["calendar_sources"] == [
        {"id": "cal-1", "name": "Work", "uid": "uid-1", "auto_join": True, "bot_name": "Vexa"}]
    assert data["status_transition"][0]["to"] == "completed"
    assert data["join_evidence"] == {"reason": "denied", "platform_response": {"status": 403, "codes": ["E1"]}}
    assert data["transcript_gaps"] == [{"start": 1.0, "end": 2.0}] and "gap_fill" not in data


def test_a_second_erase_changes_nothing():
    once = without_erased_fields(_data())
    assert without_erased_fields(once) == once


def test_a_field_nobody_listed_is_named_in_the_log_once_and_without_its_value(capsys, monkeypatch):
    monkeypatch.setattr(ports, "_reported", set())
    for _ in range(2):
        store, client = _world()
        store._meetings[MID]["data"][f"Asked by {ALICE}"] = 1
        assert client.delete(f"/meetings/{MID}", headers=H).status_code == 204
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if "meeting_erase_unlisted_fields" in line]
    assert [line["fields"] for line in lines] == [{"names": ["a_field_nobody_listed"], "others": 1}]
    assert ALICE not in json.dumps(lines)


def test_the_hosts_that_were_sent_sound_stay_and_nothing_else_of_what_was_sent():
    sent = {"participant_audio_hosts": ["sound.example.com"], "other": ALICE}
    after = without_erased_fields({"outbound_events": sent})
    assert after == {"outbound_events": {"participant_audio_hosts": ["sound.example.com"]}} == without_erased_fields(after)


def test_the_key_that_signed_the_webhooks_goes_and_the_address_stays():
    after = without_erased_fields({"webhook_url": "https://hooks.example.com/v", "webhook_secret": "signing-key"})
    assert after == {"webhook_url": "https://hooks.example.com/v"}


def test_no_field_is_listed_both_to_stay_and_to_go():
    assert not KEPT_FIELDS & GONE_FIELDS


@pytest.mark.parametrize("fault", [{"total": 1}, {"nobody_knows": ALICE}, {"kinds": [ALICE]}, [ALICE], ALICE])
def test_a_transcription_that_failed_is_not_taken_for_a_served_one_after_the_erase(fault):
    before = {"stt_fault": fault, "segments_captured": 3}
    after = without_erased_fields(before)
    assert transcription_outcome_of("vexa", after) == transcription_outcome_of("vexa", before) == "failed"
    assert ALICE not in json.dumps(after) and without_erased_fields(after) == after


@pytest.mark.parametrize("gaps", [[{"start": 1.0, "end": 2.0}], [{"nobody_knows": ALICE}], [ALICE]])
def test_missing_sound_still_shows_as_missing_after_the_erase(gaps, monkeypatch):
    monkeypatch.setenv("VEXA_TRANSCRIPTION_OUTCOME_PARTIAL", "true")
    before = {"transcript_gaps": gaps, "segments_captured": 3}
    after = without_erased_fields(before)
    assert transcription_outcome_of("vexa", after) == transcription_outcome_of("vexa", before) == "partial"
    assert ALICE not in json.dumps(after) and without_erased_fields(after) == after


def test_no_fault_is_made_up_by_the_erase():
    for empty in ({}, {"stt_fault": None, "transcript_gaps": None}, {"stt_fault": {}, "transcript_gaps": []}):
        after = without_erased_fields(empty)
        assert not after.get("stt_fault") and not after.get("transcript_gaps")


def test_every_kept_field_that_holds_free_text_names_what_stays_in_it():
    assert {k for k in TEXT_KEYS if k in KEPT_FIELDS} <= set(KEPT_WITHIN)


def test_a_deleted_call_keeps_neither_its_room_nor_its_server():
    """A room on the person's own LiveKit server bears a name they chose, often somebody's."""
    how = {"session_id": None, "transcribed": True, "transcription_switchable": False, "max_duration_sec": 14400}
    data = {**KEPT, "call": {**how, "room": f"1:1 with {ALICE}", "url": "wss://livekit.example.test"}}
    assert without_erased_fields(data)["call"] == how


def test_the_deletion_shows_in_the_meeting_and_in_the_owners_list_without_a_title():
    _, client = _deleted()
    one = client.get(f"/meetings/{MID}", headers=H)
    assert one.status_code == 200
    listed = client.get("/meetings", headers=H)
    assert listed.status_code == 200
    row = next(m for m in listed.json()["meetings"] if m["id"] == MID)
    for data in (one.json()["data"], row["data"]):
        assert data["artifact_deletion"]["state"] == "completed"
        assert not data.get("title")


def test_the_calendar_still_knows_the_occurrence_is_over():
    store, _ = _deleted()
    row = store._planned_row(MID)
    assert not may_dispatch_again(row)
    assert finished_row([row], {"uid": "uid-1", "scheduled_at": KEPT["scheduled_at"]}) is row


def test_the_calendar_knows_it_too_when_the_user_had_given_the_meeting_another_time():
    store, client = _world()
    event_at = "2026-10-01T15:00:00Z"
    store._meetings[MID]["data"]["calendar_scheduled_at"] = event_at
    assert client.delete(f"/meetings/{MID}", headers=H).status_code == 204
    row = store._planned_row(MID)
    assert finished_row([row], {"uid": "uid-1", "scheduled_at": event_at}) is row


def test_a_calendar_sync_that_read_the_meeting_before_does_not_bring_the_invitation_back():
    store, client = _world()
    read_before = json.loads(json.dumps(store._planned_row(MID)))
    assert client.delete(f"/meetings/{MID}", headers=H).status_code == 204
    after = json.dumps(store._meetings[MID]["data"], sort_keys=True)
    event = {"uid": "uid-2", "scheduled_at": KEPT["scheduled_at"], "metadata": EVENT}
    asyncio.run(attach_live_source(store, OWNER, read_before, event, calendar_id="cal-2", calendar_name=MAIL,
                                   bot_name="Vexa", auto_join_default=True))
    assert json.dumps(store._meetings[MID]["data"], sort_keys=True) == after
    assert len(calendar_sources(store._meetings[MID]["data"])) == 1


def test_a_late_step_of_the_run_brings_nothing_back():
    store, _ = _deleted()
    stored = store._meetings[MID]["data"]
    merged = with_run_facts(stored, {**_data(), "segments_captured": 5, "artifact_deletion": None})
    assert ALICE not in json.dumps(merged) and MAIL not in json.dumps(merged)
    assert merged["segments_captured"] == 5
    assert merged["artifact_deletion"] == stored["artifact_deletion"]


def test_the_default_operator_target_is_not_told_of_a_deletion():
    """It gets a meeting's whole ``data``; the targets that do hear of it get an allow-list."""
    assert "meeting.status_change" not in DEFAULT_TARGET_EVENTS


def test_every_key_a_bot_s_record_writes_is_named_kept_or_gone():
    from vexa_meeting_api.bots.lifecycle.record import MeetingRecord

    record = MeetingRecord(
        connection_id="c1", reason="r", error_details="e", bot_logs=["l"], bot_resources={},
        stt_fault={}, recording_fault={}, transcript_gaps=[{}], audio_levels={"lanes": []},
        retained_context={}, join_evidence={}, bot_hot_ran={}, stop_requested=True,
    )
    assert set(record.data) - KEPT_FIELDS - GONE_FIELDS == set()

