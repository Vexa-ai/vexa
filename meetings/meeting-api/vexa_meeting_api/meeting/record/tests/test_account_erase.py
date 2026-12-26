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
    #: A delete of such a key is answered as done and the object stays.
    keeps = None

    async def delete(self, key):
        if self.fail_on and self.fail_on in key:
            raise RuntimeError("object store is down")
        if self.keeps and self.keeps in key:
            return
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


async def _none_saved(user_id):
    return 0


def _erase(client, user=USER, headers=H):
    return client.post(f"/internal/users/{user}/erase", headers=headers)


def _of(storage, user, meetings=()):
    return [k for k in storage.blobs if k.startswith((f"recordings/{user}/", f"signal/{user}/", f"previous-transcripts/{user}/"))
            or any(k.startswith(f"join-evidence/{m}/") for m in meetings)]


def test_every_file_and_transcript_goes_and_another_persons_stay(world):
    client, store, storage = world
    who = {"retained_context": {"participants": [{"display_name": "Alice Example"}], "speaker_events": []}}
    _add(store, storage, 41, **who)
    _add(store, storage, 42, status="failed", bot_logs=["observing Alice Example"], **who)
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
    assert "Alice Example" not in str([store._meetings[m] for m in (41, 42)])
    assert 43 not in store._meetings
    assert store._meetings[50]["segments"]["s1"]["text"] == "said aloud"


def test_a_storage_failure_confirms_nothing_and_a_retry_finishes_what_is_left(world):
    client, store, storage = world
    for m in (41, 42, 43):
        _add(store, storage, m)
    storage.fail_on = "sess-42/audio/master.wav"
    assert _erase(client).status_code == 502
    assert not _of(storage, USER, [41]) or "sess-41" not in " ".join(storage.blobs)
    half = store._meetings[42]
    assert half["data"]["recordings"] and half["segments"], "what names the files left is still there"
    assert f"recordings/{USER}/420/sess-42/audio/master.wav" in storage.blobs

    storage.fail_on = None
    assert _erase(client).json() == {"status": "erased", "meetings": 3}
    assert storage.blobs == {}
    assert _erase(client).status_code == 200, "asking again once done is no error"


@pytest.mark.parametrize("kept", [
    "recordings/7/420/sess-42/audio/000000.wav", "signal/7/42/", "previous-transcripts/7/42/", "join-evidence/42/",
    "recordings/7/999/"])
def test_a_file_the_store_still_lists_is_never_answered_as_erased(world, capsys, kept):
    client, store, storage = world
    _add(store, storage, 42)
    storage.blobs[f"recordings/{USER}/999/sess-lost/audio/000000.wav"] = b"named by no row"
    storage.keeps = kept
    r = _erase(client)
    assert r.status_code == 502 and kept not in r.text
    log = capsys.readouterr().out
    assert "account_erase_failed" in log and "stored_files_left" in log and "sess-42" not in log
    storage.keeps = None
    assert _erase(client).json() == {"status": "erased", "meetings": 1}
    assert storage.blobs == {}


def test_a_file_a_recording_names_elsewhere_is_not_deleted_and_not_called_erased(world):
    client, store, storage = world
    _add(store, storage, 42)
    foreign = "recordings/999/1/conn-xyz/audio/000000.wav"
    storage.blobs[foreign] = b"theirs"
    store._meetings[42]["data"]["recordings"][0]["media_files"].append({"type": "video", "storage_path": foreign})
    assert _erase(client).status_code == 502
    assert storage.blobs[foreign] == b"theirs" and store._meetings[42]["data"]["recordings"]
    del storage.blobs[foreign]
    assert _erase(client).status_code == 200, "a path that names nothing any more holds nobody up"


def test_files_older_than_the_accounts_first_meeting_are_an_earlier_accounts_and_stay(world, capsys):
    client, store, storage = world
    _add(store, storage, 42)   # created 2026-06-20
    earlier = [f"recordings/{USER}/1/sess-old/audio/master.wav", f"signal/{USER}/3/sess-old/tape",
               f"previous-transcripts/{USER}/3/run.json"]
    for key in earlier:
        storage.blobs[key] = b"another person's"
        storage.touch(key, 1_700_000_000.0)
    mine = f"recordings/{USER}/999/sess-lost/audio/000000.wav"
    storage.blobs[mine] = b"named by no row"
    storage.touch(mine, 1_800_000_000.0)
    assert _erase(client).status_code == 200
    assert sorted(storage.blobs) == sorted(earlier)
    assert '"earlier_objects_kept":3' in capsys.readouterr().out.replace(" ", "")


