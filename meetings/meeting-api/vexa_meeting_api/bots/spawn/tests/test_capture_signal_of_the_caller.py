"""Whether a start captures the signal, by identity's answer about the caller, or without one."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER


async def test_spawn_defaults_capture_signal_on_when_identity_is_unreachable(monkeypatch):
    """No ADMIN_API_URL / a 500 / an admin-api that predates the field → the tape still runs.

    The failure this forbids is silent: a transient identity blip turns fixture collection off
    fleet-wide, prod looks entirely healthy, and nobody notices until someone asks why no fixtures
    arrived. The bot-context lookup is best-effort by contract, so its failure mode must be the
    product default, not the absence of one.
    """
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="ctx-unreachable", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["captureSignalEnabled"] is True


@pytest.mark.parametrize("ctx,expected,slug", [
    ({"capture_signal": True}, True, "on"),
    ({"capture_signal": False}, False, "off"),
    ({}, True, "absent"),                     # an older admin-api has no such key → default ON
    ({"capture_signal": "false"}, True, "str"),   # only a real boolean false is the kill switch
])
async def test_spawn_threads_capture_signal_from_bot_context(monkeypatch, ctx, expected, slug):
    """One hop, two readers: the same best-effort bot-context call feeds the STT backend AND the
    tape flag. The string case is deliberate — identity normalizes the settings string into a real
    boolean, so a string arriving here means a contract drift, and defaulting ON is the safe read."""
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)

    async def fake_ctx(_user_id):
        return ctx

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id=f"ctx-{slug}", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["captureSignalEnabled"] is expected
