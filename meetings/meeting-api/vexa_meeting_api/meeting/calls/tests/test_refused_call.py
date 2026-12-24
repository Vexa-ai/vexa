"""A call refused after its room was made takes the room away: a refusal before the spawn (a workspace the
caller is not in, a bot account it may not use) leaves no empty room waiting for its first-join timeout."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient
from vexa_meeting_api.meeting.calls.tests.test_call_spawn import USER, _client_with


def test_a_call_in_a_workspace_the_caller_is_not_in_leaves_no_room(monkeypatch):
    runtime = FakeRuntimeClient()
    client, rooms = _client_with(monkeypatch, runtime)
    resp = client.post("/bots", headers={**USER, "x-user-workspaces": "w-mine"},
                       json={"platform": "vexa_call", "workspace_id": "w-other"})
    assert resp.status_code == 403, resp.text
    assert rooms.rooms == {} and len(rooms.deleted) == 1
    assert runtime.specs == []


def test_a_call_with_a_bad_workspace_field_leaves_no_room(monkeypatch):
    client, rooms = _client_with(monkeypatch, FakeRuntimeClient())
    resp = client.post("/bots", headers=USER, json={"platform": "vexa_call", "workspace_id": ""})
    assert resp.status_code == 422, resp.text
    assert rooms.rooms == {} and len(rooms.deleted) == 1
