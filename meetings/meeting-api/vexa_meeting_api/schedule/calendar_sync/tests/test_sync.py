"""calendar_sync — ICS feed → planned meetings (parse + upsert semantics).

Pins the load-bearing rules: one row per UID (NEXT occurrence only — the unique-index sidestep
for recurring meetings), only events with recognizable meeting links import, cancelled/vanished
UIDs retire their still-planned rows, FSM-owned rows are never touched, and a manual plan on the
same link is ADOPTED (uid stamped) instead of duplicated.

Drives the SHIPPED parse_ics/sync_user over the in-memory collector store, OFFLINE.
"""
from __future__ import annotations

import copy

import pytest

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.schedule.calendar_sync import aggregate_stamps, parse_ics, sync_user
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)


def test_plural_stamps_preserve_legacy_user_status():
    stamps = [
        {"calendar_id": "work", "last_sync": "2026-07-08T12:00:00+00:00",
         "last_error": None, "counts": {"created": 1, "updated": 2, "cancelled": 0}},
        {"calendar_id": "personal", "last_sync": "2026-07-08T12:00:01+00:00",
         "last_error": "feed unavailable", "counts": {"created": 0, "updated": 1}},
    ]

    assert aggregate_stamps(stamps) == {
        "last_sync": "2026-07-08T12:00:01+00:00",
        "last_error": "feed unavailable",
        "counts": {"created": 1, "updated": 3, "cancelled": 0},
        "calendars": stamps,
    }


def _ics(*events: str) -> str:
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//EN\r\n" + "".join(events) + "END:VCALENDAR\r\n"


def _event(uid="uid-1", summary="Weekly sync", start="20260708T150000Z",
           location="https://meet.google.com/abc-defg-hij", rrule=None,
           status=None, description=None, tzid=None, conference=None, url=None) -> str:
    dtstart = f"DTSTART;TZID={tzid}:{start}" if tzid else f"DTSTART:{start}"
    lines = [f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20260701T000000Z\r\n{dtstart}\r\n"
             f"SUMMARY:{summary}\r\n"]
    if conference:
        lines.append(f"X-GOOGLE-CONFERENCE:{conference}\r\n")
    if location:
        lines.append(f"LOCATION:{location}\r\n")
    if url:
        lines.append(f"URL:{url}\r\n")
    if description:
        lines.append(f"DESCRIPTION:{description}\r\n")
    if rrule:
        lines.append(f"RRULE:{rrule}\r\n")
    if status:
        lines.append(f"STATUS:{status}\r\n")
    lines.append("END:VEVENT\r\n")
    return "".join(lines)


# ---- parse_ics ----------------------------------------------------------------------

def test_parse_single_event_with_meet_link():
    parsed = parse_ics(_ics(_event()), now=NOW)
    assert parsed["cancelled_uids"] == []
    (ev,) = parsed["events"]
    assert {key: ev[key] for key in (
        "uid", "title", "scheduled_at", "platform", "native_meeting_id",
        "meeting_url", "attendees",
    )} == {
        "uid": "uid-1", "title": "Weekly sync",
        "scheduled_at": "2026-07-08T15:00:00+00:00",
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
        "meeting_url": "https://meet.google.com/abc-defg-hij", "attendees": [],
    }
    assert ev["metadata"]["resolved_start"] == "2026-07-08T15:00:00+00:00"
    assert ev["metadata"]["calendar"]["properties"]["PRODID"][0]["value"] == "-//test//EN"
    assert ev["metadata"]["component"]["properties"]["UID"][0]["value"] == "uid-1"


def test_parse_preserves_all_event_properties_parameters_and_nested_components():
    event = _event(description="Agenda", status="CONFIRMED").replace(
        "END:VEVENT",
        "ORGANIZER;CN=Owner:mailto:owner@example.com\r\n"
        "DTEND:20260708T160000Z\r\n"
        "SEQUENCE:4\r\n"
        "LAST-MODIFIED:20260707T090000Z\r\n"
        "URL:https://example.com/events/uid-1\r\n"
        "CLASS:PRIVATE\r\n"
        "CATEGORIES:Customer,Review\r\n"
        "X-VEXA-CUSTOM;X-SOURCE=provider:kept exactly\r\n"
        "BEGIN:VALARM\r\nACTION:DISPLAY\r\nTRIGGER:-PT10M\r\n"
        "DESCRIPTION:Reminder\r\nEND:VALARM\r\n"
        "END:VEVENT",
    )
    (ev,) = parse_ics(_ics(event), now=NOW)["events"]
    component = ev["metadata"]["component"]
    props = component["properties"]
    assert props["ORGANIZER"] == [{
        "value": "mailto:owner@example.com", "parameters": {"CN": "Owner"},
    }]
    assert props["DTEND"][0]["value"] == "20260708T160000Z"
    assert props["SEQUENCE"][0]["value"] == "4"
    assert props["LAST-MODIFIED"][0]["value"] == "20260707T090000Z"
    assert props["URL"][0]["value"] == "https://example.com/events/uid-1"
    assert props["CLASS"][0]["value"] == "PRIVATE"
    assert props["CATEGORIES"][0]["value"] == "Customer,Review"
    assert props["X-VEXA-CUSTOM"] == [{
        "value": "kept exactly", "parameters": {"X-SOURCE": "provider"},
    }]
    assert component["components"][0]["name"] == "VALARM"
    assert component["components"][0]["properties"]["TRIGGER"][0]["value"] == "-PT10M"


def test_parse_redacts_connected_feed_secret_from_preserved_metadata():
    secret = "https://calendar.example/private-token/basic.ics"
    event = _event().replace("END:VEVENT", f"SOURCE:{secret}\r\nEND:VEVENT")
    (ev,) = parse_ics(_ics(event), now=NOW, redact_values=(secret,))["events"]
    source = ev["metadata"]["component"]["properties"]["SOURCE"][0]["value"]
    assert source == "[REDACTED_FEED_URL]"
    assert secret not in str(ev["metadata"])


def test_parse_link_found_in_description():
    parsed = parse_ics(_ics(_event(
        location="Conference room 4",
        description="Agenda…\\nJoin: https://us02web.zoom.us/j/1234567890?pwd=x",
    )), now=NOW)
    (ev,) = parsed["events"]
    assert ev["platform"] == "zoom" and ev["native_meeting_id"] == "1234567890"


MEET = "https://meet.google.com/abc-defg-hij"


def test_parse_meet_only_event_stays_meet():
    # Negative control: a Meet event whose description links a document, not another room.
    (ev,) = parse_ics(_ics(_event(
        conference=MEET, location="",
        description=f"Join with Google Meet: {MEET}\\nAgenda: https://docs.google.com/document/d/abc",
    )), now=NOW)["events"]
    assert (ev["platform"], ev["meeting_url"]) == ("google_meet", MEET)


@pytest.mark.parametrize("other", ["https://zoom.us/j/1234567890", "https://meet.jit.si/Standup"])
def test_parse_other_platforms_keep_the_conference_property_first(other):
    (ev,) = parse_ics(_ics(_event(conference=MEET, location=other)), now=NOW)["events"]
    assert (ev["platform"], ev["meeting_url"]) == ("google_meet", MEET)


def test_parse_url_property_is_not_read_for_other_platforms():
    (ev,) = parse_ics(_ics(_event(location="", url="https://zoom.us/j/1234567890")), now=NOW)["events"]
    assert ev["platform"] is None


def test_parse_unrecognized_link_leaves_the_attached_meet():
    other = "https://calls.example.com/j/12345678901234"
    (ev,) = parse_ics(_ics(_event(conference=MEET, location=other, url=other, description=other)), now=NOW)["events"]
    assert (ev["platform"], ev["meeting_url"]) == ("google_meet", MEET)
    (ev,) = parse_ics(_ics(_event(location=other, url=other, description=other)), now=NOW)["events"]
    assert (ev["platform"], ev["native_meeting_id"], ev["meeting_url"]) == (None, None, None)


