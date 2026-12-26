"""A write addressed by (platform, native id) when several of the person's meetings share the link (#1722).

By default it still takes the newest; ``?meeting_id=`` names another one; under
``VEXA_NATIVE_WRITES_AMBIGUOUS=refuse`` it answers 409 with the candidates."""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER, OTHER = 7, 999
H = {"x-user-id": str(USER), "x-user-writable-workspaces": "team"}
PLAT, NATIVE = "google_meet", "abc-defg-hij"
ROOT = f"/meetings/{PLAT}/{NATIVE}"

WRITES = [
    ("patch", "", {"title": "t"}),
    ("post", "/annotate", {"title": "t"}),
    ("post", "/workspace", {"workspace_id": "team"}),
    ("post", "/share", {}),
    ("post", "/docs", {"path": "notes.md", "workspace": "team"}),
    ("delete", "/docs?path=notes.md", None),
    ("put", "/intent", {"intent": "scheduled", "at": "2026-10-01T12:00:00Z"}),
    ("delete", "", None),
]
ids = [f"{m} {s or '/'}" for m, s, _ in WRITES]


@pytest.fixture()
def world(monkeypatch):
    monkeypatch.delenv("VEXA_NATIVE_WRITES_AMBIGUOUS", raising=False)
    store = InMemoryTranscriptStore()

    class Bus:
        async def publish(self, *_a):
            return 0

    return TestClient(create_app(store, redis=Bus())), store


def _seed(store, created, status="idle", user=USER, **data):
    return store.seed_meeting(user_id=user, platform=PLAT, native_meeting_id=NATIVE, status=status, created_at=created,
                              data={"docs": [{"path": "notes.md", "workspace": "w"}], **data})


def _call(client, method, suffix, body, meeting_id=None):
    if meeting_id is not None:
        suffix += ("&" if "?" in suffix else "?") + f"meeting_id={meeting_id}"
    return client.request(method, ROOT + suffix, headers=H, **({"json": body} if body is not None else {}))


@pytest.mark.parametrize("method,suffix,body", WRITES, ids=ids)
def test_by_default_the_newest_is_written_as_before(world, method, suffix, body):
    client, store = world
    older, newer = _seed(store, "2026-01-01T00:00:00Z"), _seed(store, "2026-06-01T00:00:00Z")
    before = copy.deepcopy(store._meetings)
    assert _call(client, method, suffix, body).status_code == 200
    assert store._meetings[older] == before[older]
    assert store._meetings.get(newer) != before[newer]


@pytest.mark.parametrize("method,suffix,body", WRITES, ids=ids)
def test_meeting_id_names_another_meeting_on_the_link(world, method, suffix, body):
    client, store = world
    older, newer = _seed(store, "2026-01-01T00:00:00Z"), _seed(store, "2026-06-01T00:00:00Z")
    foreign = _seed(store, "2026-07-01T00:00:00Z", user=OTHER, transcript_viewers=[USER])
    before = copy.deepcopy(store._meetings)
    for not_theirs in (foreign, 99999):
        assert _call(client, method, suffix, body, not_theirs).status_code == 404
    assert store._meetings == before
    assert _call(client, method, suffix, body, older).status_code == 200
    assert store._meetings[newer] == before[newer] and store._meetings[foreign] == before[foreign]
    assert store._meetings.get(older) != before[older]


@pytest.mark.parametrize("method,suffix,body", WRITES, ids=ids)
def test_refuse_answers_409_with_the_candidates_and_writes_nothing(world, monkeypatch, method, suffix, body):
    client, store = world
    monkeypatch.setenv("VEXA_NATIVE_WRITES_AMBIGUOUS", "refuse")
    older, newer = _seed(store, "2026-01-01T00:00:00Z"), _seed(store, "2026-06-01T00:00:00Z")
    _seed(store, "2026-07-01T00:00:00Z", user=OTHER, transcript_viewers=[USER])
    before = copy.deepcopy(store._meetings)
    r = _call(client, method, suffix, body)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["candidates"] == [
        {"id": newer, "created_at": "2026-06-01T00:00:00Z", "status": "idle"},
        {"id": older, "created_at": "2026-01-01T00:00:00Z", "status": "idle"}]
    assert store._meetings == before
    assert _call(client, method, suffix, body, older).status_code == 200


@pytest.mark.parametrize("method,suffix,body", WRITES, ids=ids)
def test_refuse_leaves_a_link_with_one_meeting_alone(world, monkeypatch, method, suffix, body):
    client, store = world
    monkeypatch.setenv("VEXA_NATIVE_WRITES_AMBIGUOUS", "refuse")
    _seed(store, "2026-01-01T00:00:00Z")
    assert _call(client, method, suffix, body).status_code == 200


def test_refuse_takes_the_one_that_has_not_ended_but_never_to_delete(world, monkeypatch):
    client, store = world
    monkeypatch.setenv("VEXA_NATIVE_WRITES_AMBIGUOUS", "refuse")
    planned = _seed(store, "2026-01-01T00:00:00Z")
    _seed(store, "2026-06-01T00:00:00Z", status="completed")
    r = client.patch(ROOT, json={"title": "t"}, headers=H)
    assert r.status_code == 200 and r.json()["id"] == planned
    assert client.delete(ROOT, headers=H).status_code == 409
    assert planned in store._meetings
