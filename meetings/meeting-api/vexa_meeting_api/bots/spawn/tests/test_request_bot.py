"""``request_bot`` over the stand-ins: the row, the session made before the bot runs, and each refusal."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import DuplicateMeeting, QuotaExceeded, request_bot, SpawnFailed
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.steps import launch
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER


async def test_request_bot_eager_creates_session_and_spawns(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    meeting = await request_bot(
        repo, runtime, user_id=USER, platform="google_meet",
        native_meeting_id="abc-defg-hij", bot_name="VexaBot",
        redis_url="redis://redis:6379/0", meeting_api_url="http://meeting-api:8080",
        token_secret=SECRET,
    )
    assert meeting["status"] == "requested"
    assert meeting["bot_container_id"] == runtime.specs[0]["workloadId"]
    # The eager MeetingSession is keyed by the bot's connectionId.
    assert len(repo.sessions) == 1
    spawned = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert repo.sessions[0]["session_uid"] == spawned["connectionId"]


async def test_fresh_spawn_purges_transcript_stream_but_continue_does_not(monkeypatch):
    """A FRESH meeting must start on an EMPTY transcript stream, so a reused row id (e.g. after a DB
    id-sequence reset without a redis flush) can't carry a prior generation's session_end → the
    terminal showing "Meeting ended" before the first word. The injected purge fires with the new row
    id on a fresh insert, and NOT on continue_meeting (which intentionally keeps the reused stream)."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    purged: list[int] = []

    async def _purge(mid):
        purged.append(mid)

    kw = dict(redis_url="r", token_secret=SECRET, meeting_api_url="http://meeting-api:8080",
              transcript_stream_purge=_purge)

    first = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                              native_meeting_id="abc-defg-hij", **kw)
    assert purged == [first["id"]]            # fresh insert → the NEW row's stream is purged

    # the meeting completes; a CONTINUED bot reuses the SAME row and must NOT purge (keeps continuity)
    repo.set_status(first["id"], "completed")
    purged.clear()
    second = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                               native_meeting_id="abc-defg-hij", continue_meeting=True, **kw)
    assert second["id"] == first["id"]
    assert purged == []                       # continue_meeting KEEPS the reused row's stream


def test_iso_utc_marks_naive_utc_with_z():
    # Meeting time columns are naive but hold UTC. Serializing must emit a Z marker so a browser
    # parses it as UTC and renders local — a bare isoformat is read as LOCAL (the 6h-skew bug).
    from datetime import datetime, timezone

    from vexa_meeting_api.bots.spawn.sql.meeting_rows import _iso_utc

    assert _iso_utc(datetime(2026, 7, 20, 1, 0, 0)) == "2026-07-20T01:00:00Z"
    assert _iso_utc(datetime(2026, 7, 20, 1, 0, 0, tzinfo=timezone.utc)) == "2026-07-20T01:00:00Z"
    assert _iso_utc(None) is None


async def test_request_bot_dedup_raises(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    kw = dict(user_id=USER, platform="google_meet", native_meeting_id="dup",
              redis_url="r", token_secret=SECRET)
    await request_bot(repo, runtime, **kw)
    with pytest.raises(DuplicateMeeting):
        await request_bot(repo, runtime, **kw)


async def test_request_bot_quota_propagates(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(quota_exceeded=True)
    with pytest.raises(QuotaExceeded):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="x", redis_url="r", token_secret=SECRET)


async def test_a_runtime_quota_refusal_fails_the_row_so_a_retry_is_not_a_duplicate(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(quota_exceeded=True)
    kw = dict(user_id=USER, platform="google_meet", native_meeting_id="q", redis_url="r", token_secret=SECRET)
    with pytest.raises(QuotaExceeded):
        await request_bot(repo, runtime, **kw)
    assert [m["status"] for m in repo._meetings.values()] == ["failed"]
    reason = next(iter(repo._meetings.values()))["data"]["failure_reason"]
    assert reason == launch.QUOTA_REFUSED and "kernel" not in reason
    assert await repo.count_active_bots(user_id=USER) == 0
    runtime._quota_exceeded = False
    again = await request_bot(repo, runtime, **kw)
    assert again["status"] == "requested"


async def test_a_quota_refusal_does_not_write_over_a_stop_that_came_first(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()

    class _StoppedThenRefused(FakeRuntimeClient):
        async def create_workload(self, spec):
            row = next(iter(repo._meetings.values()))
            row["data"]["stop_requested"] = True
            raise QuotaExceeded("owner quota exceeded")

    with pytest.raises(QuotaExceeded):
        await request_bot(repo, _StoppedThenRefused(), user_id=USER, platform="google_meet",
                          native_meeting_id="q", redis_url="r", token_secret=SECRET)
    row = next(iter(repo._meetings.values()))
    assert row["status"] == "requested" and row["data"]["stop_requested"] is True


# ── #718: a workload DEAD AT START is refused, the row is failed with the reason, no `requested` lingers
async def test_request_bot_dead_on_arrival_fails_the_row(monkeypatch):
    """C2: the kernel answers 201 but with a workload that never started (state=stopped/start_failed).
    ``create_workload`` catches the dead body → ``SpawnFailed``; ``request_bot`` marks the meeting
    row ``failed`` with the reason so NO ``requested`` row remains.

    Negative control (the bug): before the fix the dead 201 sailed through, the row stayed
    ``requested``, and the reaper flipped it reason-less 5 minutes later."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(dead_on_arrival=True)
    with pytest.raises(SpawnFailed) as ei:
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="dead", redis_url="r", token_secret=SECRET)
    # exactly one row, and it is FAILED with the reason — not a lingering `requested`.
    rows = list(repo._meetings.values())
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "failed"
    assert row["data"]["completion_reason"] == "start_failed"
    assert row["data"]["failure_reason"] == str(ei.value)
    assert runtime.specs[0]["workloadId"] in str(ei.value)
    assert [s["meeting_id"] for s in repo.sessions] == [row["id"]], "the session row is committed before the spawn"


async def test_request_bot_spawnfailed_fails_the_row(monkeypatch):
    """The same row-failing discipline on the runtime-error path (create_workload raises SpawnFailed,
    e.g. a non-201 from the kernel): the row is failed, not left ``requested``."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(fail=True)
    with pytest.raises(SpawnFailed):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="boom", redis_url="r", token_secret=SECRET)
    assert list(repo._meetings.values())[0]["status"] == "failed"


async def test_continuing_a_meeting_whose_row_is_gone_is_refused_as_taken():
    with pytest.raises(DuplicateMeeting, match="no longer exists"):
        await InMemoryMeetingRepo().reopen_meeting(meeting_id=404, user_id=USER)
