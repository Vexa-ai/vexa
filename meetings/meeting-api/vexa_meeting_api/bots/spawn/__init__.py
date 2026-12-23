"""bot_spawn — the ``POST /bots`` flow (build the invocation + mint the MeetingToken + spawn the
platform's runtime.v1 workload — ``meeting-bot`` for a browser platform, ``discord-bot`` for
discord — eager-creating the MeetingSession on spawn).

Front door (P6): import from here, never a deep module path.

Port of the parent ``meetings.request_bot`` CORE happy path. The bot's config is the sealed
``invocation.v1`` Invocation; the spawn is the sealed ``runtime.v1`` ``WorkloadSpec`` — both
validated at the seam before they ship. Collaborators (the DB, the runtime kernel) are injected as
PORTS so the same flow runs with real adapters in prod and in-process fakes in tests.

continue_meeting / max-bots / join-retry are P3 — NOT built here; the seams are marked in
``service.request_bot``.

Public surface:
  * ``build_router(repo, runtime)`` — the mountable ``POST /bots`` router (the unified app mounts it).
  * ``request_bot(...)`` — the spawn flow (the router's core; callable directly in tests).
  * ``build_invocation`` / ``build_workload_spec`` / ``mint_meeting_token`` — the
    invocation.v1 / runtime.v1 builders + the MeetingToken minter.
  * ``MeetingRepo`` / ``RuntimeClient`` ports + ``QuotaExceeded`` / ``SpawnFailed`` /
    ``DuplicateMeeting``.
  * ``adapters.build_production_router(...)`` — wire with real SQLAlchemy + the httpx runtime client.
  * ``fakes`` — ``InMemoryMeetingRepo`` / ``FakeRuntimeClient`` (offline drivers).
  * ``auth_session_config`` / ``AuthSessionConfig`` / ``AuthSessionNotConfigured`` — the
    authenticated-bot session config (``BOT_AUTHENTICATED`` + ``BOT_USERDATA_S3_PATH`` +
    ``BOT_S3_*``), read the same way by the spawn and by ``session_profile``'s write-back route,
    including the refusal of a bot pair that reuses a storage root key or secret.
"""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.auth_session import AuthSessionConfig, auth_session_config, storage_root_reuse
from vexa_meeting_api.bots.spawn.invocation import build_invocation, build_workload_spec, mint_meeting_token
from vexa_meeting_api.bots.spawn.ports import (
    AUTH_SESSION_SENTENCE,
    AuthSessionNotConfigured,
    MaxBotsExceeded,
    MeetingRepo,
    QuotaExceeded,
    RuntimeClient,
    SpawnFailed,
    TranscriptionNotConfigured,
)
from vexa_meeting_api.bots.spawn.router import build_router
from vexa_meeting_api.bots.spawn.service import DuplicateMeeting, construct_meeting_url, request_bot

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
