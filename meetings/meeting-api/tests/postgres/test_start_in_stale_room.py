"""A new start in the room of the account's own old `requested` row, which has no session, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

import asyncio
import json
import types

import pytest

from vexa_meeting_api.bots.spawn.ports import START_HEARD, WORKLOAD_LEFT
from vexa_meeting_api.bots.lifecycle.stop import router as stop_router
from vexa_meeting_api.bots.lifecycle.machine import TransitionSource
from vexa_meeting_api.bots.lifecycle.reconcile import workloads_left_sweep
from tests.postgres.test_unstarted_requests import LOG, A, B, _old, _Runtime, _stop, _token_secret  # noqa: F401
from tests.postgres.test_seat_count import SEATS, USER, _run, pytestmark  # noqa: F401

MARKS = {WORKLOAD_LEFT: "w", START_HEARD: {"workload": "w", "heard": ["no_answer"]}}
NEW, NONE_ENDED, AN_ENDED_RUN = "new", "continued, with no ended run", "continued, with an ended run"


async def _stale(c, **cols):
    mid = await c.row(A, **{"status": "requested", **cols})
    await _old(c, mid)
    return mid


async def _start(c, how, native=A, limit=5):
    """One start; what it does after its answer is done when this returns."""
    r = await c.client.post("/bots", headers={"x-user-id": str(USER), "x-user-limits": str(limit)}, json={
        "platform": "google_meet", "native_meeting_id": native, "bot_name": "b", "continue_meeting": how != NEW})
    while stop_router._spawned:
        await asyncio.sleep(0.01)
    return r


async def _room(c):
    """The account's rows for the room that hold a seat."""
    return [r["id"] for r in await c.repo.find_active_rows(USER, "google_meet", A) if r["status"] in SEATS]


@pytest.mark.parametrize("workload", [None, "w"], ids=["no workload", "a workload"])
@pytest.mark.parametrize("how", [NEW, NONE_ENDED, AN_ENDED_RUN])
def test_the_start_runs_and_ends_the_old_row(monkeypatch, how, workload):
    async def body(c):
        runtime = _Runtime(c, "running", monkeypatch)
        old = await _stale(c, bot_container_id=workload)
        ended = await c.row(A, status="completed") if how == AN_ENDED_RUN else None
        r = await _start(c, how)
        assert r.status_code == 201, r.text
        assert "ended_stale" not in r.json() and len(c.runtime.specs) == 1
        assert await _room(c) == [r.json()["id"]] and r.json()["id"] != old
        assert ended is None or r.json()["id"] == ended
        row = await c.repo.get_meeting(old)
        assert row["status"] == "failed" and row["end_time"]
        assert row["data"]["completion_reason"] == "stopped" and row["data"]["failure_stage"] == "requested"
        assert "new start" in row["data"]["failure_reason"]
        assert runtime.asked == ([workload] if workload else [])
        assert row["bot_container_id"] == workload and "workload_left" not in row["data"]

    _run(body)


@pytest.mark.parametrize("how", [NEW, AN_ENDED_RUN])
def test_two_starts_at_once_give_one_bot(how):
    async def body(c):
        for _ in range(5):
            old = await _stale(c)
            if how == AN_ENDED_RUN:
                await c.row(A, status="completed")
            before = len(c.runtime.specs)
            answers = await asyncio.gather(_start(c, how), _start(c, how))
            assert sorted(a.status_code for a in answers) == [201, 409], [a.text for a in answers]
            assert len(c.runtime.specs) == before + 1 and len(await _room(c)) == 1
            assert await c.status(old) == "failed"
            await c.sql("DELETE FROM meeting_sessions")
            await c.sql("DELETE FROM meetings")

    _run(body)


@pytest.mark.parametrize("how", [NEW, AN_ENDED_RUN])
@pytest.mark.parametrize("row", ["a session", "younger than an hour"])
def test_any_other_requested_row_is_still_a_conflict(row, how):
    async def body(c):
        mid = await c.row(A, status="requested", bot_container_id="w")
        if row == "a session":
            await c.repo.create_session(meeting_id=mid, session_uid="s-1")
            await _old(c, mid)
        else:
            await c.sql("UPDATE meetings SET updated_at = now()::timestamp - interval '59 minutes'")
        if how == AN_ENDED_RUN:
            await c.row(A, status="completed")
        assert (await _start(c, how)).status_code == 409
        assert await c.status(mid) == "requested" and not c.runtime.specs and not c.runtime.deleted

    _run(body)


