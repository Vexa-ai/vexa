"""Bot admission (bot_spawn/admission.py): which cap a spawn is counted against.

``off`` and an absent ``bot_limits`` are today's behaviour; ``shadow`` only logs; ``on`` counts against
the ceiling. A missing ``bot_limits`` refuses with 503 only when ``VEXA_BOT_LIMITS_REQUIRED`` is on.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn import admission
from vexa_meeting_api.bots.spawn import service as spawn_service
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import MaxBotsExceeded, StartsBusy

USER = 7
SECRET = "test-secret-32-bytes-long-xxxxxxxx"


def _limits(cap=3, **admission_fields):
    return {"bot_limits": {"version": 1, "max_concurrent_bots": cap,
                           "admission": {"mode": "off", **admission_fields}}}


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.delenv("VEXA_BOT_LIMITS_REQUIRED", raising=False)
    admission._peaks.clear()


def _peak(monkeypatch, value):
    async def fake(repo, user_id, days):
        return value
    monkeypatch.setattr(admission, "account_peak", fake)


# ── the decision ────────────────────────────────────────────────────────────────────────────────

async def test_absent_limits_keep_the_callers_cap():
    for ctx in ({}, {"bot_limits": None}, {"bot_limits": {"version": 2, "max_concurrent_bots": 3}},
                {"bot_limits": {"version": 1}}):
        d = await admission.admit(ctx, 3, user_id=USER)
        assert (d.mode, d.cap) == ("off", 3)


async def test_absent_limits_refuse_only_when_required(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_LIMITS_REQUIRED", "on")
    with pytest.raises(admission.AdmissionUnavailable) as refused:
        await admission.admit({}, 3, user_id=USER)
    assert isinstance(refused.value, StartsBusy)   # the router's 503 with Retry-After
    d = await admission.admit(_limits(), 3, user_id=USER)
    assert d.cap == 3


async def test_off_keeps_the_callers_cap_and_reads_no_peak(monkeypatch):
    async def boom(*a):
        raise AssertionError("no peak read when admission is off")
    monkeypatch.setattr(admission, "account_peak", boom)
    d = await admission.admit(_limits(cap=5), 2, user_id=USER)
    assert (d.mode, d.cap, d.ceiling) == ("off", 2, None)


async def test_shadow_computes_the_ceiling_but_enforces_the_callers_cap(monkeypatch):
    _peak(monkeypatch, 10)
    d = await admission.admit(_limits(cap=3, mode="shadow"), 3, user_id=USER)
    assert (d.mode, d.cap, d.ceiling, d.peak) == ("shadow", 3, 15, 10)


async def test_on_enforces_the_ceiling(monkeypatch):
    _peak(monkeypatch, 10)
    d = await admission.admit(_limits(cap=3, mode="on"), 3, user_id=USER)
    assert d.cap == 15
    _peak(monkeypatch, 1)
    d = await admission.admit(_limits(cap=3, mode="on"), 3, user_id=USER)
    assert d.cap == 3                       # never under the account's own cap
    d = await admission.admit(_limits(cap=3, mode="on", floor=8, peak_factor=2.0), 3, user_id=USER)
    assert d.cap == 8


async def test_on_a_floor_under_the_own_cap_never_lowers_it(monkeypatch):
    _peak(monkeypatch, 1)                    # ceil(1.5 * 1) = 2
    d = await admission.admit(_limits(cap=5, mode="on", floor=2), 5, user_id=USER)
    assert d.cap == 5
    assert admission.ceiling(5, {"floor": 1}, 0) == 5
    assert admission.ceiling(5, {"floor": 1}, None) == 5


async def test_on_never_unblocks_and_never_caps_an_uncapped_path(monkeypatch):
    _peak(monkeypatch, 10)
    assert (await admission.admit(_limits(cap=0, mode="on"), 0, user_id=USER)).cap == 0
    assert (await admission.admit(_limits(cap=3, mode="on"), None, user_id=USER)).cap is None


async def test_an_unreadable_peak_leaves_the_floor(monkeypatch):
    async def broken(repo, user_id, days):
        raise RuntimeError("db down")
    monkeypatch.setattr(admission, "account_peak", broken)
    d = await admission.admit(_limits(cap=4, mode="on"), 4, user_id=USER)
    assert (d.cap, d.peak) == (4, None)


async def test_a_repo_with_no_database_has_no_peak():
    assert await admission.account_peak(InMemoryMeetingRepo(), USER, 30) is None


def test_peak_concurrent():
    t = datetime(2026, 12, 1, 10, 0)
    m = timedelta(minutes=1)
    now = t + 100 * m
    assert admission.peak_concurrent([], now) == 0
    assert admission.peak_concurrent([(t, t + 10 * m), (t + 5 * m, t + 20 * m), (t + 6 * m, None)], now) == 3
    # back to back is not overlapping; a start with no time is skipped
    assert admission.peak_concurrent([(t, t + 10 * m), (t + 10 * m, t + 20 * m), (None, None)], now) == 1


# ── the call site: every spawn path goes through request_bot ─────────────────────────────────────

async def _spawn(monkeypatch, ctx, cap, n):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")

    async def fake_ctx(user_id):
        return ctx
    monkeypatch.setattr(spawn_service, "_fetch_bot_context", fake_ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    for i in range(n):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id=f"abc-defg-{i:03d}", redis_url="r", token_secret=SECRET,
                          max_concurrent=cap)
    return repo


async def test_request_bot_off_is_todays_cap(monkeypatch):
    await _spawn(monkeypatch, _limits(cap=2), 2, 2)
    with pytest.raises(MaxBotsExceeded):
        await _spawn(monkeypatch, _limits(cap=2), 2, 3)


async def test_request_bot_on_counts_against_the_ceiling(monkeypatch):
    _peak(monkeypatch, 2)                    # ceiling ceil(1.5 * 2) = 3
    await _spawn(monkeypatch, _limits(cap=2, mode="on"), 2, 3)
    with pytest.raises(MaxBotsExceeded):
        await _spawn(monkeypatch, _limits(cap=2, mode="on"), 2, 4)


async def test_request_bot_required_and_absent_is_refused_before_any_row(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_LIMITS_REQUIRED", "on")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")

    async def no_ctx(user_id):
        return {}
    monkeypatch.setattr(spawn_service, "_fetch_bot_context", no_ctx)
    repo = InMemoryMeetingRepo()
    with pytest.raises(admission.AdmissionUnavailable):
        await request_bot(repo, FakeRuntimeClient(), user_id=USER, platform="google_meet",
                          native_meeting_id="abc-defg-hij", redis_url="r", token_secret=SECRET,
                          max_concurrent=3)
    assert repo.sessions == []
