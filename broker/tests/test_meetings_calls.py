"""Starting a bot, a call held in the service's own rooms, the two reads a recap needs, and the word for a deleted transcript.

`bot.start` takes what the packages declare and nothing more. `call.link` and `call.join` answer a link's secret and a seat's token:
they pass to the one who asked and are never stored. `recap.words` brings who
said what and why the call ended, `recap.still_there` the status alone. A 410 that says the transcript was deleted is refused
`gone`; any other 410 stays `provider_refused`, at which a calendar is read afresh. The calls are the reviewed ones, held here to
the pins the image ships; the service is an httpx MockTransport."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from vexa_broker.connections import catalog as cx
from test_declared_connection import Conns, KEY, PERSON, world  # noqa: F401  (a fixture)

CALLS = json.loads(Path(__file__).with_name("meetings-calls.json").read_text(encoding="utf-8"))
NAME = "vexa-meetings"
READ = "/transcripts/by-id/7"
DELETED = {"detail": {"error": "transcript_deleted", "meeting_id": 7, "message": "words of the service"}}


@pytest.fixture
def ask(world):  # noqa: F811
    """-> (send one of the two calls, the made-up service)"""
    send, core, up = world
    door, pin = send.door, cx.load_pins()[NAME]
    door.connections = Conns({"kind": "Connection", "name": NAME, "host": pin["host"], "auth": "person", "key_header": pin["key_header"],
                              "grant_days": 365, "calls": CALLS})
    grant = "44444444-4444-4444-8444-444444444449"
    core.add(grant, connection=NAME)
    door.keys.keep(grant, NAME, KEY, PERSON)
    return (lambda call, args: send(call=call, args=args, grant=grant, connection=NAME).json()), up


@pytest.mark.parametrize("call", sorted(CALLS))
def test_the_image_pins_the_call(call):
    assert cx.digest(CALLS[call]) == cx.load_pins()[NAME]["calls"][call]


@pytest.mark.parametrize("asked", [
    {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"},   # sent again from a list or a meeting's page
    {"platform": "zoom", "native_meeting_id": "81234567890", "passcode": "pass"},   # from a pasted link
    {"platform": "teams", "native_meeting_id": "9876543210987", "meeting_url": "https://teams.example.com/meet/9876543210987",
     "passcode": "pass", "teams_base_host": "teams.example.com"},
    {"platform": "vexa_call"},   # a call held in the service's own rooms
    dict.fromkeys(CALLS["bot.start"]["args"], "x"),   # everything the packages declare, at once
], ids=["again", "link", "teams", "room", "all"])
def test_a_bot_is_started_as_the_packages_ask(ask, asked):
    send, up = ask
    up.answers["/bots"] = (201, {"id": 7, "status": "requested"})
    assert send("bot.start", asked)["status"] == "ok"
    assert json.loads(up.requests[-1].content) == asked


def test_a_bot_is_not_started_with_an_undeclared_argument(ask):
    send, up = ask
    asked = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij", "chat_notice": "words"}
    assert send("bot.start", asked)["reason"] == "undeclared_argument" and not up.requests


ROOM = "call-0123456789ab"


def test_a_seat_in_a_room_is_answered_with_its_token_and_nothing_undeclared(ask):
    send, up = ask
    seat = {"room": ROOM, "url": "wss://calls.example.com", "token": "a-seat-token", "seat": "s1", "identity": "i1", "name": "Ann", "owner": True}
    up.answers["/calls/" + ROOM + "/join"] = (200, {**seat, "server_secret": "never"})
    got = send("call.join", {"room": ROOM, "name": "Ann", "transcribe": True})
    assert got["answer"] == seat
    assert json.loads(up.requests[-1].content) == {"name": "Ann", "transcribe": True}


def test_someone_is_removed_from_the_named_room_only(ask):
    send, up = ask
    up.answers["/calls/" + ROOM + "/participants/i2"] = (200, {"removed": True})
    assert send("call.remove", {"room": ROOM, "identity": "i2"})["answer"] == {"removed": True}
    assert (up.requests[-1].method, up.requests[-1].url.path) == ("DELETE", "/calls/" + ROOM + "/participants/i2")


def test_a_deleted_transcript_is_gone(ask, capsys):
    send, up = ask
    up.answers[READ] = (410, DELETED)
    got = send("transcript.by_id", {"meeting_id": 7})
    assert (got["status"], got["reason"]) == ("refused", "gone") and "answer" not in got
    assert "words of the service" not in json.dumps(got) + capsys.readouterr().out


@pytest.mark.parametrize("code,said", [
    (410, {"error": {"code": 410, "message": "Sync token is no longer valid, a full sync is required."}}), (410, {}), (410, []),
    (410, {"detail": "transcript_deleted"}), (410, {"detail": {"error": "another"}}), (401, DELETED)])
def test_every_other_refusal_keeps_its_word(ask, code, said):
    send, up = ask
    up.answers[READ] = (code, said)
    got = send("transcript.by_id", {"meeting_id": 7})
    assert (got["status"], got["reason"]) == ("refused", "provider_refused")


def test_who_may_not_is_told_so(ask):
    send, up = ask
    up.answers[READ] = (403, DELETED)
    got = send("transcript.by_id", {"meeting_id": 7})
    assert (got["status"], got["reason"]) == ("refused", "provider_not_allowed")


CALL = {"id": 7, "status": "completed", "start_time": "2026-01-05T10:00:00Z", "end_time": "2026-01-05T10:30:00Z",
        "segments": [{"speaker": "Ann", "text": "the plan is a green door", "start": 0, "absolute_start_time": "2026-01-05T10:00:01Z"}],
        "data": {"name": "Weekly", "participants": ["Ann"], "reason": "chat_stop:stop", "chat_leave_out_words": ["no recap"],
                 "status_transition": [{"from": "requested", "to": "joining"}, {"to": "completed", "reason": "chat_stop:stop"}]}}


def test_the_words_for_a_recap_come_with_nothing_else_of_the_call(ask):
    send, up = ask
    up.answers[READ] = (200, CALL)
    assert send("recap.words", {"meeting_id": 7})["answer"] == {
        "status": "completed", "start_time": "2026-01-05T10:00:00Z", "segments": [{"speaker": "Ann", "text": "the plan is a green door"}],
        "data": {"reason": "chat_stop:stop", "status_transition": [{}, {"reason": "chat_stop:stop"}], "chat_leave_out_words": ["no recap"]}}


@pytest.mark.parametrize("call", ["recap.words", "recap.still_there"])
def test_a_deleted_call_is_gone_for_a_recap(ask, call):
    send, up = ask
    up.answers[READ] = (410, DELETED)
    assert send(call, {"meeting_id": 7})["reason"] == "gone"
