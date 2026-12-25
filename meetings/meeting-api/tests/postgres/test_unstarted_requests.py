"""`requested` meetings with and without a session, and the grace of a stopping one. Through the routes and
the sweeps, on real Postgres.

Opt-in like test_seat_count_postgres.py, whose app and helpers it uses."""
from __future__ import annotations

import asyncio
import importlib
import logging
from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.bots.lifecycle.stop import teardown
from tests.postgres.test_seat_count import H, USER, _run, pytestmark  # noqa: F401

A, B = "aaa-aaaa-aaa", "bbb-bbbb-bbb"
#: A plan's start a week ahead, so it never turns into a past date.
PLANNED_AT = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
LOG = logging.getLogger("requested-rows")


@pytest.fixture(autouse=True)
def _token_secret(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "t" * 32)


async def _old(c, mid):
    await c.sql("UPDATE meetings SET updated_at = now()::timestamp - interval '1 day' WHERE id = :m", m=mid)


async def _stop(c, native):
    r = await c.client.delete(f"/bots/google_meet/{native}", headers=H)
    while teardown.RUNNING:       # what the stop does after its answer
        await asyncio.sleep(0.01)
    return r


async def _sweep(c, **kw):
    """One pass of the general sweep and of the one for rows without a session."""
    from vexa_meeting_api.bots.lifecycle import reconcile
    from vexa_meeting_api.bots.lifecycle.status import TransitionSource

    apply = c.client._transport.app.state.apply_lifecycle_event

    async def post(body):
        return (await apply(body, transition_source=TransitionSource.RUNTIME_DESTROY,
                            force_terminal_on_destroy=True))[0]
    await reconcile.reconcile_stale_nonterminal_sweep(
        c.repo, c.runtime, post, stop_grace=45, active_grace=300, preactive_grace=660, log=LOG)
    await reconcile.unstarted_sweep(c.repo, c.runtime, log=LOG, last={}, **{"end_old": False, **kw})


@pytest.mark.parametrize("flagged", [False, True], ids=["first stop", "flagged by an earlier stop"])
def test_a_stop_ends_a_requested_meeting_that_has_no_bot(flagged):
    async def body(c):
        mid = await c.row(A, status="requested", data={"stop_requested": True} if flagged else {})
        assert (await c.post(B)).status_code == 429
        assert (await _stop(c, A)).status_code == 200
        row = await c.repo.get_meeting(mid)
        assert (row["status"], row["data"]["completion_reason"]) == ("failed", "stopped")
        assert (await c.post(B)).status_code == 201

    _run(body)


@pytest.mark.parametrize("has", ["session", "workload"])
def test_a_stop_leaves_a_started_row_to_its_bot(has):
    async def body(c):
        mid = await c.row(A, status="requested", **({"bot_container_id": "w"} if has == "workload" else {}))
        if has == "session":
            await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        await _stop(c, A)
        row = await c.repo.get_meeting(mid)
        assert row["status"] == "requested" and row["data"]["stop_requested"] is True

    _run(body)


class _Crash(BaseException):
    """The process dying: nothing after it runs."""


@pytest.mark.parametrize("how", ["new", "a plan", "continued"])
def test_a_start_that_ends_early_is_ended_by_the_sweep(monkeypatch, how):
    service = importlib.import_module("vexa_meeting_api.bots.spawn.request_bot")   # the package exports the function

    async def dies(*a, **k):
        raise _Crash()

    async def body(c):
        if how == "a plan":
            await c.row(A, status="scheduled", data={"scheduled_at": PLANNED_AT})
        if how == "continued":
            mid = await c.row(A, status="completed", data={"completion_reason": "left_alone"})
            await c.repo.create_session(meeting_id=mid, session_uid="s-first")
        with monkeypatch.context() as m:
            m.setattr(service, "refuse_if_stopped", dies)
            with pytest.raises(BaseException):  # the middleware wraps it in a group
                await c.post(A, continue_meeting=how == "continued")
        row = await c.repo.find_active(USER, "google_meet", A)
        assert row["status"] == "requested" and not c.runtime.specs
        await _sweep(c)
        assert await c.status(row["id"]) == "requested", "inside the grace"
        assert (await c.post(B)).status_code == 429
        await _old(c, row["id"])
        await _sweep(c)
        assert await c.status(row["id"]) == "failed"
        assert (await c.post(B)).status_code == 201

    _run(body)


