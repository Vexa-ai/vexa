"""POST /internal/users/{id}/erase: identity's account delete has everything stored for the person erased first."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage

SECRET = "account-erase-secret"
H = {"X-Internal-Secret": SECRET}
USER, OTHER = 7, 70   # 7 is also how "70" begins: a prefix without its slash would reach both


class FlakyStorage(InMemoryStorage):
    fail_on = None

    async def delete(self, key):
        if self.fail_on and self.fail_on in key:
            raise RuntimeError("object store is down")
        await super().delete(key)


def _add(store, storage, meeting_id, *, user=USER, status="completed", **data):
    base = f"recordings/{user}/{meeting_id}0/sess-{meeting_id}/audio/"
    recordings = [] if status in ("idle", "scheduled") else [{
        "id": meeting_id * 10, "meeting_id": meeting_id, "user_id": user, "session_uid": f"sess-{meeting_id}",
        "media_files": [{"type": "audio", "format": "wav", "storage_path": base + "master.wav"}]}]
    store.seed_meeting(meeting_id=meeting_id, user_id=user, platform="google_meet", native_meeting_id=f"room-{meeting_id}",
                       status=status, data={**data, "recordings": recordings},
                       segments=[{"segment_id": "s1", "start": 0, "end": 1, "text": "said aloud", "language": "en"}])
    if recordings:
        for key in (base + "000000.wav", base + "master.wav", f"previous-transcripts/{user}/{meeting_id}/run.json", f"signal/{user}/{meeting_id}/sess-{meeting_id}/tape",
                    f"join-evidence/{meeting_id}/sess-{meeting_id}.png"):
            storage.blobs[key] = b"x"


@pytest.fixture()
def world(monkeypatch):
    monkeypatch.delenv("VEXA_MEETING_DELETE_LIVE", raising=False)
    store, storage = InMemoryTranscriptStore(), FlakyStorage()
    app = create_app(transcript_store=store, storage=storage, internal_secret=SECRET)
    return TestClient(app, raise_server_exceptions=False), store, storage


def _erase(client, user=USER, headers=H):
    return client.post(f"/internal/users/{user}/erase", headers=headers)


def _of(storage, user, meetings=()):
    return [k for k in storage.blobs if k.startswith((f"recordings/{user}/", f"signal/{user}/", f"previous-transcripts/{user}/"))
            or any(k.startswith(f"join-evidence/{m}/") for m in meetings)]


def test_every_file_and_transcript_goes_and_another_persons_stay(world):
    client, store, storage = world
    _add(store, storage, 41)
    _add(store, storage, 42, status="failed")
    _add(store, storage, 43, status="scheduled")
    _add(store, storage, 44, room_principal={"principal": "ws:team", "principal_workspace": "team"})
    _add(store, storage, 50, user=OTHER)
    storage.blobs[f"recordings/{USER}/999/sess-lost/audio/000000.wav"] = b"named by no row"
    theirs = {k: v for k, v in storage.blobs.items() if k in _of(storage, OTHER, [50])}
    assert len(theirs) == 5

    r = _erase(client)
    assert (r.status_code, r.json()) == (200, {"status": "erased", "meetings": 4})
    assert storage.blobs == theirs
    assert all(not store._meetings[m]["segments"] and "recordings" not in store._meetings[m]["data"] for m in (41, 42, 44))
    assert 43 not in store._meetings
    assert store._meetings[50]["segments"]["s1"]["text"] == "said aloud"


def test_a_storage_failure_confirms_nothing_and_a_retry_finishes_what_is_left(world):
    client, store, storage = world
    for m in (41, 42, 43):
        _add(store, storage, m)
    storage.fail_on = "sess-42/audio/master.wav"
    assert _erase(client).status_code == 500
    assert not _of(storage, USER, [41]) or "sess-41" not in " ".join(storage.blobs)
    half = store._meetings[42]
    assert half["data"]["recordings"] and half["segments"], "what names the files left is still there"
    assert f"recordings/{USER}/420/sess-42/audio/master.wav" in storage.blobs

    storage.fail_on = None
    assert _erase(client).json() == {"status": "erased", "meetings": 3}
    assert storage.blobs == {}
    assert _erase(client).status_code == 200, "asking again once done is no error"


def test_a_repeated_call_goes_on_where_the_last_one_stopped(world, monkeypatch):
    client, store, storage = world
    for m in range(100, 120):
        _add(store, storage, m)
    finalized, listed = [], []
    finalize, listing = store.finalize_completed_artifact_deletion, storage.list

    async def count_finalize(user_id, meeting_id, **kw):
        finalized.append(meeting_id)
        return await finalize(user_id, meeting_id, **kw)

    async def count_list(prefix):
        listed.append(prefix)
        return await listing(prefix)

    monkeypatch.setattr(store, "finalize_completed_artifact_deletion", count_finalize)
    monkeypatch.setattr(storage, "list", count_list)
    storage.fail_on = "sess-110/audio/master.wav"
    assert _erase(client).status_code == 500
    assert finalized == list(range(100, 110))

    storage.fail_on = None
    assert _erase(client).json() == {"status": "erased", "meetings": 20}
    assert finalized == list(range(100, 120)), "each meeting is erased once over both calls"
    assert storage.blobs == {}

    listed.clear()
    assert _erase(client).status_code == 200
    assert len(finalized) == 20 and listed == [f"recordings/{USER}/", f"signal/{USER}/", f"previous-transcripts/{USER}/"]


def test_a_meeting_the_person_deleted_before_is_walked_once_too(world):
    client, store, storage = world
    _add(store, storage, 41)
    assert client.delete("/meetings/41", headers={"x-user-id": str(USER)}).status_code == 204
    storage.blobs["join-evidence/41/late.png"] = b"x"
    assert _erase(client).status_code == 200
    assert storage.blobs == {}


def test_a_person_without_meetings(world):
    client, store, storage = world
    _add(store, storage, 50, user=OTHER)
    assert _erase(client).json() == {"status": "erased", "meetings": 0}
    assert len(storage.blobs) == 5


@pytest.mark.parametrize("status", ["requested", "joining", "awaiting_admission", "active", "stopping"])
def test_a_bot_in_a_meeting_refuses_all_of_it(world, status):
    client, store, storage = world
    _add(store, storage, 41)
    _add(store, storage, 42, status=status)
    r = _erase(client)
    assert r.status_code == 409 and "nothing was deleted" in r.json()["detail"]
    assert len(storage.blobs) == 10 and store._meetings[41]["segments"]


def test_under_stop_the_bot_is_asked_to_leave_and_a_later_call_erases(monkeypatch):
    from vexa_meeting_api.meeting.record.account_erase import build_router
    from fastapi import FastAPI, HTTPException

    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, storage, asked, erased = InMemoryTranscriptStore(), InMemoryStorage(), [], []
    _add(store, storage, 41, status="active")

    async def stop(user_id, platform, native):
        asked.append((user_id, platform, native))
        if len(asked) > 1:
            raise HTTPException(404, "already leaving")

    async def erase(user_id, meeting_id, **kw):
        erased.append((user_id, meeting_id, kw))

    app = FastAPI()
    app.include_router(build_router(store, storage, erase_meeting=erase, meeting_stopper=stop, internal_secret=SECRET))
    client = TestClient(app)
    assert [_erase(client).status_code for _ in range(2)] == [409, 409]
    assert asked == [(USER, "google_meet", "room-41")] * 2 and not erased
    store._meetings[41]["status"] = "completed"
    assert _erase(client).status_code == 200
    assert erased == [(USER, 41, {"may_defer": False, "account": True})]


def test_a_platform_with_no_stop_still_answers_that_a_bot_is_in_a_meeting(monkeypatch):
    from fastapi import FastAPI, HTTPException

    from vexa_meeting_api.meeting.record.account_erase import build_router

    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, storage = InMemoryTranscriptStore(), InMemoryStorage()
    _add(store, storage, 41, status="active")

    async def stop(*_):
        raise HTTPException(422, "unsupported platform")

    app = FastAPI()
    app.include_router(build_router(store, storage, erase_meeting=None, meeting_stopper=stop, internal_secret=SECRET))
    assert _erase(TestClient(app)).status_code == 409


def test_only_the_internal_tier_may_ask(world):
    client, store, storage = world
    _add(store, storage, 41)
    for headers in ({}, {"X-Internal-Secret": "wrong"}, {"x-user-id": str(USER)}):
        assert _erase(client, headers=headers).status_code in (401, 403)
    unset = TestClient(create_app(transcript_store=store, storage=storage))
    assert _erase(unset, headers={"X-Internal-Secret": ""}).status_code == 401
    assert len(storage.blobs) == 5


def test_a_rooms_meeting_is_still_not_the_payers_to_delete(world):
    client, store, storage = world
    _add(store, storage, 44, room_principal={"principal": "ws:team", "principal_workspace": "team"})
    assert client.delete("/meetings/44", headers={"x-user-id": str(USER)}).status_code == 404
    assert len(storage.blobs) == 5


def test_the_database_store_reaches_a_rooms_meeting_only_for_the_account():
    pytest.importorskip("sqlalchemy")
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from vexa_meeting_api.outputs.transcripts.adapters import _deletable
    from vexa_meeting_api.outputs.transcripts.models import Meeting

    def where(account):
        return str(select(Meeting.id).where(_deletable(Meeting, USER, account)).compile(dialect=postgresql.dialect()))

    assert "meetings.user_id =" in where(True) and "data" not in where(True)
    assert "meetings.user_id =" in where(False) and "IS NULL" in where(False)
