"""A long meeting's tape comes in numbered parts while it goes on, and all of them go when the meeting says no."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import mint_meeting_token
from vexa_meeting_api.machinery.read_log.tests.test_raw_copy import ADMIN, LIST, _world
from vexa_meeting_api.machinery.read_log.tests.whole_app import MEETING, OWNER
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive
from vexa_meeting_api.outputs.recordings import (
    SIGNAL_OPEN_MARKER, SIGNAL_OPEN_NO_REFUSAL_MARKER, SIGNAL_PROMOTED_MARKER, SIGNAL_WITHDRAWN_MARKER, build_router, settle_signal_tape_at_end, signal_tape_prefix,
    sweep_signal_tapes,
)
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.signal_tape_budget import DAY_S, WITHDRAWN_FOR_S
from vexa_meeting_api.outputs.recordings.signal_tape_withdrawal import OPEN_FOR_S

FIRST, SECOND = "captured-signal.0001", "captured-signal.0002"


class Call:
    """One bot session of meeting 1 and the routes its bot sends to."""

    def __init__(self, session="sess", *, status="active", data=None, world=None, storage=None):
        self.session = session
        self.repo = world.repo if world else InMemoryRecordingRepo()
        self.repo.seed(meeting_id=1, user_id=7, session_uid=session, status=status, data=data or {})
        self.storage = storage or (world.storage if world else InMemoryStorage())
        self.held = False
        self.prefix = signal_tape_prefix(user_id=7, meeting_id=1, session_uid=session)
        app = FastAPI()
        app.include_router(build_router(self.repo, self.storage, token_secret="s", tape_deleting=self.deleting))
        self.http = TestClient(app)

    @asynccontextmanager
    async def deleting(self, user_id, meeting_id):
        assert (user_id, meeting_id) == (7, 1)
        if self.held:
            raise LegalHoldActive()
        yield

    def auth(self, session=None):
        return {"Authorization": "Bearer " + mint_meeting_token(
            1, 7, "google_meet", "abc", secret="s", session_uid=session or self.session)}

    def send(self, part, body=b"{}", fmt="jsonl", **said):
        return self.http.post(
            "/internal/recordings/upload", headers=self.auth(), files={"file": ("x", body, "application/x-ndjson")},
            data={"metadata": json.dumps({"session_uid": self.session, "media_type": "signal", "part": part, "format": fmt, **said})})

    def withdraw(self, **kw):
        return self.settle(False, **kw)

    def settle(self, keep, **kw):
        return self.http.post("/internal/recordings/signal/settle", headers=self.auth(**kw),
                              json={"session_uid": self.session, "keep": keep})

    def files(self):
        return sorted(k[len(self.prefix):] for k in self.storage.blobs if k.startswith(self.prefix))

    def end(self, reason, fault_days=None):
        asyncio.run(settle_signal_tape_at_end(self.repo, self.storage, deleting=self.deleting, meeting_id=1,
                                              session_uid=self.session, reason=reason, fault_days=fault_days))

    def sweep(self, **kw):
        return asyncio.run(sweep_signal_tapes(self.storage, deleting=self.deleting, now=kw.pop("now", 1000.0), **kw))


def test_a_part_sent_twice_is_stored_once():
    call = Call()
    for _ in range(2):
        assert call.send(FIRST, b"one").status_code == 200
    assert call.send(SECOND, b"two").status_code == 200
    assert call.files() == [SIGNAL_OPEN_MARKER, f"{FIRST}.jsonl", f"{SECOND}.jsonl"]
    assert call.storage.blobs[f"{call.prefix}{FIRST}.jsonl"] == b"one"


@pytest.mark.parametrize("part", ["captured-signal.0000", "captured-signal.1", "captured-signal.00001", "stt.0001",
                                  "captured-signal.0001/../x", "captured-signal.\u0661\u0661\u0661\u0661",
                                  "captured-signal.0001\n", "WITHDRAWN"])
def test_no_other_name_is_a_part(part):
    call = Call()
    assert call.send(part).status_code == 422
    assert call.files() == []


def test_two_bots_of_one_meeting_do_not_share_numbers():
    first = Call("one")
    second = Call("two", world=first)
    first.send(FIRST, b"1")
    second.send(FIRST, b"2")
    assert first.withdraw().json() == {"status": "withdrawn", "deleted": 2}
    assert first.files() == [SIGNAL_WITHDRAWN_MARKER] and second.files() == [SIGNAL_OPEN_MARKER, f"{FIRST}.jsonl"]


def test_a_withdrawn_tape_is_deleted_and_takes_no_later_part():
    call = Call()
    for part in (FIRST, SECOND, "stt"):
        call.send(part)
    call.storage.blobs[call.prefix + SIGNAL_PROMOTED_MARKER] = b""
    assert call.withdraw().json() == {"status": "withdrawn", "deleted": 5}
    assert call.send("captured-signal.0003").status_code == 410
    assert call.withdraw().json() == {"status": "withdrawn", "deleted": 0}
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_a_part_on_its_way_while_the_tape_is_withdrawn_is_not_kept():
    class SlowStore(InMemoryStorage):
        meanwhile = None

        async def upload(self, key, data, *, content_type):
            if self.meanwhile and key.endswith(".jsonl"):
                withdraw, self.meanwhile = self.meanwhile, None
                await withdraw()
            await super().upload(key, data, content_type=content_type)

    call = Call(storage=SlowStore())

    async def withdraw():
        await call.storage.upload(call.prefix + SIGNAL_WITHDRAWN_MARKER, b"", content_type="application/json")

    call.storage.meanwhile = withdraw
    assert call.send(FIRST).status_code == 410
    assert f"{FIRST}.jsonl" not in call.files()
    call.sweep()
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_a_store_that_does_not_say_whether_it_was_withdrawn_takes_no_part():
    class NoList(InMemoryStorage):
        async def list(self, prefix):
            raise RuntimeError("storage is down")

    call = Call(storage=NoList())
    with pytest.raises(RuntimeError):
        call.send(FIRST)
    assert call.files() == []


def test_a_bot_withdraws_its_own_tape_only():
    call = Call()
    call.send(FIRST)
    assert call.withdraw(session="another").status_code == 401
    assert call.http.post("/internal/recordings/signal/settle", json={"session_uid": "sess", "keep": False}).status_code == 401
    assert call.files() == [SIGNAL_OPEN_MARKER, f"{FIRST}.jsonl"]


def test_a_legal_hold_keeps_the_parts_and_the_janitor_deletes_them_after_it():
    call = Call()
    call.send(FIRST)
    call.held = True
    assert call.withdraw().json() == {"status": "held", "deleted": 0}
    assert call.send(SECOND).status_code == 410
    call.sweep(budget_bytes=0, min_age_s=0, max_age_days=0)
    assert call.files() == [SIGNAL_OPEN_MARKER, SIGNAL_WITHDRAWN_MARKER, f"{FIRST}.jsonl"]
    call.held = False
    call.sweep()
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_the_refusal_of_later_parts_goes_long_after_the_meeting():
    call = Call()
    call.withdraw()
    call.sweep(now=WITHDRAWN_FOR_S - DAY_S, max_age_days=1, budget_bytes=0)
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]
    call.sweep(now=WITHDRAWN_FOR_S + DAY_S)
    assert call.files() == []


@pytest.mark.parametrize("reason", ["chat_stop:stop vexa", "chat_notice_not_posted", "chat_not_readable"])
def test_a_run_that_ended_with_a_no_withdraws_what_its_bot_could_not(reason):
    call = Call(status="completed")
    call.send(FIRST)
    call.end(reason, fault_days=30)
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_the_parts_of_a_bot_that_died_where_nobody_could_say_no_stay_and_are_marked():
    call = Call(status="failed")
    call.send(FIRST, can_say_no=False)
    call.end("workload destroyed", fault_days=30)
    call.sweep(now=OPEN_FOR_S + 1000)
    assert call.files() == [SIGNAL_PROMOTED_MARKER, f"{FIRST}.jsonl"]
    assert json.loads(call.storage.blobs[call.prefix + SIGNAL_PROMOTED_MARKER])["why"] == "ended_badly"


@pytest.mark.parametrize("said", [{"can_say_no": True}, {"can_say_no": None}, {}])
def test_a_tape_that_is_never_closed_is_not_kept_where_somebody_could_say_no(said):
    """The bot could not pass a no on, and its last word was lost: to the service that is a bot that died."""
    call = Call(status="failed")
    call.send(FIRST, **said)
    call.end("workload destroyed", fault_days=30)
    call.sweep(now=OPEN_FOR_S - 1000, budget_bytes=0, min_age_s=0, max_age_days=0)
    assert f"{FIRST}.jsonl" in call.files()          # its bot may still be in the meeting
    call.sweep(now=OPEN_FOR_S + 1000)
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]
    assert call.send(SECOND).status_code == 410


def test_a_closed_tape_is_an_ordinary_one():
    call = Call()
    call.send(FIRST)
    assert call.settle(True).json() == {"status": "closed"} == call.settle(True).json()
    call.sweep(now=OPEN_FOR_S + 1000)
    assert call.files() == [f"{FIRST}.jsonl"]
    call.sweep(now=OPEN_FOR_S + 1000, budget_bytes=0)
    assert call.files() == []


def test_a_withdrawn_tape_cannot_be_closed():
    call = Call()
    call.send(FIRST)
    call.held = True
    call.withdraw()
    assert call.settle(True).json() == {"status": "withdrawn"}
    call.held = False
    call.sweep()
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_a_storage_that_was_down_at_the_end_is_made_up_for():
    class Down(InMemoryStorage):
        down = False

        async def list(self, prefix):
            if self.down:
                raise RuntimeError("storage is down")
            return await super().list(prefix)

    call = Call(storage=Down())
    call.send(FIRST)
    call.storage.down = True
    with pytest.raises(RuntimeError):
        call.end("chat_stop:stop")
    call.storage.down = False
    call.sweep(now=OPEN_FOR_S + 1000)
    assert call.files() == [SIGNAL_WITHDRAWN_MARKER]


def test_a_file_that_a_hold_keeps_is_not_deleted_by_a_late_one():
    call = Call()
    call.send(FIRST)
    call.send("stt")

    class Late(InMemoryStorage):
        async def upload(self, key, data, *, content_type):
            await super().upload(key, data, content_type=content_type)
            if key.endswith("stt.jsonl"):
                await super().upload(call.prefix + SIGNAL_WITHDRAWN_MARKER, b"", content_type="x")

    call.held, call.storage.__class__ = True, Late
    assert call.send("stt").status_code == 410
    assert "stt.jsonl" in call.files()


def test_the_end_of_a_run_that_sent_no_part_writes_nothing():
    call = Call(status="failed")
    call.end("chat_stop:stop", fault_days=30)
    call.end(None, fault_days=30)
    assert call.files() == []


def test_an_admin_sees_the_parts_in_order_and_none_of_a_withdrawn_tape():
    world = _world()
    key = signal_tape_prefix(user_id=OWNER, meeting_id=MEETING, session_uid="long")

    def store(name):
        asyncio.run(world.storage.upload(key + name, name.encode(), content_type="x"))

    def listed():
        return {t["session_uid"]: [p["part"] for p in t["parts"]]
                for t in world.ask("GET", LIST, user=ADMIN).json()["tapes"]}

    store(f"{SECOND}.jsonl")
    store(f"{FIRST}.jsonl")
    assert listed()["long"] == [FIRST, SECOND]
    assert world.ask("GET", f"{LIST}/long/{SECOND}", user=ADMIN).content == f"{SECOND}.jsonl".encode()
    store(SIGNAL_OPEN_NO_REFUSAL_MARKER)
    assert listed()["long"] == [FIRST, SECOND]
    store(SIGNAL_OPEN_MARKER)
    assert "long" not in listed()
    del world.storage.blobs[key + SIGNAL_OPEN_MARKER]
    store(SIGNAL_WITHDRAWN_MARKER)
    assert "long" not in listed()
    assert world.ask("GET", f"{LIST}/long/{FIRST}", user=ADMIN).status_code == 404


@pytest.mark.parametrize("reason, left", [("chat_stop:stop", [SIGNAL_WITHDRAWN_MARKER]), (None, [f"{FIRST}.jsonl"])])
def test_the_app_settles_the_tape_when_the_bot_reports_its_end(reason, left):
    world, session = _world(), "run"
    world.recordings.seed(meeting_id=MEETING, user_id=OWNER, session_uid=session)
    asyncio.run(world.meetings.create_session(meeting_id=MEETING, session_uid=session))
    key = signal_tape_prefix(user_id=OWNER, meeting_id=MEETING, session_uid=session)
    asyncio.run(world.storage.upload(f"{key}{FIRST}.jsonl", b"{}", content_type="x"))
    code, answer = asyncio.run(world.app.state.apply_lifecycle_event({
        "connection_id": session, "status": "completed", "completion_reason": "stopped",
        **({"reason": reason} if reason else {})}))
    assert code == 200, answer
    assert sorted(k[len(key):] for k in world.storage.blobs if k.startswith(key)) == left