def test_one_start_writes_one_session():
    async def body(c):
        mid = (await c.post(A)).json()["id"]
        assert len(await c.repo.list_sessions(meeting_id=mid)) == 1
        await c.status(mid, "completed")
        assert (await c.post(A, continue_meeting=True)).status_code == 201
        assert len(await c.repo.list_sessions(meeting_id=mid)) == 2

    _run(body)


def test_old_rows_are_counted_and_left_alone_until_the_switch(caplog):
    async def body(c):
        dead = await c.row(A, status="requested")
        await _old(c, dead)
        fresh = await c.row(B, status="requested")
        placed = await c.row("ccc-cccc-ccc", status="requested", bot_container_id="w")
        with caplog.at_level(logging.WARNING, logger="requested-rows"):
            await _sweep(c)
        assert await c.status(dead) == "requested"
        assert "1 old `requested` rows" in caplog.text and "left alone" in caplog.text
        await _sweep(c, end_old=True)
        assert [await c.status(m) for m in (dead, fresh, placed)] == ["failed", "requested", "requested"]

    _run(body)


@pytest.mark.parametrize("deletes_that_fail", [0, 1])
def test_a_stop_during_a_respawn_stops_the_next_bot(monkeypatch, deletes_that_fail):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    monkeypatch.setattr(teardown, "TEARDOWN_RETRY_S", (0.0,))

    async def body(c):
        delete, left = c.runtime.delete_workload, [deletes_that_fail]

        async def flaky(workload):
            if left[0]:
                left[0] -= 1
                raise RuntimeError("runtime away")
            await delete(workload)
        c.runtime.delete_workload = flaky
        mid = await c.row(A, status="joining", bot_container_id="mtg-1-second", data={meet_respawn.KEY: {
            "state": meet_respawn.SPAWNING, "attempts": [{"workload_id": "mtg-1-first"}]}})
        await c.repo.create_session(meeting_id=mid, session_uid="s-second")
        assert (await _stop(c, A)).status_code == 200
        assert await c.status(mid) == "failed"
        assert c.runtime.deleted == ["mtg-1-second"]

    _run(body)


def test_annotating_a_meeting_does_not_renew_its_stops_grace():
    async def body(c):
        mid = (await c.post(A)).json()["id"]
        await c.status(mid, "active")
        await _stop(c, A)
        assert await c.status(mid) == "stopping"
        await asyncio.sleep(1.2)
        r = await c.client.post(f"/meetings/google_meet/{A}/annotate", headers=H, json={"title": "renamed"})
        assert r.status_code == 200, r.text
        assert [m for m, *_ in await c.repo.list_stale_stopping(older_than_seconds=1)] == [mid]
        assert [m for m, *_ in await c.repo.list_stale_nonterminal(stop_grace=1, active_grace=300)] == [mid]

    _run(body)


def test_a_stop_from_before_the_time_was_kept_still_has_its_grace():
    async def body(c):
        mid = await c.row(A, status="stopping", data={"stop_requested": True})
        await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        assert await c.repo.list_stale_stopping(older_than_seconds=45) == []
        await _old(c, mid)
        assert [m for m, *_ in await c.repo.list_stale_stopping(older_than_seconds=45)] == [mid]

    _run(body)


class _Storage:
    async def upload(self, key, data, *, content_type):
        pass


async def _chunk(c, session, seq):
    from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo
    from vexa_meeting_api.outputs.recordings.upload import upload_chunk

    return await upload_chunk(SqlAlchemyRecordingRepo(c.sf), _Storage(), token_meeting_id=None,
                              session_uid=session, data=b"x", media_type="audio", media_format="webm",
                              chunk_seq=seq, is_final=False)


async def _stopped(c, ago):
    """A bot that was told to leave ``ago`` seconds ago."""
    mid = await c.row(A, status="stopping", data={"stop_requested": True})
    await c.repo.create_session(meeting_id=mid, session_uid="s-1")
    await c.sql("UPDATE meetings SET data = data || jsonb_build_object('stop_requested_at',"
                  " to_char(now() AT TIME ZONE 'UTC' - make_interval(secs => :s),"
                  " 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"+00:00\"')) WHERE id = :m", m=mid, s=float(ago))
    return mid


async def _due(c, grace=45):
    one = [m for m, *_ in await c.repo.list_stale_stopping(older_than_seconds=grace)]
    other = [m for m, *_ in await c.repo.list_stale_nonterminal(stop_grace=grace, active_grace=300)]
    assert one == other
    return one


