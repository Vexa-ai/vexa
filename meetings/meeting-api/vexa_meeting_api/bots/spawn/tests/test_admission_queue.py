"""The admission queue (`admission_queue.py`): a start over the account's ceiling waits.

Off (``queue`` unset or ``off``, or ``mode`` not ``on``) is today's 429. On, POST /bots answers 202 with
a ``queued`` meeting; the sweep admits each account's requests in order as seats free, takes the
accounts in turn, and fails a request past its max wait. OFFLINE over the in-memory fakes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.bots.spawn import build_router, request_bot
from vexa_meeting_api.bots.spawn import admission
from vexa_meeting_api.bots.spawn import admission_queue, admission_recheck
from vexa_meeting_api.bots.spawn import bot_context
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import DuplicateMeeting, MaxBotsExceeded
from vexa_meeting_api.bots.spawn.request_bot import admit_queued_request
from vexa_meeting_api.meeting.record.projection import project_response_data
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from doubles.places import MEETINGS

SECRET = "test-secret-32-bytes-long-xxxxxxxx"
KEY = 17
A, B = 7, 8


def _ctx(cap=1, **fields):
    return {"bot_limits": {"version": 1, "max_concurrent_bots": cap, "admission": fields}}


ON = dict(mode="on", queue="on")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S", raising=False)
    monkeypatch.delenv("VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT", raising=False)
    admission._peaks.clear()

    async def no_peak(repo, user_id, days):
        return None
    monkeypatch.setattr(admission, "account_peak", no_peak)


def _context(monkeypatch, ctx):
    async def fetch(user_id):
        return ctx
    monkeypatch.setattr(bot_context, "fetch_bot_context", fetch)


async def _spawn(repo, runtime, user, nid, *, cap=1, queue=True, key_id=KEY, **kw):
    return await request_bot(repo, runtime, user_id=user, platform="google_meet", native_meeting_id=nid,
                             redis_url="r", token_secret=SECRET, max_concurrent=cap,
                             queue_when_full=queue, key_id=key_id, **kw)


class _Keys:
    """API key state as identity would answer it now."""

    def __init__(self, active=True, down=False):
        self.active, self.down, self.asked = active, down, []

    async def is_active(self, user_id, key_id):
        self.asked.append((user_id, key_id))
        if self.down:
            raise admission_recheck.KeysUnavailable("down")
        return self.active


class _Roles:
    """Workspace roles as identity would answer them now."""

    def __init__(self, role="owner", down=False):
        self.role, self.down = role, down

    async def role_of(self, user_id, workspace_id):
        from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable
        if self.down:
            raise RoleUnavailable("down")
        return self.role


async def _admit(repo, runtime, roles=None, keys=None, accounts=None):
    async def admit(row):
        return await admit_queued_request(repo, runtime, row, workspace_roles=roles or _Roles(),
                                          api_keys=keys or _Keys(), bot_accounts=accounts,
                                          redis_url="r", token_secret=SECRET)
    return admit


# ── off is today's behaviour ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ctx", [{}, _ctx(), _ctx(mode="on"), _ctx(mode="on", queue="off"),
                                 _ctx(mode="shadow", queue="on"), _ctx(mode="off", queue="on")])
async def test_without_mode_on_and_queue_on_over_the_ceiling_is_refused(monkeypatch, ctx):
    _context(monkeypatch, ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    with pytest.raises(MaxBotsExceeded):
        await _spawn(repo, runtime, A, "m-2", passcode="secret-pass")
    assert [m["status"] for m in repo._meetings.values()] == ["requested"]
    assert await repo.count_queued() == 0


async def test_a_caller_that_does_not_ask_for_the_queue_is_refused(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    with pytest.raises(MaxBotsExceeded):
        await _spawn(repo, runtime, A, "m-2", queue=False)


# ── enqueue ──────────────────────────────────────────────────────────────────────────────────────

async def test_over_the_ceiling_is_queued_with_no_bot(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    specs, sessions = len(runtime.specs), len(repo.sessions)
    answer = await _spawn(repo, runtime, A, "m-2", passcode="secret-pass", bot_name="Notes")
    assert answer["status"] == "queued"
    info = answer["data"]["admission_queue"]
    assert info["position"] == 1 and info["expected_admit_at"] is None
    assert info["queued_at"] and info["deadline"]
    assert "queued_request" not in answer["data"]                 # never served: it holds the passcode
    assert "secret-pass" not in repr(answer)
    assert (len(runtime.specs), len(repo.sessions)) == (specs, sessions)   # no pod, no session
    row = repo._meetings[answer["id"]]
    assert row["status"] == "queued"
    assert row["data"]["queued_request"]["passcode"] == "secret-pass"
    assert "service_authority" not in row["data"]
    # a queued request holds no seat
    assert await repo.count_active_bots(user_id=A) == 1


async def test_the_same_room_cannot_be_queued_twice(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    await _spawn(repo, runtime, A, "m-2")
    with pytest.raises(DuplicateMeeting):
        await _spawn(repo, runtime, A, "m-2")


async def test_positions_count_the_accounts_own_queue(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    first = await _spawn(repo, runtime, A, "m-2")
    second = await _spawn(repo, runtime, A, "m-3")
    assert (first["data"]["admission_queue"]["position"],
            second["data"]["admission_queue"]["position"]) == (1, 2)


# ── admit ────────────────────────────────────────────────────────────────────────────────────────

async def test_a_queued_request_is_not_armed_where_bots_have_no_voice(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    monkeypatch.setenv("VEXA_BOT_VOICE", "true")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    queued = await _spawn(repo, runtime, A, "m-2", voice_agent_enabled=True)
    assert repo._meetings[queued["id"]]["data"]["queued_request"]["voice_agent_enabled"] is True

    monkeypatch.delenv("VEXA_BOT_VOICE")
    repo.set_status(m1["id"], "completed")
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))

    assert counts["admitted"] == 1 and len(runtime.specs) == 2
    assert "voiceAgentEnabled" not in runtime.specs[1]["env"]["BOT_CONFIG"]


async def test_a_queued_zoom_start_keeps_its_stop_words_and_reads_the_chat_first(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    first = await _spawn(repo, runtime, A, "m-1")
    queued = await request_bot(repo, runtime, user_id=A, platform="zoom", native_meeting_id="123456789",
                               redis_url="r", token_secret=SECRET, max_concurrent=1, queue_when_full=True,
                               key_id=KEY, chat_stop_words=["stop"])
    assert queued["status"] == "queued"
    repo.set_status(first["id"], "completed")
    await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    invocation = json.loads(runtime.specs[1]["env"]["BOT_CONFIG"])
    assert invocation["chatStopWords"] == ["stop"] and invocation["chatReadFirst"] is True


async def test_the_sweep_admits_in_order_when_a_seat_frees(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_VOICE", "true")
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q1 = await _spawn(repo, runtime, A, "m-2", passcode="p-2", chat_notice="Taking notes.",
                      chat_stop_words=["stop"], voice_agent_enabled=True)
    q2 = await _spawn(repo, runtime, A, "m-3")
    admit = await _admit(repo, runtime)

    counts = await admission_queue.admit_tick(repo, admit)       # no seat yet
    assert counts["admitted"] == 0 and counts["waiting"] == 2
    assert metrics.QUEUE_DEPTH.value() == 2

    repo.set_status(m1["id"], "completed")
    counts = await admission_queue.admit_tick(repo, admit)
    assert counts["admitted"] == 1                               # one seat: the oldest only
    row = repo._meetings[q1["id"]]
    assert row["status"] == "requested"
    assert "queued_request" not in row["data"]
    assert row["data"]["admission_queue"]["admitted_at"]
    assert len(runtime.specs) == 2                                # a pod was asked for
    invocation = json.loads(runtime.specs[1]["env"]["BOT_CONFIG"])
    assert invocation["chatNotice"] == "Taking notes." and invocation["chatStopWords"] == ["stop"]
    assert invocation["voiceAgentEnabled"] is True
    assert repo._meetings[q2["id"]]["status"] == "queued"
    # the next answer for this account has an admit rate to go by
    third = await _spawn(repo, runtime, A, "m-4")
    assert third["data"]["admission_queue"]["position"] == 2
    assert third["data"]["admission_queue"]["expected_admit_at"] is not None


async def test_accounts_take_turns(monkeypatch):
    _context(monkeypatch, _ctx(cap=2, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    a = [await _spawn(repo, runtime, A, f"a-{i}", cap=2) for i in range(2)]
    b = [await _spawn(repo, runtime, B, f"b-{i}", cap=2) for i in range(2)]
    qa = [await _spawn(repo, runtime, A, f"a-q{i}", cap=2) for i in range(3)]
    qb = [await _spawn(repo, runtime, B, f"b-q{i}", cap=2) for i in range(1)]
    for m in a + b:
        repo.set_status(m["id"], "completed")
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert counts["admitted"] == 3
    st = lambda m: repo._meetings[m["id"]]["status"]           # noqa: E731
    assert [st(m) for m in qa] == ["requested", "requested", "queued"]
    assert [st(m) for m in qb] == ["requested"]


async def test_the_cap_is_read_again_at_admit(monkeypatch):
    _context(monkeypatch, _ctx(cap=2, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1", cap=2)
    m2 = await _spawn(repo, runtime, A, "m-2", cap=2)
    q = await _spawn(repo, runtime, A, "m-3", cap=2)
    repo.set_status(m1["id"], "completed")
    _context(monkeypatch, _ctx(cap=1, **ON))                    # the account's cap was lowered meanwhile
    assert (await admission_queue.admit_tick(repo, await _admit(repo, runtime)))["admitted"] == 0
    assert repo._meetings[q["id"]]["status"] == "queued"
    repo.set_status(m2["id"], "completed")
    assert (await admission_queue.admit_tick(repo, await _admit(repo, runtime)))["admitted"] == 1


async def test_an_unreadable_cap_keeps_the_request_queued(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    _context(monkeypatch, {})                                    # identity did not answer
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert counts["admitted"] == 0 and counts["failed"] == 0
    assert repo._meetings[q["id"]]["status"] == "queued"


def test_account_cap():
    assert admission_queue.account_cap({"max_concurrent": 4, **_ctx(cap=2)}) == 4
    assert admission_queue.account_cap(_ctx(cap=2)) == 2
    assert admission_queue.account_cap({"max_concurrent": 0}) == 0
    assert admission_queue.account_cap({}) is None


async def test_one_accounts_long_queue_does_not_hide_another(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    monkeypatch.setattr(admission_queue, "SWEEP_ROW_LIMIT", 2)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "a-0")
    b0 = await _spawn(repo, runtime, B, "b-0")
    for i in range(5):
        await _spawn(repo, runtime, A, f"a-q{i}")               # A's queue is longer than a sweep's read
    qb = await _spawn(repo, runtime, B, "b-q0")
    heads = await repo.list_queued_heads(limit=2)
    assert {r["user_id"] for r in heads} == {A, B}               # one per account, so B is read
    repo.set_status(b0["id"], "completed")
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert counts["admitted"] == 1
    assert repo._meetings[qb["id"]]["status"] == "requested"


async def test_expiry_reaches_every_queued_request(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S", "60")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "a-0")
    queued = [await _spawn(repo, runtime, A, f"a-q{i}") for i in range(4)]
    later = datetime.now(timezone.utc) + timedelta(seconds=61)
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime), now=later)
    assert counts["expired"] == 4
    assert all(repo._meetings[q["id"]]["status"] == "failed" for q in queued)


async def test_the_per_account_queue_limit_is_a_switch(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    for i in range(3):                                           # unset: no limit
        await _spawn(repo, runtime, A, f"q-{i}")
    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT", "3")
    with pytest.raises(MaxBotsExceeded):                         # on: past it, 429 as without the queue
        await _spawn(repo, runtime, A, "q-3")
    assert await repo.count_queued() == 3
    await _spawn(repo, runtime, B, "b-1")
    assert (await _spawn(repo, runtime, B, "b-2"))["status"] == "queued"   # per account
    for bad in ("0", "-1", "x", ""):
        monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_PER_ACCOUNT", bad)
        assert admission_queue.max_queued_per_account() is None


@pytest.mark.parametrize("roles,status", [(_Roles("owner"), "requested"), (_Roles("contributor"), "requested"),
                                          (_Roles("viewer"), "failed"), (_Roles(None), "failed"),
                                          (_Roles(down=True), "queued")])
async def test_workspace_write_access_is_asked_again_at_admit(monkeypatch, roles, status):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", workspace_id="ws-1")
    repo.set_status(m1["id"], "completed")
    await admission_queue.admit_tick(repo, await _admit(repo, runtime, roles))
    assert repo._meetings[q["id"]]["status"] == status


async def test_a_queued_request_past_its_wait_fails_clearly(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S", "60")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", passcode="p")
    later = datetime.now(timezone.utc) + timedelta(seconds=61)

    async def no_second_write(*a, **k):
        raise AssertionError("the passcode is cleared by the failing write, not after it")
    monkeypatch.setattr(repo, "merge_meeting_data", no_second_write)
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime), now=later)
    assert counts["expired"] == 1
    row = repo._meetings[q["id"]]
    assert row["status"] == "failed"
    assert "admission queue" in row["data"]["failure_reason"]
    assert row["data"]["completion_reason"] == "start_failed"
    assert row["data"]["queued_request"] is None                 # cleared in the failing write itself
    assert row["data"]["admission_queue"]["expired_at"]


async def test_a_start_refused_for_good_fails_that_request_only(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_URL")              # the backend is gone meanwhile
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert counts["failed"] == 1
    row = repo._meetings[q["id"]]
    assert row["status"] == "failed"
    # A fixed reason, never the exception's text: the owner and the webhooks read it.
    assert row["data"]["failure_reason"] == admission_queue.FAILURE_REASONS["start_refused"]


# ── what the request was allowed is asked again at admit ─────────────────────────────────────────

async def test_the_queued_row_records_the_key_id_never_the_key(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    assert repo._meetings[q["id"]]["data"]["queued_request"]["key_id"] == KEY


async def test_a_request_with_no_key_id_is_not_queued(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    with pytest.raises(MaxBotsExceeded):
        await _spawn(repo, runtime, A, "m-2", key_id=None)


@pytest.mark.parametrize("keys,status", [(_Keys(active=True), "requested"),
                                         (_Keys(active=False), "failed"),
                                         (_Keys(down=True), "queued")])
async def test_the_api_key_is_asked_again_at_admit(monkeypatch, keys, status):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    specs = len(runtime.specs)
    await admission_queue.admit_tick(repo, await _admit(repo, runtime, keys=keys))
    row = repo._meetings[q["id"]]
    assert keys.asked == [(A, KEY)]
    assert len(runtime.specs) == specs + (1 if status == "requested" else 0)   # no bot otherwise
    assert row["status"] == status
    if status == "failed":
        assert row["data"]["failure_reason"] == admission_queue.FAILURE_REASONS["api_key_revoked"]
        assert row["data"]["queued_request"] is None


class _Accounts:
    """The bot-account store as the route asks it: resolve_for_spawn with every rule."""

    def __init__(self, answer=None, refuse=False):
        self.answer, self.refuse, self.asked = answer, refuse, []

    async def resolve_for_spawn(self, user_id, platform, choice, *, room=None, load=None):
        from vexa_meeting_api.bots.bot_accounts import BotAccountRefused
        self.asked.append((user_id, platform, choice))
        if self.refuse:
            raise BotAccountRefused(404, "no such bot account")
        return self.answer


async def test_the_bot_account_is_resolved_again_at_admit(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", bot_account_choice="ba_123",
                     bot_account={"id": "ba_123", "verified_at": "2026-01-01T00:00:00Z"})
    replay = repo._meetings[q["id"]]["data"]["queued_request"]
    assert "bot_account" not in replay and replay["bot_account_choice"] == "ba_123"
    repo.set_status(m1["id"], "completed")
    accounts = _Accounts(refuse=True)                            # withdrawn while it waited
    await admission_queue.admit_tick(repo, await _admit(repo, runtime, accounts=accounts))
    row = repo._meetings[q["id"]]
    assert accounts.asked == [(A, "google_meet", "ba_123")]
    assert row["status"] == "failed"
    assert row["data"]["failure_reason"] == admission_queue.FAILURE_REASONS["bot_account_unavailable"]


async def test_an_explicit_bot_account_with_no_store_fails_at_admit(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", bot_account_choice="ba_123")
    repo.set_status(m1["id"], "completed")
    await admission_queue.admit_tick(repo, await _admit(repo, runtime, accounts=None))
    assert repo._meetings[q["id"]]["status"] == "failed"


async def test_a_default_choice_resolves_to_what_the_store_answers_now(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    accounts = _Accounts(answer=None)
    await admission_queue.admit_tick(repo, await _admit(repo, runtime, accounts=accounts))
    assert accounts.asked == [(A, "google_meet", None)]
    assert repo._meetings[q["id"]]["status"] == "requested"


async def test_switching_the_queue_off_still_drains_what_is_queued(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    _context(monkeypatch, _ctx(mode="off"))
    repo.set_status(m1["id"], "completed")
    await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert repo._meetings[q["id"]]["status"] == "requested"


async def test_the_sweep_with_nothing_queued_does_nothing():
    repo = InMemoryMeetingRepo()

    async def never(row):
        raise AssertionError("nothing to admit")
    assert (await admission_queue.admit_tick(repo, never))["admitted"] == 0


def test_expected_admit_at():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    seen = [(now - timedelta(seconds=s)).isoformat() for s in (60, 120, 180)]   # 3 admits in 900 s
    assert admission_queue.expected_admit_at(1, seen, now) == "2026-01-01T12:05:00.000000Z"
    assert admission_queue.expected_admit_at(1, [], now) is None
    old = [(now - timedelta(seconds=5000)).isoformat()]
    assert admission_queue.expected_admit_at(1, old, now) is None


# ── the route ────────────────────────────────────────────────────────────────────────────────────

def test_route_answers_202_queued_and_429_when_off(monkeypatch):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    client = TestClient(app)
    headers = {"x-user-id": str(A), "x-user-limits": "1", "x-user-key-id": str(KEY)}
    _context(monkeypatch, _ctx(**ON))
    r1 = client.post("/bots", headers=headers, json={"platform": "google_meet", "native_meeting_id": "m-1"})
    assert r1.status_code == 201, r1.text
    r2 = client.post("/bots", headers=headers,
                     json={"platform": "google_meet", "native_meeting_id": "m-2", "passcode": "pw"})
    assert r2.status_code == 202, r2.text
    body = r2.json()
    assert body["status"] == "queued" and body["data"]["admission_queue"]["position"] == 1
    assert "queued_request" not in body["data"]
    _context(monkeypatch, _ctx(mode="on", queue="off"))
    r3 = client.post("/bots", headers=headers, json={"platform": "google_meet", "native_meeting_id": "m-3"})
    assert r3.status_code == 429, r3.text


def test_a_caller_with_no_key_id_is_not_queued(monkeypatch):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    client = TestClient(app)
    _context(monkeypatch, _ctx(**ON))
    headers = {"x-user-id": str(A), "x-user-limits": "1"}
    assert client.post("/bots", headers=headers,
                       json={"platform": "google_meet", "native_meeting_id": "m-1"}).status_code == 201
    r = client.post("/bots", headers=headers, json={"platform": "google_meet", "native_meeting_id": "m-2"})
    assert r.status_code == 429, r.text


def test_a_delegated_caller_is_not_queued(monkeypatch):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    client = TestClient(app)
    _context(monkeypatch, _ctx(**ON))
    person = {"x-user-id": str(A), "x-user-limits": "1", "x-user-key-id": str(KEY)}
    assert client.post("/bots", headers=person,
                       json={"platform": "google_meet", "native_meeting_id": "m-1"}).status_code == 201
    worker = {**person, "x-user-regime": "human"}
    r = client.post("/bots", headers=worker, json={"platform": "google_meet", "native_meeting_id": "m-2"})
    assert r.status_code == 429, r.text
    assert all(m["status"] != "queued" for m in repo._meetings.values())


async def test_a_stop_cancels_a_queued_request(monkeypatch):
    from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher, build_stop_router

    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", passcode="p")
    app = FastAPI()
    app.include_router(build_stop_router(repo, InMemoryCommandPublisher(), runtime))
    r = TestClient(app).delete("/bots/google_meet/m-2", headers={"x-user-id": str(A)})
    assert r.status_code < 300, r.text
    row = repo._meetings[q["id"]]
    assert row["status"] == "failed" and row["data"]["completion_reason"] == "stopped"
    assert row["data"]["queued_request"] is None


async def test_a_stop_clears_the_stored_start_even_when_read_before_it_was_queued(monkeypatch):
    # The stop path read the row as `scheduled`; a queued start claimed it before the write. The
    # write clears the stored start whatever status it was read with.
    from vexa_meeting_api.bots.lifecycle.stop.endings import cancel_planned

    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2", passcode="p")
    stale = {**repo._meetings[q["id"]], "status": "scheduled"}
    await cancel_planned(repo, stale)
    row = repo._meetings[q["id"]]
    assert row["status"] == "failed"
    assert row["data"]["queued_request"] is None


# ── internal keys stay internal ──────────────────────────────────────────────────────────────────

def test_booking_and_the_queued_request_reach_no_webhook_and_no_meeting_read():
    data = {"booking": {"at": "2026-01-01T12:00:00Z", "seen": "2026-01-01T11:00:00Z"},
            "queued_request": {"passcode": "p"}, "admission_queue": {"queued_at": "x"}, "title": "t"}
    delivered = clean_meeting_data(data)
    assert "booking" not in delivered and "queued_request" not in delivered
    assert delivered["title"] == "t" and "admission_queue" in delivered
    for owner in (True, False):
        served = project_response_data(data, viewer_is_owner=owner)
        assert "booking" not in served and "queued_request" not in served


# ── the deciding service refuses for concurrency ─────────────────────────────────────────────────

class _Authority:
    """A deciding service that allows ``limit`` bots at once and answers ``reason`` past it."""

    configured = True
    mode = "enforce"

    def __init__(self, limit=1, reason=admission_queue.AUTHORITY_FULL_REASON):
        self.limit, self.reason, self.asked = limit, reason, 0

    async def decide(self, request):
        from vexa_meeting_api.bots.authority import ServiceAuthorityDecision
        self.asked += 1
        allow = request.active_concurrency < self.limit
        return ServiceAuthorityDecision(
            authority_version="service-authority.v1", decision_id=f"d-{self.asked}",
            request_id=request.request_id, service_identity=request.service_identity,
            allow=allow, reason="allowed" if allow else self.reason,
            decided_at=datetime.now(timezone.utc))


async def _admit_with(repo, runtime, authority):
    async def admit(row):
        return await admit_queued_request(repo, runtime, row, workspace_roles=_Roles(), api_keys=_Keys(),
                                          bot_accounts=None, redis_url="r", token_secret=SECRET,
                                          authority=authority)
    return admit


async def test_a_concurrency_refusal_by_the_deciding_service_queues_a_new_meeting(monkeypatch, capsys):
    _context(monkeypatch, _ctx(cap=5, **ON))                    # this service's own ceiling is not reached
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    answer = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth, passcode="secret-pass")
    assert answer["status"] == "queued"
    assert answer["data"]["admission_queue"]["position"] == 1
    row = repo._meetings[answer["id"]]
    assert "service_authority" not in row["data"]               # the refusal is not a launch record
    assert len(runtime.specs) == 1
    assert "bot_start_refused_by_authority" not in capsys.readouterr().out      # it waits, it was not refused


@pytest.mark.parametrize("ctx,queue,key_id", [(_ctx(cap=5, **ON), False, KEY), (_ctx(cap=5, **ON), True, None),
                                             (_ctx(cap=5, mode="on"), True, KEY), ({}, True, KEY)])
async def test_a_concurrency_refusal_that_may_not_queue_stays_a_refusal(monkeypatch, ctx, queue, key_id):
    from vexa_meeting_api.bots.authority import ServiceAuthorityDenied
    _context(monkeypatch, ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    with pytest.raises(ServiceAuthorityDenied) as e:
        await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth, queue=queue, key_id=key_id)
    assert e.value.reason == admission_queue.AUTHORITY_FULL_REASON
    assert await repo.count_queued() == 0


async def test_a_refusal_by_the_deciding_service_is_logged_with_what_it_counted(monkeypatch, capsys):
    """This service's own cap is not reached, so its admission log alone would read as an admitted start."""
    from vexa_meeting_api.bots.authority import ServiceAuthorityDenied
    _context(monkeypatch, _ctx(cap=5, mode="on"))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    with pytest.raises(ServiceAuthorityDenied):
        await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    [said] = [line for line in lines if line.get("event") == "bot_start_refused_by_authority"]
    assert said["fields"] == {"reason": admission_queue.AUTHORITY_FULL_REASON, "decision_id": "d-2",
                              "running": 1, "cap": 5}


