"""The deployment default for the captured-signal tape (``VEXA_CAPTURE_SIGNAL_DEFAULT``).

The Helm chart ships it ``false``: an enterprise install tapes nothing unless an operator turns it
on. meeting-api reads it in exactly one case — identity gave no decision (unreachable, or an
admin-api that predates the field) — so that case can no longer turn taping ON behind the operator's
back. A reachable identity's explicit boolean is still final. Compose and Lite leave it unset, which
keeps their behaviour (ON) byte-for-byte.
"""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn.env_flags import InvalidDeploymentFlag, capture_signal_default
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo

SECRET = "test-admin-token"
USER = 7


async def _spawned_capture(monkeypatch, ctx, slug):
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    if ctx is not None:
        async def fake_ctx(_user_id):
            return ctx
        monkeypatch.setattr(bot_context, "fetch_bot_context", fake_ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id=f"cap-{slug}", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])["captureSignalEnabled"]


async def test_an_unreachable_identity_does_not_turn_tapes_on_where_the_deployment_said_off(monkeypatch):
    # Deny: the old code defaulted ON here regardless of the deployment, so a Helm install whose
    # identity blipped taped meetings nobody had agreed to tape.
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "false")
    assert await _spawned_capture(monkeypatch, None, "unreachable") is False


@pytest.mark.parametrize("ctx,slug", [({}, "absent"), ({"capture_signal": "true"}, "str")])
async def test_no_boolean_answer_falls_to_the_deployment_default_off(monkeypatch, ctx, slug):
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "false")
    assert await _spawned_capture(monkeypatch, ctx, slug) is False


async def test_an_explicit_identity_answer_still_wins_over_the_deployment_default(monkeypatch):
    # An operator who turned taping on for one account (platform or per-user setting) gets it.
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "false")
    assert await _spawned_capture(monkeypatch, {"capture_signal": True}, "explicit-on") is True
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "true")
    assert await _spawned_capture(monkeypatch, {"capture_signal": False}, "explicit-off") is False


async def test_unset_keeps_the_compose_and_lite_behaviour(monkeypatch):
    monkeypatch.delenv("VEXA_CAPTURE_SIGNAL_DEFAULT", raising=False)
    assert await _spawned_capture(monkeypatch, None, "unset") is True


@pytest.mark.parametrize("raw,expected", [
    ("", True), ("  ", True), ("true", True), ("1", True), ("ON", True),
    ("false", False), ("0", False), ("no", False), ("Off", False),
])
def test_the_switch_reads_the_boolean_vocabulary(raw, expected):
    assert capture_signal_default(raw) is expected


@pytest.mark.parametrize("raw", ["flase", "disabled", "2"])
def test_a_typo_in_the_switch_refuses_the_boot(raw):
    from vexa_meeting_api.boot.settings import check_capture_signal_default
    from vexa_meeting_api.machinery.infra.declared_settings import ConfigError

    with pytest.raises(InvalidDeploymentFlag):
        capture_signal_default(raw)
    with pytest.raises(ConfigError, match="VEXA_CAPTURE_SIGNAL_DEFAULT"):
        check_capture_signal_default({"VEXA_CAPTURE_SIGNAL_DEFAULT": raw})


TOLD = "A copy is kept for 30 days to repair faults."


async def _launch(monkeypatch, slug, *, capture=True, **ask):
    from vexa_meeting_api.bots.spawn import bot_context

    async def fake_ctx(_user_id):
        return {"capture_signal": capture}
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_NOTICE", TOLD)
    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet", native_meeting_id=f"told-{slug}",
                      redis_url="redis://redis:6379/0", token_secret=SECRET, **ask)
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])


async def test_with_a_sentence_a_told_and_recorded_meeting_is_taped_and_hears_it(monkeypatch):
    bot = await _launch(monkeypatch, "yes", recording_enabled=True, chat_notice="This call is recorded.", chat_notice_first=True)
    assert bot["captureSignalEnabled"] is True and bot["chatNotice"] == f"This call is recorded. {TOLD}"


@pytest.mark.parametrize("slug,ask", [
    ("unrecorded", {"recording_enabled": False, "chat_notice": "Hello.", "chat_notice_first": True}),
    ("later", {"recording_enabled": True, "chat_notice": "Hello."}),
    ("silent", {"recording_enabled": True}),
    ("long", {"recording_enabled": True, "chat_notice": "x" * 470, "chat_notice_first": True}),
    ("off", {"capture": False, "recording_enabled": True, "chat_notice": "Hello.", "chat_notice_first": True}),
])
async def test_with_a_sentence_no_other_meeting_is_taped_and_its_notice_stays(monkeypatch, slug, ask):
    bot = await _launch(monkeypatch, slug, **ask)
    assert bot["captureSignalEnabled"] is False and bot.get("chatNotice") == ask.get("chat_notice")


def test_while_a_tape_needs_accepted_terms_no_answer_from_identity_means_no_tape(monkeypatch):
    from vexa_meeting_api.bots.spawn.bot_context import capture_signal_from_context

    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "true")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_TERMS", "2027-01-15")
    assert capture_signal_from_context({}) is False
    assert capture_signal_from_context({"capture_signal": True}) is True
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_TERMS", " ")
    assert capture_signal_from_context({}) is True
