"""The production loops over the parts a test has: `boot.background` as the service starts it."""
from __future__ import annotations

import os

from vexa_meeting_api.boot import settings
from vexa_meeting_api.boot.background import attach_background_loops
from vexa_meeting_api.boot.parts import BootParts
from vexa_meeting_api.health import PipelineWatch


def attach_loops(app, transcript_store, segment_bus, redis, meeting_repo=None, runtime=None, **parts) -> BootParts:
    """Attach the loops to `app`, their settings read from the environment as it is now. A part left
    out is one this deployment lacks."""
    env = os.environ
    made = BootParts(
        settings=settings.Settings(
            stores=settings.Stores(settings.database_url(env), settings.redis_url(env), "http://runtime:8090"),
            credentials=settings.Credentials(
                token_secret=env.get("MEETING_TOKEN_SECRET") or None, bot_redis_secret="",
                internal_secret=env.get("INTERNAL_API_SECRET") or "", runtime_callback_secret="",
                identity_key=None, identity_url=(env.get("ADMIN_API_URL") or "").rstrip("/"),
                meeting_token_ttl_s=18000),
            loops=settings.loop_settings(env),
            read_log=settings.read_log_settings(env),
            redis_workload_acl="per-workload",
            auto_join_block=settings.auto_join_block(env)),
        app=app, watch=PipelineWatch(redis=redis, stream="transcription_segments", group="collector_group"),
        redis=redis, transcript_store=transcript_store, segment_bus=segment_bus,
        meeting_repo=meeting_repo, runtime=runtime, **parts)
    attach_background_loops(made)
    return made