def test_a_stopping_bot_that_still_uploads_its_recording_is_waited_for():
    async def body(c):
        mid = await _stopped(c, ago=60)
        assert await _due(c) == [mid]
        await _chunk(c, "s-1", 1)
        assert await _due(c) == []

    _run(body)


def test_what_is_not_the_bots_write_does_not_renew_the_grace():
    async def body(c):
        from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo

        mid = await _stopped(c, ago=60)
        r = await c.client.post(f"/meetings/google_meet/{A}/annotate", headers=H, json={"title": "renamed"})
        assert r.status_code == 200, r.text
        # What reading the recording's master writes (finalize-on-read).
        await SqlAlchemyRecordingRepo(c.sf).mutate_recordings(mid, lambda recs: (recs, None))
        assert await _due(c) == [mid]

    _run(body)


def test_a_bot_that_never_stops_uploading_is_due_at_the_maximum():
    async def body(c):
        mid = await _stopped(c, ago=124)
        await _chunk(c, "s-1", 1)
        assert await _due(c) == []
        await c.sql("DELETE FROM meeting_sessions")
        await c.sql("DELETE FROM meetings")
        mid = await _stopped(c, ago=126)
        await _chunk(c, "s-1", 1)
        assert await _due(c) == [mid]
        assert await _due(c, grace=200) == []      # a longer configured grace wins

    _run(body)


def test_a_stop_without_redis_still_deletes_the_workload(monkeypatch):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn
    from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher

    async def away(self, channel, message):
        raise ConnectionError("redis away")
    monkeypatch.setattr(InMemoryCommandPublisher, "publish", away)

    async def body(c):
        mid = await c.row(A, status="joining", bot_container_id="mtg-1-second", data={meet_respawn.KEY: {
            "state": meet_respawn.SPAWNING, "attempts": [{"workload_id": "mtg-1-first"}]}})
        await c.repo.create_session(meeting_id=mid, session_uid="s-second")
        assert (await _stop(c, A)).status_code == 503
        assert await c.status(mid) == "failed" and c.runtime.deleted == ["mtg-1-second"]

    _run(body)


@pytest.mark.parametrize("read,now,then", [
    ("requested", "failed", "failed"), ("active", "completed", "completed"),
    ("requested", "joining", "joining"), ("awaiting_admission", "active", "stopping")])
def test_a_stop_does_not_write_back_the_status_it_read(read, now, then):
    async def body(c):
        mid = await c.row(A, status=read, bot_container_id="w")
        await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        sessions = c.repo.list_sessions

        async def moved(**kw):
            await c.status(mid, now)
            c.repo.list_sessions = sessions
            return await sessions(**kw)
        c.repo.list_sessions = moved
        assert (await _stop(c, A)).status_code == 200
        row = await c.repo.get_meeting(mid)
        assert row["status"] == then
        assert bool(row["data"].get("stop_requested")) is (then not in ("failed", "completed"))

    _run(body)


class _Runtime:
    """What the runtime answers about the workload a row names."""

    def __init__(self, c, answer, monkeypatch):
        monkeypatch.setattr(teardown, "TEARDOWN_RETRY_S", (0.0,))
        self.asked, self.answer, self._delete = [], answer, c.runtime.delete_workload
        c.runtime.delete_workload = self

    async def __call__(self, workload):
        from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown

        self.asked.append(workload)
        if self.answer == "gone":
            raise WorkloadUnknown(workload)
        if self.answer == "silent":
            raise RuntimeError("no answer")
        await self._delete(workload)


@pytest.mark.parametrize("by", ["stop", "stop of a flagged row", "sweep"])
@pytest.mark.parametrize("answer", ["gone", "running", "silent"])
def test_a_requested_meeting_without_a_session_that_names_a_workload(monkeypatch, by, answer):
    async def body(c):
        runtime = _Runtime(c, answer, monkeypatch)
        mid = await c.row(A, status="requested", bot_container_id="w",
                          data={"stop_requested": True} if "flagged" in by else {})
        await _old(c, mid)

        async def act():
            if by == "sweep":
                await _sweep(c, end_old=True)
            else:
                assert (await _stop(c, A)).status_code == 200
        await act()
        row = await c.repo.get_meeting(mid)
        assert set(runtime.asked) == {"w"}
        if answer != "silent":
            assert row["status"] == "failed"
            assert row["data"]["completion_reason"] == ("start_failed" if by == "sweep" else "stopped")
            return
        assert row["status"] == "requested" and row["bot_container_id"] == "w"
        assert (await c.post(B)).status_code == 201, "it holds no seat meanwhile, stopped or not"
        runtime.answer = "gone"
        await act()
        assert await c.status(mid) == "failed"

    _run(body)


