"""A stored credential carries its owner inside the encrypted value, and every read checks it.

The owner column in metadata.sqlite is plaintext on the state volume. Changing it must not hand a
connection's credential to anybody else: the sealed owner decides, and a mismatch is refused before
any credential is used. Records written before owners were sealed are sealed once, to the owner the
metadata names at that moment.
"""
import sqlite3
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi import HTTPException

from conftest import OWNER

from credential_broker import providers
from credential_broker.broker import Broker

OTHER = "someone-else"


def _saved_calendar(signed, connection):
    """A calendar connection whose credential the Google callback stored (the custom-secret route
    that these tests once used was deleted on R21)."""
    cid = connection("acme_cal", "Calendar")
    url = signed("human", "POST", f"/api/connections/{cid}/authorize").json()["authorize_url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    token = {"access_token": "fixture-secret", "refresh_token": "r", "expires_at": 99999999999, "scope": ""}
    with patch.object(providers, "tokens", return_value=token):
        r = signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": state, "code": "c"}))
    assert r.json()["status"] == "connected", r.text
    return cid


def test_every_record_written_for_a_connection_names_its_owner(signed, connection, store):
    cid = _saved_calendar(signed, connection)
    assert store.rows[cid][-1]["owner"] == OWNER


def test_a_connection_reassigned_in_the_metadata_does_not_hand_over_its_credential(signed, connection, broker):
    cid = _saved_calendar(signed, connection)
    broker.sql("UPDATE connections SET actor=? WHERE id=?", (OTHER, cid))
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    with pytest.raises(HTTPException) as e:
        broker.must_get(cid, row["version"], owner=row["actor"])
    assert e.value.status_code == 503


def test_the_owner_still_uses_the_credential(signed, connection, broker):
    cid = _saved_calendar(signed, connection)
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    assert broker.must_get(cid, row["version"], owner=OWNER)["value"]["access_token"] == "fixture-secret"


def _legacy_state(broker, store):
    """Metadata and records as a broker that predates sealed owners left them."""
    rows = [("live", OWNER, "ready", 1, 1), ("gone", OWNER, "deleted", 1, 1), ("off", OWNER, "disconnected", 1, 1)]
    for cid, actor, status, version, app in rows:
        broker.sql("INSERT INTO connections(id,actor,session,label,status,version,created,oauth_app_version)"
                   " VALUES (?,?,?,?,?,?,?,?)", (cid, actor, "s", "L", status, version, 0, app))
        store.put(cid, {"value": {"access_token": "T-" + cid}})
        store.put("oauth-app-" + cid, {"value": {"client_id": "c", "client_secret": "S-" + cid}})
    try:
        broker.sql("DELETE FROM broker_meta")
    except sqlite3.OperationalError:
        pass                                          # a broker from before has no such table


def test_records_from_before_are_sealed_once_to_the_metadata_owner(settings, store, broker):
    _legacy_state(broker, store)
    after = Broker(settings, store)                   # the upgraded broker starts on that state
    live = after.sql("SELECT version, oauth_app_version FROM connections WHERE id='live'", one=True)
    assert store.rows["live"][live["version"] - 1] == {"value": {"access_token": "T-live"}, "owner": OWNER}
    assert store.rows["oauth-app-live"][live["oauth_app_version"] - 1]["owner"] == OWNER
    # A deleted connection keeps nothing; a disconnected one keeps only its application.
    assert "gone" not in store.rows and "oauth-app-gone" not in store.rows
    assert "off" not in store.rows and "oauth-app-off" in store.rows
    # Once: a second start rewrites nothing.
    puts = len([c for c in store.calls if c[0] == "put"])
    Broker(settings, store)
    assert len([c for c in store.calls if c[0] == "put"]) == puts


def test_a_record_without_an_owner_is_refused_once_owners_are_sealed(connection, ready, store, broker):
    cid = connection("acme_cal", "Calendar")
    store.put(cid, {"value": {"access_token": "x", "expires_at": 0, "scope": ""}})
    ready(cid)
    broker.seal_owners()
    with pytest.raises(HTTPException) as e:
        broker.must_get(cid, 1, owner=OWNER)
    assert e.value.status_code == 503
