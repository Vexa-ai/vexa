"""Nextcloud Talk: only hosts the operator declares, and only for the people the operator names."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import bots_client, HEADERS, spawn_env, USER

_TALK = {"platform": "nextcloud_talk", "native_meeting_id": "abc123xy",
         "meeting_url": "https://cloud.example.org/call/abc123xy", "bot_name": "Note Taker"}


def test_post_bots_nextcloud_talk_201_on_declared_host(monkeypatch):
    spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    runtime = FakeRuntimeClient()
    r = bots_client(runtime=runtime).post("/bots", headers=HEADERS, json=_TALK)
    assert r.status_code == 201, r.text
    assert r.json()["platform"] == "nextcloud_talk"
    assert r.json()["native_meeting_id"] == "abc123xy"
    inv = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
    assert inv["platform"] == "nextcloud_talk"
    assert inv["meetingUrl"] == "https://cloud.example.org/call/abc123xy"
    # The login is not in the spec; the runtime's Talk profile adds it.
    assert runtime.specs[0]["profile"] == "nextcloud-talk-bot"
    assert not any(k.startswith("NEXTCLOUD_") for k in runtime.specs[0]["env"])


@pytest.mark.parametrize("hosts, url", [
    ("cloud.example.org", "https://evil.example.net/call/abc123xy"),
    ("cloud.example.org", "http://cloud.example.org/call/abc123xy"),
    (None, _TALK["meeting_url"]),
    ("cloud.example.org", "https://evil.example\\@cloud.example.org/call/abc123xy"),
    ("cloud.example.org", "https://user:pw@cloud.example.org/call/abc123xy"),
    ("cloud.example.org", "https://cloud.example.org:8443/call/abc123xy"),
])
def test_post_bots_nextcloud_talk_undeclared_host_422(monkeypatch, hosts, url):
    """The login must never travel to a host the operator did not name, nor in cleartext."""
    spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    if hosts:
        monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", hosts)
    else:
        monkeypatch.delenv("VEXA_NEXTCLOUD_HOSTS", raising=False)
    repo = InMemoryMeetingRepo()
    r = bots_client(repo).post("/bots", headers=HEADERS, json={**_TALK, "meeting_url": url})
    assert r.status_code == 422, r.text
    assert repo._meetings == {}


def test_post_bots_nextcloud_talk_declared_port_201(monkeypatch):
    spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org:8443")
    r = bots_client().post("/bots", headers=HEADERS,
                       json={**_TALK, "meeting_url": "https://cloud.example.org:8443/call/abc123xy"})
    assert r.status_code == 201, r.text


def test_post_bots_nextcloud_talk_token_mismatch_422(monkeypatch):
    spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    r = bots_client().post("/bots", headers=HEADERS, json={**_TALK, "native_meeting_id": "other999"})
    assert r.status_code == 422, r.text


def test_post_bots_nextcloud_talk_url_only_derives_token(monkeypatch):
    spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    r = bots_client().post("/bots", headers=HEADERS,
                       json={"meeting_url": "https://cloud.example.org/call/abc123xy"})
    assert r.status_code == 201, r.text
    assert (r.json()["platform"], r.json()["native_meeting_id"]) == ("nextcloud_talk", "abc123xy")


@pytest.mark.parametrize("users, status", [(None, 422), (f"{USER}0", 403), (str(USER), 201)])
def test_post_bots_nextcloud_talk_is_for_the_people_the_operator_names(monkeypatch, users, status):
    """The one Nextcloud login can enter every room its user is in."""
    spawn_env(monkeypatch)
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    monkeypatch.delenv("NEXTCLOUD_TALK_USERS", raising=False)
    if users:
        monkeypatch.setenv("NEXTCLOUD_TALK_USERS", users)
    runtime = FakeRuntimeClient()
    r = bots_client(runtime=runtime).post("/bots", headers=HEADERS, json=_TALK)
    assert r.status_code == status, r.text
    assert len(runtime.specs) == (status == 201)
