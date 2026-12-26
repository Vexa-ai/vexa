"""A call to a provider holds only its own connection's lock: while Google is slow on one
connection, meeting-api's bot-account reads and the other connections still answer, and one
connection's token is still refreshed once."""
import base64
import threading
import time
import uuid
import zlib
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from vexa_broker.own_caller import providers
from conftest import OWNER

BOTS = "/api/internal/bot-account"
ACCOUNT = "a" * 32
FILES = [{"path": "Default/Cookies", "data": base64.b64encode(b"fixture-profile").decode()}]
FRESH = {"access_token": "TOKEN", "expires_at": time.time() + 500,
         "scope": f"{providers.DRAFT_SCOPE} {providers.READ_SCOPE} {providers.CALENDAR_WRITE_SCOPE}"}
EXPIRED = {**FRESH, "expires_at": time.time() - 10, "refresh_token": "REFRESH"}
EVENT = {"request_id": "fixture-event-lock", "action": "calendar.event.create", "title": "Review",
         "start": {"date_time": "2026-10-20T10:00:00", "time_zone": "Europe/Lisbon"},
         "end": {"date_time": "2026-10-20T10:30:00", "time_zone": "Europe/Lisbon"}}
DRAFT = {"request_id": "fixture-draft-lock", "recipient": "test@example.test", "subject": "s", "body": "b"}


def _ready(connection, ready, store, provider, value):
    cid = connection(provider)
    store.put(cid, {"owner": OWNER, "value": value})
    ready(cid)
    return cid


def _draft(signed, connection, ready, store):
    cid = _ready(connection, ready, store, "google_email", FRESH)
    return "create_gmail_draft", lambda: signed("agent", "POST", f"/api/connections/{cid}/draft", DRAFT)


def _calendar(signed, connection, ready, store):
    cid = _ready(connection, ready, store, "google_calendar", FRESH)
    return "write_calendar_event", lambda: signed("agent", "POST", f"/api/connections/{cid}/calendar-event", EVENT)


def _read_refresh(signed, connection, ready, store):
    cid = _ready(connection, ready, store, "google_email", EXPIRED)
    return "refresh", lambda: signed("agent", "POST", f"/api/connections/{cid}/read", {"action": "gmail.search"})


def _sensor_refresh(signed, connection, ready, store):
    _ready(connection, ready, store, "google_calendar", EXPIRED)
    assert signed("agent", "POST", "/api/sensor-grants", {}, actor=OWNER).status_code == 200
    return "refresh", lambda: signed("sensors", "POST", "/api/internal/sensor/calendar-changes",
                                     {"owner": OWNER, "cursor": "c"}, actor=OWNER)