def test_parse_imports_events_without_meeting_link_as_linkless():
    # fail loud (v4 BUG-2): a link-less event is NOT silently dropped — it imports link-less
    parsed = parse_ics(_ics(_event(location="Dentist, Main St 4", description="checkup")), now=NOW)
    (ev,) = parsed["events"]
    assert ev["uid"] == "uid-1" and ev["title"] == "Weekly sync"
    assert ev["platform"] is None and ev["native_meeting_id"] is None and ev["meeting_url"] is None


def test_parse_weekly_rrule_imports_only_next_occurrence():
    # started weeks ago, repeats weekly — only the NEXT upcoming occurrence imports
    parsed = parse_ics(_ics(_event(start="20260610T150000Z", rrule="FREQ=WEEKLY")), now=NOW)
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-08T15:00:00+00:00"  # today's occurrence, not all of them
    assert len(parsed["events"]) == 1


def test_parse_weekly_rrule_keeps_the_events_wall_clock_across_dst():
    # A weekly meeting created in WINTER (Europe/Madrid = UTC+1) still happens at 15:00 local
    # in SUMMER (UTC+2), i.e. at 13:00Z - not at 14:00Z. Expanding the rule from a DTSTART that
    # was already normalised to UTC pins every occurrence to the offset of the FIRST one, so
    # every summer instance lands an hour late and the auto-join window (lead 120s / grace 600s)
    # misses the meeting entirely.
    parsed = parse_ics(_ics(_event(start="20251203T150000", tzid="Europe/Madrid",
                                   rrule="FREQ=WEEKLY;BYDAY=WE")), now=NOW)
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-08T13:00:00+00:00"


def test_parse_exdate_matches_after_a_dst_change():
    # The same normalisation bug makes EXDATE comparison miss: the cancelled instance is stored
    # with the correct summer offset while the expansion produces the winter one, so a cancelled
    # occurrence quietly comes back to life.
    parsed = parse_ics(_ics(_event(start="20251203T150000", tzid="Europe/Madrid",
                                   rrule="FREQ=WEEKLY;BYDAY=WE") .replace(
        "END:VEVENT", "EXDATE;TZID=Europe/Madrid:20260708T150000\r\nEND:VEVENT")), now=NOW)
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-15T13:00:00+00:00"  # the excluded 08.07 is skipped


# A weekly 15:00 Madrid series whose first instance is in summer: in winter it runs at 14:00Z.
WINTER = datetime(2026, 12, 22, 12, 0, 0, tzinfo=timezone.utc)
SUMMER_START = {"start": "20260701T150000", "tzid": "Europe/Madrid"}


def _starts(*events: str, now: datetime) -> list:
    return [ev["scheduled_at"] for ev in parse_ics(_ics(*events), now=now)["events"]]


@pytest.mark.parametrize("now, expected", [
    (NOW, "2026-07-12T22:30:00+00:00"),
    (WINTER, "2026-12-27T23:30:00+00:00"),
])
def test_parse_byday_is_the_weekday_of_the_events_own_zone(now, expected):
    # Monday 00:30 in Madrid is still Sunday in UTC. A rule that reads BYDAY=MO in UTC lands a day late.
    assert _starts(_event(start="20260706T003000", tzid="Europe/Madrid",
                          rrule="FREQ=WEEKLY;BYDAY=MO"), now=now) == [expected]


def test_parse_moved_instance_replaces_its_original_after_a_dst_change():
    series = _event(rrule="FREQ=WEEKLY;BYDAY=WE", **SUMMER_START)
    moved = _event(start="20261223T170000", tzid="Europe/Madrid").replace(
        "END:VEVENT", "RECURRENCE-ID;TZID=Europe/Madrid:20261223T150000\r\nEND:VEVENT")
    assert _starts(series, moved, now=WINTER) == ["2026-12-23T16:00:00+00:00"]


def test_parse_exdate_on_the_last_instance_ends_the_series_after_a_dst_change():
    last = _event(rrule="FREQ=WEEKLY;BYDAY=WE;UNTIL=20261223T140000Z", **SUMMER_START)
    assert _starts(last, now=WINTER) == ["2026-12-23T14:00:00+00:00"]
    cancelled = last.replace(
        "END:VEVENT", "EXDATE;TZID=Europe/Madrid:20261223T150000\r\nEND:VEVENT")
    assert _starts(cancelled, now=WINTER) == []


@pytest.mark.parametrize("until, expected", [
    ("20270331", ["2026-12-23T14:00:00+00:00"]),
    ("20261223", ["2026-12-23T14:00:00+00:00"]),       # its last day still counts
    ("20261222", []),
])
@pytest.mark.parametrize("changeover", [None, (WINTER - timedelta(days=60), None)])
def test_parse_a_series_that_ends_on_a_plain_date_runs_through_that_day(until, expected, changeover):
    feed = _ics(_event(rrule=f"FREQ=WEEKLY;BYDAY=WE;UNTIL={until}", **SUMMER_START))
    assert [ev["scheduled_at"] for ev in parse_ics(feed, now=WINTER, changeover=changeover)["events"]] == expected


def test_parse_the_last_day_of_a_series_is_the_one_of_the_events_own_zone():
    # 20:00 in Los Angeles on the 23rd is the 24th in UTC
    late = _event(start="20260701T200000", tzid="America/Los_Angeles", rrule="FREQ=WEEKLY;BYDAY=WE;UNTIL=20261223")
    assert _starts(late, now=WINTER) == ["2026-12-24T04:00:00+00:00"]


def test_parse_a_rule_that_cannot_be_read_is_named_and_not_taken_for_a_cancelled_event():
    parsed = parse_ics(_ics(_event(rrule="FREQ=WEEKLY;BYDAY=WE;UNTIL=20270331T150000", **SUMMER_START)), now=WINTER)
    assert parsed["events"] == [] and parsed["cancelled_uids"] == []
    assert parsed["unreadable_uids"] == ["uid-1"]


async def test_a_planned_meeting_whose_rule_cannot_be_read_any_more_stays_and_the_log_says_so(caplog):
    store = InMemoryTranscriptStore()
    weekly = _event(start="20260708T150000Z", rrule="FREQ=WEEKLY")
    await sync_user(store, 7, parse_ics(_ics(weekly), now=NOW))
    broken = _ics(_event(start="20260708T150000Z", rrule="FREQ=WEEKLY;UNTIL=20270331T150000"))
    with caplog.at_level("WARNING"):
        result = await sync_user(store, 7, parse_ics(broken, now=NOW))
    assert result["cancelled"] == [] and len(await store.list_meetings(7)) == 1
    assert "repeating rule" in caplog.text
    later = NOW + timedelta(days=30)      # a date that is over is retired as any other
    assert len((await sync_user(store, 7, parse_ics(broken, now=later)))["cancelled"]) == 1


def test_parse_hourly_series_plans_its_next_hour_across_a_dst_change():
    assert _starts(_event(rrule="FREQ=HOURLY", **SUMMER_START),
                   now=WINTER + timedelta(minutes=20)) == ["2026-12-22T13:00:00+00:00"]


@pytest.mark.parametrize("with_definition", [False, True])
def test_parse_outlook_zone_name_keeps_the_wall_clock_across_dst(with_definition):
    # Outlook names zones its own way and usually ships the definition along.
    definition = (
        "BEGIN:VTIMEZONE\r\nTZID:W. Europe Standard Time\r\n"
        "BEGIN:STANDARD\r\nDTSTART:16010101T030000\r\nTZOFFSETFROM:+0200\r\nTZOFFSETTO:+0100\r\n"
        "RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=10\r\nEND:STANDARD\r\n"
        "BEGIN:DAYLIGHT\r\nDTSTART:16010101T020000\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0200\r\n"
        "RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=-1SU;BYMONTH=3\r\nEND:DAYLIGHT\r\nEND:VTIMEZONE\r\n"
    ) if with_definition else ""
    assert _starts(definition, _event(start="20260701T150000", tzid="W. Europe Standard Time",
                                      rrule="FREQ=WEEKLY;BYDAY=WE"), now=WINTER) == [
        "2026-12-23T14:00:00+00:00"]