def test_the_row_is_judged_once_it_is_locked():
    """A session written while the start waits for the row makes it a started one."""
    async def body(c):
        from sqlalchemy import text

        mid = await _stale(c)
        async with c.sf() as db:
            await db.execute(text("SELECT 1 FROM meetings WHERE id = :m FOR UPDATE"), {"m": mid})
            start = asyncio.ensure_future(_start(c, NEW))
            await asyncio.sleep(0.5)
            assert not start.done()
            await db.execute(text("INSERT INTO meeting_sessions (meeting_id, session_uid) VALUES (:m, 's-1')"),
                             {"m": mid})
            await db.commit()
        assert (await start).status_code == 409
        assert await c.status(mid) == "requested" and not c.runtime.specs

    _run(body)


@pytest.mark.parametrize("how", [NEW, AN_ENDED_RUN])
@pytest.mark.parametrize("why", ["the limit", "an error in the transaction"])
def test_a_start_that_is_refused_ends_nothing(monkeypatch, how, why):
    async def body(c):
        runtime = _Runtime(c, "running", monkeypatch)
        old = await _stale(c, bot_container_id="w")
        if how == AN_ENDED_RUN:
            await c.row(A, status="completed")
        before = await c.repo.get_meeting(old)
        if why == "the limit":
            assert (await _start(c, NEW, B)).status_code == 201
            assert (await _start(c, how, limit=1)).status_code == 429
        else:
            def broken(*a, **kw):
                raise RuntimeError("no session")
            monkeypatch.setattr("vexa_meeting_api.bots.spawn.sql.seats.new_session", broken)
            with pytest.raises(RuntimeError, match="no session"):
                await _start(c, how)
        assert await c.repo.get_meeting(old) == before and not runtime.asked

    _run(body)


def test_another_accounts_row_for_the_room_is_left_alone(monkeypatch):
    async def body(c):
        runtime = _Runtime(c, "running", monkeypatch)
        theirs = await _stale(c, bot_container_id="w")
        await c.sql("UPDATE meetings SET user_id = :u, updated_at = updated_at WHERE id = :m", u=USER + 1, m=theirs)
        other_room = await c.row(B, status="requested", bot_container_id="w2")
        await _old(c, other_room)
        assert (await _start(c, NEW)).status_code == 201
        assert [await c.status(m) for m in (theirs, other_room)] == ["requested"] * 2 and not runtime.asked

    _run(body)


@pytest.mark.parametrize("then", ["running", "gone"])
def test_a_workload_that_could_not_be_deleted_is_deleted_by_the_sweep(monkeypatch, then):
    """``gone``: the runtime does not know the workload any more."""
    async def body(c):
        runtime = _Runtime(c, "silent", monkeypatch)
        old = await _stale(c, bot_container_id="w")
        r = await _start(c, NEW)
        assert r.status_code == 201 and len(c.runtime.specs) == 1
        before = await c.repo.get_meeting(old)
        for _ in range(3):
            assert await workloads_left_sweep(c.repo, c.runtime, log=LOG) == 0
            assert await c.repo.get_meeting(old) == before, "no answer: asked again at the next tick"
        assert before["data"][WORKLOAD_LEFT] == "w"
        runtime.answer = then
        assert await workloads_left_sweep(c.repo, c.runtime, log=LOG) == 1
        assert c.runtime.deleted == (["w"] if then == "running" else [])
        after = await c.repo.get_meeting(old)
        before["data"].pop(WORKLOAD_LEFT)
        assert after == before and await c.repo.list_workloads_left() == []
        runtime.asked.clear()
        assert await workloads_left_sweep(c.repo, c.runtime, log=LOG) == 0 and not runtime.asked
        assert await _room(c) == [r.json()["id"]]

    _run(body)


class _Sent:
    """Both webhook targets: the customer's and the system's."""

    def __init__(self):
        self.bodies = []

    def parts(self, _sf):
        from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
        from vexa_meeting_api.events.webhooks import WebhookSink

        async def send(url, body, headers):
            self.bodies.append((url, body.decode()))
            return types.SimpleNamespace(status_code=200)
        return {
            "webhook_sink": WebhookSink(send, resolver=lambda _host: ["93.184.216.34"]),
            "system_webhook_sink": SystemWebhookFanout([
                SystemWebhookSink(url="http://webapp:3000/h", secret="s", transport=send, allow_private_http=True),
                SystemWebhookSink(name="brain", url="https://brain.example/h", secret="s", transport=send)])}


