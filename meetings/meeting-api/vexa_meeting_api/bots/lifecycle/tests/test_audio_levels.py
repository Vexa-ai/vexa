"""How loud a call was is kept on the meeting: numbers only, bounded, unknown keys refused, sent to nobody.

The bot reports ``audio_levels`` on its terminal lifecycle.v1 event. The receiver keeps it at
``meeting.data.audio_levels`` when it is well formed; a bot that does not send it leaves the row as it was. No answer
and no webhook carries it.
"""
from __future__ import annotations

import json
import math

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.lifecycle import MeetingStore
from vexa_meeting_api.bots.lifecycle.callbacks.alone import create_app as create_receiver
from vexa_meeting_api.bots.lifecycle.receiver import conforms
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.meeting.record.projection import project_list_data, project_response_data

LEVELS = {
    "active_rms_p50": 0.0213, "active_rms_p10": 0.0052, "over_silence_s": 3.5,
    "lanes": [
        {"lane": "ch-0", "active_s": 412.3, "active_rms_p50": 0.0251, "active_rms_p10": 0.0071, "over_silence_s": 0},
        {"lane": "ch-1", "active_s": 98.0, "active_rms_p50": 0.0042, "active_rms_p10": 0.0029, "over_silence_s": 3.5},
    ],
}
MAX_LANES = 64
JOINING = {"connection_id": "sess-levels", "container_id": "mtg-2-bot", "status": "joining"}
ACTIVE = {"connection_id": "sess-levels", "status": "active"}
TERMINAL = {"connection_id": "sess-levels", "status": "completed", "exit_code": 0, "completion_reason": "stopped"}


def _drive(*events):
    deliveries: list = []
    client = TestClient(create_receiver(store=MeetingStore(), on_status_change=lambda e: deliveries.append(e)))
    out = None
    for ev in events:
        r = client.post("/bots/internal/callback/lifecycle", json=ev)
        assert r.status_code == 200, r.text
        out = r.json()
    return out, deliveries


def _sanitize(raw):
    from vexa_meeting_api.bots.lifecycle.audio_levels import MAX_LANES as bound, sanitize_audio_levels
    assert bound == MAX_LANES
    return sanitize_audio_levels(raw)


def test_a_terminal_event_with_levels_lands_as_before():
    """A receiver that does not know the section, and one that does, both end the meeting as before."""
    final, _ = _drive(JOINING, ACTIVE, {**TERMINAL, "audio_levels": LEVELS})
    assert final["meeting_status"] == "completed"
    assert final["data"]["completion_reason"] == "stopped"


def test_a_terminal_event_with_levels_conforms_and_is_kept():
    terminal = {**TERMINAL, "audio_levels": LEVELS}
    conforms(terminal, "LifecycleEvent")
    final, _ = _drive(JOINING, ACTIVE, terminal)
    assert final["data"]["audio_levels"] == LEVELS


def test_a_bot_that_sends_no_levels_leaves_no_key():
    final, _ = _drive(JOINING, ACTIVE, TERMINAL)
    assert final["meeting_status"] == "completed"
    assert "audio_levels" not in final["data"]


def test_levels_on_a_non_terminal_event_are_not_kept():
    final, _ = _drive(JOINING, {**ACTIVE, "audio_levels": LEVELS})
    assert "audio_levels" not in final.get("data", {})


def test_a_refused_report_is_not_kept_and_the_event_still_lands():
    final, _ = _drive(JOINING, ACTIVE, {**TERMINAL, "audio_levels": {**LEVELS, "words": "hello"}})
    assert final["meeting_status"] == "completed"
    assert "audio_levels" not in final["data"]


def test_nobody_gets_the_levels_in_an_answer_or_a_webhook():
    _, deliveries = _drive(JOINING, ACTIVE, {**TERMINAL, "audio_levels": LEVELS})
    hooks = [d for d in deliveries if d["event_type"] == "meeting.status_change"]
    assert hooks and all("audio_levels" not in (h["data"]["meeting"].get("data") or {}) for h in hooks)
    data = {"title": "t", "audio_levels": LEVELS}
    for owner in (True, False):
        assert project_response_data(data, viewer_is_owner=owner) == {"title": "t"}
        assert project_list_data(data, viewer_is_owner=owner) == {"title": "t"}
    assert clean_meeting_data(data) == {"title": "t"}


def test_a_well_formed_report_is_kept_as_numbers_and_lane_names():
    kept = _sanitize(LEVELS)
    assert kept == LEVELS
    text = [v for v in json.dumps(kept).split('"')[1::2] if not v.replace("_", "").isalnum() or v.startswith(("ch-", "mixed"))]
    assert set(text) <= {"ch-0", "ch-1"}
    assert _sanitize({"lanes": [{"lane": "mixed", "active_s": 10}]}) == {"lanes": [{"lane": "mixed", "active_s": 10.0}]}
    assert _sanitize({"lanes": [{"lane": "ch-?"}]}) == {"lanes": [{"lane": "ch-?"}]}


@pytest.mark.parametrize("raw", [
    None, "loud", [], 3,
    {**LEVELS, "speaker": "Anna"},
    {**LEVELS, "lanes": [{**LEVELS["lanes"][0], "text": "good morning"}]},
    {**LEVELS, "lanes": [{**LEVELS["lanes"][0], "lane": "Anna"}]},
    {**LEVELS, "lanes": [{**LEVELS["lanes"][0], "lane": "ch-12345"}]},
    {**LEVELS, "lanes": [{"active_s": 1}]},
    {**LEVELS, "lanes": ["ch-0"]},
    {**LEVELS, "lanes": "ch-0"},
    {**LEVELS, "active_rms_p50": math.nan},
    {**LEVELS, "active_rms_p50": math.inf},
    {**LEVELS, "active_rms_p50": -0.1},
    {**LEVELS, "active_rms_p50": 1.5},
    {**LEVELS, "active_rms_p50": True},
    {**LEVELS, "active_rms_p50": "0.02"},
    {**LEVELS, "over_silence_s": 10 ** 9},
    {**LEVELS, "lanes": [{"lane": f"ch-{n}"} for n in range(MAX_LANES + 1)]},
])
def test_a_report_with_anything_else_is_refused_whole(raw):
    assert _sanitize(raw) is None


def test_the_bound_on_lanes_is_reached_not_passed():
    kept = _sanitize({"lanes": [{"lane": f"ch-{n}"} for n in range(MAX_LANES)]})
    assert kept is not None and len(kept["lanes"]) == MAX_LANES
