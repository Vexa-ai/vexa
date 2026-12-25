"""A person's own LiveKit server: its key is kept in the broker, its address is checked twice, and one of its rooms is
listened to by the same listener as a call of ours."""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.bot_accounts import BotAccounts, FakeBroker
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_shared.outbound_url import check

SECRET = "test-admin-token"
USER = {"x-user-id": "7"}
OTHER = {"x-user-id": "8"}
SERVER = {"url": "wss://live.example.com", "api_key": "APIabc", "api_secret": "s" * 40}
START = {"platform": "vexa_call", "livekit_room": "Weekly sync"}


@pytest.fixture()
def names(monkeypatch):
    """What each host name resolves to."""
    table = {"live.example.com": ["93.184.216.34"]}
    monkeypatch.setattr(check, "resolve_host", lambda host: table.get(host, []))
    return table


@pytest.fixture()
def env(monkeypatch, names):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt:8000/v1/audio/transcriptions")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "stt-token")
    monkeypatch.delenv("VEXA_MEETING_HOST_ALLOW", raising=False)
    monkeypatch.setenv("CALL_OWN_SERVERS", "true")
    runtime, broker = FakeRuntimeClient(), FakeBroker()
    # no LiveKit server of the deployment's own: a person's works without one
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=runtime, token_secret=SECRET, calls=None,
                     bot_accounts=BotAccounts(broker=broker, runtime=runtime))
    return TestClient(app), runtime, broker


def test_a_saved_server_is_shown_without_its_secret_and_only_to_its_owner(env):
    client, _, _ = env
    saved = client.put("/calls/server", headers=USER, json=SERVER)
    assert saved.status_code == 200, saved.text
    shown = client.get("/calls/server", headers=USER)
    assert shown.json()["server"]["url"] == SERVER["url"]
    assert SERVER["api_secret"] not in saved.text + shown.text
    assert client.get("/calls/server", headers=OTHER).json() == {"server": None}
    assert client.delete("/calls/server", headers=USER).status_code == 204
    assert client.get("/calls/server", headers=USER).json() == {"server": None}


@pytest.mark.parametrize("off", [None, "false"])
def test_while_the_operator_does_not_offer_it_nothing_is_saved_or_started_and_the_old_key_can_go(env, monkeypatch, off):
    client, runtime, _ = env
    client.put("/calls/server", headers=USER, json=SERVER)
    monkeypatch.delenv("CALL_OWN_SERVERS") if off is None else monkeypatch.setenv("CALL_OWN_SERVERS", off)
    for refused in (client.put("/calls/server", headers=USER, json=SERVER), client.post("/bots", headers=USER, json=START)):
        assert (refused.status_code, refused.json()["detail"]["error"]) == (503, "own_server_unavailable")
    assert not runtime.specs
    assert client.get("/calls/server", headers=USER).json()["server"]["url"] == SERVER["url"]
    assert client.delete("/calls/server", headers=USER).status_code == 204


def test_a_room_of_it_gets_the_same_listener_as_a_call_of_ours(env):
    client, runtime, _ = env
    client.put("/calls/server", headers=USER, json=SERVER)
    started = client.post("/bots", headers=USER, json=START)
    assert started.status_code == 201, started.text
    body = started.json()
    assert body["platform"] == "vexa_call" and body["native_meeting_id"].startswith("lk-")
    invocation = json.loads(runtime.specs[-1]["env"]["VEXA_BOT_CONFIG"])
    assert invocation["call"]["url"] == SERVER["url"] and invocation["call"]["room"] == "Weekly sync"
    assert invocation["call"]["token"] == "token-for-Weekly sync"
    assert invocation["call"]["ownServer"] is True
    assert SERVER["api_secret"] not in json.dumps(runtime.specs[-1])
    assert "token-for" not in started.text
    again = client.post("/bots", headers=USER, json=START)
    assert again.status_code == 409, again.text