@pytest.mark.parametrize("now, expected", [
    # 29 March: 02:30 does not exist, the offset before the gap applies (RFC 5545, 3.3.5)
    (datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc), "2026-03-29T01:30:00+00:00"),
    # 25 October: 02:30 happens twice, the first one counts
    (datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc), "2026-10-25T00:30:00+00:00"),
    # and the day after it is winter time
    (datetime(2026, 10, 25, 12, 0, tzinfo=timezone.utc), "2026-10-26T01:30:00+00:00"),
])
def test_parse_daily_series_through_the_missing_and_the_doubled_hour(now, expected):
    assert _starts(_event(start="20260110T023000", tzid="Europe/Madrid", rrule="FREQ=DAILY"),
                   now=now) == [expected]


def test_parse_cancelled_event_surfaces_as_cancellation():
    parsed = parse_ics(_ics(_event(status="CANCELLED")), now=NOW)
    assert parsed["events"] == []
    assert parsed["cancelled_uids"] == ["uid-1"]


def test_parse_event_beyond_horizon_skipped():
    parsed = parse_ics(_ics(_event(start="20261001T150000Z")), now=NOW, horizon_days=14)
    assert parsed["events"] == []


def test_parse_past_event_skipped():
    parsed = parse_ics(_ics(_event(start="20260708T100000Z")), now=NOW)  # 2h ago, lookback 15m
    assert parsed["events"] == []


# ---- sync_user ----------------------------------------------------------------------

async def test_sync_creates_planned_row_with_uid_provenance():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    result = await sync_user(store, USER, parsed, auto_join_default=True)
    assert result["counts"] == {"created": 1, "updated": 0, "cancelled": 0}
    rows = await store.list_meetings(USER)
    (row,) = rows
    assert row["status"] == "scheduled"
    assert row["data"]["calendar_uid"] == "uid-1"
    assert row["data"]["title"] == "Weekly sync"
    assert row["data"]["auto_join"] is True


async def test_sync_respects_global_auto_join_off():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, auto_join_default=False)
    (row,) = await store.list_meetings(USER)
    assert row["data"]["auto_join"] is False


async def test_sync_is_idempotent():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed)
    result = await sync_user(store, USER, parsed)
    assert result["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    assert len(await store.list_meetings(USER)) == 1


async def test_sync_moved_event_updates_time():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    moved = parse_ics(_ics(_event(start="20260708T170000Z")), now=NOW)
    result = await sync_user(store, USER, moved)
    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    assert row["data"]["scheduled_at"] == "2026-07-08T17:00:00+00:00"


async def test_sync_vanished_uid_retires_planned_row():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    result = await sync_user(store, USER, parse_ics(_ics(), now=NOW))  # feed now empty
    assert result["counts"]["cancelled"] == 1
    assert await store.list_meetings(USER) == []


async def test_sync_cancelled_event_retires_planned_row():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    cancelled = parse_ics(_ics(_event(status="CANCELLED")), now=NOW)
    result = await sync_user(store, USER, cancelled)
    assert result["counts"]["cancelled"] == 1
    assert await store.list_meetings(USER) == []


async def test_sync_never_touches_fsm_rows():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    (row,) = await store.list_meetings(USER)
    store._meetings[row["id"]]["status"] = "active"  # the bot joined
    # the event moves AND then vanishes — the live row must survive both
    await sync_user(store, USER, parse_ics(_ics(_event(start="20260708T170000Z")), now=NOW))
    result = await sync_user(store, USER, parse_ics(_ics(), now=NOW))
    assert result["counts"]["cancelled"] == 0
    (still,) = await store.list_meetings(USER)
    assert still["status"] == "active"


async def test_sync_adopts_manual_plan_on_same_link():
    store = InMemoryTranscriptStore()
    manual = await store.create_planned_meeting(
        USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        title="My prep title", meeting_url="https://meet.google.com/abc-defg-hij",
        workspace_id="ws-1",
    )
    result = await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    assert result["counts"] == {"created": 0, "updated": 1, "cancelled": 0}
    rows = await store.list_meetings(USER)
    (row,) = rows                                     # adopted, NOT duplicated
    assert row["id"] == manual["id"]
    assert row["data"]["calendar_uid"] == "uid-1"     # provenance stamped
    assert row["data"]["title"] == "My prep title"    # the user's title wins
    assert row["data"]["workspace_id"] == "ws-1"      # the workspace bind survives
    assert row["status"] == "scheduled"               # feed time attached


async def test_sync_adopts_a_LIVE_row_on_the_same_link_and_never_duplicates_it():
    """A manual bot is already in the room when the calendar imports
    the same Meet. The import must attach to the live row — a sibling row is what the auto-join
    sweep then sends a SECOND bot for."""
    store = InMemoryTranscriptStore()
    live = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="active", data={"title": "sent by hand"},
        constructed_meeting_url="https://meet.google.com/abc-defg-hij",
    )
    result = await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                             calendar_id="work", calendar_name="Work")
    rows = await store.list_meetings(USER)
    assert len(rows) == 1                              # ONE row — no sibling to dispatch for
    (row,) = rows
    assert row["id"] == live
    assert row["status"] == "active"                   # the FSM still owns it
    assert result["counts"] == {"created": 0, "updated": 1, "cancelled": 0}
    data = row["data"]
    assert data["calendar_uid"] == "uid-1"             # calendar identity attached
    assert [s["id"] for s in data["calendar_sources"]] == ["work"]
    assert data["calendar_connection_id"] == "work"
    # adopting a LIVE row must never re-arm it: no auto_join, no calendar_managed, no re-schedule
    assert "auto_join" not in data
    assert "calendar_managed" not in data
    assert "scheduled_at" not in data


async def test_live_row_adoption_is_idempotent_and_survives_the_feed_vanishing():
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="active", data={},
    )
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work")
    again = await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work")
    assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}   # nothing to re-write
    gone = await sync_user(store, USER, parse_ics(_ics(), now=NOW),
                           calendar_id="work", calendar_name="Work")
    assert gone["counts"]["cancelled"] == 0                                  # never retires a live row
    (row,) = await store.list_meetings(USER)
    assert row["status"] == "active"


async def test_sync_other_users_rows_untouched():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    await sync_user(store, 99, parse_ics(_ics(), now=NOW))  # user 99's empty feed
    assert len(await store.list_meetings(USER)) == 1


async def test_two_calendars_same_native_meeting_share_one_row_and_both_sources():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work",
                    auto_join_default=False)
    result = await sync_user(store, USER, parsed, calendar_id="personal",
                             calendar_name="Personal", auto_join_default=True)
    assert result["counts"] == {"created": 0, "updated": 1, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    sources = row["data"]["calendar_sources"]
    assert [{key: source[key] for key in ("id", "name", "uid", "auto_join", "bot_name")}
            for source in sources] == [
        {"id": "work", "name": "Work", "uid": "uid-1", "auto_join": False,
         "bot_name": "Vexa"},
        {"id": "personal", "name": "Personal", "uid": "uid-1", "auto_join": True,
         "bot_name": "Vexa"},
    ]
    assert all(source["event"] == parsed["events"][0]["metadata"] for source in sources)
    assert row["data"]["auto_join"] is True


async def test_same_uid_in_two_calendars_is_scoped_by_connection_id():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                    calendar_id="work", calendar_name="Work")
    other = parse_ics(_ics(_event(
        location="https://meet.google.com/xyz-abcd-efg",
        start="20260709T150000Z",
    )), now=NOW)
    result = await sync_user(store, USER, other,
                             calendar_id="personal", calendar_name="Personal")
    assert result["counts"]["created"] == 1
    rows = await store.list_meetings(USER)
    assert len(rows) == 2
    assert {row["data"]["calendar_connection_id"] for row in rows} == {"work", "personal"}


