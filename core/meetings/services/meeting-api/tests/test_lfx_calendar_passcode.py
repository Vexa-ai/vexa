"""Gap #10: a calendar invite whose only link is LFX gets a bot, with the Zoom passcode from the invite.

Zenith SIG, 10 Dec 2026: the invite's only link was
``https://zoom-lfx.platform.linuxfoundation.org/meeting/<id>?password=<uuid>``, no bot came, and the
founder pasted the zoom.us link by hand. The ``password=<uuid>`` is an LFX token, not the Zoom passcode
(#2099), so meeting-api refuses an LFX link without a separate passcode. The passcode IS in the
invite's description ("Meeting Passcode: …" and the one-tap dial string). These tests hold:

  * the LFX link is read as Zoom with the meeting id from ``/meeting/<digits>``;
  * the passcode is read from real-shaped invite text, and the LFX token never is;
  * calendar sync stores it, the API never echoes it, and the sweep hands it to the bot;
  * with no passcode anywhere, the row shows ``join_warning: passcode_missing`` ahead of time and the
    bot is STILL sent (whether the room needs one is unproven; the bot fails fast if Zoom asks);
  * the passcode is read only where the link cannot carry it (LFX, or Zoom without ``pwd``);
  * a labelled value with no digit ("Password: see below") is not a passcode;
  * "Send bot now" on such a row uses the stored passcode.

Every id, token and passcode below is invented; only the SHAPE is LFX's (the repo is public: never
put a real invite's values here).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from meeting_api.bot_spawn.auto_join import auto_join_tick, due_rows
from meeting_api.bot_spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from meeting_api.calendar_sync import parse_ics, sync_user
from meeting_api.collector.fakes import InMemoryTranscriptStore
from meeting_api.collector.meeting_link import find_meeting_link, parse_meeting_url
from meeting_api.collector.projection import project_list_data, project_response_data
from meeting_api.collector.zoom_passcode import (
    PASSCODE_MISSING,
    find_zoom_passcode,
    is_lfx_link,
    join_warning,
    link_needs_passcode_from_text,
)

USER = 7
NATIVE = "96088138284"
TOKEN = "0f6c1d2e-1111-2222-3333-444455556666"
PASSCODE = "482913"
LFX = f"https://zoom-lfx.platform.linuxfoundation.org/meeting/{NATIVE}?password={TOKEN}"
START = datetime(2026, 12, 10, 15, 0, 0, tzinfo=timezone.utc)

#: The description LFX writes into its invites (shape copied from the Zenith SIG invite, values
#: replaced). It carries the passcode twice: a labelled line and the one-tap dial strings.
LFX_DESCRIPTION = f"""
You have been invited to a recurring meeting for Zenith

Zenith - Emerging Technologies SIG bi-weekly meeting

Ways to join meeting:

1. Join from PC, Mac, iPad, or Android

{LFX}

2. Join via audio

One tap mobile:
US (iOS): +12532158782,,{NATIVE}#,,,,*{PASSCODE}# or +13462487799,,{NATIVE}#,,,,*{PASSCODE}#
US (Android): +12532158782;{NATIVE}#;{PASSCODE}# or +13462487799;{NATIVE}#;{PASSCODE}#

Or dial:
US: +1 253 215 8782 or +1 346 248 7799 or 877 369 0926 (Toll Free)

Meeting ID: {NATIVE}

Meeting Passcode: {PASSCODE}


