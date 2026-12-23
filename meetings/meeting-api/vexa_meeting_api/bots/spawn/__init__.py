"""``POST /bots``: one request for a bot becomes a meeting row, a session and a running workload.

The door of the folder: other folders import from here. ``build_router`` makes the route and
``request_bot`` is the start itself; the repository and the runtime come in as ports (``ports/``), with
the Postgres side in ``sql/`` and stand-ins in ``fakes/``.
"""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.auth_session import AuthSessionConfig, auth_session_config, storage_root_reuse
from vexa_meeting_api.bots.spawn.invocation import build_invocation, build_workload_spec, mint_meeting_token
from vexa_meeting_api.bots.spawn.ports import (
    AUTH_SESSION_SENTENCE,
    AuthSessionNotConfigured,
    DuplicateMeeting,
    MaxBotsExceeded,
    MeetingRepo,
    QuotaExceeded,
    RuntimeClient,
    SpawnFailed,
    TranscriptionNotConfigured,
)
from vexa_meeting_api.bots.spawn.request_bot import request_bot
from vexa_meeting_api.bots.spawn.router import build_router
from vexa_meeting_api.bots.spawn.steps import construct_meeting_url

__all__ = [
    "AUTH_SESSION_SENTENCE",
    "build_router",
    "request_bot",
    "construct_meeting_url",
    "build_invocation",
    "build_workload_spec",
    "mint_meeting_token",
    "MeetingRepo",
    "RuntimeClient",
    "QuotaExceeded",
    "MaxBotsExceeded",
    "SpawnFailed",
    "TranscriptionNotConfigured",
    "DuplicateMeeting",
    "AuthSessionConfig",
    "AuthSessionNotConfigured",
    "auth_session_config",
    "storage_root_reuse",
]