async def test_disconnecting_one_calendar_preserves_other_source_and_recomputes_auto_join():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work",
                    auto_join_default=True)
    await sync_user(store, USER, parsed, calendar_id="personal", calendar_name="Personal",
                    auto_join_default=False)
    result = await sync_user(store, USER, {"events": [], "cancelled_uids": []},
                             calendar_id="work", calendar_name="Work")
    assert result["counts"] == {"created": 0, "updated": 1, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    (source,) = row["data"]["calendar_sources"]
    assert {key: source[key] for key in ("id", "name", "uid", "auto_join", "bot_name")} == {
        "id": "personal", "name": "Personal", "uid": "uid-1", "auto_join": False,
        "bot_name": "Vexa",
    }
    assert row["data"]["calendar_name"] == "Personal"
    assert row["data"]["auto_join"] is False


async def test_disconnecting_last_calendar_removes_calendar_managed_plan():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                    calendar_id="work", calendar_name="Work")
    result = await sync_user(store, USER, {"events": [], "cancelled_uids": []},
                             calendar_id="work", calendar_name="Work")
    assert result["counts"]["cancelled"] == 1
    assert await store.list_meetings(USER) == []


async def test_disconnecting_calendar_does_not_delete_adopted_manual_plan():
    store = InMemoryTranscriptStore()
    manual = await store.create_planned_meeting(
        USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        title="Manual", auto_join=True,
    )
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                    calendar_id="work", calendar_name="Work")
    await sync_user(store, USER, {"events": [], "cancelled_uids": []},
                    calendar_id="work", calendar_name="Work")
    (row,) = await store.list_meetings(USER)
    assert row["id"] == manual["id"]
    assert row["data"]["title"] == "Manual"
    assert "calendar_sources" not in row["data"]

# ---- link-less imports (fail loud, v4 BUG-2) -----------------------------------------

async def test_sync_creates_linkless_planned_row():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event(location="Room 4", description="no link here")), now=NOW)
    result = await sync_user(store, USER, parsed)
    assert result["counts"] == {"created": 1, "updated": 0, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    assert row["platform"] == "unknown" and row["native_meeting_id"] is None
    assert row["status"] == "scheduled"
    assert row["data"]["calendar_uid"] == "uid-1"
    assert row["data"]["title"] == "Weekly sync"


async def test_sync_linkless_import_is_idempotent_and_never_strips_a_link():
    store = InMemoryTranscriptStore()
    linkless = parse_ics(_ics(_event(location="Room 4")), now=NOW)
    await sync_user(store, USER, linkless)
    # idempotent re-sweep of the same link-less feed: no churn
    again = await sync_user(store, USER, linkless)
    assert again["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    # a later sweep where the event GAINS a link arms the SAME row
    armed = parse_ics(_ics(_event()), now=NOW)
    result = await sync_user(store, USER, armed)
    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    assert row["platform"] == "google_meet" and row["native_meeting_id"] == "abc-defg-hij"
    # and the reverse: the feed dropping the link does NOT strip the armed row
    stripped = await sync_user(store, USER, linkless)
    assert stripped["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    assert row["native_meeting_id"] == "abc-defg-hij"


async def test_sync_two_linkless_events_create_two_rows():
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(
        _event(uid="u-a", summary="Standup", location="Office"),
        _event(uid="u-b", summary="1:1", location="Cafe", start="20260709T090000Z"),
    ), now=NOW)
    result = await sync_user(store, USER, parsed)
    assert result["counts"]["created"] == 2
    rows = await store.list_meetings(USER)
    assert sorted((r["data"]["calendar_uid"] for r in rows)) == ["u-a", "u-b"]


async def test_sync_vanished_linkless_uid_retires_row():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event(location="Room 4")), now=NOW))
    result = await sync_user(store, USER, parse_ics(_ics(), now=NOW))
    assert result["counts"]["cancelled"] == 1
    assert await store.list_meetings(USER) == []


# ---- attendees + series workspace inheritance (prep-v3 slices a+b) -------------------

def _attendee_lines() -> str:
    return ("ATTENDEE;CN=Robin Vale;PARTSTAT=ACCEPTED:mailto:robin.vale@example.com\r\n"
            "ATTENDEE;CN=Sasha Iyer:mailto:Sasha.Iyer@example.com\r\n"
            "ATTENDEE;CUTYPE=ROOM;CN=Room 4F:mailto:room4f@example.com\r\n"
            "ATTENDEE:mailto:robin.vale@example.com\r\n")


def _event_with_attendees(uid="uid-1", **kw) -> str:
    ev = _event(uid=uid, **kw)
    return ev.replace("END:VEVENT", _attendee_lines() + "END:VEVENT")


def test_parse_extracts_attendees_filtering_rooms_and_dupes():
    parsed = parse_ics(_ics(_event_with_attendees()), now=NOW)
    (ev,) = parsed["events"]
    assert ev["attendees"] == [
        {"email": "robin.vale@example.com", "name": "Robin Vale", "partstat": "accepted"},
        {"email": "sasha.iyer@example.com", "name": "Sasha Iyer"},
    ]


def test_parse_event_without_attendee_lines_has_empty_list():
    parsed = parse_ics(_ics(_event()), now=NOW)
    assert parsed["events"][0]["attendees"] == []


async def test_sync_stores_attendees_on_create_and_follows_feed_changes():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event_with_attendees()), now=NOW))
    (row,) = await store.list_meetings(USER)
    assert [a["email"] for a in row["data"]["attendees"]] == [
        "robin.vale@example.com", "sasha.iyer@example.com"]
    # feed drops one attendee → the row follows (invite lists change up to the call)
    result = await sync_user(store, USER, parse_ics(_ics(
        _event(uid="uid-1").replace(
            "END:VEVENT",
            "ATTENDEE;CN=Robin Vale:mailto:robin.vale@example.com\r\nEND:VEVENT")), now=NOW))
    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    assert [a["email"] for a in row["data"]["attendees"]] == ["robin.vale@example.com"]


async def test_sync_stores_and_updates_complete_event_metadata_per_calendar_source():
    store = InMemoryTranscriptStore()
    first = parse_ics(_ics(_event(description="First").replace(
        "END:VEVENT", "X-PROVIDER-REV:one\r\nEND:VEVENT")), now=NOW)
    await sync_user(store, USER, first, calendar_id="work", calendar_name="Work",
                    bot_name="Work Notes")
    (row,) = await store.list_meetings(USER)
    (source,) = row["data"]["calendar_sources"]
    assert source["bot_name"] == "Work Notes"
    assert source["event"] == first["events"][0]["metadata"]

    changed = parse_ics(_ics(_event(description="Second").replace(
        "END:VEVENT", "X-PROVIDER-REV:two\r\nEND:VEVENT")), now=NOW)
    result = await sync_user(store, USER, changed, calendar_id="work", calendar_name="Work",
                             bot_name="Work Notes")
    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    props = row["data"]["calendar_sources"][0]["event"]["component"]["properties"]
    assert props["DESCRIPTION"][0]["value"] == "Second"
    assert props["X-PROVIDER-REV"][0]["value"] == "two"


async def test_sync_new_occurrence_inherits_series_workspace():
    store = InMemoryTranscriptStore()
    # last week's occurrence of the series ran and completed, bound to the series room
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-07-01T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_id": "acme-1424e3"},
    )
    result = await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                             writable_workspaces={"acme-1424e3"})
    assert result["counts"]["created"] == 1
    new = next(r for r in await store.list_meetings(USER) if r["status"] in ("idle", "scheduled"))
    assert new["data"]["workspace_id"] == "acme-1424e3"
    assert new["data"]["workspace_source"] == "series"


@pytest.mark.parametrize("writable", [set(), {"another-room"}, None],
                         ids=["demoted-to-viewer", "removed", "identity-did-not-answer"])
