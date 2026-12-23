"""Bookings (bot_spawn/booking.py): planned meetings booked ahead are warmed before they start, and an
account whose bookings do not show up is not warmed. A booked bot is admitted like any other bot of its
account: whatever cap the bot-context gives every bot.

Everything here is a no-op while ``VEXA_BOT_BOOKING`` is off; that is checked first.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.bots.spawn import booking
from vexa_meeting_api.bots.spawn import service as spawn_service
from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

USER = 7
NOW = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)
SECRET = "test-secret-32-bytes-long-xxxxxxxx"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for name in ("VEXA_BOT_BOOKING", "VEXA_BOT_BOOKING_WARM_AHEAD_S", "VEXA_BOT_BOOKING_NOSHOW_MAX",
                 "VEXA_BOT_BOOKING_NOSHOW_WINDOW_DAYS", "VEXA_BOT_LIMITS_REQUIRED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    booking._noshows.clear()
    metrics.BOOKINGS_WARM._value = None


def _on(monkeypatch, **env):
    monkeypatch.setenv("VEXA_BOT_BOOKING", "on")
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))


def _limits(cap=1, mode="on", lead=600):
    admission = {"mode": mode}
    if lead is not None:
        admission["booking_min_lead_s"] = lead
    return {"max_concurrent": cap,
            "bot_limits": {"version": 1, "max_concurrent_bots": cap, "admission": admission}}


def _ctx(monkeypatch, ctx):
    async def fake(user_id):
        return ctx
    monkeypatch.setattr(spawn_service, "_fetch_bot_context", fake)


def _seed(repo, mid, *, at, user_id=USER, status="scheduled", extra=None):
    native = f"abc-defg-{mid:03d}"
    data = {"title": "t", "auto_join": True, "scheduled_at": at.isoformat(), **(extra or {})}
    repo._meetings[mid] = {
        "id": mid, "user_id": user_id, "platform": "google_meet",
        "native_meeting_id": native, "platform_specific_id": native,
        "status": status, "bot_container_id": None, "start_time": None, "end_time": None,
        "data": data, "created_at": "2026-11-30T09:00:00Z", "updated_at": "2026-11-30T09:00:00Z",
    }
    return mid


def _mark(at, seen):
    return {"booking": {"at": at.isoformat(), "seen": seen.isoformat()}}


async def _tick(repo, runtime, ctx, now=NOW):
    async def fetch(uid):
        return ctx
    return await auto_join_tick(repo, runtime, fetch_bot_context=fetch,
                                now=now, token_secret=SECRET, redis_url="redis://r")


# ── off is today ─────────────────────────────────────────────────────────────────────────────────

async def test_off_marks_nothing_admits_as_before_and_publishes_no_gauge(monkeypatch):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _ctx(monkeypatch, _limits(cap=1))
    at = NOW + timedelta(seconds=60)
    _seed(repo, 1, at=at, extra=_mark(at, NOW - timedelta(days=1)))
    _seed(repo, 2, at=at, extra=_mark(at, NOW - timedelta(days=1)))
    _seed(repo, 3, at=NOW + timedelta(hours=3))
    counters = await _tick(repo, runtime, _limits(cap=1))
    assert (counters["spawned"], counters["errors"]) == (1, 1)     # the cap of 1 holds
    assert "booking" not in repo._meetings[3]["data"]
    assert "spawned" not in repo._meetings[1]["data"]["booking"]
    assert await booking.warm_tick(repo, NOW) is None
    assert "vexa_bot_bookings_warm" not in metrics.render()     # not even HELP or TYPE


# ── marks ────────────────────────────────────────────────────────────────────────────────────────

async def test_marks_each_start_time_once_and_again_when_it_moves(monkeypatch):
    _on(monkeypatch)
    repo = InMemoryMeetingRepo()
    at = NOW + timedelta(hours=2)
    _seed(repo, 1, at=at)
    assert await booking.mark_rows(repo, await repo.list_scheduled_meetings(), NOW) == 1
    assert repo._meetings[1]["data"]["booking"] == {"at": at.isoformat(), "seen": NOW.isoformat()}
    later = NOW + timedelta(minutes=5)
    assert await booking.mark_rows(repo, await repo.list_scheduled_meetings(), later) == 0
    moved = NOW + timedelta(minutes=8)
    repo._meetings[1]["data"]["scheduled_at"] = moved.isoformat()
    assert booking.lead_s(repo._meetings[1]["data"]) is None       # the old mark is for the old time
    assert await booking.mark_rows(repo, await repo.list_scheduled_meetings(), later) == 1
    assert booking.lead_s(repo._meetings[1]["data"]) == 180.0


# ── a booked bot reads the same cap as every bot ──────────────────────────────────────────────

def _bot_ctx(cap):
    """The bot-context the switch yields: no cap (None) when limits are off, the account's cap when on."""
    ctx = {"max_concurrent": cap}
    if cap is not None:
        ctx["bot_limits"] = {"version": 1, "max_concurrent_bots": cap,
                             "admission": {"mode": "on", "booking_min_lead_s": 600}}
    return ctx