@pytest.mark.parametrize("change", ["fresh", "a session", "another workload", "joining"])
def test_such_a_meeting_is_ended_only_if_it_still_is_one(monkeypatch, change):
    async def body(c):
        runtime = _Runtime(c, "gone", monkeypatch)
        mid = await c.row(A, status="requested", bot_container_id="w")
        if change != "fresh":
            await _old(c, mid)

        async def moves(workload):
            from vexa_meeting_api.bots.spawn.ports import WorkloadUnknown

            if change == "a session":
                await c.repo.create_session(meeting_id=mid, session_uid="s-1")
            elif change == "another workload":
                await c.repo.set_bot_container(meeting_id=mid, bot_container_id="w2")
            elif change == "joining":
                await c.status(mid, "joining")
            raise WorkloadUnknown(workload)
        c.runtime.delete_workload = moves
        await _stop(c, A)
        assert await c.status(mid) != "failed"

    _run(body)


def test_the_workloads_id_is_on_the_row_before_the_workload_exists():
    async def body(c):
        create, seen = c.runtime.create_workload, []

        async def looks(spec):
            row = await c.repo.find_active(USER, "google_meet", A)
            seen.append(row["bot_container_id"] == spec["workloadId"])
            return await create(spec)
        c.runtime.create_workload = looks
        assert (await c.post(A)).status_code == 201
        assert seen == [True]

    _run(body)


def test_a_start_that_ends_after_the_create_leaves_a_workload_the_stop_deletes(monkeypatch):
    async def body(c):
        create = c.runtime.create_workload

        async def then_ends(spec):
            await create(spec)
            raise _Crash()
        c.runtime.create_workload = then_ends
        with pytest.raises(BaseException):
            await c.post(A)
        await _stop(c, A)
        assert c.runtime.deleted == [c.runtime.specs[0]["workloadId"]]

    _run(body)


def test_a_start_the_runtime_refuses_for_quota_names_no_workload():
    async def body(c):
        c.runtime._quota_exceeded = True
        assert (await c.post(A)).status_code == 429
        assert (await c.repo.find_latest(USER, "google_meet", A))["bot_container_id"] is None

    _run(body)


def _between(state, container):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    return {"status": "joining", "bot_container_id": container, "data": {meet_respawn.KEY: {
        "state": state, "attempts": [{"workload_id": "mtg-1-first"}]}}}


def test_between_two_meet_bots_the_row_ends_after_its_workload_is_gone(monkeypatch):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    async def body(c):
        runtime = _Runtime(c, "silent", monkeypatch)
        mid = await c.row(A, **_between(meet_respawn.PENDING, "mtg-1-first"))
        await c.repo.create_session(meeting_id=mid, session_uid="s-first")
        assert (await _stop(c, A)).status_code == 200
        row = await c.repo.get_meeting(mid)
        assert row["status"] == "joining" and row["data"]["stop_requested"] is True
        runtime.answer = "running"
        await _old(c, mid)
        await _sweep(c)
        row = await c.repo.get_meeting(mid)
        assert (row["status"], row["data"]["completion_reason"]) == ("failed", "stopped")

    _run(body)


@pytest.mark.parametrize("state,container,answer,then", [
    ("pending", "mtg-1-first", "gone", "failed"), ("pending", None, "gone", "failed"),
    ("spawning", "mtg-1-first", "gone", "joining"), ("spawning", "mtg-1-second", "gone", "joining"),
    ("spawning", "mtg-1-second", "running", "failed")])
def test_a_next_bot_that_is_starting_is_ended_by_its_own_start(monkeypatch, state, container, answer, then):
    """The runtime may not know the next workload yet: the start that names it reads the stop after it."""
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    async def body(c):
        _Runtime(c, answer, monkeypatch)
        mid = await c.row(A, **_between({"pending": meet_respawn.PENDING, "spawning": meet_respawn.SPAWNING}[state],
                                        container))
        await c.repo.create_session(meeting_id=mid, session_uid="s-first")
        await _stop(c, A)
        assert await c.status(mid) == then

    _run(body)


