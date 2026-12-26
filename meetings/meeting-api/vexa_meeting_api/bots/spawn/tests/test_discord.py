"""POST /bots for Discord: a bot service of its own, reached through one login of the deployment."""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import build_router
from vexa_meeting_api.bots.spawn.invocation import build_invocation, build_workload_spec, conforms_workload_spec
from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher, build_stop_router
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

SECRET = "test-admin-token"
HEADERS = {"x-user-id": "7"}
CHANNEL = "222222222222222222"
BODY = {"platform": "discord", "native_meeting_id": CHANNEL}
USER = HEADERS["x-user-id"]


@pytest.fixture
def stand(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    app.include_router(build_stop_router(repo, InMemoryCommandPublisher(), runtime))
    return TestClient(app), runtime


@pytest.mark.parametrize("users", [None, "", " , "])
def test_it_is_off_until_the_operator_names_its_users(stand, monkeypatch, users):
    client, runtime = stand
    monkeypatch.delenv("DISCORD_USERS", raising=False)
    if users is not None:
        monkeypatch.setenv("DISCORD_USERS", users)
    r = client.post("/bots", headers=HEADERS, json=BODY)
    assert r.status_code == 422
    assert "discord" not in r.json()["detail"].split("supported:")[1]
    assert runtime.specs == []


def test_only_the_named_people_may_send_it(stand, monkeypatch):
    client, runtime = stand
    monkeypatch.setenv("DISCORD_USERS", f"{USER}0")
    r = client.post("/bots", headers=HEADERS, json=BODY)
    assert r.status_code == 403, r.text
    assert runtime.specs == []


@pytest.mark.parametrize("users", ["*", f"1000, {USER}"])
def test_the_channel_id_alone_sends_the_discord_bot(stand, monkeypatch, users):
    client, runtime = stand
    monkeypatch.setenv("DISCORD_USERS", users)
    r = client.post("/bots", headers=HEADERS, json={**BODY, "recording_enabled": True})
    assert r.status_code == 201, r.text
    spec = runtime.specs[-1]
    assert spec["profile"] == "discord-bot"
    invocation = json.loads(spec["env"]["VEXA_BOT_CONFIG"])
    assert invocation["meetingUrl"] is None
    assert not invocation.get("recordingEnabled")
    r = client.delete(f"/bots/discord/{CHANNEL}", headers=HEADERS)
    assert (r.status_code, r.json()["status"]) == (200, "stopping")


def test_a_link_must_be_discords(stand, monkeypatch):
    client, _ = stand
    monkeypatch.setenv("DISCORD_USERS", "*")
    for url, status in (("https://discord.com/channels/1/2", 201), ("https://discord.com.evil.example/channels/1/2", 422)):
        r = client.post("/bots", headers=HEADERS, json={**BODY, "native_meeting_id": f"{CHANNEL}{status}", "meeting_url": url})
        assert r.status_code == status, r.text


@pytest.mark.parametrize("platform", ["google_meet", "teams", "zoom", "jitsi"])
def test_every_other_platform_keeps_the_browser_bot(platform):
    spec = build_workload_spec(workload_id="mtg-1-conn", invocation=build_invocation(
        meeting_id=1, platform=platform, meeting_url="https://meet.example/x", bot_name="VexaBot", token="t",
        native_meeting_id="x", connection_id="conn-1", redis_url="redis://redis:6379/0"))
    conforms_workload_spec(spec)
    assert spec["profile"] == "meeting-bot"
