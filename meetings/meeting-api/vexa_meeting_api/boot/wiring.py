"""build_production_app: the real adapter behind every port, handed to `create_app`.

The only file in the service that names Postgres, Redis, object storage and the runtime together.
"""
from __future__ import annotations

import logging
from typing import Optional

import httpx
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import async_sessionmaker

from vexa_meeting_api import create_app
from vexa_meeting_api.boot.background import attach_background_loops
from vexa_meeting_api.boot.official_sources import official_sources
from vexa_meeting_api.boot.parts import BootParts
from vexa_meeting_api.boot.settings import Settings, read_settings
from vexa_meeting_api.boot.status_frames import entry_publisher
from vexa_meeting_api.bots.authority import build_service_authority_from_env
from vexa_meeting_api.bots.bot_accounts import build_bot_accounts_from_env
from vexa_meeting_api.bots.commands import ActResults
from vexa_meeting_api.bots.spawn.bot_context import bot_context_fetcher
from vexa_meeting_api.bots.spawn.sql.meeting_repo import SqlAlchemyMeetingRepo
from vexa_meeting_api.bots.spawn.workload_redis import BOT_REDIS_USER_SLACK_S, BotRedisUsers
from vexa_meeting_api.bots.workloads.http import HttpRuntimeClient, runtime_caller_headers
from vexa_meeting_api.events import webhooks
from vexa_meeting_api.health import PipelineWatch
from vexa_meeting_api.machinery.infra.db import build_engine, database_probe
from vexa_meeting_api.machinery.infra.single_flight import PgTransactionLock
from vexa_meeting_api.machinery.read_log import ReadLog, RedisStreams
from vexa_meeting_api.machinery.read_log.sql import SqlReadRows
from vexa_meeting_api.meeting.calls import Calls
from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo
from vexa_meeting_api.outputs.recordings.storage_choice import build_storage_from_env
from vexa_meeting_api.outputs.transcripts.redis_bus import RedisStreamBus
from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore
from vexa_meeting_api.outputs.transcripts.db_writer import finalize_meeting
from vexa_meeting_api.outputs.transcripts.stream_worker import CONSUMER_GROUP, STREAM_NAME
from vexa_meeting_api.outputs.voice_notes import RedisAudioStreamWriter
from vexa_meeting_api.schedule.calendar_sync import build_user_sync
from vexa_shared.meeting_tables.legal_hold import HOLD_TABLES_READABLE

log = logging.getLogger("meeting_api.entrypoint")