def test_somebody_else_cannot_use_it(env):
    client, runtime, _ = env
    client.put("/calls/server", headers=USER, json=SERVER)
    refused = client.post("/bots", headers=OTHER, json=START)
    assert refused.status_code == 422 and "PUT /calls/server" in refused.text
    assert runtime.specs == []


@pytest.mark.parametrize("url", [
    "ws://live.example.com", "https://live.example.com", "wss://key:secret@live.example.com", "wss://live.example.com/?t=1",
    "wss://127.0.0.1:7880", "wss://10.0.0.5", "wss://169.254.169.254", "wss://[::1]:7880", "wss://localhost",
    "wss://redis", "wss://2130706433", None, 5,
])
def test_an_address_into_this_network_is_not_saved(env, url):
    client, _, broker = env
    answer = client.put("/calls/server", headers=USER, json={**SERVER, "url": url})
    assert answer.status_code == 422, answer.text
    assert broker.servers == {} and SERVER["api_secret"] not in answer.text


def test_a_name_that_leads_into_this_network_later_is_refused_at_the_start(env, names):
    client, runtime, broker = env
    client.put("/calls/server", headers=USER, json=SERVER)
    names["live.example.com"] = ["93.184.216.34", "10.0.0.5"]
    refused = client.post("/bots", headers=USER, json=START)
    assert refused.status_code == 422, refused.text
    assert runtime.specs == [] and "livekit_listen" not in [action for action, _ in broker.calls]


def test_an_operator_admits_a_server_on_the_internal_network(env, names, monkeypatch):
    client, runtime, _ = env
    names["live.corp.example"] = ["10.20.0.5"]
    monkeypatch.setenv("VEXA_MEETING_HOST_ALLOW", "live.corp.example")
    client.put("/calls/server", headers=USER, json={**SERVER, "url": "wss://live.corp.example"})
    assert client.post("/bots", headers=USER, json=START).status_code == 201
    [spec] = runtime.specs
    assert json.loads(spec["env"]["VEXA_BOT_CONFIG"])["meetingHostAllow"] == ["live.corp.example"]


@pytest.mark.parametrize("body", [
    {**START, "livekit_room": ""}, {**START, "livekit_room": "a\nb"}, {**START, "livekit_room": 5},
    {**START, "transcribe": False}, {**START, "platform": "google_meet", "native_meeting_id": "abc-defg-hij"},
])
def test_a_request_that_does_not_fit_starts_nothing(env, body):
    client, runtime, _ = env
    client.put("/calls/server", headers=USER, json=SERVER)
    assert client.post("/bots", headers=USER, json=body).status_code == 422
    assert runtime.specs == []


@pytest.mark.parametrize("broker", [None, FakeBroker(fail=True)])
def test_without_a_place_to_keep_the_key_nothing_is_saved(monkeypatch, names, broker):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    client = TestClient(create_app(meeting_repo=InMemoryMeetingRepo(), runtime=runtime, token_secret=SECRET, calls=None,
                                   bot_accounts=BotAccounts(broker=broker, runtime=runtime)))
    for answer in (client.put("/calls/server", headers=USER, json=SERVER), client.post("/bots", headers=USER, json=START)):
        assert answer.status_code == 503, answer.text
        assert answer.json()["detail"]["error"] == "own_server_unavailable"


async def test_an_account_is_forgotten_by_a_store_from_before_own_servers():
    from vexa_meeting_api.bots.bot_accounts.errors import BrokerError, BrokerNotFound
    from vexa_meeting_api.meeting.calls.customer_server import forget
    from vexa_meeting_api.meeting.calls.errors import OwnServerUnavailable

    class Store:
        def __init__(self, error):
            self.error = error

        async def livekit_server(self, user_id, action, **fields):
            raise self.error

    await forget(Store(BrokerNotFound("no such route")), 7)
    with pytest.raises(OwnServerUnavailable):
        await forget(Store(BrokerError("did not answer")), 7)