def test_a_next_bot_that_reports_during_the_stop_is_stopped_like_any_other(monkeypatch):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    async def body(c):
        runtime = _Runtime(c, "running", monkeypatch)
        mid = await c.row(A, **_between(meet_respawn.SPAWNING, "mtg-1-second"))
        await c.repo.create_session(meeting_id=mid, session_uid="s-second")
        delete = runtime._delete

        async def reports(workload):
            await delete(workload)
            await c.repo.merge_meeting_data(mid, {meet_respawn.KEY: {"state": meet_respawn.RUNNING}})
        runtime._delete = reports
        await _stop(c, A)
        row = await c.repo.get_meeting(mid)
        assert row["status"] == "joining" and row["data"]["stop_requested"] is True

    _run(body)


def test_a_chunk_every_20_s_for_90_s_is_kept_and_a_silent_bot_is_due_after_45_s(monkeypatch):
    """The clock is moved by ageing the stored times, as 20 s passing would."""
    async def body(c):
        async def passes(seconds):
            await c.sql("UPDATE meetings SET data = data || (SELECT jsonb_object_agg(k, to_char("
                        "(data->>k)::timestamptz AT TIME ZONE 'UTC' - make_interval(secs => :s),"
                        " 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"+00:00\"')) FROM unnest(ARRAY["
                        "'stop_requested_at','bot_wrote_at']) k WHERE data ? k)", s=float(seconds))
        mid = await _stopped(c, ago=0)
        for seq in range(1, 5):
            await passes(20)
            assert await _due(c) == []
            await _chunk(c, "s-1", seq)
        await passes(10)
        assert await _due(c) == [], "90 s after the stop"
        await passes(36)
        assert await _due(c) == [mid], "126 s after the stop"
        monkeypatch.setenv("STOP_RECONCILE_MAX_S", "300")
        await _chunk(c, "s-1", 5)
        assert await _due(c) == [], "the maximum is a setting"
        await passes(46)
        assert await _due(c) == [mid], "a bot that went silent"
        await c.sql("DELETE FROM meeting_sessions")
        await c.sql("DELETE FROM meetings")
        mid = await _stopped(c, ago=44)
        assert await _due(c) == []
        await passes(2)
        assert await _due(c) == [mid]

    _run(body)


def test_the_owners_list_does_not_show_the_sweeps_times():
    async def body(c):
        await _stopped(c, ago=5)
        await _chunk(c, "s-1", 1)
        for path in ("/meetings", f"/meetings/{(await c.repo.find_latest(USER, 'google_meet', A))['id']}"):
            answer = (await c.client.get(path, headers=H)).text
            assert "stop_requested_at" not in answer and "bot_wrote_at" not in answer

    _run(body)


class _RedisUsers:
    """The bots' own Redis users: one per start, removed with its run."""

    def __init__(self):
        self.users, self.parts = set(), lambda sf: {"bot_redis": self, "open_callbacks": True}

    async def grant(self, connection_id, meeting_id, token_sec=0):
        self.users.add(connection_id)
        return "redis://u:p@redis:6379/0"

    async def revoke(self, connection_id):
        self.users.discard(connection_id)


async def _start_failed(c, workload):
    r = await c.client.post("/runtime/callback", json={
        "workloadId": workload, "state": "stopped", "stopReason": "start_failed"})
    assert r.status_code == 200


ZOOM = "82345678901"


async def _zoom(c):
    """A start where no next bot follows one that fails (a Meet row would wait for it)."""
    return await c.post(ZOOM, platform="zoom", meeting_url=f"https://us02web.zoom.us/j/{ZOOM}")


def _unanswered(c, before=None):
    """A create that gets no answer; ``before`` happens while it is open."""
    async def create(spec):
        c.runtime.specs.append(spec)
        if before is not None:
            await before(spec["workloadId"])
        raise TimeoutError("runtime did not answer")
    answers, c.runtime.create_workload = c.runtime.create_workload, create
    return answers


class _Kernel:
    """The runtime's delete as the kernel does it: what its ``answer`` says, and a ``destroyed`` callback once
    it looked, whether or not it found the workload."""

    def __init__(self, c, monkeypatch, answer="running"):
        self.inner, self.c = _Runtime(c, answer, monkeypatch), c
        c.runtime.delete_workload = self

    async def __call__(self, workload):
        await self.inner(workload)
        r = await self.c.client.post("/runtime/callback", json={"workloadId": workload, "state": "destroyed"})
        assert r.status_code == 200