HOOK = {"webhook_url": "https://customer.example/h", "webhook_events": {
    "meeting.completed": True, "meeting.status_change": True, "bot.failed": True}}


def test_the_row_ends_as_its_owners_stop_ends_it(monkeypatch):
    """The same record but for the reason's words; both tell the operator's named targets the same, and neither
    sends the customer, or the target billing reads, anything."""
    sent = _Sent()

    async def body(c):
        _Runtime(c, "running", monkeypatch)
        rows = []
        for act in (_stop, lambda c, native: _start(c, NEW, native)):
            mid = await _stale(c, bot_container_id="w", data=dict(HOOK))
            assert (await act(c, A)).status_code in (200, 201)
            await asyncio.sleep(0.2)
            told = [(url, json.loads(b)["data"]) for url, b in sent.bodies]
            told = [(url, d) for url, d in told if d["meeting"]["id"] == mid]
            sent.bodies.clear()
            assert told and {url for url, _ in told} == {"https://brain.example/h"}
            for _, d in told:
                d["meeting"] = {k: v for k, v in d["meeting"].items() if k not in ("id", "created_at", "end_time")}
                d.get("status_change", {}).pop("timestamp", None)
            row = await c.repo.get_meeting(mid)
            data = {k: v for k, v in row["data"].items() if k not in ("failure_reason", "stop_requested_at")}
            rows.append((row["status"], row["start_time"], bool(row["end_time"]), set(row["data"]), data,
                         told))
        assert rows[0] == rows[1]

    _run(body, sent.parts)


def test_the_mark_is_in_no_webhook():
    sent = _Sent()

    async def body(c):
        mid = await c.row(A, status="active", data={**HOOK, **MARKS})
        await c.repo.create_session(meeting_id=mid, session_uid="s-1")
        for status, more in (("active", {}), ("completed", {"completion_reason": "stopped"})):
            code, answer = await c.client._transport.app.state.apply_lifecycle_event(
                {"connection_id": "s-1", "status": status, "timestamp": "2026-07-29T10:00:00.000Z", **more},
                transition_source=TransitionSource.BOT_CALLBACK)
            assert code == 200 and not [k for k in MARKS if k in json.dumps(answer)]
        await asyncio.sleep(0.2)
        assert {url for url, _ in sent.bodies} == {
            "https://customer.example/h", "http://webapp:3000/h", "https://brain.example/h"}
        assert not [(b, k) for b in sent.bodies for k in MARKS if k in b[1]]

    _run(body, sent.parts)


def _all_parts(sf):
    from vexa_meeting_api.outputs.recordings.adapters import SqlAlchemyRecordingRepo
    from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage

    return {"recording_repo": SqlAlchemyRecordingRepo(sf), "storage": InMemoryStorage()}


