"""The steps of a bot's start, in the order ``request_bot`` takes them."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.steps.spawn_request import CALL_PLATFORM, SpawnRequest, VOICE_NOTE_PLATFORM
from vexa_meeting_api.bots.spawn.steps.meeting_url import (
    construct_meeting_url, meeting_link, resolve_teams_base_host, teams_id_needs_meeting_url,
)
from vexa_meeting_api.bots.spawn.steps.hot_choice import choose_hot_launch
from vexa_meeting_api.bots.spawn.steps.transcription import transcription_backend, transcription_language
from vexa_meeting_api.bots.spawn.steps.bot_account import resolve_bot_account
from vexa_meeting_api.bots.spawn.steps.sign_in import chat_the_bot_can_use, refuse_busy_session, sign_in
from vexa_meeting_api.bots.spawn.steps.participant_audio import participant_audio
from vexa_meeting_api.bots.spawn.steps.reuse import meeting_to_continue
from vexa_meeting_api.bots.spawn.steps.authority import ask_authority
from vexa_meeting_api.bots.spawn.steps.meeting_row import run_facts
from vexa_meeting_api.bots.spawn.steps.seat import seat_cap, take_seat
from vexa_meeting_api.bots.spawn.steps.leave_times import hold_leave_times
from vexa_meeting_api.bots.spawn.steps.bot_invocation import bot_invocation, bot_workload, meeting_token_seconds
from vexa_meeting_api.bots.spawn.steps.launch import bot_redis_url, launch_workload
from vexa_meeting_api.bots.spawn.steps.source_grant import forget_source, forget_source_of, grant_source
from vexa_meeting_api.bots.spawn.steps.stop_fence import refuse_if_stopped, tear_down_if_stopped
from vexa_meeting_api.bots.spawn.steps.response import started_response

__all__ = [
    "CALL_PLATFORM", "SpawnRequest", "VOICE_NOTE_PLATFORM", "ask_authority", "bot_invocation",
    "bot_redis_url", "bot_workload", "chat_the_bot_can_use", "choose_hot_launch", "construct_meeting_url", "forget_source",
    "forget_source_of", "grant_source", "hold_leave_times",
    "launch_workload", "meeting_link", "meeting_to_continue", "meeting_token_seconds", "participant_audio",
    "refuse_busy_session", "refuse_if_stopped",
    "resolve_bot_account", "resolve_teams_base_host", "run_facts", "seat_cap", "sign_in",
    "started_response", "take_seat", "tear_down_if_stopped", "teams_id_needs_meeting_url",
    "transcription_backend", "transcription_language",
]