async def test_a_new_occurrence_does_not_inherit_a_workspace_its_owner_can_no_longer_write(writable):
    """Binding takes edit access on every path, the calendar series included. An owner who
    bound last week's occurrence and has since been demoted or removed gets this week's created
    PRIVATE — and so does one whose rights could not be read right now."""
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-07-01T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_id": "acme-1424e3"},
    )
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), writable_workspaces=writable)
    new = next(r for r in await store.list_meetings(USER) if r["status"] in ("idle", "scheduled"))
    assert "workspace_id" not in new["data"]


async def test_the_sweep_reads_the_owners_current_rights_and_passes_them_on():
    from vexa_meeting_api.schedule.calendar_sync.runner import run_user_sync
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-07-01T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_id": "acme-1424e3"},
    )
    asked = []

    async def writable_of(uid):
        asked.append(uid)
        return set()          # a viewer now

    async def fake_fetch(url, client=None):
        return _ics(_event()), None
    import vexa_meeting_api.schedule.calendar_sync.runner as cs
    orig = cs.fetch_ics
    cs.fetch_ics = fake_fetch
    try:
        stamp = await run_user_sync(store, {"user_id": USER, "ics_url": "https://example.test/f.ics"},
                                    now=NOW, writable_of=writable_of)
    finally:
        cs.fetch_ics = orig
    assert stamp.get("last_error") is None and asked == [USER]
    new = next(r for r in await store.list_meetings(USER) if r["status"] in ("idle", "scheduled"))
    assert "workspace_id" not in new["data"]


async def test_sync_inherit_respects_unbind_tombstone():
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-07-01T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_unbound": True},
    )
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    new = next(r for r in await store.list_meetings(USER) if r["status"] in ("idle", "scheduled"))
    assert "workspace_id" not in new["data"]


async def test_sync_inherit_newest_row_wins():
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-06-24T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_id": "old-room"},
    )
    # the newer occurrence was explicitly unbound — inheritance must stop
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", start_time="2026-07-01T15:00:00Z",
        data={"calendar_uid": "uid-1", "workspace_unbound": True},
    )
    # still able to write there, so it is the tombstone — not the rights check — that stops it
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), writable_workspaces={"old-room"})
    new = next(r for r in await store.list_meetings(USER) if r["status"] in ("idle", "scheduled"))
    assert "workspace_id" not in new["data"]


async def test_unbind_writes_tombstone_and_rebind_lifts_it():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    (row,) = await store.list_meetings(USER)
    updated = await store.update_planned_meeting(USER, row["id"], {"workspace_id": None})
    assert updated["data"].get("workspace_unbound") is True
    rebound = await store.update_planned_meeting(USER, row["id"], {"workspace_id": "acme-1424e3"})
    assert rebound["data"]["workspace_id"] == "acme-1424e3"
    assert rebound["data"]["workspace_source"] == "user"
    assert "workspace_unbound" not in rebound["data"]


# ---- recurring series with RECURRENCE-ID overrides (the vanishing-series regression) ----------

def _override(uid: str, rec_id: str, start: str, summary="Weekly sync",
              location="https://meet.google.com/abc-defg-hij", status=None) -> str:
    ev = _event(uid=uid, summary=summary, start=start, location=location, status=status)
    return ev.replace("DTSTART:", f"RECURRENCE-ID:{rec_id}\r\nDTSTART:", 1)


def test_parse_series_survives_past_overrides_walking_before_master():
    """The live vanishing-series bug: past RECURRENCE-ID instances precede the RRULE master in the feed —
    first-component-wins consumed the UID on a dead override and dropped the whole series."""
    parsed = parse_ics(_ics(
        _override("uid-1", "20260622T150000Z", "20260622T150000Z"),   # past instance, walks FIRST
        _override("uid-1", "20260629T150000Z", "20260629T150000Z"),   # another past instance
        _event(uid="uid-1", start="20260223T150000Z", rrule="FREQ=WEEKLY;INTERVAL=2;BYDAY=MO"),
    ), now=NOW)
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-13T15:00:00+00:00"  # the master's next Monday-biweekly


def test_parse_moved_override_wins_over_master_expansion():
    """An occurrence moved via RECURRENCE-ID replaces the master's instance — the override's
    NEW time imports, and the master must not re-emit the claimed slot."""
    parsed = parse_ics(_ics(
        _event(uid="uid-1", start="20260622T150000Z", rrule="FREQ=WEEKLY;BYDAY=MO"),
        _override("uid-1", "20260713T150000Z", "20260710T090000Z"),   # Jul 13 moved to Jul 10
    ), now=NOW)
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-10T09:00:00+00:00"
    assert ev["metadata"]["component"]["properties"]["RECURRENCE-ID"][0]["value"] == \
        "20260713T150000Z"
    assert ev["metadata"]["series_master"]["properties"]["RRULE"][0]["value"] == \
        "FREQ=WEEKLY;BYDAY=MO"


def test_parse_cancelled_override_skips_occurrence_not_series():
    """STATUS:CANCELLED on ONE instance skips that occurrence; the series lives on."""
    parsed = parse_ics(_ics(
        _event(uid="uid-1", start="20260622T150000Z", rrule="FREQ=WEEKLY;BYDAY=MO"),
        _override("uid-1", "20260713T150000Z", "20260713T150000Z", status="CANCELLED"),
    ), now=NOW)
    assert parsed["cancelled_uids"] == []
    (ev,) = parsed["events"]
    assert ev["scheduled_at"] == "2026-07-20T15:00:00+00:00"  # next non-cancelled Monday


def test_parse_cancelled_master_retires_series():
    parsed = parse_ics(_ics(
        _override("uid-1", "20260713T150000Z", "20260713T150000Z"),
        _event(uid="uid-1", start="20260622T150000Z", rrule="FREQ=WEEKLY;BYDAY=MO", status="CANCELLED"),
    ), now=NOW)
    assert parsed["cancelled_uids"] == ["uid-1"]
    assert parsed["events"] == []


# ---- the user's own choices outrank the feed --------------------------------------------

async def test_user_disarmed_meeting_stays_disarmed_across_sweeps():
    """A PATCH of `auto_join` is the user's decision about ONE meeting. The sweep derives the
    flag from the connected calendars' policy on every pass, so it must stand down on that row —
    otherwise the next tick silently re-arms a bot the user turned off."""
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work",
                    auto_join_default=True)
    (row,) = await store.list_meetings(USER)
    await store.update_planned_meeting(USER, row["id"],
                                       {"auto_join": False, "auto_join_user_set": True})

    # a sweep that genuinely changes the sources (renamed calendar, moved event) still runs
    moved = parse_ics(_ics(_event(start="20260708T160000Z")), now=NOW)
    result = await sync_user(store, USER, moved, calendar_id="work",
                             calendar_name="Work calendar", auto_join_default=True)

    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    assert row["data"]["auto_join"] is False
    assert row["data"]["calendar_name"] == "Work calendar"


@pytest.mark.parametrize("bot", [False, True], ids=["switched off", "switched on"])
async def test_a_choice_made_while_the_feeds_are_fetched_stays(bot):
    """The pass reads the person's rows before it fetches their feeds. A choice made in between is on the stored
    row and not in what the pass read."""
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work", auto_join_default=not bot)
    read_before = copy.deepcopy(await store.list_meetings(USER))
    await store.update_planned_meeting(USER, read_before[0]["id"], {"auto_join": bot, "auto_join_user_set": True})

    result = await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Renamed",
                             auto_join_default=not bot, rows=read_before)

    assert result["counts"]["updated"] == 1
    (row,) = await store.list_meetings(USER)
    assert row["data"]["calendar_name"] == "Renamed"
    assert (row["data"]["auto_join"], row["data"]["auto_join_user_set"]) == (bot, True)


def _patch_time(store, meeting_id, at):
    answer = TestClient(create_app(store, redis=None)).patch(
        f"/meetings/{meeting_id}", json={"scheduled_at": at}, headers={"x-user-id": str(USER)})
    assert answer.status_code == 200, answer.text