def test_an_account_that_never_had_a_meeting_sweeps_nothing(world):
    client, _, storage = world
    storage.blobs[f"recordings/{USER}/1/sess-old/audio/master.wav"] = b"another person's"
    assert _erase(client).json() == {"status": "erased", "meetings": 0}
    assert len(storage.blobs) == 1


def test_deleting_one_meeting_is_read_back_too(world):
    client, store, storage = world
    _add(store, storage, 41)
    storage.keeps = "signal/"
    r = client.delete("/meetings/41", headers={"x-user-id": str(USER)})
    assert r.status_code == 502 and "still there" in r.json()["detail"]
    assert store._meetings[41]["segments"], "the meeting stays, so the delete can be asked for again"
    storage.keeps = None
    assert client.delete("/meetings/41", headers={"x-user-id": str(USER)}).status_code == 204
    assert storage.blobs == {}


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
    assert _erase(client).status_code == 502
    assert finalized == list(range(100, 110))

    storage.fail_on = None
    assert _erase(client).json() == {"status": "erased", "meetings": 20}
    assert finalized == list(range(100, 120)), "each meeting is erased once over both calls"
    assert storage.blobs == {}

    listed.clear()
    assert _erase(client).status_code == 200
    assert len(finalized) == 20
    assert set(listed) == {f"recordings/{USER}/", f"signal/{USER}/", f"previous-transcripts/{USER}/"}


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


def test_what_is_noted_of_the_calendar_meetings_they_deleted_goes_too(world):
    client, store, storage = world
    for meeting_id, user in ((41, USER), (50, OTHER)):
        _add(store, storage, meeting_id, user=user, status="scheduled", scheduled_at="2999-01-01T09:00:00+00:00",
             calendar_sources=[{"id": "work", "uid": "standup"}])
        assert client.delete(f"/meetings/{meeting_id}", headers={"x-user-id": str(user)}).status_code == 204
    assert len(store._deleted_plans) == 2
    assert _erase(client).status_code == 200
    (left,) = store._deleted_plans
    assert left.startswith(f"cal:deleted:{OTHER}:")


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

    async def forget(user_id):
        forgotten.append(user_id)

    forgotten = []
    app = FastAPI()
    app.include_router(build_router(store, storage, erase_meeting=erase, meeting_stopper=stop, forget_sign_ins=_none_saved,
                                    forget_server=forget, internal_secret=SECRET))
    client = TestClient(app)
    assert [_erase(client).status_code for _ in range(2)] == [409, 409]
    assert asked == [(USER, "google_meet", "room-41")] * 2 and not erased and not forgotten
    store._meetings[41]["status"] = "completed"
    assert _erase(client).status_code == 200
    assert erased == [(USER, 41, {"may_defer": False, "account": True})] and forgotten == [USER]


def test_a_platform_with_no_stop_still_answers_that_a_bot_is_in_a_meeting(monkeypatch):
    from fastapi import FastAPI, HTTPException

    from vexa_meeting_api.meeting.record.account_erase import build_router

    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, storage = InMemoryTranscriptStore(), InMemoryStorage()
    _add(store, storage, 41, status="active")

    async def stop(*_):
        raise HTTPException(422, "unsupported platform")

    app = FastAPI()
    app.include_router(build_router(store, storage, erase_meeting=None, meeting_stopper=stop, forget_sign_ins=_none_saved,
                                    forget_server=None, internal_secret=SECRET))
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

    from vexa_meeting_api.meeting.sharing.sql import deletable
    from vexa_meeting_api.outputs.transcripts.models import Meeting

    def where(account):
        return str(select(Meeting.id).where(deletable(Meeting, USER, account)).compile(dialect=postgresql.dialect()))

    assert "meetings.user_id =" in where(True) and "data" not in where(True)
    assert "meetings.user_id =" in where(False) and "IS NULL" in where(False)


