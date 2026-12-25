"""A delete asked for while the bot ran is finished later when the meeting's end did not finish it.

The end tries once. When that try fails (storage refused), or when the meeting ended with no bot to
report it (a stop ended the row itself), the retry pass finds the meeting and deletes it.
"""
from __future__ import annotations

import asyncio

from vexa_meeting_api.meeting.record.tests.test_delete_while_finishing import (  # noqa: F401 - fixture
    NATIVE, OWNER, PREFIX, _stop_mode, _world,
)


def _ask_delete(client) -> None:
    r = client.delete(f"/meetings/google_meet/{NATIVE}", headers={"x-user-id": str(OWNER)})
    assert r.status_code == 202, r.text


def _deleted(store, storage, mid) -> bool:
    data = store._meetings[mid]["data"]
    return data.get("artifact_deletion", {}).get("state") == "completed" and not storage.blobs


def test_a_delete_whose_try_at_the_end_failed_is_finished_by_the_retry():
    mid, repo, store, storage, app, client = _world()
    _ask_delete(client)
    real_delete = storage.delete

    async def refuse(key):
        raise RuntimeError("storage unavailable")

    storage.delete = refuse
    store._meetings[mid]["status"] = "completed"
    r = client.post("/bots/internal/callback/lifecycle",
                    json={"connection_id": "sess-41", "status": "completed", "completion_reason": "stopped",
                          "timestamp": "2026-10-14T10:05:00.000Z"})
    assert r.status_code == 200, r.text
    assert not _deleted(store, storage, mid)

    storage.delete = real_delete
    assert asyncio.run(app.state.complete_left_deferred()) == 1
    assert _deleted(store, storage, mid)
    assert asyncio.run(app.state.complete_left_deferred()) == 0, "a finished delete is not tried again"


def test_a_delete_asked_while_the_bot_ran_is_done_when_the_bot_reports_a_failed_end():
    mid, repo, store, storage, app, client = _world()
    _ask_delete(client)
    store._meetings[mid]["status"] = "failed"
    r = client.post("/bots/internal/callback/lifecycle",
                    json={"connection_id": "sess-41", "status": "failed", "exit_code": 1,
                          "completion_reason": "join_failure",
                          "timestamp": "2026-10-14T10:05:00.000Z"})
    assert r.status_code == 200, r.text
    assert _deleted(store, storage, mid)
    assert asyncio.run(app.state.complete_left_deferred()) == 0, "nothing is left for the retry"


def test_a_meeting_a_stop_ended_without_a_bot_is_deleted_by_the_retry():
    mid, repo, store, storage, app, client = _world()
    _ask_delete(client)
    store._meetings[mid]["status"] = "failed"            # ended by the stop itself: no callback comes
    assert asyncio.run(app.state.complete_left_deferred()) == 1
    assert _deleted(store, storage, mid)


def test_the_retry_leaves_a_running_meeting_and_one_nobody_deleted():
    mid, repo, store, storage, app, client = _world()
    _ask_delete(client)                                  # still running: the end does it
    assert asyncio.run(app.state.complete_left_deferred()) == 0
    assert storage.blobs
    other, _, other_store, other_storage, other_app, _ = _world()
    other_store._meetings[other]["status"] = "completed"
    assert asyncio.run(other_app.state.complete_left_deferred()) == 0
    assert other_storage.blobs


def test_deletions_that_keep_failing_do_not_hold_up_the_others(monkeypatch):
    """Three older meetings whose recordings lie in another store fail on every pass. The pass tries two at a
    time; the ones that failed go after the rest, so the newer meeting is deleted by the second pass."""
    from vexa_meeting_api.outputs.transcripts import ports

    monkeypatch.setattr(ports, "DEFERRED_DELETES_PER_PASS", 2)
    mid, repo, store, storage, app, client = _world()        # its bot still runs: not a candidate
    asked = {"delete_when_ended": {"requested_at": "2026-10-14T10:00:00Z"}}
    for stuck in (2, 3, 4):
        store.seed_meeting(meeting_id=stuck, user_id=OWNER, platform="zoom", native_meeting_id=f"n{stuck}",
                           status="completed", data={**asked, "recordings": [{"id": stuck, "media_files": [
                               {"type": "audio", "storage_backend": "gcs", "storage_path": "x/a.wav"}]}]})
    store.seed_meeting(meeting_id=10, user_id=OWNER, platform="zoom", native_meeting_id="n10",
                       status="failed", data=dict(asked))

    assert asyncio.run(app.state.complete_left_deferred()) == 0
    assert asyncio.run(app.state.complete_left_deferred()) == 1
    assert store._meetings[10]["data"]["artifact_deletion"]["state"] == "completed"
    assert all("completed" != store._meetings[n]["data"].get("artifact_deletion", {}).get("state") for n in (2, 3, 4))


def test_a_meeting_that_just_ended_is_left_to_its_own_end():
    from datetime import datetime, timezone

    mid, repo, store, storage, app, client = _world()
    _ask_delete(client)
    store._meetings[mid]["status"] = "completed"
    store._meetings[mid]["updated_at"] = datetime.now(timezone.utc).isoformat()
    assert asyncio.run(app.state.complete_left_deferred()) == 0
    assert storage.blobs


def test_a_deletion_that_waits_for_a_legal_hold_is_not_tried_again_each_pass():
    """The retention sweep finishes it once the hold is lifted; trying it here would only be refused, each pass."""
    from vexa_meeting_api.outputs.transcripts.ports import WAITS_FOR_HOLD, deferred_delete_left

    asked = {"delete_when_ended": {"requested_at": "2026-12-24T10:00:00Z"}}
    assert deferred_delete_left("completed", asked)
    held = {"delete_when_ended": {**asked["delete_when_ended"], WAITS_FOR_HOLD: True}}
    assert not deferred_delete_left("completed", held)
    assert not deferred_delete_left("failed", {**held, "artifact_deletion": {"state": "pending"}})
