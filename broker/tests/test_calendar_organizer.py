"""The organizer's address of a calendar event: which call keeps it, and where it then stands.

`calendar.events` of the google-calendar Connection keeps `items.organizer.email`, so that a mapping can compare the organizer's mail
domain with the person's. The address leaves the broker in that call's signed answer alone. The broker keeps an answer for a day,
encrypted, so that a repeat of the same request reads the same; the address is in no log line and in no row of the metadata database.
The Connection is the reviewed one, held here to the pins the image ships; the service is an httpx MockTransport."""
from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

import pytest

from vexa_broker.connections import catalog as cx
from test_credential_account import Conns, world  # noqa: F401  (a fixture)
from test_declared_connection import AUTO, GRANT, PERSON

ORGANIZER = "organizer.person@company.example.test"
ORGANIZER_NAME = "Organizer Person"
CREATOR = "creator.person@company.example.test"
EVENTS = "/calendar/v3/calendars/primary/events"


def reviewed() -> dict:
    """the google-calendar Connection the image pins, as its declaration stands in the brain"""
    return json.loads(Path(__file__).with_name("google-calendar.connection.json").read_text(encoding="utf-8"))


def test_the_image_pins_this_connection_and_each_of_its_calls():
    body, pin = reviewed(), cx.load_pins()["google-calendar"]
    assert cx.fits(body) == "" and cx.body_pinned(body, cx.load_pins())
    assert {c: cx.digest(d) for c, d in body["calls"].items()} == pin["calls"]


def test_only_the_events_call_keeps_the_organizers_address_and_nothing_more_of_the_organizer():
    kept = {c: [p for p in d.get("keep", []) if "organizer" in p or "creator" in p] for c, d in reviewed()["calls"].items()}
    assert kept == {"calendar.events": ["items.organizer.self", "items.organizer.email", "items.creator.self"], "calendar.list": [],
                    "calendar.primary": [], "calendar.watch": [], "calendar.unwatch": []}


@pytest.mark.parametrize("field", ["items.organizer", "items.organizer.displayName", "items.creator.email", "items.attendees"])
def test_a_wider_events_call_does_not_run(field):
    body = reviewed()
    body["calls"]["calendar.events"]["keep"].append(field)
    assert cx.call_pinned(body, "calendar.events", cx.load_pins()) == "call_unpinned"
    assert not cx.body_pinned(body, cx.load_pins())


def test_the_address_is_in_the_answer_and_in_no_log_line_or_metadata_row(world, broker, caplog, capsys):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    world.door.connections = Conns(reviewed())
    world.core.add(GRANT, connection="google-calendar", state="active")
    account = world.account()
    broker.sql("UPDATE connections SET provider='google_calendar' WHERE id=?", (account,))
    world.up.answers[EVENTS] = (200, {"items": [{
        "id": "e1", "organizer": {"email": ORGANIZER, "displayName": ORGANIZER_NAME}, "creator": {"email": CREATOR}}]})
    rid = str(uuid.uuid4())
    req = {"v": 1, "request_id": rid, "connection": "google-calendar", "call": "calendar.events", "as": PERSON, "grant": GRANT,
           "run_as": None, "cause": {"automation": AUTO}, "args": {"resource": "primary", "account": account}}
    first = world.door._answer(req, rid, "f")
    assert first["status"] == "ok", first
    assert first["answer"]["items"][0]["organizer"] == {"email": ORGANIZER}
    assert ORGANIZER_NAME not in json.dumps(first) and CREATOR not in json.dumps(first)
    sent = len(world.up.requests)
    assert world.door._answer(req, rid, "f") == first and len(world.up.requests) == sent        # the kept answer, nothing sent again

    world.up.answers[EVENTS] = (500, {"error": {"message": "event of " + ORGANIZER}})
    failed = world.door._answer(req, str(uuid.uuid4()), "g")
    assert failed["status"] != "ok" and ORGANIZER not in json.dumps(failed)

    lines = capsys.readouterr().out + caplog.text
    assert "request_answered" in lines and "calendar.events" in lines
    assert ORGANIZER not in lines and "company.example.test" not in lines
    tables = [r["name"] for r in broker.sql("SELECT name FROM sqlite_master WHERE type='table'", rows=True)]
    rows = json.dumps([broker.sql('SELECT * FROM "%s"' % t, rows=True) for t in tables], default=str)
    assert "audit" in tables and ORGANIZER not in rows

    world.door.kept.drop_grant(GRANT)                       # a revoked Grant takes the kept answer with it
    assert world.door.kept.get(rid, "f") is None