async def _booked_sweep(monkeypatch, cap):
    _on(monkeypatch)
    ctx = _bot_ctx(cap)
    _ctx(monkeypatch, ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    at = NOW + timedelta(seconds=60)
    for mid in (1, 2, 3):
        _seed(repo, mid, at=at, extra=_mark(at, NOW - timedelta(days=1)))   # booked a day ahead
    return repo, await _tick(repo, runtime, ctx)


async def test_limits_off_booked_bots_are_uncapped_like_every_bot(monkeypatch):
    repo, counters = await _booked_sweep(monkeypatch, None)
    assert (counters["spawned"], counters["errors"]) == (3, 0)
    for mid in (1, 2, 3):
        assert repo._meetings[mid]["status"] == "requested"
        assert repo._meetings[mid]["data"]["booking"]["spawned"] == NOW.isoformat()


async def test_limits_on_booked_bots_get_the_accounts_cap_like_every_bot(monkeypatch):
    repo, counters = await _booked_sweep(monkeypatch, 1)
    assert (counters["spawned"], counters["errors"]) == (1, 2)     # booked a day ahead, still capped
    started = [m for m in repo._meetings.values() if m["status"] == "requested"]
    assert len(started) == 1 and started[0]["data"]["booking"]["spawned"] == NOW.isoformat()


def test_no_bypass_is_left():
    assert not hasattr(booking, "admit")


# ── no-shows ─────────────────────────────────────────────────────────────────────────────────────

def test_mark_only_future_auto_joins():
    future = (NOW + timedelta(minutes=5)).isoformat()
    for data in ({"scheduled_at": future, "auto_join": False},
                 {"scheduled_at": future, "stop_requested": True},
                 {"scheduled_at": (NOW - timedelta(days=1)).isoformat()}):
        assert booking.mark_patch({"data": data}, NOW) is None
    assert booking.mark_patch({"data": {"scheduled_at": future}}, NOW)


def test_is_no_show():
    at = NOW - timedelta(hours=1)
    mark = {"at": at.isoformat(), "seen": (at - timedelta(days=1)).isoformat()}
    spawned = {**mark, "spawned": at.isoformat()}

    def row(status, m, start=None, **data):
        return {"status": status, "start_time": start, "data": {"booking": m, "scheduled_at": m["at"], **data}}

    assert not booking.is_no_show(row("scheduled", mark, auto_join=False), NOW)
    assert not booking.is_no_show(row("scheduled", mark, scheduled_at=NOW.isoformat()), NOW)
    assert booking.is_no_show(row("failed", spawned), NOW)
    assert booking.is_no_show(row("completed", spawned), NOW)
    assert not booking.is_no_show(row("completed", spawned, start=at.isoformat()), NOW)   # joined
    assert not booking.is_no_show(row("failed", spawned, stop_requested=True), NOW)       # owner stopped
    assert not booking.is_no_show(row("completed", spawned, completion_reason="stopped"), NOW)
    assert not booking.is_no_show(row("failed", mark), NOW)                     # never started by a booking
    assert booking.is_no_show(row("scheduled", mark), NOW)                      # start passed, no bot
    assert not booking.is_no_show(row("scheduled", mark), at + timedelta(minutes=5))   # still in grace
    assert not booking.is_no_show(row("active", spawned), NOW)
    assert not booking.is_no_show({"status": "failed", "data": {}}, NOW)        # not a booking


async def test_a_repo_with_no_database_has_no_noshows():
    assert await booking.account_noshows(InMemoryMeetingRepo(), USER, 7) is None


# ── warm-up ──────────────────────────────────────────────────────────────────────────────────────

def test_warm_count():
    seen = NOW - timedelta(hours=1)

    def row(mid, at, user=USER, status="scheduled", **data):
        return {"id": mid, "user_id": user, "status": status, "platform": "google_meet",
                "native_meeting_id": f"n{mid}",
                "data": {"scheduled_at": at.isoformat(), **_mark(at, seen), **data}}

    rows = [
        row(1, NOW + timedelta(minutes=5)),
        row(2, NOW + timedelta(minutes=15)),                       # exactly at the horizon
        row(3, NOW + timedelta(minutes=16)),                       # past it
        row(4, NOW - timedelta(minutes=1)),                        # already started
        row(5, NOW + timedelta(minutes=5), auto_join=False),
        row(6, NOW + timedelta(minutes=5), stop_requested=True),
        row(7, NOW + timedelta(minutes=5), user=8),                # held
        row(8, NOW + timedelta(minutes=5), status="requested"),
        {"id": 9, "user_id": USER, "status": "scheduled", "platform": "google_meet",
         "native_meeting_id": "n9", "data": {"scheduled_at": (NOW + timedelta(minutes=5)).isoformat()}},
    ]
    assert booking.warm_count(rows, NOW, 900, held=[8]) == 2


async def test_warm_tick_publishes_the_gauge(monkeypatch):
    _on(monkeypatch, VEXA_BOT_BOOKING_WARM_AHEAD_S=900, VEXA_BOT_BOOKING_NOSHOW_MAX=2)
    repo = InMemoryMeetingRepo()
    seen = NOW - timedelta(hours=1)
    for mid, user in ((1, USER), (2, USER), (3, 8)):
        at = NOW + timedelta(minutes=5)
        _seed(repo, mid, at=at, user_id=user, extra=_mark(at, seen))

    async def noshows(repo_, user_id, days, grace_s=booking.DEFAULT_GRACE_S):
        return 5 if user_id == 8 else 0
    monkeypatch.setattr(booking, "account_noshows", noshows)
    assert await booking.warm_tick(repo, NOW) == 2
    assert "vexa_bot_bookings_warm 2" in metrics.render()


async def test_warming_needs_bookings_on(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_BOOKING_WARM_AHEAD_S", "900")
    assert booking.warm_ahead_s() is None
    _on(monkeypatch)
    assert booking.warm_ahead_s() == 900
    monkeypatch.setenv("VEXA_BOT_BOOKING_WARM_AHEAD_S", "nonsense")
    assert booking.warm_ahead_s() is None
