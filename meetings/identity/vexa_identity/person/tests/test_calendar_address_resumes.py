"""PUT /user/calendar with a new address connects a paused calendar, and nothing else unpauses it.

The singular door shows ``ics_url_set`` and knows no pause, so a new address saved onto the person's
calendar must reach meeting-api's calendar sync as a live connection, not as a paused one whose
meetings are never joined. Re-sending the same address, or saving while another calendar is active,
lifts no pause.

Offline: the DB session and the caller are stubbed, so no Postgres and no docker.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_identity import db as app_db
from vexa_identity.app import create_app
from vexa_identity.callers import person_key
from vexa_identity.person.calendars import internal_connections
from vexa_identity.schema.models import User

OLD = "https://calendar.google.com/calendar/ical/a/private-old0000/basic.ics"
NEW = "https://calendar.google.com/calendar/ical/a/private-new1111/basic.ics"


class _Session:
    def add(self, obj):
        pass

    async def commit(self):
        pass

    async def refresh(self, obj):
        pass


@pytest.fixture()
def person():
    return User(id=7, data={"calendar_connections": [{
        "id": "c1", "name": "Calendar", "ics_url": OLD, "auto_join": True,
        "bot_name": "Vexa", "enabled": False,
    }]})


@pytest.fixture()
def client(monkeypatch, person):
    monkeypatch.setenv("ADMIN_API_TOKEN", "admin-token-for-the-calendar-test")
    app = create_app()

    async def _db():
        yield _Session()

    async def _me():
        return person

    app.dependency_overrides[app_db.get_db] = _db
    app.dependency_overrides[person_key.get_current_user] = _me
    app.dependency_overrides[person_key.get_current_user_for_update] = _me
    with TestClient(app) as c:
        yield c


def test_a_new_address_on_a_paused_calendar_reaches_the_sync_as_live(client, person):
    r = client.put("/user/calendar", json={"ics_url": NEW})
    assert r.status_code == 200, r.text
    assert r.json()["ics_url_set"] is True
    [entry] = internal_connections(person.data, person.id)
    assert "paused" not in entry
    assert entry["ics_url"] == NEW


def test_the_same_address_sent_again_keeps_the_pause(client, person):
    r = client.put("/user/calendar", json={"ics_url": OLD, "auto_join_block": ["gated.example"]})
    assert r.status_code == 200, r.text
    [entry] = internal_connections(person.data, person.id)
    assert entry.get("paused") is True


def test_a_paused_calendar_stays_paused_while_another_is_active(client, person):
    person.data["calendar_connections"].append({
        "id": "c2", "name": "Work", "ics_url": NEW, "auto_join": True, "bot_name": "Vexa", "enabled": True})
    r = client.put("/user/calendar", json={"ics_url": NEW})
    assert r.status_code == 200, r.text
    first = next(e for e in internal_connections(person.data, person.id) if e["calendar_id"] == "c1")
    assert first.get("paused") is True