def build_production_app(settings: Optional[Settings] = None):
    """The app with real adapters and its background loops attached."""
    settings = settings or read_settings()
    stores, creds = settings.stores, settings.credentials

    # ---- connections ----
    session_factory = async_sessionmaker(build_engine(stores.database_url), expire_on_commit=False)
    redis = _redis_client(stores.redis_url)
    runtime = HttpRuntimeClient(
        httpx.AsyncClient(timeout=30.0, headers=runtime_caller_headers()), stores.runtime_api_url)

    # ---- one adapter per port ----
    transcript_store = SqlAlchemyTranscriptStore(session_factory, redis_client=redis)
    segment_bus = RedisStreamBus(redis)
    meeting_repo = SqlAlchemyMeetingRepo(session_factory)
    storage = build_storage_from_env()
    authority = build_service_authority_from_env()
    bot_accounts = build_bot_accounts_from_env(runtime, redis, authority=authority)
    bot_redis = _bot_redis_users(settings, redis, meeting_repo)
    # A bot answers on its stream, which one replica reads; whoever sent the command may be on another.
    act_results = ActResults(redis)
    system_webhook_sink = webhooks.build_system_webhook_from_env(redis)
    read_log = _read_log(settings, session_factory, redis)

    async def transcript_finalizer(meeting_id: int) -> int:
        # A finished meeting's words are in Postgres at once, not at the next db-writer pass.
        return await finalize_meeting(redis, transcript_store, meeting_id)

    user_sync = build_user_sync(
        transcript_store, redis,
        identity_url=creds.identity_url, internal_secret=creds.internal_secret,
        publish=entry_publisher(redis))

    audio_writer = RedisAudioStreamWriter(redis)
    official = official_sources(
        redis=redis, repo=meeting_repo, runtime=runtime, audio_writer=audio_writer,
        bot_context=bot_context_fetcher(creds.identity_url, creds.internal_secret),
        spawn={"authority": authority, "token_secret": creds.token_secret, "redis_url": stores.redis_url,
               "redis_grant": bot_redis.grant if bot_redis is not None else None})

    watch = PipelineWatch(
        redis=redis, stream=STREAM_NAME, group=CONSUMER_GROUP,
        tick_stale_s=settings.loops.pipeline_tick_stale,
        lag_alarm=settings.loops.pipeline_lag_alarm,
        pending_alarm=settings.loops.pipeline_pending_alarm)

    recording_repo = SqlAlchemyRecordingRepo(session_factory)
    app = create_app(
        transcript_store=transcript_store,
        redis=segment_bus,
        meeting_repo=meeting_repo,
        runtime=runtime,
        service_authority=authority,
        recording_repo=recording_repo,
        storage=storage,
        token_secret=creds.token_secret,
        command_publisher=redis,    # the Redis client is the command publisher: it has publish()
        act_results=act_results,
        webhook_sink=webhooks.WebhookSink(
            webhooks.pinned_transport, queue=webhooks.RetryQueue(redis),
            default_events=webhooks.DEFAULT_ENABLED_EVENTS | (
                {webhooks.WAITING_EVENT} if settings.waiting_told_by_default else frozenset())),
        system_webhook_sink=system_webhook_sink,
        delivery_ledger=webhooks.RedisDeliveryLedger(redis),
        transcript_finalizer=transcript_finalizer,
        calendar_sync_now=user_sync.now,
        calendar_sync_status=user_sync.status,
        identity_key=creds.identity_key,
        internal_secret=creds.internal_secret,
        bot_redis=bot_redis,
        runtime_callback_token=creds.runtime_callback_secret,
        voice_note_writer=audio_writer,
        source_grants=official.grants,
        jitsi_rooms=official.jitsi_rooms,
        jitsi_servers=official.jitsi_servers,
        jitsi_start_room=official.jitsi_start_room,
        calls=Calls.from_env(PgTransactionLock(session_factory)),
        bot_accounts=bot_accounts,
        pipeline_watch=watch,
        database_answers=database_probe(stores.database_url, serves_when=HOLD_TABLES_READABLE),
        read_log=read_log,
    )

    attach_background_loops(BootParts(
        settings=settings, app=app, watch=watch, redis=redis,
        transcript_store=transcript_store, segment_bus=segment_bus, session_factory=session_factory,
        meeting_repo=meeting_repo, runtime=runtime, storage=storage, recording_repo=recording_repo,
        service_authority=authority, system_webhook_sink=system_webhook_sink, bot_accounts=bot_accounts, bot_redis=bot_redis,
        act_results=act_results, read_log=read_log,
    ))
    return app


def _read_log(settings: Settings, session_factory, redis) -> ReadLog:
    """The read log over Postgres. With a login of its own for adding rows, that login gets a pool of at most
    three connections beside the service's."""
    chosen = settings.read_log
    adding = None
    if chosen.enabled and chosen.database_url:
        adding = async_sessionmaker(build_engine(chosen.database_url, pool_size=1, max_overflow=2))
    return ReadLog(SqlReadRows(session_factory, add_with=adding), enabled=chosen.enabled, strict=chosen.strict,
                   keep_days=chosen.keep_days, streams=RedisStreams(redis))


def _redis_client(redis_url: str):
    """One client for the process. Every await is bounded and a dead peer is detected, so a Redis
    outage is an exception each loop already catches, never a socket that hangs until restart."""
    return aioredis.from_url(
        redis_url, decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )


def _bot_redis_users(settings: Settings, redis, meeting_repo) -> Optional[BotRedisUsers]:
    """Each bot connects to Redis as its own session's user; a restore also defines the users of the
    sessions the meetings table holds as running. None, with a warning, when the
    deployment chose REDIS_WORKLOAD_ACL=shared: every bot then holds the service credential."""
    if settings.redis_workload_acl == "shared":
        log.warning("REDIS_WORKLOAD_ACL=shared — every meeting bot connects to Redis with the "
                    "service credential")
        return None
    return BotRedisUsers(
        redis, settings.stores.redis_url, secret=settings.credentials.bot_redis_secret,
        max_age_sec=settings.credentials.meeting_token_ttl_s + BOT_REDIS_USER_SLACK_S,
        running_sessions=meeting_repo.list_running_sessions)
