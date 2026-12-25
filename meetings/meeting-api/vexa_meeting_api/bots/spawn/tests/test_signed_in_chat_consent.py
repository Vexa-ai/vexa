"""``chat_notice`` and ``chat_stop_words`` with the signed-in profile (``VEXA_SIGNED_IN_BOT_PROFILE``).

That profile's image may be older than this service: it refuses an invocation that carries either field, and
the bot ends at its start. So the caller who names them is refused before anything is written, and a start
from the queue, a calendar or a respawn goes on without them, with a warning.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import admission, admission_queue, bot_context, build_router, request_bot
from vexa_meeting_api.bots.spawn.errors import ChatConsentRefused
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.request_bot import admit_queued_request
from vexa_meeting_api.bots.spawn.respawn_sweep import respawn_due

USER, SECRET = 7, "test-secret-32-bytes-long-xxxxxxxx"
PROFILE = "meeting-bot-signed-in"
CHAT = {"chat_notice": "Taking notes.", "chat_stop_words": ["stop"]}
ACCOUNT = {"id": "c0ffee" + "0" * 26, "owner": "company", "platform": "google", "state": "ok",
           "verified_at": "2026-01-01T00:00:00Z"}
KW = dict(redis_url="redis://r", token_secret=SECRET)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("VEXA_SIGNED_IN_BOT_PROFILE", PROFILE)
    monkeypatch.setenv("VEXA_MEET_ROOM_ROUTING", "1")


class _Accounts:
    def __init__(self, answer):
        self.answer = answer

    async def resolve_for_spawn(self, user_id, platform, choice, *, room=None, load=None):
        return None if choice == "none" else self.answer


def _deployment_session(monkeypatch):
    for key, value in {"BOT_AUTHENTICATED": "true", "BOT_USERDATA_S3_PATH": "userdata/bot-identity-1",
                       "BOT_S3_ENDPOINT": "http://minio:9000", "BOT_S3_BUCKET": "vexa",
                       "BOT_S3_ACCESS_KEY": "k", "BOT_S3_SECRET_KEY": "s"}.items():
        monkeypatch.setenv(key, value)


def _post(repo, runtime, account=None, **body):
    app = FastAPI()
    app.include_router(build_router(repo, runtime, bot_accounts=_Accounts(account)))
    return TestClient(app).post("/bots", headers={"x-user-id": str(USER)}, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij", **body})


def _started(runtime, i=-1):
    """The profile and the invocation the runtime was handed."""
    spec = runtime.specs[i]
    return spec["profile"], json.loads(spec["env"]["VEXA_BOT_CONFIG"])


def _has_chat(invocation):
    return "chatNotice" in invocation, "chatStopWords" in invocation


def _dropped(capsys):
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    return [line["level"] for line in lines if line["event"] == "bot_spawn_chat_consent_dropped"]


# ── the request that names them ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("field", list(CHAT))
def test_a_request_that_joins_as_a_bot_account_is_422_and_writes_nothing(field):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _post(repo, runtime, ACCOUNT, **{field: CHAT[field]})
    assert r.status_code == 422, r.text
    assert "chat_notice and chat_stop_words" in r.json()["detail"] and "signed in" in r.json()["detail"]
    assert repo._meetings == {} and repo.sessions == [] and runtime.specs == []


def test_a_request_on_the_deployments_own_session_is_422_and_writes_nothing(monkeypatch):
    _deployment_session(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    assert _post(repo, runtime, None, **CHAT).status_code == 422
    assert repo._meetings == {} and runtime.specs == []


async def test_a_request_that_continues_a_meeting_is_refused_and_leaves_its_row():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    ask = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", **KW)
    m = await request_bot(repo, runtime, **ask)
    repo.set_status(m["id"], "completed")
    with pytest.raises(ChatConsentRefused):
        await request_bot(repo, runtime, continue_meeting=True, bot_account=ACCOUNT, **CHAT, **ask)
    assert repo._meetings[m["id"]]["status"] == "completed" and len(runtime.specs) == 1


def test_a_guest_keeps_both():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    assert _post(repo, runtime, ACCOUNT, bot_account="none", **CHAT).status_code == 201
    profile, invocation = _started(runtime)
    assert profile == "meeting-bot" and _has_chat(invocation) == (True, True)


async def test_a_later_bot_that_can_use_the_chat_clears_the_note():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    ask = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", **CHAT, **KW)
    m = await request_bot(repo, runtime, for_plan=True, bot_account=ACCOUNT, **ask)
    assert m["data"]["chat_unavailable"] == list(CHAT)
    repo.set_status(m["id"], "completed")
    again = await request_bot(repo, runtime, continue_meeting=True, **ask)
    assert again["id"] == m["id"] and not again["data"].get("chat_unavailable")


def test_a_signed_in_bot_without_them_starts_as_before():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    assert _post(repo, runtime, ACCOUNT).status_code == 201
    profile, invocation = _started(runtime)
    assert profile == PROFILE and _has_chat(invocation) == (False, False)


@pytest.mark.parametrize("value", [None, "", "  "])
def test_with_the_setting_empty_a_signed_in_bot_gets_both(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("VEXA_SIGNED_IN_BOT_PROFILE")
    else:
        monkeypatch.setenv("VEXA_SIGNED_IN_BOT_PROFILE", value)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    assert _post(repo, runtime, ACCOUNT, **CHAT).status_code == 201
    profile, invocation = _started(runtime)
    assert profile == "meeting-bot" and invocation["authenticated"] is True
    assert _has_chat(invocation) == (True, True)


# ── the starts with nobody waiting for the answer ─────────────────────────────────────────────────

async def test_a_queued_guest_that_became_signed_in_starts_without_them(monkeypatch, capsys):
    """The account is chosen again when the seat frees: the request was accepted for a guest."""
    context = {"bot_limits": {"version": 1, "max_concurrent_bots": 1, "admission": {"mode": "on", "queue": "on"}}}

    async def fetch(user_id):
        return context

    async def no_peak(repo, user_id, days):
        return None

    class _Keys:
        async def is_active(self, user_id, key_id):
            return True
    monkeypatch.setattr(bot_context, "fetch_bot_context", fetch)
    monkeypatch.setattr(admission, "account_peak", no_peak)
    admission._peaks.clear()
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    ask = dict(user_id=USER, platform="google_meet", max_concurrent=1, queue_when_full=True, key_id=17, **KW)
    first = await request_bot(repo, runtime, native_meeting_id="m-1", **ask)
    queued = await request_bot(repo, runtime, native_meeting_id="m-2", **CHAT, **ask)
    assert queued["status"] == "queued"
    repo.set_status(first["id"], "completed")

    async def admit(row):
        return await admit_queued_request(repo, runtime, row, api_keys=_Keys(), bot_accounts=_Accounts(ACCOUNT), **KW)
    await admission_queue.admit_tick(repo, admit)
    profile, invocation = _started(runtime)
    assert repo._meetings[queued["id"]]["status"] == "requested"
    assert profile == PROFILE and _has_chat(invocation) == (False, False)
    assert repo._meetings[queued["id"]]["data"]["chat_unavailable"] == list(CHAT)
    assert _dropped(capsys) == ["warning"]


async def test_a_start_that_must_tell_the_meeting_first_is_never_run_without_telling(monkeypatch):
    _deployment_session(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    with pytest.raises(ChatConsentRefused):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
                          for_plan=True, chat_notice_first=True, **CHAT, **KW)
    assert runtime.specs == []


async def test_a_calendars_start_goes_on_without_them(monkeypatch, capsys):
    _deployment_session(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="abc-defg-hij", for_plan=True, **CHAT, **KW)
    profile, invocation = _started(runtime)
    assert m["data"]["chat_unavailable"] == list(CHAT), "the meeting says what its bot could not do"
    assert m["status"] == "requested" and profile == PROFILE and _has_chat(invocation) == (False, False)
    assert _dropped(capsys) == ["warning"]


@pytest.mark.parametrize("account,profile,has", [(ACCOUNT, PROFILE, False), (None, "meeting-bot", True)])
async def test_a_respawn_drops_them_only_when_it_joins_signed_in(capsys, account, profile, has):
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="abc-defg-hij", **CHAT, **KW)
    now = datetime.now(timezone.utc)
    row = repo._meetings[m["id"]]
    row["status"] = "joining"
    row["data"][decision.KEY].update(state=decision.PENDING, next_at=decision.iso(now), signed_in_pod=True)

    async def resolve(_row):
        return account
    assert await respawn_due(repo, runtime, now=now + timedelta(seconds=1), resolve_account=resolve, **KW) == 1
    got, invocation = _started(runtime)
    assert len(runtime.specs) == 2 and got == profile and _has_chat(invocation) == (has, has)
    assert row["data"].get("chat_unavailable") == (None if has else list(CHAT))
    assert _dropped(capsys) == ([] if has else ["warning"])
    kept = row["data"][decision.KEY]["spawn"]
    assert {k: kept[k] for k in CHAT} == CHAT, "a later guest attempt still tells the room"