def test_the_mark_is_in_no_answer():
    """Every GET of the app, and the writes that answer with a meeting, as its owner, as a person it is
    shared with and as a member of its workspace."""
    async def body(c):
        import io
        import zipfile

        mid = await c.row(A, status="failed", bot_container_id="w", data={
            **MARKS, "title": "t", "stop_requested": True, "completion_reason": "stopped",
            "transcript_viewers": [8], "workspace_id": "ws"})
        owner, viewer = {"x-user-id": str(USER)}, {"x-user-id": "8"}
        member = {"x-user-id": "9", "x-user-workspaces": "ws"}
        assert len(await c.repo.list_workloads_left()) == 1

        def routes(items):
            for r in items:
                if hasattr(r, "original_router"):
                    yield from routes(r.original_router.routes)
                elif hasattr(r, "routes"):
                    yield from routes(r.routes)
                else:
                    yield r
        gets = {r.path for r in routes(c.client._transport.app.routes) if "GET" in (getattr(r, "methods", None) or ())}
        answered = {}
        for who, headers in (("owner", owner), ("viewer", viewer), ("member", member)):
            for path in sorted(gets):
                url = path.replace("{meeting_id}", str(mid)).replace("{platform}", "google_meet").replace(
                    "{native_meeting_id}", A)
                if "{" in url or "stream" in url or path == "/link/events":      # no ids, waits 25 s
                    continue
                r = await c.client.get(url, headers=headers, params={"q": "t"} if "search" in url else {})
                content = r.content
                if content[:2] == b"PK":
                    z = zipfile.ZipFile(io.BytesIO(content))
                    content = b"".join(z.read(n) for n in z.namelist())
                assert not [k for k in MARKS if k.encode() in content], (who, path)
                if r.status_code == 200:
                    answered.setdefault(who, set()).add(path)
        one = {"/meetings", "/meetings/{meeting_id}", "/transcripts/by-id/{meeting_id}",
               "/transcripts/{platform}/{native_meeting_id}"}
        assert answered["owner"] >= one | {"/meetings/{meeting_id}/export", "/bots", "/bots/status",
                                           "/meetings/{meeting_id}/access"}, answered
        assert answered["viewer"] >= one and answered["member"] >= one - {
            "/transcripts/{platform}/{native_meeting_id}"}, answered
        native = f"/meetings/google_meet/{A}"
        codes = []
        for method, path, payload in (
                ("POST", f"/meetings/{mid}/annotate", {"title": "u"}), ("POST", f"{native}/annotate", {"title": "u"}),
                ("POST", f"/meetings/{mid}/export", None), ("PATCH", f"/meetings/{mid}", {"title": "u"}),
                ("PUT", f"{native}/intent", {"intent": "idle"}), ("POST", f"/meetings/{mid}/share", {}),
                ("POST", f"{native}/workspace", {"workspace_id": None}), ("POST", f"{native}/docs", {"path": "p"}),
                ("POST", "/bots", {"platform": "google_meet", "native_meeting_id": A, "bot_name": "b"}),
                ("DELETE", f"/bots/google_meet/{A}", None), ("DELETE", f"/meetings/{mid}", None)):
            r = await c.client.request(method, path, headers={**owner, "x-user-limits": "5"}, json=payload)
            assert not [k for k in MARKS if k in r.text], (method, path)
            codes.append((method, path, r.status_code))
        assert sum(code < 300 for *_, code in codes) >= 5, codes

    _run(body, _all_parts)


@pytest.mark.parametrize("workload", [None, "w"], ids=["no workload", "a workload"])
@pytest.mark.parametrize("how", [NEW, NONE_ENDED])
def test_a_signed_in_start_beside_an_old_row_that_holds_the_sign_in_is_refused(monkeypatch, how, workload):
    """One stored sign-in, one bot: that row keeps it, and the refusal names the row."""
    async def body(c):
        for k, v in {"BOT_AUTHENTICATED": "true", "BOT_USERDATA_S3_PATH": "p", "BOT_S3_ENDPOINT": "http://minio:9000",
                     "BOT_S3_BUCKET": "vexa", "BOT_S3_ACCESS_KEY": "userdata-key",
                     "BOT_S3_SECRET_KEY": "userdata-secret"}.items():
            monkeypatch.setenv(k, v)
        old = await _stale(c, bot_container_id=workload, data={"auth_userdata_path": "p"})
        r = await _start(c, how)
        assert r.status_code == 409 and f"meeting {old}" in r.text, r.text
        assert await c.status(old) == "requested" and not c.runtime.specs and not c.runtime.deleted
        await c.sql("UPDATE meetings SET data = '{}', updated_at = updated_at")
        assert (await _start(c, how)).status_code == 201, "a row that holds no sign-in is ended as ever"
        assert await c.status(old) == "failed"

    _run(body)


def test_a_row_ended_by_a_start_keeps_the_sign_in_until_its_workload_is_gone(monkeypatch):
    async def body(c):
        runtime = _Runtime(c, "silent", monkeypatch)
        old = await _stale(c, bot_container_id="w", data={"auth_userdata_path": "p"})
        assert (await _start(c, NEW)).status_code == 201, "a start that uses no sign-in"
        assert await c.status(old) == "failed"
        for answer, holds in (("silent", True), ("gone", False)):
            runtime.answer = answer
            await workloads_left_sweep(c.repo, c.runtime, log=LOG)
            assert ((await c.repo.find_active_by_userdata("p")) or {}).get("id") == (old if holds else None)
            assert await c.repo.count_active_by_userdata("p") == int(holds)
        assert await c.repo.count_active_bots(user_id=USER) == 1

    _run(body)