WORK = {"calendar_id": "work", "calendar_name": "Work"}
WEEKLY_AT_15 = _event(start="20260701T150000Z", rrule="FREQ=WEEKLY")
LATER, NEXT_WEEK = "2026-07-08T17:00:00+00:00", "2026-07-15T15:00:00+00:00"


@pytest.mark.parametrize("calendar", [WORK, {}], ids=["plural", "legacy"])
@pytest.mark.parametrize("at", ["2026-07-08T13:00:00+00:00", LATER, None])
async def test_a_time_the_user_set_stays_until_the_event_moves(calendar, at):
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **calendar)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], "2026-07-08T12:00:00+00:00")
    _patch_time(store, row["id"], at)
    for title in ("Weekly sync", "Renamed"):       # another change of the event is no new time
        await sync_user(store, USER, parse_ics(_ics(_event(summary=title)), now=NOW), **calendar)
        (row,) = await store.list_meetings(USER)
        assert (row["data"].get("scheduled_at"), row["data"]["title"]) == (at, title)
        assert row["data"]["calendar_scheduled_at"] == "2026-07-08T15:00:00+00:00"

    await sync_user(store, USER, parse_ics(_ics(_event(start="20260708T160000Z")), now=NOW), **calendar)
    (row,) = await store.list_meetings(USER)
    assert (row["status"], row["data"]["scheduled_at"]) == ("scheduled", "2026-07-08T16:00:00+00:00")
    assert "calendar_scheduled_at" not in row["data"]


async def test_a_second_calendar_minutes_off_keeps_the_time_the_user_set():
    """Within the few minutes in which two times name one occurrence, the event has not moved."""
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], LATER)
    await sync_user(store, USER, parse_ics(_ics(_event(start="20260708T150200Z")), now=NOW), **WORK)
    await sync_user(store, USER, parse_ics(_ics(_event(uid="uid-2", start="20260708T150300Z")), now=NOW), calendar_id="home")
    (row,) = await store.list_meetings(USER)
    assert row["data"]["scheduled_at"] == LATER


async def test_a_time_set_as_an_intent_stays_too():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **WORK)
    answer = TestClient(create_app(store, redis=None)).put(
        "/meetings/google_meet/abc-defg-hij/intent", json={"intent": "scheduled", "at": LATER},
        headers={"x-user-id": str(USER)})
    assert answer.status_code == 200, answer.text
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    assert row["data"]["scheduled_at"] == LATER


async def test_another_calendar_with_the_same_meeting_keeps_the_time_the_user_set():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], LATER)
    for uid, home in (("uid-1", "home"), ("uid-2", "club")):
        await sync_user(store, USER, parse_ics(_ics(_event(uid=uid)), now=NOW), calendar_id=home)
    (row,) = await store.list_meetings(USER)
    assert row["data"]["scheduled_at"] == LATER
    assert [s["id"] for s in row["data"]["calendar_sources"]] == ["work", "home", "club"]


@pytest.mark.parametrize("event", [_event(), WEEKLY_AT_15], ids=["once", "weekly"])
async def test_a_later_time_the_user_set_outlives_the_events_own(event):
    """At 15:16 the event is over: the feed has its next date or none. The bot is still due at 17:00."""
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(event), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], LATER)
    await sync_user(store, USER, parse_ics(_ics(event), now=START + timedelta(minutes=16)), **WORK)
    (kept,) = await store.list_meetings(USER)
    assert (kept["id"], kept["data"]["scheduled_at"]) == (row["id"], LATER)

    await sync_user(store, USER, parse_ics(_ics(event), now=START + timedelta(hours=3)), **WORK)
    assert [r["data"]["scheduled_at"] for r in await store.list_meetings(USER)] == (
        [NEXT_WEEK] if event is WEEKLY_AT_15 else [])


async def test_an_event_called_off_takes_the_users_time_with_it():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], LATER)
    await sync_user(store, USER, parse_ics(_ics(_event(status="CANCELLED")), now=NOW), **WORK)
    assert await store.list_meetings(USER) == []


async def test_a_call_held_at_an_earlier_time_the_user_set_is_not_planned_again_at_the_events():
    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(WEEKLY_AT_15), now=NOW), **WORK)
    (row,) = await store.list_meetings(USER)
    _patch_time(store, row["id"], "2026-07-08T13:00:00+00:00")
    store._meetings[row["id"]]["status"] = "completed"
    store._meetings[row["id"]]["data"]["completion_reason"] = "normal_completion"
    await sync_user(store, USER, parse_ics(_ics(WEEKLY_AT_15), now=START - timedelta(hours=1)), **WORK)
    assert len(store._meetings) == 1
    await sync_user(store, USER, parse_ics(_ics(WEEKLY_AT_15), now=START + timedelta(hours=1)), **WORK)
    assert [r["data"]["scheduled_at"] for r in await store.list_meetings(USER) if r["status"] == "scheduled"] == [
        NEXT_WEEK]


# ---- rows imported before calendar_sources existed ---------------------------------------

def _legacy_row(store, uid="uid-1", native="abc-defg-hij"):
    """A row the singular pre-plural feed imported: `calendar_uid`, no sources, no marker."""
    return store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id=native, status="scheduled",
        data={"auto_join": True, "title": "Weekly sync",
              "scheduled_at": "2026-07-08T15:00:00+00:00", "calendar_uid": uid},
    )


async def test_legacy_row_gone_from_the_feed_is_deleted_not_stripped():
    """A row with only `calendar_uid` is calendar-managed all the same. Cancelled upstream, it
    must be deleted — stripping the stamp instead leaves an armed orphan no calendar can reach."""
    store = InMemoryTranscriptStore()
    mid = _legacy_row(store)

    result = await sync_user(store, USER, {"events": [], "cancelled_uids": []},
                             calendar_id="work", calendar_name="Work", legacy=True)

    assert result["counts"]["cancelled"] == 1
    assert [row["id"] for row in await store.list_meetings(USER)] == []
    assert mid not in store._meetings


async def test_second_calendar_never_claims_a_legacy_row():
    """Only the connection that inherited the singular feed may match a bare `calendar_uid`.
    Another calendar's sweep sees a row it never imported — and leaves it alone."""
    store = InMemoryTranscriptStore()
    mid = _legacy_row(store)

    result = await sync_user(store, USER, {"events": [], "cancelled_uids": []},
                             calendar_id="personal", calendar_name="Personal")

    assert result["counts"] == {"created": 0, "updated": 0, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    assert row["id"] == mid
    assert row["data"]["calendar_uid"] == "uid-1"
    assert row["data"]["auto_join"] is True


async def test_paused_calendar_disarms_the_rows_it_manages():
    """`enabled: false` reaches the sweep as a tombstone-shaped config, so the pass parses an
    empty feed and retires this connection's managed rows. Re-enabling re-imports next sweep."""
    from vexa_meeting_api.schedule.calendar_sync import run_user_sync

    store = InMemoryTranscriptStore()
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW),
                    calendar_id="work", calendar_name="Work")
    assert len(await store.list_meetings(USER)) == 1

    stamp = await run_user_sync(store, {
        "user_id": USER, "calendar_id": "work", "calendar_name": "Work",
        "bot_name": "Vexa", "deleted": False, "paused": True,
    })

    assert stamp["last_error"] is None
    assert stamp["counts"]["cancelled"] == 1
    assert await store.list_meetings(USER) == []


# ---- one row read per user per tick, shared across their calendars ------------------------

async def test_shared_rows_stay_current_across_a_users_calendars():
    """The sweep reads a user's rows ONCE and threads the list through every connection, so the
    second calendar must see the first one's insert — and share the row instead of duplicating."""
    store = InMemoryTranscriptStore()
    parsed = parse_ics(_ics(_event()), now=NOW)
    rows: list = await store.list_meetings(USER)

    first = await sync_user(store, USER, parsed, calendar_id="work", calendar_name="Work",
                            rows=rows)
    second = await sync_user(store, USER, parsed, calendar_id="personal",
                             calendar_name="Personal", rows=rows)

    assert first["counts"]["created"] == 1
    assert second["counts"] == {"created": 0, "updated": 1, "cancelled": 0}
    (row,) = await store.list_meetings(USER)
    assert [source["id"] for source in row["data"]["calendar_sources"]] == ["work", "personal"]
    assert [entry["id"] for entry in rows] == [row["id"]]