async def test_any_other_refusal_by_the_deciding_service_is_not_queued(monkeypatch):
    from vexa_meeting_api.bots.authority import ServiceAuthorityDenied
    _context(monkeypatch, _ctx(cap=5, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=0, reason="insufficient_balance")
    with pytest.raises(ServiceAuthorityDenied):
        await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    assert await repo.count_queued() == 0 and not repo._meetings


async def test_a_queued_start_refused_again_for_concurrency_waits_then_is_admitted(monkeypatch):
    _context(monkeypatch, _ctx(cap=5, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    m1 = await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    q = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    admit = await _admit_with(repo, runtime, auth)
    asked = auth.asked
    counts = await admission_queue.admit_tick(repo, admit)       # asked again, still full
    assert auth.asked == asked + 1
    assert counts["admitted"] == 0 and counts["failed"] == 0
    assert repo._meetings[q["id"]]["status"] == "queued"
    repo.set_status(m1["id"], "completed")
    counts = await admission_queue.admit_tick(repo, admit)
    assert counts["admitted"] == 1
    row = repo._meetings[q["id"]]
    assert row["status"] == "requested"
    assert row["data"]["service_authority"]["allow"] is True     # the admitting decision is recorded


async def test_a_queued_start_still_refused_for_concurrency_fails_at_its_max_wait(monkeypatch):
    _context(monkeypatch, _ctx(cap=5, **ON))
    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S", "60")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    q = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    admit = await _admit_with(repo, runtime, auth)
    assert (await admission_queue.admit_tick(repo, admit))["failed"] == 0
    later = datetime.now(timezone.utc) + timedelta(seconds=61)
    counts = await admission_queue.admit_tick(repo, admit, now=later)
    assert counts["expired"] == 1
    assert repo._meetings[q["id"]]["status"] == "failed"
    assert "admission queue" in repo._meetings[q["id"]]["data"]["failure_reason"]


async def test_a_queued_start_refused_at_admit_for_another_reason_fails(monkeypatch):
    _context(monkeypatch, _ctx(cap=5, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    m1 = await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    q = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    repo.set_status(m1["id"], "completed")
    auth.limit, auth.reason = 0, "insufficient_balance"
    counts = await admission_queue.admit_tick(repo, await _admit_with(repo, runtime, auth))
    assert counts["failed"] == 1
    assert repo._meetings[q["id"]]["status"] == "failed"


async def test_a_queued_start_waits_while_the_deciding_service_cannot_answer(monkeypatch):
    from vexa_meeting_api.bots.authority import ServiceAuthorityUnreachable
    _context(monkeypatch, _ctx(cap=5, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    m1 = await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    q = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    await _spawn(repo, runtime, B, "m-1", cap=5, authority=_Authority(limit=0))
    repo.set_status(m1["id"], "completed")

    class _Down(_Authority):
        async def decide(self, request):
            raise ServiceAuthorityUnreachable("down")

    counts = await admission_queue.admit_tick(repo, await _admit_with(repo, runtime, _Down()))
    assert counts["failed"] == 0 and counts["admitted"] == 0
    assert repo._meetings[q["id"]]["status"] == "queued"
    assert await repo.count_queued() == 2
    counts = await admission_queue.admit_tick(repo, await _admit_with(repo, runtime, auth))
    assert counts["admitted"] == 2 and repo._meetings[q["id"]]["status"] == "requested"


async def test_a_queued_start_fails_when_the_deciding_service_answers_what_cannot_be_trusted(monkeypatch):
    from vexa_meeting_api.bots.authority import ServiceAuthorityUnavailable
    _context(monkeypatch, _ctx(cap=5, **ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    auth = _Authority(limit=1)
    m1 = await _spawn(repo, runtime, A, "m-1", cap=5, authority=auth)
    q = await _spawn(repo, runtime, A, "m-2", cap=5, authority=auth)
    repo.set_status(m1["id"], "completed")

    class _Untrusted(_Authority):
        async def decide(self, request):
            raise ServiceAuthorityUnavailable("an answer the contract does not allow")

    counts = await admission_queue.admit_tick(repo, await _admit_with(repo, runtime, _Untrusted()))
    assert counts["failed"] == 1
    assert repo._meetings[q["id"]]["status"] == "failed"


async def test_a_key_answer_that_is_not_json_keeps_the_request_queued(monkeypatch):
    import httpx
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    real = httpx.AsyncClient

    def client(**kw):
        return real(transport=httpx.MockTransport(
            lambda request: httpx.Response(200, text="<html>sign in</html>")), **kw)
    monkeypatch.setattr(admission_recheck.httpx, "AsyncClient", client)
    keys = admission_recheck.IdentityApiKeys("http://identity.test", "s")
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime, keys=keys))
    assert counts["failed"] == 0
    assert repo._meetings[q["id"]]["status"] == "queued"


async def test_an_expired_request_that_already_left_the_queue_is_not_counted(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    monkeypatch.setenv("VEXA_BOT_ADMISSION_QUEUE_MAX_WAIT_S", "60")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    read = repo.list_expired_queued

    async def read_then_admitted_elsewhere(**kw):
        rows = await read(**kw)
        for row in rows:
            repo.set_status(row["id"], "requested")
        return rows
    monkeypatch.setattr(repo, "list_expired_queued", read_then_admitted_elsewhere)
    later = datetime.now(timezone.utc) + timedelta(seconds=61)
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime), now=later)
    assert counts["expired"] == 0
    assert repo._meetings[q["id"]]["status"] == "requested"


async def test_a_queued_start_refused_by_the_runtime_after_admit_is_counted_as_failed(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m1 = await _spawn(repo, runtime, A, "m-1")
    q = await _spawn(repo, runtime, A, "m-2")
    repo.set_status(m1["id"], "completed")
    runtime._quota_exceeded = True
    counts = await admission_queue.admit_tick(repo, await _admit(repo, runtime))
    assert counts["failed"] == 1 and counts["admitted"] == 0
    assert repo._meetings[q["id"]]["status"] == "failed"


def test_the_queued_reason_is_the_one_the_contract_declares():
    import json
    golden = (MEETINGS / "shared" / "contracts" / "service-authority.v1" / "golden"
              / "Decision.full.json")
    decision = json.loads(golden.read_text())
    assert decision["allow"] is False
    assert decision["reason"] == admission_queue.AUTHORITY_FULL_REASON


async def test_a_queued_start_leaves_a_later_calendar_occurrence_to_its_calendar(monkeypatch):
    _context(monkeypatch, _ctx(**ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await _spawn(repo, runtime, A, "aaa-aaaa-aaa")
    later = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    repo._meetings[900] = {
        "id": 900, "user_id": A, "platform": "google_meet", "native_meeting_id": "bbb-bbbb-bbb",
        "platform_specific_id": "bbb-bbbb-bbb", "status": "scheduled", "bot_container_id": None,
        "start_time": None, "end_time": None,
        "data": {"scheduled_at": later, "auto_join": True, "calendar_uid": "uid-1"},
        "created_at": "2026-07-08T09:00:00Z", "updated_at": "2026-07-08T09:00:00Z",
    }
    await _spawn(repo, runtime, A, "bbb-bbbb-bbb")
    row = repo._meetings[900]
    assert row["status"] == "queued" and row["data"]["calendar_uid"] == "uid-1"
    assert datetime.fromisoformat(row["data"]["scheduled_at"]) < datetime.now(timezone.utc) + timedelta(minutes=1)