async def _settled():
    while teardown.RUNNING:
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("answer", ["running", "silent"])
@pytest.mark.parametrize("first", ["the timeout", "the callback", "a refusal"])
def test_a_start_that_the_runtime_reports_as_failed_frees_its_seat_and_its_workload_is_deleted(
        monkeypatch, first, answer):
    """`start_failed` may only mean that the runtime's own call had no answer: the Pod may run."""
    from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT, SpawnFailed
    from vexa_meeting_api.bots.lifecycle.reconcile import workloads_left_sweep

    redis = _RedisUsers()

    async def body(c):
        kernel = _Kernel(c, monkeypatch, answer)
        answers = _unanswered(c, None if first == "the timeout" else lambda w: _start_failed(c, w))
        if first == "a refusal":
            async def refuses(spec):
                c.runtime.specs.append(spec)
                await _start_failed(c, spec["workloadId"])
                raise SpawnFailed(status=502)
            c.runtime.create_workload = refuses
        r = await _zoom(c)
        assert r.status_code == (201 if first == "the timeout" else 502), r.text
        c.runtime.create_workload = answers
        workload = c.runtime.specs[0]["workloadId"]
        if first == "the timeout":
            assert (await c.post(B)).status_code == 429 and not kernel.inner.asked, "its bot may still come"
            await _start_failed(c, workload)
        await _settled()
        row = await c.repo.find_latest(USER, "zoom", ZOOM)
        assert (row["status"], row["data"]["failure_stage"]) == ("failed", "requested")
        assert set(kernel.inner.asked) == {workload}
        if answer == "silent":
            assert row["data"][WORKLOAD_LEFT] == workload and len(redis.users) == 1, "a bot may still use it"
            await workloads_left_sweep(c.repo, c.runtime, log=LOG)
            assert len(await c.repo.list_workloads_left()) == 1
            kernel.inner.answer = "running"
            await workloads_left_sweep(c.repo, c.runtime, log=LOG)
        assert c.runtime.deleted == [workload] and not redis.users and not await c.repo.list_workloads_left()
        assert (await c.post(B)).status_code == 201
        listed = (await c.client.get("/meetings", headers=H)).text
        assert "start_heard" not in listed and "workload_left" not in listed

    _run(body, redis.parts)


@pytest.mark.parametrize("reports", ["joining", "active"])
@pytest.mark.parametrize("first", ["the timeout", "the callback"])
def test_a_bot_that_comes_up_after_its_end_is_stopped(monkeypatch, first, reports):
    """Its Pod appears after the delete that found nothing. It reports with its own token, as a bot does."""
    from vexa_meeting_api.doors.inbound.meeting_token import mint_meeting_token
    from tests.postgres.test_start_in_stale_room import _Sent

    redis, sent = _RedisUsers(), _Sent()

    async def body(c):
        kernel = _Kernel(c, monkeypatch)
        _unanswered(c, None if first == "the timeout" else lambda w: _start_failed(c, w))
        await _zoom(c)
        workload = c.runtime.specs[0]["workloadId"]
        await _start_failed(c, workload)
        await _settled()
        row = await c.repo.find_latest(USER, "zoom", ZOOM)
        assert row["status"] == "failed" and kernel.inner.asked == [workload]
        await asyncio.sleep(0.2)
        told = len(sent.bodies)
        (session,) = await c.repo.list_sessions(meeting_id=row["id"])
        token = mint_meeting_token(row["id"], USER, "zoom", ZOOM, secret="t" * 32, session_uid=session)
        r = await c.client.post("/bots/internal/callback/lifecycle", headers={"authorization": f"Bearer {token}"},
                                json={"connection_id": session, "status": reports,
                                      "timestamp": "2026-07-29T10:00:00.000Z"})
        assert r.status_code == 409, r.text
        await _settled()
        assert kernel.inner.asked == [workload, workload] and not await c.repo.list_workloads_left()
        now = await c.repo.get_meeting(row["id"])
        assert {k: now[k] for k in ("status", "start_time", "end_time")} == {
            k: row[k] for k in ("status", "start_time", "end_time")} and now["start_time"] is None
        await asyncio.sleep(0.2)
        assert len(sent.bodies) == told, "nobody is told of it"
        assert await c.repo.count_active_bots(user_id=USER) == 0 and await c.watched() == []

    _run(body, lambda sf: {**sent.parts(sf), **redis.parts(sf)})