def _consent(signed, connection, ready, store):
    cid = connection("google_email")
    url = signed("human", "POST", f"/api/connections/{cid}/authorize").json()["authorize_url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    return "tokens", lambda: signed("human", "GET", "/api/auth/callback/google?" + urlencode({"state": state, "code": "c"}))


ANSWERS = {
    "create_gmail_draft": {"draft_id": "d", "message_id": None, "status": "draft_created", "sent": False},
    "write_calendar_event": {"status": "event_created", "event_id": "e", "calendar_id": "primary",
                             "html_link": "", "meet_link": "", "notified": False},
    "refresh": {**FRESH, "expires_at": time.time() + 500},
    "tokens": {**FRESH, "refresh_token": "REFRESH"},
}


@pytest.mark.parametrize("slow", [_draft, _calendar, _read_refresh, _sensor_refresh, _consent],
                         ids=["draft", "calendar", "read-refresh", "sensor-refresh", "consent"])
def test_a_slow_provider_does_not_hold_up_bot_accounts(signed, connection, ready, store, slow):
    assert signed("bots", "POST", BOTS, {"action": "put", "id": ACCOUNT, "files": FILES, "account": {
        "owner": "user:42", "platform": "google", "display_name": "Notetaker", "created_by": "user:42"}},
        actor="meeting-api").status_code == 200
    name, call = slow(signed, connection, ready, store)
    entered, release = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(10)
        return dict(ANSWERS[name])

    answers = {}

    def run(key, fn):
        answers[key] = fn()

    with patch.object(providers, name, side_effect=blocked), \
            patch.object(providers, "account_email", return_value=""), \
            patch.object(providers, "calendar_changes", return_value={"items": [], "cursor": "n", "resync_required": False}), \
            patch.object(providers, "read_account", return_value={"items": []}):
        slow_call = threading.Thread(target=run, args=("slow", call))
        slow_call.start()
        try:
            assert entered.wait(5), "the provider call was not reached"
            bot = threading.Thread(target=run, args=("bot", lambda: signed(
                "bots", "POST", BOTS, {"action": "get", "id": ACCOUNT}, actor="meeting-api")))
            bot.start()
            bot.join(1.0)
            answered = not bot.is_alive()
        finally:
            release.set()
            slow_call.join(10)
        bot.join(10)
    assert answered, "a bot-account read waited for the provider"
    assert answers["bot"].status_code == 200 and answers["bot"].json()["files"] == FILES
    assert answers["slow"].status_code == 200, answers["slow"].text


def test_a_request_id_taken_on_another_connection_is_refused_not_a_server_error(signed, connection, ready, store, broker):
    first = _ready(connection, ready, store, "google_email", FRESH)
    second = _ready(connection, ready, store, "google_email", FRESH)
    # The other connection's call claimed this id between this call's check and its claim.
    broker.sql("INSERT INTO draft_requests VALUES (?,?,?,?,?)", (DRAFT["request_id"], OWNER, first, "f", ""))
    real = broker.sql

    def unseen(statement, args=(), **kw):
        if statement.startswith("SELECT * FROM draft_requests"):
            return None
        return real(statement, args, **kw)

    with patch.object(broker, "sql", side_effect=unseen), \
            patch.object(providers, "create_gmail_draft") as create:
        r = signed("agent", "POST", f"/api/connections/{second}/draft", DRAFT)
    assert r.status_code == 409 and r.json()["detail"] == "Request ID already used"
    create.assert_not_called()


def test_a_slow_provider_does_not_hold_up_another_connection(signed, connection, ready, store, broker):
    slow = _ready(connection, ready, store, "google_email", FRESH)
    # Any other id must not share the slow one's lock; this one also shares its crc32 bucket of 64, so a lock
    # kept per bucket rather than per id would fail here.
    other = next(c for c in (uuid.uuid4().hex for _ in range(100000))
                 if zlib.crc32(c.encode()) % 64 == zlib.crc32(slow.encode()) % 64)
    broker.sql("UPDATE connections SET id=? WHERE id=?", (other, _ready(connection, ready, store, "google_email", FRESH)))
    store.put(other, {"owner": OWNER, "value": FRESH})
    entered, release = threading.Event(), threading.Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(10)
        return dict(ANSWERS["create_gmail_draft"])

    answers = {}

    def run(key, fn):
        answers[key] = fn()

    with patch.object(providers, "create_gmail_draft", side_effect=blocked), \
            patch.object(providers, "read_account", return_value={"items": []}):
        draft = threading.Thread(target=run, args=("slow", lambda: signed(
            "agent", "POST", f"/api/connections/{slow}/draft", DRAFT)))
        draft.start()
        try:
            assert entered.wait(5), "the provider call was not reached"
            read = threading.Thread(target=run, args=("other", lambda: signed(
                "agent", "POST", f"/api/connections/{other}/read", {"action": "gmail.search"})))
            read.start()
            read.join(1.0)
            answered = not read.is_alive()
        finally:
            release.set()
            draft.join(10)
        read.join(10)
    assert answered, "a read of another connection waited for the provider"
    assert answers["other"].status_code == 200 and answers["slow"].status_code == 200


def test_one_connections_token_is_refreshed_once_by_reads_at_the_same_time(signed, connection, ready, store):
    cid = _ready(connection, ready, store, "google_email", EXPIRED)
    calls = []

    def refresh(*args, **kwargs):
        calls.append(1)
        time.sleep(0.3)
        return dict(ANSWERS["refresh"])

    answers = []
    with patch.object(providers, "refresh", side_effect=refresh), \
            patch.object(providers, "read_account", return_value={"items": []}):
        reads = [threading.Thread(target=lambda: answers.append(signed(
            "agent", "POST", f"/api/connections/{cid}/read", {"action": "gmail.search"}))) for _ in range(2)]
        for t in reads:
            t.start()
        for t in reads:
            t.join(10)
    assert [a.status_code for a in answers] == [200, 200]
    assert len(calls) == 1
