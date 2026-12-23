"""The steps of a bot's start, in the order ``request_bot`` takes them."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.steps.authority import ask_authority
from vexa_meeting_api.bots.spawn.steps.bot_account import resolve_bot_account
from vexa_meeting_api.bots.spawn.steps.hot_choice import choose_hot_launch, HotChoice
from vexa_meeting_api.bots.spawn.steps.launch import bot_redis_url, launch_workload
from vexa_meeting_api.bots.spawn.steps.meeting_row import continued_row, new_row, respawned_row, RunFacts
from vexa_meeting_api.bots.spawn.steps.meeting_url import (
    apply_join_passcode, construct_meeting_url, resolve_teams_base_host, teams_id_needs_meeting_url,
)
from vexa_meeting_api.bots.spawn.steps.response import meeting_response
from vexa_meeting_api.bots.spawn.steps.reuse import meeting_to_continue
from vexa_meeting_api.bots.spawn.steps.seat import (
    delete_stale_workloads, queue_request, start_on_empty_stream, take_seat,
)
from vexa_meeting_api.bots.spawn.steps.sign_in import refuse_busy_session, sign_in, SignIn
from vexa_meeting_api.bots.spawn.steps.spawn_request import (
    CALL_PLATFORM, may_queue, SpawnRequest, VOICE_NOTE_PLATFORM,
)
from vexa_meeting_api.bots.spawn.steps.stop_fence import refuse_if_stopped, tear_down_if_stopped
from vexa_meeting_api.bots.spawn.steps.transcription import transcription_backend, transcription_language

__all__ = [
    "CALL_PLATFORM", "HotChoice", "RunFacts", "SignIn", "SpawnRequest", "VOICE_NOTE_PLATFORM",
    "apply_join_passcode", "ask_authority", "bot_redis_url", "choose_hot_launch",
    "construct_meeting_url", "continued_row", "delete_stale_workloads", "launch_workload",
    "may_queue", "meeting_response", "meeting_to_continue", "new_row", "queue_request",
    "refuse_busy_session", "refuse_if_stopped", "resolve_bot_account", "resolve_teams_base_host",
    "respawned_row", "sign_in", "start_on_empty_stream", "take_seat", "teams_id_needs_meeting_url",
    "tear_down_if_stopped", "transcription_backend", "transcription_language",
]