@pytest.mark.parametrize("data", [{}, {"start_heard": {"workload": "w-0", "heard": ["start_failed"]}},
                                  {"start_heard": {"workload": "w", "heard": ["no_answer"]}}],
                         ids=["no mark", "another workload's", "only the timeout"])
def test_a_report_after_any_other_end_deletes_nothing(data):
    async def body(c):
        mid = await c.row(A, status="failed", bot_container_id="w", data=data)
        await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        r = await c.client.post("/bots/internal/callback/lifecycle", headers={"x-internal-secret": "i" * 32}, json={
            "connection_id": "s-1", "status": "joining", "timestamp": "2026-07-29T10:00:00.000Z"})
        assert r.status_code == 409, r.text
        await _settled()
        assert c.runtime.deleted == []

    _run(body, lambda sf: {"internal_secret": "i" * 32})


@pytest.mark.parametrize("why", ["another workload", "its bot is joining", "its bot is in the lobby",
                                 "the row went on to another workload"])
def test_a_create_that_started_late_is_not_ended_by_a_start_failed(why):
    from vexa_meeting_api.bots.lifecycle.status import TransitionSource

    redis = _RedisUsers()

    async def body(c):
        _unanswered(c)
        mid = (await _zoom(c)).json()["id"]
        workload, status = c.runtime.specs[0]["workloadId"], "requested"
        if why == "another workload":
            workload = "mtg-0-other"
        elif why == "the row went on to another workload":
            await c.repo.set_bot_container(meeting_id=mid, bot_container_id="mtg-1-next")
        else:
            (sid,) = redis.users
            status = {"its bot is joining": "joining", "its bot is in the lobby": "awaiting_admission"}[why]
            for s in ("joining", "awaiting_admission")[:1 if status == "joining" else 2]:
                code, answer = await c.client._transport.app.state.apply_lifecycle_event(
                    {"connection_id": sid, "status": s,
                     "timestamp": "2026-07-29T10:00:00.000Z"}, transition_source=TransitionSource.BOT_CALLBACK)
                assert code == 200, answer
        await _start_failed(c, workload)
        assert await c.status(mid) == status and len(redis.users) == 1
        assert (await c.post(B)).status_code == 429

    _run(body, redis.parts)


def test_the_next_meet_bot_whose_create_had_no_answer_is_ended_the_same_way():
    """Its row is `joining` from the first one."""
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision as meet_respawn

    redis = _RedisUsers()

    async def body(c):
        mid = await c.row(A, **_between(meet_respawn.RUNNING, "mtg-1-first"))
        await c.repo.create_session(meeting_id=mid, session_uid="s-second")
        await c.sql("UPDATE meetings SET data = jsonb_set(data, '{meet_respawn,rule}', '\"fail\"')")
        assert (await c.repo.note_start(bot_container_id="mtg-1-first", heard="no_answer"))["both"] is False
        await c.repo.set_bot_container(meeting_id=mid, bot_container_id="mtg-1-second")
        for workload in ("mtg-1-first", "mtg-1-second"):
            await _start_failed(c, workload)
            assert await c.status(mid) == "joining", "the second one's create may still be open"
        assert (await c.repo.note_start(bot_container_id="mtg-1-second", heard="no_answer"))["both"] is True
        await _start_failed(c, "mtg-1-second")
        assert await c.status(mid) == "failed"

    _run(body, redis.parts)


def test_a_start_failed_during_an_open_create_leaves_the_row_to_its_start():
    async def body(c):
        from vexa_meeting_api.bots.spawn.ports import SpawnFailed

        seen = []

        async def refuses(spec):
            await _start_failed(c, spec["workloadId"])
            seen.append((await c.repo.find_active(USER, "google_meet", A))["status"])
            raise SpawnFailed(kind="image_missing")
        c.runtime.create_workload = refuses
        r = await c.post(A)
        assert r.status_code == 502 and "its image is not available" in r.text
        row = await c.repo.find_latest(USER, "google_meet", A)
        assert seen == ["requested"] and row["status"] == "failed"
        assert row["data"]["failure_reason"].endswith("its image is not available to the runtime.")

    _run(body, _RedisUsers().parts)


