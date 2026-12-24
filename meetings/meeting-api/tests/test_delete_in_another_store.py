"""A deletion is refused while the recording's bytes are in a store this deployment does not use.

``STORAGE_BACKEND`` was changed after the recording was made: the configured store never held its
objects and answers their deletion as done.
"""
from __future__ import annotations

import asyncio
import copy

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from vexa_meeting_api.meeting.record.tests.test_delete_completed import MEETING_ID as DELETED_MEETING
from vexa_meeting_api.meeting.record.tests.test_delete_completed import OWNER, _fixture
from vexa_meeting_api.meeting.record.tests.test_delete_while_finishing import NATIVE, _world
from vexa_meeting_api.outputs.recordings.tests.test_upload_finalize import MEETING_ID, SECRET, SESSION_UID, USER, _seeded, _wav

from tests.postgres.test_room_history import _EVENT_TIME, pytestmark as needs_postgres
from tests.postgres.test_room_history import URL as POSTGRES

from vexa_meeting_api.outputs.recordings import build_router, upload_chunk
from vexa_meeting_api.outputs.recordings.storage_azure import AzureBlobStorage
from vexa_meeting_api.outputs.recordings.storage_gcs import GCSStorage
from vexa_meeting_api.outputs.recordings.storage_s3 import S3Storage
from vexa_meeting_api.outputs.recordings.deletion import RecordingInAnotherStore, delete_recording_objects
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.recordings.storage_keys import store_of

HEADERS = {"x-user-id": str(USER)}


class AzureStore(InMemoryStorage):
    store = "azure"


async def _chunk(repo, storage, seq, final=False):
    return await upload_chunk(repo, storage, token_meeting_id=MEETING_ID, session_uid=SESSION_UID,
                              data=_wav(), media_format="wav", chunk_seq=seq, is_final=final)


def _client(repo, storage):
    app = FastAPI()
    app.include_router(build_router(repo, storage, token_secret=SECRET))
    return TestClient(app)


async def test_a_recording_in_the_former_store_is_refused_and_stays_as_it_was(monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "s3")
    repo, former = _seeded()
    rid = (await _chunk(repo, former, 0, final=True))["recording_id"]
    repo._meetings[MEETING_ID]["status"] = "completed"
    before = await repo.get_recordings(MEETING_ID)

    monkeypatch.setenv("STORAGE_BACKEND", "azure")
    configured = AzureStore()
    refused = _client(repo, configured).delete(f"/recordings/{rid}", headers=HEADERS)
    assert refused.status_code == 503, refused.text
    assert "not deleted" in refused.json()["detail"]
    assert "kept in s3" in refused.json()["detail"] and "with azure" in refused.json()["detail"]
    assert await repo.get_recordings(MEETING_ID) == before, "the metadata says where the bytes are"
    assert former.blobs and configured.deleted == []

    deleted = _client(repo, former).delete(f"/recordings/{rid}", headers=HEADERS)
    assert deleted.status_code == 200 and former.blobs == {}


async def test_a_recording_uploaded_across_the_change_is_refused_by_both_stores(monkeypatch):
    repo, former = _seeded()
    configured = AzureStore()
    monkeypatch.setenv("STORAGE_BACKEND", "minio")
    await _chunk(repo, former, 0)
    monkeypatch.setenv("STORAGE_BACKEND", "azure")
    await _chunk(repo, configured, 1)
    await _chunk(repo, configured, 2, final=True)

    (recording,) = await repo.get_recordings(MEETING_ID)
    assert recording["media_files"][0]["storage_backend"] == "azure"
    assert recording["media_files"][0]["earlier_stores"] == ["s3"]
    for storage in (former, configured):
        with pytest.raises(RecordingInAnotherStore):
            await delete_recording_objects(storage, recording)
    assert len(former.blobs) == 1 and len(configured.blobs) == 2


def _listed(client, meeting_id):
    rows = client.get("/meetings", headers={"x-user-id": str(OWNER)}).json()["meetings"]
    (row,) = [m for m in rows if m["id"] == meeting_id]
    return row


def test_a_meeting_with_one_recording_elsewhere_stays_as_it_was():
    store, storage, client = _fixture()
    data = store._meetings[DELETED_MEETING]["data"]
    data["recordings"].append({
        **data["recordings"][0], "id": 9002, "session_uid": "sess-later",
        "media_files": [{"type": "audio", "storage_backend": "gcs",
                         "storage_path": f"recordings/{OWNER}/9002/sess-later/audio/master.wav"}],
    })
    kept, before = dict(storage.blobs), copy.deepcopy(store._meetings[DELETED_MEETING])
    listed = _listed(client, DELETED_MEETING)

    refused = client.delete(f"/meetings/{DELETED_MEETING}", headers={"x-user-id": str(OWNER)})
    assert refused.status_code == 503 and "kept in gcs" in refused.json()["detail"]
    assert storage.blobs == kept
    assert "artifact_deletion" not in store._meetings[DELETED_MEETING]["data"]
    assert store._meetings[DELETED_MEETING] == before, "recordings and transcript included"
    assert _listed(client, DELETED_MEETING) == listed