# ---- the auto-join retry storm --------------------------------

class _SharedStore(InMemoryTranscriptStore):
    """The transcript store, over rows the bot-spawn repo also understands.

    Production has ONE ``meetings`` table that calendar sync and the auto-join sweep both reach
    through different ports. The two in-memory fakes model that table twice, and the storm lives in
    the SEAM between them — so the reproduction below has to share one table, not two. The extra
    keys are the repo shape's (``id`` is the dict key in the store, a column in the repo)."""

    def seed_meeting(self, **kwargs) -> int:
        mid = super().seed_meeting(**kwargs)
        row = self._meetings[mid]
        row["id"] = mid
        row["platform_specific_id"] = row["native_meeting_id"]
        return mid


def _storm_rig():
    """(store, repo, runtime) over ONE row table — calendar sync writes it, the sweep dispatches
    off it, exactly as the two services do against one Postgres."""
    from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

    store = _SharedStore()
    repo = InMemoryMeetingRepo()
    repo._meetings = store._meetings   # one table, two ports
    repo._next_id = 10_000             # spawn-minted ids never collide with the store's
    return store, repo, FakeRuntimeClient()


async def _sweep(repo, runtime, at):
    from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick

    return await auto_join_tick(
        repo, runtime, now=at,
        token_secret="s", redis_url="redis://r", allow_uncapped=True,
    )


START = datetime(2026, 7, 8, 15, 0, 0, tzinfo=timezone.utc)   # the event's own start


async def test_failed_auto_join_does_not_restorm_through_a_recreated_row():
    """Spawn → the bot fails to join → re-sync the SAME feed → NO second dispatch inside the
    backoff, exactly ONE once it expires.

    What it prevents: a meeting's bot failed, calendar sync recreated the same UID as a new row
    seconds later, and the sweep dispatched again — one bot every ~2.5 minutes until the 600s grace closed. The terminal row dropped
    out of sync's UID index, so a sibling was created; the sibling was brand new, so it carried no
    backoff and was due on sight.
    """
    store, repo, runtime = _storm_rig()
    feed = _ics(_event(start="20260708T150000Z"))

    # 1. the feed imports and the sweep sends the bot
    await sync_user(store, USER, parse_ics(feed, now=START))
    assert (await _sweep(repo, runtime, START))["spawned"] == 1
    (first,) = await store.list_meetings(USER)
    assert first["status"] == "requested"
    assert first["data"]["auto_join_last_attempt"] == START.isoformat()

    # 2. the bot fails to JOIN — the row goes terminal with no spawn-side error on it
    store._meetings[first["id"]]["status"] = "failed"

    # 3. the next sync of the same feed recreates the occurrence (the terminal row is past)…
    failed_at = START + timedelta(seconds=10)
    result = await sync_user(store, USER, parse_ics(feed, now=failed_at))
    assert result["counts"]["created"] == 1
    fresh = next(r for r in await store.list_meetings(USER) if r["id"] != first["id"])
    assert fresh["status"] == "scheduled"
    # …carrying the spent attempt, and saying why it is not firing (P18 — never a silent hold)
    assert fresh["data"]["auto_join_last_attempt"] == START.isoformat()
    assert "backoff" in fresh["data"]["auto_join_error"]

    # 4. …and it does NOT re-dispatch inside the backoff — the storm, absent
    for delay in (10, 150, 299):
        counters = await _sweep(repo, runtime, START + timedelta(seconds=delay))
        assert counters["due"] == 0 and counters["spawned"] == 0, f"re-stormed at +{delay}s"
    assert len(runtime.specs) == 1

    # 5. one retry once the backoff expires (still inside the 600s grace)
    counters = await _sweep(repo, runtime, START + timedelta(seconds=301))
    assert counters == {"due": 1, "spawned": 1, "already": 0, "errors": 0,
                        "skipped_uncapped": 0, "skipped_live": 0, "stopped": 0, "blocked": 0}
    assert len(runtime.specs) == 2


async def test_recreated_row_carries_the_attempt_only_for_the_same_occurrence():
    """The suppression is OCCURRENCE-scoped, never UID-scoped: a weekly meeting whose bot failed
    today still sends one next week. Same UID, a start a week out → nothing owed, armed on sight."""
    store, _repo, _runtime = _storm_rig()
    weekly = _ics(_event(start="20260708T150000Z", rrule="FREQ=WEEKLY"))

    # today's occurrence was dispatched for and ended failed
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="failed", data={
            "calendar_uid": "uid-1", "auto_join": True,
            "scheduled_at": START.isoformat(),
            "auto_join_last_attempt": START.isoformat(),
        },
    )

    # sync two hours later — today's occurrence is out of the window, next week's is the event
    later = START + timedelta(hours=2)
    result = await sync_user(store, USER, parse_ics(weekly, now=later))

    assert result["counts"]["created"] == 1
    fresh = next(r for r in await store.list_meetings(USER) if r["status"] == "scheduled")
    assert fresh["data"]["scheduled_at"] == "2026-07-15T15:00:00+00:00"
    assert "auto_join_last_attempt" not in fresh["data"]   # a different occurrence owes nothing
    assert "auto_join_error" not in fresh["data"]


async def test_terminal_row_the_sweep_never_dispatched_for_owes_no_backoff():
    """Positive evidence only. A row that reached terminal WITHOUT an auto-join dispatch (a manual
    "Send bot now" whose bot could not get in) is not evidence of a spent attempt — the re-imported
    occurrence arms normally, with no backoff to wait out.

    The fixture is a FAILED row, not a completed one. A completed row is a served occurrence and is
    no longer recreated at all (``lifecycle.occurrence`` — an occurrence whose bot did the job never
    gets another), so it cannot carry this rule; the retry-eligible shape is the pre-active failure.
    """
    store, _repo, _runtime = _storm_rig()
    feed = _ics(_event(start="20260708T150000Z"))
    store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="failed", data={"calendar_uid": "uid-1", "auto_join": True,
                               "completion_reason": "join_failure",
                               "failure_stage": "joining",
                               "scheduled_at": START.isoformat()},
    )

    await sync_user(store, USER, parse_ics(feed, now=START + timedelta(seconds=10)))

    fresh = next(r for r in await store.list_meetings(USER) if r["status"] == "scheduled")
    assert "auto_join_last_attempt" not in fresh["data"]
    assert "auto_join_error" not in fresh["data"]


_ATTEMPT_KEYS = ("auto_join_error", "auto_join_last_attempt", "auto_join_next_retry")


async def test_a_failed_occurrence_does_not_mark_the_next_one():
    """The attempt stamps belong to the OCCURRENCE. The replacement row of a failed occurrence
    inherits them (``_spent_attempt``), but once that occurrence is over, sync moves the same row to
    the next one — and the stamps must not ride along, or next week's row looks broken.
    """
    store, repo, runtime = _storm_rig()
    weekly = _ics(_event(start="20260708T150000Z", rrule="FREQ=WEEKLY"))

    # 1. today's occurrence imports, the sweep sends the bot, the bot fails to join
    await sync_user(store, USER, parse_ics(weekly, now=START))
    assert (await _sweep(repo, runtime, START))["spawned"] == 1
    (first,) = await store.list_meetings(USER)
    store._meetings[first["id"]]["status"] = "failed"

    # 2. the replacement row of the SAME occurrence still inherits the spent attempt
    await sync_user(store, USER, parse_ics(weekly, now=START + timedelta(seconds=10)))
    fresh = next(r for r in await store.list_meetings(USER) if r["id"] != first["id"])
    assert fresh["data"]["auto_join_last_attempt"] == START.isoformat()
    assert "backoff" in fresh["data"]["auto_join_error"]

    # 3. today's occurrence is over — sync moves that row to next week's, without today's stamps
    result = await sync_user(store, USER, parse_ics(weekly, now=START + timedelta(hours=2)))
    assert result["counts"]["updated"] == 1
    moved = next(r for r in await store.list_meetings(USER) if r["id"] == fresh["id"])
    assert moved["data"]["scheduled_at"] == "2026-07-15T15:00:00+00:00"
    for key in _ATTEMPT_KEYS:
        assert key not in moved["data"], f"{key} rode along to the next occurrence"

    # 4. next week's occurrence dispatches as any armed row does
    counters = await _sweep(repo, runtime, START + timedelta(days=7))
    assert counters["due"] == 1 and counters["spawned"] == 1