International numbers: https://zoom.us/u/aExampleXYZ
"""


def _ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _feed(description: str | None = LFX_DESCRIPTION, location: str = LFX, uid: str = "lfx-1") -> str:
    lines = ["BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//EN\r\n",
             f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261201T000000Z\r\nDTSTART:20261210T150000Z\r\n"
             "SUMMARY:Zenith - Emerging Technologies SIG\r\n",
             f"LOCATION:{location}\r\n"]
    if description is not None:
        lines.append(f"DESCRIPTION:{_ics_text(description)}\r\n")
    lines.append("END:VEVENT\r\nEND:VCALENDAR\r\n")
    return "".join(lines)


# ---- the link ---------------------------------------------------------------------------------

def test_the_lfx_link_is_zoom_with_the_meeting_id_from_its_path():
    assert parse_meeting_url(LFX) == ("zoom", NATIVE)
    assert find_meeting_link(f"Join: {LFX}") == ("zoom", NATIVE, LFX)
    # the calendar scan (generic_hosts=False) still claims it, without the token too
    bare = f"https://zoom-lfx.platform.linuxfoundation.org/meeting/{NATIVE}"
    assert find_meeting_link(bare) == ("zoom", NATIVE, bare)
    assert is_lfx_link(LFX) and not is_lfx_link(f"https://zoom.us/j/{NATIVE}")


# ---- the passcode in the invite's text ----------------------------------------------------------

def test_the_passcode_is_read_from_the_lfx_invite_text():
    assert find_zoom_passcode(LFX_DESCRIPTION, NATIVE) == PASSCODE


def test_the_lfx_token_is_never_read_as_the_passcode():
    assert find_zoom_passcode(LFX, NATIVE) is None
    assert find_zoom_passcode(f"Join from PC: {LFX}\nMeeting ID: {NATIVE}", NATIVE) is None
    # a "Password:" label in front of the 36-char token is not cut down to 10 characters
    assert find_zoom_passcode(f"Password: {TOKEN}", NATIVE) is None


@pytest.mark.parametrize("text,expected", [
    ("Meeting Passcode: 000111", "000111"),
    ("Passcode: aB3@x_9", "aB3@x_9"),
    ("Password: see below. Passcode: 778899", "778899"),
    ("Password: 112233.", "112233"),
    ("Meeting ID: 960 8813 8284   Passcode: 556677", "556677"),
    ("Meeting Passcode: <b>334455</b><br>", "334455"),            # Google's HTML descriptions
    ("Meeting Passcode:&nbsp;667788", "667788"),
])
def test_labelled_passcodes(text, expected):
    assert find_zoom_passcode(text, NATIVE) == expected


def test_the_one_tap_dial_string_gives_the_passcode_when_there_is_no_label():
    assert find_zoom_passcode(f"US (iOS): +12532158782,,{NATIVE}#,,,,*{PASSCODE}#", NATIVE) == PASSCODE
    assert find_zoom_passcode(f"US (Android): +12532158782;{NATIVE}#;{PASSCODE}#", NATIVE) == PASSCODE


def test_another_meetings_dial_string_is_not_this_meetings_passcode():
    assert find_zoom_passcode("+12532158782,,11122233344#,,,,*999999#", NATIVE) is None


def test_no_passcode_anywhere():
    assert find_zoom_passcode("", NATIVE) is None
    assert find_zoom_passcode("Bi-weekly SIG call. Agenda in the doc.", NATIVE) is None


# ---- calendar sync → row → sweep ------------------------------------------------------------------

class _SharedStore(InMemoryTranscriptStore):
    """One meetings table for calendar sync (store port) and the sweep (repo port), as in prod."""

    def seed_meeting(self, **kwargs) -> int:
        mid = super().seed_meeting(**kwargs)
        row = self._meetings[mid]
        row["id"] = mid
        row["platform_specific_id"] = row["native_meeting_id"]
        return mid


def _rig():
    store = _SharedStore()
    repo = InMemoryMeetingRepo()
    repo._meetings = store._meetings
    repo._next_id = 10_000
    return store, repo, FakeRuntimeClient()


async def _sweep(repo, runtime, at=START):
    return await auto_join_tick(
        repo, runtime, transcribe_gate=lambda: None, now=at,
        token_secret="s", redis_url="redis://r", allow_uncapped=True,
    )


def test_parse_ics_carries_the_invite_passcode():
    (ev,) = parse_ics(_feed(), now=START - timedelta(hours=1))["events"]
    assert (ev["platform"], ev["native_meeting_id"], ev["meeting_url"]) == ("zoom", NATIVE, LFX)
    assert ev["passcode"] == PASSCODE


def test_parse_ics_without_a_passcode_says_none():
    (ev,) = parse_ics(_feed(description=None), now=START - timedelta(hours=1))["events"]
    assert ev["platform"] == "zoom" and ev["passcode"] is None


async def test_an_lfx_only_invite_gets_its_bot_with_the_passcode_from_the_invite():
    store, repo, runtime = _rig()
    await sync_user(store, USER, parse_ics(_feed(), now=START - timedelta(hours=1)))
    (row,) = await store.list_meetings(USER)
    assert row["data"]["join_passcode"] == PASSCODE
    assert join_warning(row["data"]) is None

    # the API never echoes the passcode, and says nothing is blocking
    for projected in (project_response_data(row["data"], viewer_is_owner=True),
                      project_list_data(row["data"], viewer_is_owner=True)):
        assert "join_passcode" not in projected and PASSCODE not in json.dumps(projected)
        assert "join_warning" not in projected

    # on time: due inside the lead window, spawned with the passcode
    counters = await _sweep(repo, runtime, START - timedelta(seconds=60))
    assert counters["spawned"] == 1, counters
    (spec,) = runtime.specs
    assert PASSCODE in json.dumps(spec)
    assert TOKEN not in json.dumps(spec).replace(LFX, "")  # the token rides only inside the link


async def test_no_passcode_shows_a_warning_ahead_of_time_and_still_sends_the_bot():
    store, repo, runtime = _rig()
    await sync_user(store, USER, parse_ics(_feed(description="SIG call"), now=START - timedelta(days=1)))
    (row,) = await store.list_meetings(USER)

    # the warning is there the moment the event imports, a day before the meeting
    assert join_warning(row["data"]) == PASSCODE_MISSING
    assert project_response_data(row["data"], viewer_is_owner=False)["join_warning"] == PASSCODE_MISSING
    assert project_list_data(row["data"], viewer_is_owner=False)["join_warning"] == PASSCODE_MISSING

    # at start the bot is still sent: no passcode is not a refusal (the join module fails fast,
    # `passcode_required`, only if Zoom's page asks for one), and the LFX token is not the passcode
    assert due_rows([row], now=START) == [row]
    counters = await _sweep(repo, runtime, START)
    assert counters["spawned"] == 1 and counters["errors"] == 0, counters
    (spec,) = runtime.specs
    assert f'"passcode": "{TOKEN}"' not in json.dumps(spec)


async def test_a_passcode_added_to_the_invite_later_unblocks_the_row():
    store, repo, runtime = _rig()
    await sync_user(store, USER, parse_ics(_feed(description="SIG call"), now=START - timedelta(days=1)))
    await sync_user(store, USER, parse_ics(_feed(), now=START - timedelta(hours=1)))
    (row,) = await store.list_meetings(USER)
    assert row["data"]["join_passcode"] == PASSCODE
    assert join_warning(row["data"]) is None
    assert (await _sweep(repo, runtime, START))["spawned"] == 1


async def test_a_feed_that_drops_the_passcode_keeps_the_one_the_row_has():
    store, _, _ = _rig()
    await sync_user(store, USER, parse_ics(_feed(), now=START - timedelta(days=1)))
    await sync_user(store, USER, parse_ics(_feed(description="SIG call"), now=START - timedelta(hours=1)))
    (row,) = await store.list_meetings(USER)
    assert row["data"]["join_passcode"] == PASSCODE


async def test_send_bot_now_on_an_lfx_row_uses_the_stored_passcode():
    """The page's "Send bot now" sends the row's LFX link without a passcode (the API never showed
    it one). request_bot reads it back from the planned row it is claiming."""
    from meeting_api.bot_spawn.service import request_bot

    store, repo, runtime = _rig()
    await sync_user(store, USER, parse_ics(_feed(), now=START - timedelta(hours=1)))
    await request_bot(repo, runtime, user_id=USER, platform="zoom", native_meeting_id=NATIVE,
                      meeting_url=LFX, token_secret="s", redis_url="redis://r")
    (spec,) = runtime.specs
    assert PASSCODE in json.dumps(spec)


# ---- scope and strictness (review of #2105) ---------------------------------------------------------

def test_the_text_supplies_the_passcode_only_where_the_link_cannot():
    assert link_needs_passcode_from_text(LFX)
    assert link_needs_passcode_from_text(f"https://zoom.us/j/{NATIVE}")
    assert not link_needs_passcode_from_text(f"https://us06web.zoom.us/j/{NATIVE}?pwd=AbCdEf123")


def test_a_zoom_us_invite_with_pwd_does_not_pick_up_a_password_line():
    link = f"https://us06web.zoom.us/j/{NATIVE}?pwd=AbCdEf123"
    description = f"Join: {link}\nGuest wifi Password: 445566"
    (ev,) = parse_ics(_feed(description=description, location=link), now=START - timedelta(hours=1))["events"]
    assert ev["passcode"] is None


@pytest.mark.parametrize("text", ["Password: see below", "Passcode: TBD", "Meeting Passcode: none"])
def test_a_labelled_value_without_a_digit_is_not_a_passcode(text):
    assert find_zoom_passcode(text, NATIVE) is None


def test_a_wordy_label_falls_through_to_the_dial_string():
    text = f"Password: see below\nUS (iOS): +12532158782,,{NATIVE}#,,,,*{PASSCODE}#"
    assert find_zoom_passcode(text, NATIVE) == PASSCODE


def test_a_row_moved_to_a_zoom_us_link_has_no_warning():
    data = {"constructed_meeting_url": f"https://zoom.us/j/{NATIVE}?pwd=abc"}
    assert join_warning(data) is None
