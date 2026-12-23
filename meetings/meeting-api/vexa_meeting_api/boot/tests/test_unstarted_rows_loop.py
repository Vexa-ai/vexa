"""The stop-reconcile loop ends old `requested` rows only with RECONCILE_END_OLD_UNSTARTED on. Offline:
one tick of the shipped loops, as vexa_meeting_api/boot/tests/test_auto_join_loop.py runs them."""
from __future__ import annotations

import asyncio
import types

import pytest

import vexa_meeting_api.__main__ as main_mod
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT
from vexa_meeting_api.boot.tests.test_auto_join_loop import _fake_app, _FakeRedis, _StopLoop


@pytest.mark.parametrize("switch,status", [(None, "requested"), ("", "requested"), ("0", "requested"),
                                           ("1", "failed")])
async def test_one_tick_of_the_loop(monkeypatch, switch, status):
    if switch is None:
        monkeypatch.delenv("RECONCILE_END_OLD_UNSTARTED", raising=False)
    else:
        monkeypatch.setenv("RECONCILE_END_OLD_UNSTARTED", switch)
    repo = InMemoryMeetingRepo()
    row = await repo.create_meeting(user_id=7, platform="google_meet", native_meeting_id="m", data={})
    ended = await repo.create_meeting(user_id=7, platform="google_meet", native_meeting_id="n",
                                      data={WORKLOAD_LEFT: "w"})
    await repo.fail_meeting(meeting_id=ended["id"], reason="x")
    runtime = FakeRuntimeClient()
    asked = []
    listed = repo.list_unstarted

    async def list_unstarted():
        asked.append(True)
        return await listed()
    repo.list_unstarted = list_unstarted

    async def none_stopping(**kw):
        return []
    repo.list_stale_stopping = none_stopping
    sleep = asyncio.sleep

    async def stop(*a, **k):
        raise _StopLoop()
    monkeypatch.setattr(asyncio, "sleep", stop)
    app = _fake_app()

    async def apply(*a, **k):
        return 200, {}
    app.state.apply_lifecycle_event = apply
    main_mod._attach_background_loops(
        app, transcript_store=types.SimpleNamespace(), segment_bus=types.SimpleNamespace(),
        redis_client=_FakeRedis(), meeting_repo=repo, runtime=runtime, service_authority=None,
        system_webhook_sink=None, session_factory=None, storage=None)
    async with app.router.lifespan_context(app):
        await sleep(0.05)
    assert asked
    assert (await repo.get_meeting(row["id"]))["status"] == status
    # What a new start left behind is deleted with the switch off too.
    assert runtime.deleted == ["w"] and WORKLOAD_LEFT not in (await repo.get_meeting(ended["id"]))["data"]