def test_a_write_that_is_not_a_start_does_not_make_an_old_row_young():
    """Whatever edits it, such a row holds no seat, and its owner's stop ends it."""
    async def body(c):
        mid = await c.row(A, status="requested", bot_container_id="w")
        young = await c.row("ccc-cccc-ccc", status="requested")
        await c.repo.create_session(meeting_id=young, session_uid="s-1")
        for m in (mid, young):
            await _old(c, m)
        before = {m: (await c.repo.get_meeting(m)) for m in (mid, young)}
        room = f"/meetings/google_meet/{A}"
        wrote = []

        async def route(method, path, payload):
            r = await c.client.request(method, path, headers=H, json=payload)
            assert r.status_code < 300, (path, r.text)
        writes = {
            "title": lambda: route("POST", f"/meetings/{mid}/annotate", {"title": "t"}),
            "metadata": lambda: route("POST", f"{room}/annotate", {"metadata": {"k": "v"}}),
            "calendar": lambda: c.store.attach_calendar_source(
                USER, mid, calendar_uid="u@x", calendar_sources=[{"id": "1", "name": "Work"}]),
            "share": lambda: route("POST", f"/meetings/{mid}/share", {}),
            "workspace": lambda: c.store.bind_workspace(USER, "google_meet", A, "ws"),
            "a document": lambda: c.store.connect_doc(USER, "google_meet", A, {"path": "p"}),
            "data": lambda: c.repo.merge_meeting_data(mid, {"k": 1}),
        }
        for name, write in writes.items():
            was = await c.repo.get_meeting(mid)
            await write()
            now = await c.repo.get_meeting(mid)
            assert now["data"] != was["data"], name
            assert now["updated_at"] == before[mid]["updated_at"], name
            wrote.append(name)
        assert len(wrote) == 7
        assert await c.repo.count_active_bots(user_id=USER) == 1, "the one with a session"
        await c.repo.merge_meeting_data(young, {"k": 1})
        assert (await c.repo.get_meeting(young))["updated_at"] > before[young]["updated_at"]
        await _stop(c, A)
        row = await c.repo.get_meeting(mid)
        assert row["status"] == "failed" and row["updated_at"] > before[mid]["updated_at"]

    _run(body)


async def _swept_after_a_stop(c, status):
    """One sweep over a stopped, long quiet row whose workload still runs: its status, and what was deleted."""
    c.runtime._workloads = {"w": {"workloadId": "w", "state": "running"}}
    mid = await c.row(A, status=status, bot_container_id="w", data={"stop_requested": True})
    await c.repo.create_session(meeting_id=mid, session_uid="s-1")
    await _old(c, mid)
    await _sweep(c)
    return await c.status(mid), c.runtime.deleted


def test_the_sweep_deletes_a_bot_let_in_after_its_stop():
    """An `active` row with a stop was stopped before it was let in: the stop route writes `stopping` over a bot
    already in the meeting. Its bot is deleted without a question, and the meeting ends as one that took place."""
    async def body(c):
        assert await _swept_after_a_stop(c, "active") == ("completed", ["w"])
    _run(body)


@pytest.mark.parametrize("status", ["joining", "awaiting_admission", "needs_help"])
def test_the_sweep_deletes_a_bot_stopped_on_its_way_in(status):
    """It has no recording to finish. That holds for `needs_help` too: a bot asks for help only on its way in.
    `active` leads to `completed` or `failed` and nowhere else, so a bot that was let in never has this status
    (`test_a_bot_that_was_let_in_cannot_ask_for_help`)."""
    async def body(c):
        assert await _swept_after_a_stop(c, status) == ("failed", ["w"])
    _run(body)


def test_a_stop_during_a_start_whose_workload_is_not_deleted_keeps_the_row_for_the_sweep(monkeypatch):
    async def body(c):
        create = c.runtime.create_workload

        async def stopped_meanwhile(spec):
            mid = (await c.repo.find_active(USER, "google_meet", A))["id"]
            await c.repo.merge_meeting_data(mid, {"stop_requested": True})
            return await create(spec)
        c.runtime.create_workload = stopped_meanwhile
        runtime = _Runtime(c, "silent", monkeypatch)
        assert (await c.post(A)).status_code == 409
        row = await c.repo.find_latest(USER, "google_meet", A)
        assert row["status"] == "requested" and row["bot_container_id"] == c.runtime.specs[0]["workloadId"]
        runtime.answer = "running"
        await _old(c, row["id"])
        await _sweep(c)
        row = await c.repo.get_meeting(row["id"])
        assert (row["status"], row["data"]["completion_reason"]) == ("failed", "stopped")
        assert c.runtime.deleted == [row["bot_container_id"]]

    _run(body)