async def test_a_nudged_start_keeps_the_attempt():
    """A start nudged inside ``OCCURRENCE_MATCH_S`` is the SAME occurrence: the attempt and its
    backoff are still owed. Past it, the row is another occurrence and the stamps go."""
    store, _repo, _runtime = _storm_rig()
    stamps = {
        "auto_join_error": "bot workload failed to start",
        "auto_join_last_attempt": START.isoformat(),
        "auto_join_next_retry": (START + timedelta(minutes=5)).isoformat(),
    }
    mid = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="scheduled", data={"calendar_uid": "uid-1", "auto_join": True,
                                  "scheduled_at": START.isoformat(), **stamps},
    )
    before = START - timedelta(hours=1)

    # 240s later — inside the 300s match, the same occurrence
    await sync_user(store, USER, parse_ics(_ics(_event(start="20260708T150400Z")), now=before))
    data = store._meetings[mid]["data"]
    assert data["scheduled_at"] == "2026-07-08T15:04:00+00:00"
    for key, value in stamps.items():
        assert data[key] == value

    # 30 minutes later — past the match, another occurrence
    await sync_user(store, USER, parse_ics(_ics(_event(start="20260708T153000Z")), now=before))
    data = store._meetings[mid]["data"]
    assert data["scheduled_at"] == "2026-07-08T15:30:00+00:00"
    for key in _ATTEMPT_KEYS:
        assert key not in data


async def test_adopting_a_plan_for_another_occurrence_drops_its_attempt():
    """Adoption writes ``scheduled_at`` too, so it follows the same rule as the by-UID path: the
    event's row from another calendar, stamped for another start, is adopted without those stamps."""
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="scheduled", data={"auto_join": True, "scheduled_at": START.isoformat(),
                                  "calendar_sources": [{"id": "home", "uid": "uid-1"}],
                                  "auto_join_error": "bot workload failed to start",
                                  "auto_join_last_attempt": START.isoformat()},
    )

    result = await sync_user(store, USER, parse_ics(_ics(_event(start="20260715T150000Z")),
                                                    now=START + timedelta(hours=2)), calendar_id="work")

    assert result["counts"]["updated"] == 1
    data = store._meetings[mid]["data"]
    assert data["calendar_uid"] == "uid-1"
    assert data["scheduled_at"] == "2026-07-15T15:00:00+00:00"
    for key in _ATTEMPT_KEYS:
        assert key not in data


# ---- a finished occurrence and its link ---------------------------------------------------

FINISHED = {"calendar_uid": "uid-1", "scheduled_at": "2026-07-08T15:00:00+00:00", "auto_join": True}


@pytest.mark.parametrize("by_hand", [True, False])
@pytest.mark.parametrize("status, ended", [
    ("completed", {}),
    ("failed", {"completion_reason": "stopped"}),
    ("failed", {"completion_reason": "join_failure", "auto_join": False, "auto_join_user_set": True}),
])
async def test_a_finished_occurrence_takes_over_no_other_plan_on_its_link(status, ended, by_hand):
    """One link, a finished call and a plan for another day: by hand, or another event of the calendar. Moved
    to the finished call, the plan would send a bot where the visit is over."""
    store, friday = InMemoryTranscriptStore(), "2026-07-10T09:00:00+00:00"
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status=status,
                       data={**FINISHED, **ended})
    plan = store.seed_meeting(
        user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status="scheduled",
        data={"scheduled_at": friday, "auto_join": True, **({} if by_hand else {"calendar_uid": "uid-2"})})
    feed = parse_ics(_ics(_event(), *([] if by_hand else [_event(uid="uid-2", start="20260710T090000Z")])), now=NOW)
    for _ in range(2):
        await sync_user(store, USER, feed)
        row = store._meetings[plan]
        assert (row["status"], row["data"]["scheduled_at"]) == ("scheduled", friday)
        assert row["data"].get("calendar_uid") == (None if by_hand else "uid-2")
        assert len(store._meetings) == 2


async def test_a_bot_sent_again_by_hand_belongs_to_the_finished_occurrence():
    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status="failed",
                       data={**FINISHED, "completion_reason": "stopped"})
    live = store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
                              status="active", data={})
    await sync_user(store, USER, parse_ics(_ics(_event()), now=NOW))
    assert store._meetings[live]["data"]["calendar_uid"] == "uid-1"
    assert len(store._meetings) == 2


@pytest.mark.parametrize("auto_join, user_set, planned", [
    (False, True, False),   # the person switched it off
    (True, True, True),     # the person switched it on
    (False, False, True),   # the calendar had it off: the new row follows the calendar
])
async def test_a_failed_run_does_not_bring_back_a_bot_the_person_switched_off(auto_join, user_set, planned):
    """A bot sent by hand on a switched-off meeting could not join. A new row would be armed by the calendar."""
    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", status="failed",
                       data={**FINISHED, "completion_reason": "join_failure",
                             "auto_join": auto_join, "auto_join_user_set": user_set})
    weekly = _ics(_event(start="20260701T150000Z", rrule="FREQ=WEEKLY"))
    result = await sync_user(store, USER, parse_ics(weekly, now=NOW))
    assert len(result["created"]) == planned
    # the week after is another occurrence
    await sync_user(store, USER, parse_ics(weekly, now=NOW + timedelta(hours=4)))
    (row,) = [row for row in await store.list_meetings(USER) if row["status"] == "scheduled"]
    assert (row["data"]["scheduled_at"], row["data"]["auto_join"]) == ("2026-07-15T15:00:00+00:00", True)


# ---- one event's snapshot is ONE event's -----------

def test_event_snapshot_holds_only_its_own_properties():
    """icalendar's ``property_items`` walks DESCENDANTS by default, so every event's stored
    snapshot embedded every OTHER event's UID/SUMMARY/DESCRIPTION/ATTENDEE/LOCATION — a
    cross-event disclosure inside one row, and O(N²) stored bytes. Measured live: four UIDs in
    one event's snapshot."""
    feed = _ics(
        _event(uid="uid-1", summary="Mine", location="https://meet.google.com/abc-defg-hij",
               description="my agenda"),
        _event(uid="uid-2", summary="Someone else's board review",
               location="https://meet.google.com/xyz-wxyz-abc", description="their agenda"),
        _event(uid="uid-3", summary="A third", location="https://meet.google.com/qqq-wwww-eee"),
    )
    events = parse_ics(feed, now=NOW)["events"]
    assert len(events) == 3

    for event in events:
        props = event["metadata"]["component"]["properties"]
        assert [entry["value"] for entry in props["UID"]] == [event["uid"]]
        assert len(props["SUMMARY"]) == 1
        assert len(props["LOCATION"]) == 1
    # and the calendar-level snapshot is the CALENDAR's properties, not every event's
    calendar = events[0]["metadata"]["calendar"]["properties"]
    assert set(calendar) == {"VERSION", "PRODID"}
    # nobody else's agenda rides in mine
    assert "their agenda" not in str(events[0]["metadata"])
    assert "Someone else's board review" not in str(events[0]["metadata"])
