"""A calendar event carries its meeting link (the agent could not find the link of an event whose call
came through a Calendar add-on — it lives in conferenceData). The account-read route that also answered it was deleted on
R21; the calendar sensor's `CalendarChange.video_url` is the one path left. The broker names no platform: the hosts here are
neutral ones a fake declaration would name (test_link_hosts.py)."""
from credential_broker.calendar_sync import normalise

HOSTS = ("example-meet.test", "example-call.test")
ADDON = {
    "id": "e1", "summary": "Weekly", "description": "Booked by someone",
    "start": {"dateTime": "2026-10-16T12:00:00+01:00"}, "end": {"dateTime": "2026-10-16T12:30:00+01:00"},
    "location": None,
    "conferenceData": {
        "conferenceSolution": {"key": {"type": "addOn"}, "name": "Some add-on"},
        "entryPoints": [
            {"entryPointType": "video", "uri": "https://us02.example-call.test/j/81234567890?pwd=abc", "label": "x"},
            {"entryPointType": "phone", "uri": "tel:+1-555-0100"},
        ],
    },
}


def _events(*items, hosts=HOSTS):
    return [{**e, "meeting_url": e.get("video_url")} for e in (normalise(x, hosts) for x in items)]


def test_an_add_on_event_carries_its_meeting_url():
    (e,) = _events(ADDON)
    assert e["meeting_url"] == "https://us02.example-call.test/j/81234567890?pwd=abc"


def test_the_conference_entry_point_wins_then_hangout_then_a_declared_text_link():
    both = {**ADDON, "hangoutLink": "https://example-meet.test/abc-defg-hij"}
    assert _events(both)[0]["meeting_url"].startswith("https://us02.example-call.test/")
    assert _events(both)[0]["links"] == ["https://us02.example-call.test/j/81234567890?pwd=abc",
                                         "https://example-meet.test/abc-defg-hij"]
    hangout = {"id": "e2", "summary": "x", "hangoutLink": "https://example-meet.test/abc-defg-hij"}
    assert _events(hangout)[0]["meeting_url"] == "https://example-meet.test/abc-defg-hij"
    text = {"id": "e3", "summary": "x", "description": "Join: https://example-call.test/l/join/19%3a1 thanks"}
    assert _events(text)[0]["meeting_url"] == "https://example-call.test/l/join/19%3a1"
    assert _events(text, hosts=())[0]["meeting_url"] is None          # nothing declared: the provider's own entry only
    none = {"id": "e4", "summary": "x", "description": "lunch"}
    assert _events(none)[0].get("meeting_url") is None