def _in_gcs(store, meeting_id):
    """What the operator's change of store does to a recording already made: it is in the other one."""
    store._meetings[meeting_id]["data"]["recordings"][0]["media_files"][0]["storage_backend"] = "gcs"


def test_a_running_meeting_is_refused_before_its_bot_is_asked_to_leave(monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    mid, repo, store, storage, _app, client = _world()
    _in_gcs(store, mid)
    before = copy.deepcopy(store._meetings[mid])

    refused = client.delete(f"/meetings/google_meet/{NATIVE}", headers={"x-user-id": str(OWNER)})
    assert refused.status_code == 503 and "kept in gcs" in refused.json()["detail"]
    assert not repo._meetings[mid]["data"].get("stop_requested")
    assert store._meetings[mid] == before, "neither deleted nor scheduled"
    assert storage.blobs and _listed(client, mid)


def test_a_scheduled_deletion_refused_at_the_end_leaves_the_meeting_listed(monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    mid, _repo, store, storage, _app, client = _world()
    assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 202
    _in_gcs(store, mid)                                   # the store changed while the bot was leaving
    store._meetings[mid]["status"] = "completed"
    ended = client.post("/bots/internal/callback/lifecycle",
                        json={"connection_id": "sess-41", "status": "completed", "completion_reason": "stopped",
                              "timestamp": "2026-10-14T10:05:00.000Z"})
    assert ended.status_code == 200, ended.text
    data = store._meetings[mid]["data"]
    assert "artifact_deletion" not in data
    assert data["recordings"] and data["notes"] and store._meetings[mid]["segments"] and storage.blobs
    assert not (_listed(client, mid).get("data") or {}).get("artifact_deletion")


@needs_postgres
def test_the_real_store_keeps_the_row_and_the_documented_step_lets_the_deletion_through():
    async def go():
        from sqlalchemy import text
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore
        from vexa_meeting_api.outputs.recordings.deletion import refuse_other_store
        from vexa_meeting_api.meeting.tables.models import Base, Meeting

        engine = create_async_engine(POSTGRES)
        async with engine.begin() as c:
            await c.execute(text(_EVENT_TIME))
            await c.run_sync(Base.metadata.drop_all)
            await c.run_sync(Base.metadata.create_all)
        sf = async_sessionmaker(engine, expire_on_commit=False)
        data = {"recordings": [{"id": 9001, "media_files": [
            {"type": "audio", "storage_backend": "azure", "earlier_stores": ["s3"]}]}]}

        async def row(status):
            async with sf() as db:
                meeting = Meeting(user_id=OWNER, platform="google_meet", platform_specific_id=status,
                                  status=status, data=copy.deepcopy(data))
                db.add(meeting)
                await db.commit()
                return meeting.id

        async def stored(meeting_id):
            async with sf() as db:
                return (await db.get(Meeting, meeting_id)).data

        def check(recording):
            refuse_other_store(AzureStore(), recording)

        ended, running = await row("completed"), await row("active")
        store = SqlAlchemyTranscriptStore(sf)
        try:
            with pytest.raises(RecordingInAnotherStore):
                await store.prepare_completed_artifact_deletion(OWNER, ended, check_recording=check)
            with pytest.raises(RecordingInAnotherStore):
                await store.mark_delete_when_ended(OWNER, running, check_recording=check)
            assert await stored(ended) == data and await stored(running) == data

            # shared/docs/docs/configuration.mdx, once the operator removed the parts in the earlier store
            async with engine.begin() as c:
                await c.exec_driver_sql("UPDATE meetings SET data = data #- "
                                        "'{recordings,0,media_files,0,earlier_stores}' "
                                        f"WHERE id = {ended}")
            plan = await store.prepare_completed_artifact_deletion(OWNER, ended, check_recording=check)
            assert [r["id"] for r in plan["recordings"]] == [9001]
            assert (await stored(ended))["artifact_deletion"]["state"] == "pending"
        finally:
            async with engine.begin() as c:
                await c.run_sync(Base.metadata.drop_all)
            await engine.dispose()

    asyncio.run(go())


def test_every_store_says_which_one_it_is():
    assert (S3Storage.store, AzureBlobStorage.store, GCSStorage.store) == ("s3", "azure", "gcs")
    assert [store_of(x) for x in (None, "", "minio", "S3", " Azure ", "gcs")] == [
        "s3", "s3", "s3", "s3", "azure", "gcs"]
