"""The minutes an admission leaves the account reach the caller that started the bot, and nothing else."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from doubles.pytest_fixtures import _repo_root
from vexa_meeting_api.bots.authority import ServiceAuthorityDecision, ServiceAuthorityRequest
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.request_bot import request_bot
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data

GOLDEN = _repo_root() / "meetings" / "shared" / "contracts" / "service-authority.v1" / "golden"
BODY = json.loads((GOLDEN / "Decision.allow-minutes.json").read_text())


def _parse(**changes):
    body = {**BODY, **changes}
    return ServiceAuthorityDecision.from_wire(
        body,
        request=ServiceAuthorityRequest.admit(
            user_id=41,
            request_id=body["request_id"],
            service_identity=body["service_identity"],
            transcription_provider="none",
            active_concurrency=0,
        ),
        now=datetime.fromisoformat(body["decided_at"].replace("Z", "+00:00")),
        max_age_seconds=60,
        strict=True,
    )


def test_an_allowed_decision_states_the_minutes():
    assert _parse().minutes_left == 48
    assert _parse(minutes_left=0).minutes_left == 0


@pytest.mark.parametrize("value", [None, -1, 1.5, "48", True, [], {}])
def test_a_malformed_value_is_dropped_and_the_bot_still_admitted(value):
    decision = _parse(minutes_left=value)
    assert decision.allow is True
    assert decision.minutes_left is None


def test_a_denied_decision_carries_none():
    assert _parse(allow=False, reason="insufficient_balance").minutes_left is None


class _Authority:
    configured = True
    mode = "enforce"

    def __init__(self, minutes_left):
        self.minutes_left = minutes_left

    async def decide(self, request):
        return ServiceAuthorityDecision(
            authority_version="service-authority.v1",
            decision_id=f"decision-{request.request_id}",
            request_id=request.request_id,
            service_identity=request.service_identity,
            allow=True,
            reason="allowed",
            decided_at=datetime.now(timezone.utc),
            minutes_left=self.minutes_left,
        )


async def _start(minutes_left, **asked):
    repo = InMemoryMeetingRepo()
    answer = await request_bot(
        repo,
        FakeRuntimeClient(),
        authority=_Authority(minutes_left),
        user_id=41,
        platform="google_meet",
        native_meeting_id="minutes-fixture",
        transcribe_enabled=False,
        recording_enabled=False,
        token_secret="fixture-token-secret",
        **asked,
    )
    return repo._meetings[answer["id"]]["data"], answer["data"]


@pytest.mark.asyncio
@pytest.mark.parametrize("minutes", [48, 0])
async def test_the_answer_to_a_start_says_them_and_the_row_does_not_keep_them(minutes):
    stored, answered = await _start(minutes)
    assert answered["minutes_left"] == minutes
    assert "minutes_left" not in stored
    assert "minutes_left" not in stored["service_authority"]


@pytest.mark.asyncio
async def test_nothing_is_said_when_the_authority_states_none():
    _stored, answered = await _start(None)
    assert "minutes_left" not in answered


@pytest.mark.asyncio
async def test_a_room_is_not_told_the_minutes_of_the_account_that_pays():
    _stored, answered = await _start(48, room_principal={"principal": "7", "principal_workspace": "w1"})
    assert "minutes_left" not in answered


@pytest.mark.asyncio
async def test_no_webhook_carries_them():
    _stored, answered = await _start(48)
    assert "minutes_left" not in clean_meeting_data(answered)