def _with_sign_ins(broker):
    from vexa_meeting_api.bots.bot_accounts import BotAccounts

    store, storage = InMemoryTranscriptStore(), FlakyStorage()
    accounts = BotAccounts(broker=broker, runtime=None)
    app = create_app(transcript_store=store, storage=storage, internal_secret=SECRET, bot_accounts=accounts)
    return TestClient(app, raise_server_exceptions=False), store, storage, accounts


def _broker():
    from vexa_meeting_api.bots.bot_accounts import FakeBroker

    broker = FakeBroker()
    for account_id, owner in (("a", f"user:{USER}"), ("b", f"user:{USER}"), ("c", f"user:{OTHER}"), ("d", "company")):
        broker.seed({"id": account_id, "owner": owner, "platform": "google_meet", "display_name": account_id})
    broker.chosen = {f"user:{USER}": {"google_meet": "a", "teams": "d"}, f"user:{OTHER}": {"google_meet": "c"}}
    return broker


def test_the_saved_sign_ins_of_the_person_go_and_the_companys_and_others_stay():
    broker = _broker()
    client, *_ = _with_sign_ins(broker)
    assert _erase(client).status_code == 200
    assert set(broker.accounts) == {"c", "d"}
    assert not broker.chosen.get(f"user:{USER}") and broker.chosen[f"user:{OTHER}"] == {"google_meet": "c"}
    assert _erase(client).status_code == 200, "a second call finds nothing left to do"


def test_nothing_is_deleted_while_the_store_of_sign_ins_fails():
    broker = _broker()
    broker.fail = True
    client, store, storage, _ = _with_sign_ins(broker)
    _add(store, storage, 41)
    before = dict(storage.blobs)
    assert _erase(client).status_code == 502 and storage.blobs == before


def test_a_sign_in_the_store_only_says_it_deleted_is_a_failure():
    broker = _broker()

    async def says_so(account_id, *, actor):
        return None

    broker.delete = says_so
    client, *_ = _with_sign_ins(broker)
    assert _erase(client).status_code == 502


def test_an_open_sign_in_browser_is_waited_for():
    import asyncio

    broker = _broker()
    client, _, _, accounts = _with_sign_ins(broker)
    asyncio.run(accounts.store.claim_user(USER, "session", ttl_s=60))
    r = _erase(client)
    assert r.status_code == 409 and "sign-in browser" in r.json()["detail"] and len(broker.accounts) == 4


def test_a_sign_in_saved_while_the_meetings_were_erased_goes_too():
    broker = _broker()
    client, store, storage, _ = _with_sign_ins(broker)
    _add(store, storage, 41)
    done = store.mark_account_erased

    async def late(user_id, meeting_id):
        broker.seed({"id": "late", "owner": f"user:{USER}", "platform": "teams", "display_name": "late"})
        await done(user_id, meeting_id)

    store.mark_account_erased = late
    assert _erase(client).status_code == 200 and set(broker.accounts) == {"c", "d"}


def _shared(store, storage, meeting_id):
    _add(store, storage, meeting_id, user=OTHER, transcript_viewers=[USER, 8],
         share_viewers=[{"user_id": USER, "email": "ana@example.test"}, {"user_id": 8, "email": "bo@example.test"}],
         share_grants=[{"id": "only", "mode": "restricted", "allowed_emails": ["Ana@example.test"]},
                       {"id": "both", "mode": "restricted", "allowed_emails": ["ana@example.test", "bo@example.test"]},
                       {"id": "open", "mode": "open", "allowed_emails": None}])


def test_the_person_leaves_the_sharing_of_other_peoples_meetings(world):
    client, store, storage = world
    _shared(store, storage, 50)
    assert _erase(client).status_code == 200
    data = store._meetings[50]["data"]
    assert data["transcript_viewers"] == [8] and [v["user_id"] for v in data["share_viewers"]] == [8]
    assert [(g["id"], g["allowed_emails"]) for g in data["share_grants"]] == [("both", ["bo@example.test"]), ("open", None)]
    assert store._meetings[50]["segments"], "the meeting itself stays with its owner"


def test_a_held_meeting_of_somebody_else_keeps_its_sharing_and_does_not_stop_the_deletion(world):
    import asyncio

    client, store, storage = world
    _shared(store, storage, 50)
    asyncio.run(store.place_hold("meeting", "50", reason="case", placed_by=1, placed_as="admin"))
    assert _erase(client).status_code == 200
    assert store._meetings[50]["data"]["transcript_viewers"] == [USER, 8]
