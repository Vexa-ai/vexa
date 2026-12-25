"""A Google token refresh holds only its own connection's lock: while Google is slow to refresh one person's
calendar, meeting-api's bot-account reads still answer, and one connection's token is still refreshed once."""
import base64
import threading
import time
from dataclasses import replace
from unittest.mock import patch

import pytest

from vexa_broker.broker import Broker
from vexa_broker.google import providers
from conftest import OWNER

BOTS = "/api/internal/bot-account"
SENSOR = "/api/internal/sensor/calendar-changes"
ACCOUNT = "a" * 32
FILES = [{"path": "Default/Cookies", "data": base64.b64encode(b"fixture-profile").decode()}]
EXPIRED = {"access_token": "OLD", "expires_at": time.time() - 10, "refresh_token": "REFRESH"}
UNCHANGED = {"items": [], "cursor": "n", "resync_required": False}


@pytest.fixture
def settings(settings, keys):
    """a deployment that gave the bot-account door its key"""
    return replace(settings, bots_key_file=keys["bots"])


def _calendar(signed, stored_row, ready, store):
    cid = stored_row("google_calendar", actor=OWNER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": dict(EXPIRED)})
    assert signed("agent", "POST", "/api/sensor-grants", {}, actor=OWNER).status_code == 200
    return lambda: signed("sensors", "POST", SENSOR, {"owner": OWNER, "cursor": "c"}, actor=OWNER)


def test_a_slow_refresh_does_not_hold_up_bot_accounts(signed, stored_row, ready, store):
    assert signed("bots", "POST", BOTS, {"action": "put", "id": ACCOUNT, "files": FILES, "account": {
        "owner": "user:42", "platform": "google", "display_name": "Notetaker", "created_by": "user:42"}},
        actor="meeting-api").status_code == 200
    sensor = _calendar(signed, stored_row, ready, store)
    entered, release = threading.Event(), threading.Event()

    def blocked(self, row, value):
        entered.set()
        release.wait(10)
        return {**value, "access_token": "NEW", "expires_at": time.time() + 500}

    answers = {}

    def run(key, fn):
        answers[key] = fn()

    with patch.object(Broker, "renewed", blocked), patch.object(providers, "calendar_changes", return_value=UNCHANGED):
        slow = threading.Thread(target=run, args=("slow", sensor))
        slow.start()
        try:
            assert entered.wait(5), "the refresh was not reached"
            bot = threading.Thread(target=run, args=("bot", lambda: signed(
                "bots", "POST", BOTS, {"action": "get", "id": ACCOUNT}, actor="meeting-api")))
            bot.start()
            bot.join(1.0)
            answered = not bot.is_alive()
        finally:
            release.set()
            slow.join(10)
        bot.join(10)
    assert answered, "a bot-account read waited for the refresh"
    assert answers["bot"].status_code == 200 and answers["bot"].json()["files"] == FILES
    assert answers["slow"].status_code == 200, answers["slow"].text


def test_one_connections_token_is_refreshed_once_by_reads_at_the_same_time(signed, stored_row, ready, store):
    sensor = _calendar(signed, stored_row, ready, store)
    calls = []

    def renewed(self, row, value):
        calls.append(1)
        time.sleep(0.3)
        return {**value, "access_token": "NEW", "expires_at": time.time() + 500}

    answers = []
    with patch.object(Broker, "renewed", renewed), patch.object(providers, "calendar_changes", return_value=UNCHANGED):
        reads = [threading.Thread(target=lambda: answers.append(sensor())) for _ in range(2)]
        for t in reads:
            t.start()
        for t in reads:
            t.join(10)
    assert [a.status_code for a in answers] == [200, 200]
    assert len(calls) == 1
