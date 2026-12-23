"""``python -m meeting_api`` — the production meeting-api (P4 compose CMD).

Assembles the unified modular-monolith (``meeting_api.create_app``) with the REAL per-module
adapters (SQLAlchemy + redis + MinIO/S3 + httpx-runtime), then — per P4 — ALSO starts the
control-plane background loops alongside the HTTP app via the FastAPI lifespan:

  * **collector segment consumer** — drains the ``transcription_segments`` redis stream
    (``consume_segments`` → ``ingest`` → publish ``tc:…:mutable``) on a poll interval.
  * **db-writer** — the RESTORED parent flush loop (0.10 ``process_redis_to_postgres``): each tick
    moves immutable live segments from the redis hash ``meeting:{id}:segments`` into the
    ``transcriptions`` table (upsert on segment identity; redis trimmed only after the confirmed
    write).
  * **webhook retry-drain** — one ``drain_retry_queue`` sweep per interval over the redis retry
    queue (failed ``meeting.status_change`` deliveries are retried with backoff).

Each loop is a single-tick function the eval drives explicitly; here the entrypoint wraps it in the
``while True: tick; sleep`` poll the deployment uses. uvicorn-target: ``uvicorn vexa_meeting_api.__main__:app``.

#637 — at ``meetingApi.replicaCount>1`` every replica starts these same loops, so each live tick body
is wrapped in a per-loop Postgres advisory lock (``sweeps.single_flight``): the real work runs once per
interval, not once per replica. ``segment-consumer`` is intentionally left unguarded (Redis competing
consumer). The former ``scheduler-tick`` loop was dead code (``app.state.scheduler`` was never wired —
the ``Scheduler`` in ``scheduling/`` is an eval-only engine) and has been removed.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from urllib.parse import quote

log = logging.getLogger("meeting_api.entrypoint")


def _database_url() -> str:
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit
    host = os.getenv("DB_HOST", "postgres")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "vexa")
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "")  # required: the boot preflight refuses unset
    # Percent-encoded: a password may hold the characters an address reserves (``@ : / ? # %``).
    return f"postgresql+asyncpg://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}/{name}"


def _require_config(env: "os._Environ | dict | None" = None) -> None:
    """Fail-fast on missing required config (A4), driven by the config.v1 declaration (ADR-0026).

    ``config.v1.json`` (next to this module) declares every env key the service consumes; the
    vendored shared preflight raises ``ConfigError`` (a ``RuntimeError``) naming every missing
    *required-explicit* key — e.g. MEETING_TOKEN_SECRET, which the MeetingToken key is derived from,
    which every spawn mints with and the lifecycle callback and the uploads verify with (meeting_token); unset, the deploy would 500
    every POST /bots, so it refuses to boot instead. Capability tri-states
    (stt · object_storage, incl. the STT live auth probe) are logged here and exposed on
    ``/health``; they never block boot.
    """
    from vexa_meeting_api.machinery.infra.config_preflight import preflight
    from vexa_meeting_api.boot.health_rows import capability_rows

    preflight(env, capability_rows)


# What a meeting bot connects to Redis as. The accepted values are the ones agent-api's settings
# validate (`redis_workload_acl`, pattern ^(per-workload|shared)$ in core/agent/shared/config.py) —
# one switch across both services, held equal by the parity fact `redis-workload-acl-modes`.
_REDIS_WORKLOAD_ACL = re.compile(r"^(per-workload|shared)$")


def _redis_workload_acl(env: "os._Environ | dict | None" = None) -> str:
    """``REDIS_WORKLOAD_ACL``, or refuse the boot (S51).

    Unset or empty is the default, ``per-workload``. Any other value that is not one of the two modes
    raises — a typo must not quietly read as the default, which is what agent-api already refuses and
    what this service used to do: it compared the value to ``"shared"`` and treated everything else,
    ``Shared`` and ``share`` included, as ``per-workload``."""
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    env = os.environ if env is None else env
    raw = env.get("REDIS_WORKLOAD_ACL")
    value = (raw or "per-workload").strip()
    if not _REDIS_WORKLOAD_ACL.match(value):
        raise ConfigError(
            f"REDIS_WORKLOAD_ACL={raw!r} is not a mode meeting-api knows — set `per-workload` (each "
            "meeting bot its own Redis user, the default) or `shared` (the service connection)")
    return value


def _auth_session_at_boot(env: "os._Environ | dict | None" = None) -> None:
    """The authenticated-bot storage, checked once at boot (P14) with the same reading the spawn and
    the session write-back apply (`bot_spawn.auth_session.auth_session_config`). With
    ``BOT_AUTHENTICATED`` on, an incomplete userdata store or a bots' key pair that reuses a storage
    root key refuses the boot, naming the variables and never a value. Off, nothing is checked."""
    from vexa_meeting_api.bots.spawn.auth_session import auth_session_config
    from vexa_meeting_api.bots.spawn.ports import AuthSessionNotConfigured
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    try:
        auth_session_config(env)
    except AuthSessionNotConfigured as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _capture_signal_default_at_boot(env: "os._Environ | dict | None" = None) -> bool:
    """``VEXA_CAPTURE_SIGNAL_DEFAULT``, read once at boot (P18). An unrecognized value refuses the
    boot naming the key: whether meetings are taped is a data-protection decision, and neither side
    of it may be picked for the operator by a typo."""
    from vexa_meeting_api.bots.spawn.env_flags import InvalidDeploymentFlag, capture_signal_default
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    env = os.environ if env is None else env
    try:
        return capture_signal_default(env.get("VEXA_CAPTURE_SIGNAL_DEFAULT") or "")
    except InvalidDeploymentFlag as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _calendar_feed_allow_at_boot(env: "os._Environ | dict | None" = None):
    """``VEXA_CALENDAR_FEED_ALLOW``, parsed once at boot (P14/P18). A bad entry — a wildcard, a
    network overlapping loopback or cloud metadata, a malformed name — refuses the boot naming it."""
    from vexa_meeting_api.schedule.calendar_sync.adapters import FEED_ALLOW_ENV, feed_allowance
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    env = os.environ if env is None else env
    try:
        return feed_allowance(env.get(FEED_ALLOW_ENV) or "")
    except ValueError as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _calendar_changeover_at_boot(env: "os._Environ | dict | None" = None):
    """``VEXA_CALENDAR_LOCAL_TIME_FROM`` and ``VEXA_CALENDAR_LOCAL_TIME_UNTIL``, parsed once at boot. A
    value that is not a time with an offset refuses the boot naming it; set ones are written to the log,
    so an operator can see that every replica holds the same."""
    from vexa_meeting_api.schedule.calendar_sync.changeover import local_time_changeover
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    try:
        changeover = local_time_changeover(env)
    except ValueError as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None
    if changeover is not None:
        from vexa_meeting_api.machinery.infra.logs import log_event

        begins, ends = changeover
        log_event("calendar_local_time", audience="system", span="boot",
                  fields={"from": begins.isoformat(), "until": ends.isoformat() if ends else None})
    return changeover


def _meeting_host_allow_at_boot(env: "os._Environ | dict | None" = None):
    """``VEXA_MEETING_HOST_ALLOW``, parsed once at boot. A bad entry — a wildcard, a network
    overlapping loopback or cloud metadata, a malformed name — refuses the boot naming it."""
    from vexa_meeting_api.bots.spawn.meeting_host import MEETING_HOST_ALLOW_ENV, meeting_host_allowance
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    env = os.environ if env is None else env
    try:
        return meeting_host_allowance(env.get(MEETING_HOST_ALLOW_ENV) or "")
    except ValueError as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _auto_join_block_at_boot(env: "os._Environ | dict | None" = None):
    """``VEXA_AUTO_JOIN_BLOCK``, parsed once at boot. A bad entry refuses the boot naming it: a
    block list that silently matched nothing would send bots where the operator forbade them."""
    from vexa_meeting_api.bots.spawn.auto_join.block_list import BLOCK_ENV, deployment_block
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    env = os.environ if env is None else env
    try:
        return deployment_block(env.get(BLOCK_ENV) or "")
    except ValueError as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _transcription_language_at_boot(env: "os._Environ | dict | None" = None) -> None:
    """The deployment's default transcription language, checked once at boot (P14, P18) with the
    reading every spawn applies (`bot_spawn.transcription_language.deployment_tier`). A value
    transcription-language.v1 refuses stops the boot naming the variable and the fix, instead of
    being found by the first spawn."""
    from vexa_meeting_api.bots.transcription_language import LanguageRefused, deployment_tier
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    try:
        deployment_tier(env)
    except LanguageRefused as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def _bot_hot_source_at_boot() -> None:
    """``VEXA_BOT_HOT_SOURCE``, loaded once at boot (bots/hot/source.py). Unset: hot bots are off. A source that is named
    but malformed, not importable, or whose factory raises refuses the boot naming it; a source that cannot read
    later is not a boot failure (the last good rollout serves)."""
    from vexa_meeting_api.bots.hot.store import at_boot
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    try:
        at_boot()
    except Exception as e:  # noqa: BLE001 — whatever the named source raises, the service does not start
        raise ConfigError(f"meeting-api refuses to boot: VEXA_BOT_HOT_SOURCE: {type(e).__name__}: {e}") from None


#: The runtime refuses a shorter ``RUNTIME_CALLBACK_SECRET`` too.
ADVISED_CALLBACK_SECRET_BYTES = 32


def _callback_secret_at_boot() -> str:
    """``RUNTIME_CALLBACK_SECRET``, the secret the runtime's events are signed with. The settings check
    refuses an empty one and the published examples. One under 32 bytes is named in a warning and
    works: an earlier release asked no length of the key it takes its value from."""
    secret = os.environ.get("RUNTIME_CALLBACK_SECRET", "").strip()
    if len(secret.encode("utf-8")) < ADVISED_CALLBACK_SECRET_BYTES:
        log.warning("RUNTIME_CALLBACK_SECRET is shorter than advised: use at least %d bytes, the same "
                    "value as on the runtime", ADVISED_CALLBACK_SECRET_BYTES)
    return secret


def _identity_key():
    """gateway-identity.v1 — the gateway's Ed25519 public key, or a refused boot. A file that is
    unreadable, or is anything but an Ed25519 public key (the private key included: a verifier that
    holds it could sign), stops the boot naming the fault, never the key."""
    from vexa_meeting_api.doors.inbound import identity_token
    from vexa_meeting_api.machinery.infra.config_preflight import ConfigError

    try:
        return identity_token.read_verify_key(os.environ.get("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE", ""))
    except identity_token.KeyUnavailable as e:
        raise ConfigError(f"meeting-api refuses to boot: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE — {e}") from None


# How many users a calendar sweep syncs at once. Users are independent, so the tick's wall time
# tracks concurrency rather than the number of connected feeds; the bound keeps the DB pool and
# the outbound feed fetches inside the budget a handful of users would already use.
CALENDAR_SYNC_CONCURRENCY = 4


async def _sync_user_calendars(store, redis_client, user_id: int, configs: list,
                               *, publish=None, client=None) -> list:
    """Sync ONE user's calendar connections and return their ACTIVE connections' stamps.

    The user's meeting rows are read ONCE here and threaded through every connection —
    ``sync_user`` keeps the list current as it writes, so a second calendar sees the first one's
    inserts without a second full read. Each connection's stamp is persisted under its own key,
    exactly as the per-connection panel reads it.

    Every config passed in IS synced, tombstones included — that empty-feed pass is how a deleted
    connection's sources get stripped and its rows retired. But a tombstone's stamp is neither
    persisted nor RETURNED: the returned list is what ``aggregate_stamps`` turns into the
    user-visible ``calendars[]`` roster, and a connection the user deleted has no place in it."""
    from vexa_meeting_api.schedule.calendar_sync import run_user_sync, store_stamp

    rows = await store.list_meetings(user_id)
    stamps = []
    for cfg in configs:
        stamp = await run_user_sync(store, cfg, publish=publish, rows=rows, client=client)
        if cfg.get("deleted"):
            continue
        stamp["calendar_id"] = cfg.get("calendar_id")
        stamp["calendar_name"] = cfg.get("calendar_name")
        await store_stamp(redis_client, user_id, stamp, cfg.get("calendar_id"))
        stamps.append(stamp)
    return stamps


def build_production_app():
    """Wire the unified meeting-api with the real adapters + the lifespan-driven loops."""
    _require_config()  # A4: refuse to boot a misconfigured deploy (no MEETING_TOKEN_SECRET → every spawn 500s).
    workload_acl = _redis_workload_acl()  # S51: an unknown mode refuses the boot, as agent-api's does
    _auth_session_at_boot()  # S64: a broken authenticated-bot store refuses the boot, not the first spawn
    _capture_signal_default_at_boot()  # a typo in the tape switch refuses the boot, never guesses
    _calendar_feed_allow_at_boot()  # a malformed internal-feed allowance refuses the boot
    _calendar_changeover_at_boot()  # a malformed changeover time refuses the boot
    _auto_join_block_at_boot()  # a malformed auto-join block list refuses the boot
    _meeting_host_allow_at_boot()  # a malformed meeting-host allowance refuses the boot
    _transcription_language_at_boot()  # a refused default language stops the boot, not the first spawn
    callback_secret = _callback_secret_at_boot()
    _bot_hot_source_at_boot()  # a hot bots source that cannot be loaded stops the boot, not the first spawn
    from vexa_meeting_api.machinery.infra.removed_config import warn_at_boot

    warn_at_boot()  # a configuration key this release does not read is named at every boot

    import redis.asyncio as aioredis

    from vexa_meeting_api.outputs.voice_notes import RedisAudioStreamWriter
    from vexa_meeting_api.meeting.calls import Calls
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from vexa_meeting_api import create_app
    from vexa_meeting_api.machinery.infra.db import build_engine
    from vexa_meeting_api.bots.spawn.adapters import HttpRuntimeClient, SqlAlchemyMeetingRepo, runtime_caller_headers
    from vexa_meeting_api.outputs.transcripts.adapters import RedisStreamBus, SqlAlchemyTranscriptStore
    from vexa_meeting_api.outputs.recordings.adapters import SqlAlchemyRecordingRepo, build_storage_from_env

    database_url = _database_url()
    redis_url = os.getenv("REDIS_URL", "redis://redis:6379/0")
    runtime_api_url = os.getenv("RUNTIME_API_URL", "http://runtime:8090")
    # MEETING_TOKEN_SECRET is what the MeetingToken key is derived from (meeting_token.signing_key):
    # spawns mint with that key; the lifecycle callback and the uploads admit a bot's token with it. _require_config() refused a boot without it.
    # INTERNAL_API_SECRET is a different credential, the internal tier (internal_secret below).
    token_secret = os.getenv("MEETING_TOKEN_SECRET") or None

    engine = build_engine(database_url)  # #635: env-steered pool (pool_pre_ping preserved in the helper)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    # #528: harden the shared Redis client so a Redis outage surfaces as a bounded exception the
    # per-tick handlers already catch — not a hung/zombie socket that only a restart heals. Same
    # kwargs as the gateway (adapters.py): socket_timeout bounds every await, keepalive + health
    # checks detect a dead peer, connect timeout bounds re-dial, retry_on_timeout re-issues once.
    redis_client = aioredis.from_url(
        redis_url, decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )

    # Per-module production adapters (each module's adapters.* builders) injected into create_app.
    transcript_store = SqlAlchemyTranscriptStore(session_factory, redis_client=redis_client)
    segment_bus = RedisStreamBus(redis_client)
    meeting_repo = SqlAlchemyMeetingRepo(session_factory)

    # Each bot connects to Redis as its session's own user (bot_spawn.workload_redis) unless the
    # deployment chose REDIS_WORKLOAD_ACL=shared. A user outlives no MeetingToken: past its TTL (+1h)
    # it is removed on the next spawn.
    bot_redis = None
    if workload_acl == "shared":
        log.warning("REDIS_WORKLOAD_ACL=shared — every meeting bot connects to Redis with the "
                    "service credential")
    else:
        from vexa_meeting_api.bots.spawn.workload_redis import BotRedisUsers

        bot_redis = BotRedisUsers(
            redis_client, redis_url, secret=os.getenv("BOT_REDIS_PASSWORD_SECRET") or "",
            max_age_sec=float(os.getenv("MEETING_TOKEN_TTL_SECONDS") or 18000) + 3600,
        )

    import httpx

    # Every runtime.v1 call carries the runtime caller credential (required-explicit; the runtime
    # answers 401 to anything else).
    runtime_http = httpx.AsyncClient(timeout=30.0, headers=runtime_caller_headers())
    runtime_client = HttpRuntimeClient(runtime_http, runtime_api_url)
    from vexa_meeting_api.bots.authority import build_service_authority_from_env

    service_authority = build_service_authority_from_env()

    recording_repo = SqlAlchemyRecordingRepo(session_factory)
    storage = build_storage_from_env()

    # Per-user webhook delivery (WebhookSink: SSRF-guard → event-filter → sign → POST → enqueue-retry).
    # httpx transport; failures route to the redis RetryQueue the background drain loop sweeps.
    # WH2: the transport is IP-PINNED — it re-resolves + re-validates the host at connect time and
    # dials the validated IP (preserving Host + TLS SNI), closing the DNS-rebinding TOCTOU window
    # between submit-time validate_webhook_url and the actual socket connect.
    from vexa_meeting_api.events.webhooks import RetryQueue, WebhookSink
    from vexa_meeting_api.events.webhooks.ssrf import build_pinned_transport

    async def _webhook_transport(url: str, body: bytes, headers: dict):
        async with httpx.AsyncClient(timeout=10.0, transport=build_pinned_transport()) as client:
            return await client.post(url, content=body, headers=headers)

    webhook_sink = WebhookSink(_webhook_transport, queue=RetryQueue(redis_client))
    from vexa_meeting_api.events.webhooks import build_system_webhook_from_env

    system_webhook_sink = build_system_webhook_from_env(redis_client)

    # #841: the per-user delivery ledger — the queryable record GET /webhooks/deliveries serves.
    # A per-user capped Redis list; the lifecycle callback records each delivery outcome so the
    # dashboard's Delivery History reflects real deliveries, not just its own Test button.
    from vexa_meeting_api.events.webhooks import RedisDeliveryLedger

    delivery_ledger = RedisDeliveryLedger(redis_client)

    # Completion finalization: when the lifecycle FSM lands on a terminal status the callback runs
    # this — flush the meeting's remaining redis segments to Postgres (threshold 0) + persist the
    # processed doc into meeting.data, so a finished meeting is durable IMMEDIATELY (not `whenever
    # the next db-writer tick happens to run`).
    from vexa_meeting_api.outputs.transcripts.db_writer import finalize_meeting

    async def _transcript_finalizer(meeting_id: int) -> int:
        return await finalize_meeting(redis_client, transcript_store, meeting_id)

    # Calendar-sync user edges (GET/POST /user/calendar/sync): the SAME one-user pass the
    # background sweep runs, on demand — paste-a-feed gets an immediate result instead of a
    # silent wait for the next tick (fail loud to the user). None-returns mean "no feed / sync
    # unavailable" and the route answers 404/503 accordingly.
    async def _calendar_sync_now(user_id: int, calendar_id: str | None = None):
        admin_api_url = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
        internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
        import json as _json

        from vexa_meeting_api.schedule.calendar_sync import (active_configs, aggregate_stamps, fetch_configs,
                                    store_stamp)

        configs = await fetch_configs(admin_api_url, internal_secret)
        # ACTIVE connections only — a deleted one is the background sweep's to retire, never a feed
        # the user can sync and never a roster the response names. None here → the route's 404.
        selected = active_configs(configs, user_id, calendar_id)
        if not selected:
            return None

        async def _pub(uid, entry):
            frame = {"type": "meeting.status", "meeting_id": entry["id"],
                     "native": entry.get("native"), "status": entry.get("status"),
                     "when": entry.get("when")}
            try:
                await redis_client.publish(f"u:{uid}:meetings", _json.dumps(frame))
            except Exception:
                pass

        stamps = await _sync_user_calendars(
            transcript_store, redis_client, user_id, selected, publish=_pub,
        )
        if calendar_id is not None:
            return stamps[0]
        aggregate = aggregate_stamps(stamps)
        await store_stamp(redis_client, user_id, aggregate)
        return aggregate

    async def _calendar_sync_status(user_id: int, calendar_id: str | None = None):
        from vexa_meeting_api.schedule.calendar_sync import read_stamp
        return await read_stamp(redis_client, user_id, calendar_id)

    # Bot accounts (ADR-0049): the credential broker's `bots` role when VEXA_BOT_ACCOUNTS_BROKER_URL +
    # VEXA_BOT_ACCOUNTS_KEY_FILE are set (an unusable key file refuses the boot), browser sessions in
    # this Redis, workloads over the same runtime.
    from vexa_meeting_api.bots.bot_accounts import build_bot_accounts_from_env
    from vexa_meeting_api.bots.commands import ActResults

    bot_accounts = build_bot_accounts_from_env(runtime_client, redis_client, authority=service_authority)

    # A bot answers on its stream, which one replica reads; whoever sent the command may be on another.
    act_results = ActResults(redis_client)

    app = create_app(
        bot_accounts=bot_accounts,
        transcript_store=transcript_store,
        redis=segment_bus,
        meeting_repo=meeting_repo,
        runtime=runtime_client,
        service_authority=service_authority,
        recording_repo=recording_repo,
        storage=storage,
        token_secret=token_secret,
        # The user-stop (DELETE /bots), config (PUT …/config) and chat-send (POST …/chat) routes
        # publish acts.v1 commands on redis pub/sub. redis.asyncio's client satisfies the
        # CommandPublisher port directly (async publish()).
        command_publisher=redis_client,
        act_results=act_results,
        webhook_sink=webhook_sink,
        system_webhook_sink=system_webhook_sink,
        delivery_ledger=delivery_ledger,
        transcript_finalizer=_transcript_finalizer,
        calendar_sync_now=_calendar_sync_now,
        calendar_sync_status=_calendar_sync_status,
        # gateway-identity.v1: the door for x-user-*, holding the gateway's PUBLIC key — this service
        # verifies the gateway's signature and cannot make one. _require_config() refused a boot
        # without the path; _identity_key() refuses one whose file is not that key.
        identity_key=_identity_key(),
        internal_secret=os.environ.get("INTERNAL_API_SECRET", ""),
        bot_redis=bot_redis,
        runtime_callback_token=callback_secret,
        voice_note_writer=RedisAudioStreamWriter(redis_client),
        calls=Calls.from_env(),
    )

    _attach_background_loops(
        app, transcript_store, segment_bus, redis_client, meeting_repo, runtime_client,
        bot_redis=bot_redis,
        act_results=act_results,
        service_authority=service_authority,
        system_webhook_sink=system_webhook_sink,
        session_factory=session_factory,
        storage=storage,
    )
    return app


def _attach_background_loops(
    app, transcript_store, segment_bus, redis_client, meeting_repo=None, runtime=None,
    service_authority=None, system_webhook_sink=None, session_factory=None, storage=None,
    bot_redis=None, act_results=None,
) -> None:
    """Register the FastAPI lifespan that starts/stops the control-plane poll loops.

    #637 — single-flight sweeps: at ``replicaCount>1`` every replica runs these same loops, so each
    live tick body is wrapped in a per-loop Postgres advisory lock (``_guarded``) — the real work runs
    once per interval, not once per replica. With no ``session_factory`` (Lite / a store without PG)
    the guard degrades to run-the-tick, so single-replica behavior is unchanged. ``segment-consumer``
    is DELIBERATELY left unguarded — it is a Redis competing consumer (``XREADGROUP … ">"``) whose
    single-delivery is already exact, and guarding it would needlessly serialize the replicas' reads.
    """
    from vexa_meeting_api.outputs.transcripts.ingest import RECLAIM_MIN_IDLE_MS, consume_segments, reclaim_segments
    from vexa_meeting_api.machinery.infra.single_flight import PgAdvisoryLock, run_single_flight, sweep_lock_key

    # One shared advisory-lock backend across the guarded loops (each keyed by its own loop name).
    # None when there is no Postgres session factory → the guard runs every tick (Lite single-replica).
    sweep_lock = PgAdvisoryLock(session_factory) if session_factory is not None else None

    async def _guarded(loop_name: str, body):
        """Run ``body`` (a zero-arg coroutine fn) at most once per interval across replicas."""
        return await run_single_flight(sweep_lock, sweep_lock_key(loop_name), body)

    seg_interval = float(os.getenv("SEGMENT_CONSUMER_INTERVAL", "0.5"))
    # #636: orphan-reclaim cadence — fold a bounded XAUTOCLAIM into the consumer loop every N ticks
    # (default 120 ⇒ ~60s at the 0.5s tick), so a crashed replica's un-acked batch is picked up by a
    # survivor without a dedicated loop (no second /health heartbeat to maintain). The min-idle gate
    # (RECLAIM_MIN_IDLE_MS) ensures a live peer's in-flight batch is never stolen.
    seg_reclaim_every = max(1, int(os.getenv("SEGMENT_RECLAIM_EVERY_N_TICKS", "120")))
    webhook_interval = float(os.getenv("WEBHOOK_DRAIN_INTERVAL", "5"))
    # The db-writer cadence — the parent's BACKGROUND_TASK_INTERVAL (10s); either env name works.
    db_writer_interval = float(
        os.getenv("DB_WRITER_INTERVAL_S", os.getenv("BACKGROUND_TASK_INTERVAL", "10"))
    )
    # #893: the self-healing keyspace SCAN is OFF the 10s hot path. The active_meetings set is
    # authoritative in steady state, so a tick sweeps the set alone; the O(keyspace) scan that
    # self-heals a set/hash divergence runs only on startup + every this-many seconds. The per-tick
    # scan saturated redis and starved /health, restarting healthy pods.
    db_writer_reconcile_interval = float(os.getenv("DB_WRITER_RECONCILE_INTERVAL_S", "300"))
    # Stop-reconcile backstop: a meeting whose bot was told to leave but never sent its own terminal
    # callback would stay `stopping` forever. After a grace window, complete it through the same
    # lifecycle callback the bot uses — so the FSM, webhook, and ws status frame all fire identically.
    stop_grace = float(os.getenv("STOP_RECONCILE_GRACE_S", "45"))
    stop_interval = float(os.getenv("STOP_RECONCILE_INTERVAL_S", "15"))
    # GENERAL reconcile: ANY non-terminal status whose bot is gone (its row quiet past the grace) is
    # converged to a terminal state through the same lifecycle callback. `stopping` uses stop_grace
    # (a stop was requested); `active`/etc. use `active_grace`. The reap is ADDITIONALLY gated on
    # runtime WORKLOAD liveness (reconcile.py `_probe_bot_workload`): a meeting whose bot workload is still
    # alive is NEVER reaped, even past the grace — so a quiet-but-live (silent) bot is safe regardless of
    # this window. With that gate in place, 300s is a SANE default again (the 86400 env stopgap, which
    # only worked because it disabled the time-based reap entirely, is no longer needed).
    active_grace = float(os.getenv("RECONCILE_ACTIVE_GRACE_S", "300"))
    # A bot that has NOT yet reached the meeting gets its OWN, longer window (#862). The control plane
    # hands every spawn a lobby budget (`waitingRoomTimeout`) and the bot reports `awaiting_admission`
    # exactly ONCE before polling silently for the rest of it — so a HEALTHY bot waiting to be let in
    # is indistinguishable from a dead one for the whole wait, and OUR patience has to outlast the
    # deadline WE issued. Hence a floor DERIVED from that budget (+60s of headroom for the bot's own
    # terminal callback to land) rather than a second number free to drift under it. The liveness
    # gate is the primary defence; this is the belt for an inconclusive probe.
    from vexa_meeting_api.bots.lifecycle.reconcile import default_preactive_grace

    preactive_grace = float(
        os.getenv("RECONCILE_PREACTIVE_GRACE_S", str(default_preactive_grace()))
    )
    # Bounded untracked escalation (the zombie-loop fix): a meeting whose workload stays UNTRACKED
    # (runtime 404) CONTINUOUSLY past this window — no runtime re-adoption, no bot callback — is
    # presumed lost (runtime restart on the process backend / external removal) and advanced to
    # `failed` with the evidence note, instead of retrying an error + dead DELETE every sweep forever.
    untracked_grace = float(os.getenv("MEETING_UNTRACKED_GRACE_SEC", "600"))
    end_old_unstarted = os.getenv("RECONCILE_END_OLD_UNSTARTED", "").strip().lower() in ("1", "true", "yes", "on")
    service_authority_interval = float(
        os.getenv("SERVICE_AUTHORITY_SWEEP_INTERVAL_S", "15")
    )

    # #527: per-loop liveness heartbeats. A loop hung inside an await stops stamping, so /health can
    # SEE a dead consumer that would otherwise look alive (live WS keeps flowing on a SEPARATE path —
    # the 2026-04-26 silent-hang, found only by a user opening an empty transcript). Stored on
    # app.state so /health reads them; the raw redis client + stream/group let /health also report
    # collector-group lag (XINFO) — the diagnostic signal that existed but was exposed nowhere.
    import time as _time

    from vexa_meeting_api.outputs.transcripts.ingest import CONSUMER_GROUP as _SEG_GROUP
    from vexa_meeting_api.outputs.transcripts.ingest import STREAM_NAME as _SEG_STREAM

    ticks: dict[str, float] = {}
    app.state.pipeline_ticks = ticks
    app.state.pipeline_redis = redis_client
    app.state.pipeline_stream = _SEG_STREAM
    app.state.pipeline_group = _SEG_GROUP
    app.state.pipeline_tick_stale_s = float(os.getenv("PIPELINE_TICK_STALE_S", "120"))
    app.state.pipeline_lag_alarm = int(os.getenv("PIPELINE_LAG_ALARM", "500"))
    # #636: group PEL depth (delivered-but-un-acked) alarm. Steady state acks within a tick, so a
    # SUSTAINED total above this threshold is an orphaned batch (a crashed replica's un-reclaimed
    # PEL) → /health degrades + 503. Default headroom over one in-flight batch (count=10 default).
    app.state.pipeline_pending_alarm = int(os.getenv("PIPELINE_PENDING_ALARM", "100"))

    # Browser sessions and verify checks past their expiry: close the record and stop the workload
    # (bot_accounts.BotAccounts.reap). Started only on a deployment with the bot-account store.
    bot_accounts = getattr(app.state, "bot_accounts", None)
    bot_accounts_live = bool(getattr(bot_accounts, "configured", False))

    async def _bot_accounts_reaper_loop() -> None:
        interval = float(os.getenv("BOT_ACCOUNTS_REAPER_INTERVAL_S", "30"))
        while True:
            try:
                reaped = await bot_accounts.reap()
                if reaped:
                    log.info("closed %d expired browser session(s)/check(s)", reaped)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("bot-accounts reaper failed")
            await asyncio.sleep(interval)

    async def _bot_redis_restore_loop() -> None:
        # Redis keeps no ACL user across a restart; a live bot's user is defined again from the index
        # (the password is derived, so the bot's own URL is valid again unchanged).
        interval = float(os.getenv("BOT_REDIS_RESTORE_INTERVAL_S", "1"))
        while True:
            try:
                restored = await bot_redis.restore_if_restarted()
                if restored:
                    log.warning("redis lost %d bot user(s) (a restart?) — defined again", restored)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("bot redis restore failed")
            await asyncio.sleep(interval)

    async def _segment_consumer_loop() -> None:
        # Drain the transcription_segments stream → persist + publish tc:…:mutable.
        tick_n = 0
        while True:
            try:
                await consume_segments(transcript_store, segment_bus, act_results=act_results)
                # #636: every N ticks, reclaim any ORPHANED (crashed-replica) un-acked batch idle
                # past RECLAIM_MIN_IDLE_MS and drain it through the same ingest→ack path. Bounded to
                # one XAUTOCLAIM per pass (its cursor continues next time) — never a hang surface.
                tick_n += 1
                if tick_n % seg_reclaim_every == 0:
                    await reclaim_segments(
                        transcript_store, segment_bus, act_results=act_results,
                        min_idle_ms=RECLAIM_MIN_IDLE_MS,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("segment consumer tick failed")
            ticks["segment-consumer"] = _time.monotonic()  # #527: alive this iteration
            await asyncio.sleep(seg_interval)

    async def _db_writer_loop() -> None:
        # The RESTORED parent db-writer (0.10 process_redis_to_postgres): each tick, flush every
        # active meeting's IMMUTABLE redis-hash segments into the transcriptions table (upsert on
        # (meeting_id, segment_id)).
        # Redis is trimmed only AFTER the confirmed durable write. Without this loop nothing ever
        # moved segments to Postgres — the transcriptions table stayed EMPTY and a redis eviction
        # was unrecoverable transcript loss (the 0.12 release blocker).
        from vexa_meeting_api.outputs.transcripts.db_writer import db_writer_tick

        if not hasattr(transcript_store, "upsert_segments"):
            return  # a store without a durable sink (bare fake) — nothing to flush into

        # #893: reconcile (the O(keyspace) self-healing scan) only on the FIRST tick — catch any
        # mid-upgrade orphan hash on boot — then at most every db_writer_reconcile_interval seconds.
        # Every other tick sweeps the authoritative active_meetings set alone, no scan.
        last_reconcile = [0.0]  # 0 ⇒ the first tick reconciles

        async def _tick(reconcile: bool):
            await db_writer_tick(redis_client, transcript_store, reconcile=reconcile)

        while True:
            now = _time.monotonic()
            do_reconcile = (now - last_reconcile[0]) >= db_writer_reconcile_interval
            try:
                await _guarded("db-writer", lambda: _tick(do_reconcile))  # #637: one flush/interval
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("db-writer tick failed")
            if do_reconcile:
                last_reconcile[0] = now  # bound the scan cadence per replica, run or guarded-skip
            ticks["db-writer"] = _time.monotonic()  # #527: alive this iteration
            await asyncio.sleep(db_writer_interval)

    async def _webhook_drain_loop() -> None:
        import httpx

        from vexa_meeting_api.events.webhooks.retry import drain_retry_queue
        from vexa_meeting_api.events.webhooks.ssrf import build_pinned_transport

        # The injected Transport: POST the signed envelope; return the response (its .status_code
        # drives the retry/permanent decision in retry._deliver_one). WH2: IP-pinned at connect
        # (re-resolve + re-validate + dial the validated IP) so a rebinding flip can't slip an
        # internal target into a retry sweep either.
        async def _transport(url: str, body: bytes, headers: dict):
            async with httpx.AsyncClient(timeout=10.0, transport=build_pinned_transport()) as client:
                return await client.post(url, content=body, headers=headers)

        async def _tick():
            # Customer retries only. Each operator system target drains in its own loop
            # (_system_webhook_drain_loops), so a dead target never stalls this queue.
            await drain_retry_queue(redis_client, _transport)

        while True:
            try:
                await _guarded("webhook-drain", _tick)  # #637: one drain sweep per interval
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("webhook retry-drain tick failed")
            await asyncio.sleep(webhook_interval)

    def _system_webhook_drain_tasks() -> list:
        from vexa_meeting_api.events.webhooks import run_system_drain_loop, system_target_sinks

        def _on_error(sink) -> None:
            log.exception("system webhook retry-drain tick failed (target=%s)", sink.name)

        return [
            asyncio.create_task(
                run_system_drain_loop(
                    sink,
                    interval=webhook_interval,
                    guard=_guarded,
                    on_error=_on_error,
                ),
                name=f"system-webhook-drain:{sink.name}",
            )
            for sink in system_target_sinks(system_webhook_sink)
        ]

    async def _stop_reconcile_loop() -> None:
        # Complete meetings stuck in `stopping` past the grace window AND kill any orphan workload (CC6 /
        # ADR-0024) — through the importable reconcile sweep, reusing the SAME in-process lifecycle logic
        # so the FSM → persist → webhook → ws-publish path fires identically (no duplicate logic).
        if meeting_repo is None or not hasattr(meeting_repo, "list_stale_stopping"):
            return
        from vexa_meeting_api.bots.lifecycle.machine import TransitionSource as _TS
        from vexa_meeting_api.bots.lifecycle.reconcile import (
            reconcile_stale_nonterminal_sweep,
            reconcile_stale_stopping_sweep,
            unstarted_sweep,
            workloads_left_sweep,
        )

        # Drive the sweep's synthetic terminals through the in-process lifecycle entry — NOT an httpx
        # POST to 127.0.0.1:PORT. The sweeps only ever post a TERMINAL status after their own evidence
        # gate (confirmed teardown / bounded untracked escalation), so they are a runtime-destroy-class
        # advance: `force_terminal_on_destroy=True` lets the terminal edge land even when the in-process
        # FSM record is a stale non-terminal state the DB already moved past (the loopback self-POST
        # 409'd on exactly that — `joining → completed` for a bot stopped before it reported active —
        # leaving the meeting `stopping` and the reaper re-DELETEing every tick forever).
        apply_lifecycle_event = app.state.apply_lifecycle_event

        async def _post_lifecycle(body: dict):
            status_code, _content = await apply_lifecycle_event(
                body,
                transition_source=_TS.RUNTIME_DESTROY,
                force_terminal_on_destroy=True,
            )
            return status_code

        # The general sweep (any stale non-terminal status whose bot is gone) subsumes the stale-
        # stopping sweep, but we keep the latter as the guaranteed orphan-kill backstop for `stopping`.
        has_general = hasattr(meeting_repo, "list_stale_nonterminal")

        async def _tick():
            if has_general:
                await reconcile_stale_nonterminal_sweep(
                    meeting_repo, runtime, _post_lifecycle,
                    stop_grace=stop_grace, active_grace=active_grace, log=log,
                    preactive_grace=preactive_grace, untracked_grace=untracked_grace,
                )
            await reconcile_stale_stopping_sweep(
                meeting_repo, runtime, _post_lifecycle, stop_grace=stop_grace, log=log,
            )
            await unstarted_sweep(meeting_repo, runtime, end_old=end_old_unstarted, log=log)
            await workloads_left_sweep(meeting_repo, runtime, log=log)

        while True:
            try:
                await _guarded("stop-reconcile", _tick)  # #637: one reconcile pass per interval
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("stop-reconcile tick failed")
            await asyncio.sleep(stop_interval)

    async def _service_authority_loop() -> None:
        if (
            service_authority is None
            or not getattr(service_authority, "configured", False)
            or meeting_repo is None
            or runtime is None
        ):
            return
        from vexa_meeting_api.bots.authority import run_service_authority_sweep

        async def _tick():
            observation = await run_service_authority_sweep(
                meeting_repo,
                runtime,
                service_authority,
            )
            if observation.faults:
                log.warning(
                    "service-authority sweep faults=%s decisions=%s "
                    "teardowns_confirmed=%s",
                    observation.faults,
                    observation.decisions,
                    observation.teardowns_confirmed,
                )

        while True:
            try:
                await _guarded("service-authority", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("service-authority sweep failed")
            ticks["service-authority"] = _time.monotonic()
            await asyncio.sleep(service_authority_interval)

    # Auto-join: "scheduled" means the bot joins. The sweep spawns a bot for every scheduled row
    # whose data.scheduled_at arrived (lead window) and whose auto_join toggle is on, through the
    # SAME request_bot flow POST /bots runs — the claim/upgrade branch makes it idempotent. The
    # per-user spawn context (max-bots cap + webhook config the gateway would inject as headers)
    # is fetched from admin-api's internal edge. Fail-closed: unset ADMIN_API_URL/INTERNAL_API_SECRET
    # makes the cap unresolvable, so the sweep REFUSES to spawn (AUTO_JOIN_ALLOW_UNCAPPED=1 is the
    # explicit self-host opt-in); an UNREACHABLE identity likewise skips the tick.
    from vexa_meeting_api.bots.spawn.auto_join.sweep import DEFAULT_LEAD_S

    auto_join_interval = float(os.getenv("AUTO_JOIN_SWEEP_INTERVAL_S", "30"))
    # The DEFAULT lives in one place (``auto_join.DEFAULT_LEAD_S``) so the sweep's own default and
    # the entrypoint's env fallback can never drift apart. Deploy values may still override it.
    auto_join_lead = float(os.getenv("AUTO_JOIN_LEAD_S", str(DEFAULT_LEAD_S)))
    auto_join_grace = float(os.getenv("AUTO_JOIN_GRACE_S", "600"))
    auto_join_backoff = float(os.getenv("AUTO_JOIN_RETRY_BACKOFF_S", "300"))
    admin_api_url = (os.getenv("ADMIN_API_URL") or "").rstrip("/")
    internal_secret = os.getenv("INTERNAL_API_SECRET") or ""
    # Fail-closed default: with no admin edge configured the per-user cap is unresolvable, so the
    # sweep refuses to spawn rather than spawn uncapped. AUTO_JOIN_ALLOW_UNCAPPED=1 is the explicit
    # self-host opt-in that chooses the uncapped mode (never defaulted).
    from vexa_meeting_api.machinery.infra.env_flags import env_flag
    auto_join_allow_uncapped = env_flag("AUTO_JOIN_ALLOW_UNCAPPED", default=False)
    auto_join_block = _auto_join_block_at_boot()

    async def _auto_join_loop() -> None:
        if meeting_repo is None or runtime is None or not hasattr(meeting_repo, "list_scheduled_meetings"):
            return
        import json as _json

        from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick

        fetch_bot_context = _bot_context_fetcher(admin_api_url, internal_secret)

        async def publish_status(*, user_id, meeting_id, native_id, status, when):
            frame = {"type": "meeting.status", "meeting_id": meeting_id,
                     "native": native_id, "status": status, "when": when}
            try:
                await redis_client.publish(f"u:{user_id}:meetings", _json.dumps(frame))
            except Exception:
                pass  # best-effort, like the collector's publish

        async def _tick():
            await auto_join_tick(
                meeting_repo, runtime,
                authority=service_authority,
                fetch_bot_context=fetch_bot_context,
                publish_status=publish_status,
                lead_s=auto_join_lead, grace_s=auto_join_grace,
                retry_backoff_s=auto_join_backoff,
                token_secret=os.getenv("MEETING_TOKEN_SECRET") or None,
                redis_url=os.getenv("REDIS_URL"),
                redis_grant=bot_redis.grant if bot_redis is not None else None,
                allow_uncapped=auto_join_allow_uncapped,
                deployment_block=auto_join_block,
            )

        while True:
            try:
                # #637: one sweep per interval — the per-user spawn stays single-flighted by its own
                # xact lock, but this also single-flights the doubled admin-api bot-context fetch.
                await _guarded("auto-join", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("auto-join tick failed")
            await asyncio.sleep(auto_join_interval)

    # Booking warm-up (bot_spawn/booking.py): every replica counts the booked bots that start within
    # VEXA_BOT_BOOKING_WARM_AHEAD_S and publishes the count on /metrics, so any replica a reader reaches
    # answers the same number. Reads only; returns at once while bookings or warming are off.
    booking_warm_interval = float(os.getenv("VEXA_BOT_BOOKING_WARM_INTERVAL_S", "30"))

    async def _booking_warm_loop() -> None:
        from vexa_meeting_api.bots.spawn import booking

        if booking.warm_ahead_s() is None or meeting_repo is None \
                or not hasattr(meeting_repo, "list_scheduled_meetings"):
            return
        while True:
            try:
                await booking.warm_tick(meeting_repo)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("booking warm tick failed")
            await asyncio.sleep(booking_warm_interval)

    # Admission queue (bot_spawn/admission_queue.py): admit queued bot requests as their accounts'
    # seats free, expire those past their max wait. Single-flighted across replicas. One read of the
    # queued rows per interval; with the queue off nothing is ever queued and the read finds none.
    admission_queue_interval = float(os.getenv("VEXA_BOT_ADMISSION_QUEUE_INTERVAL_S", "5"))

    async def _admission_queue_loop() -> None:
        if meeting_repo is None or runtime is None or not hasattr(meeting_repo, "list_queued_heads"):
            return
        from vexa_meeting_api.bots.spawn import admission_queue
        from vexa_meeting_api.bots.spawn.service import admit_queued_request
        from vexa_meeting_api.bots.lifecycle.reconfigure import workspace_roles_from_env

        roles = workspace_roles_from_env()
        keys = admission_queue.api_keys_from_env()

        async def _admit(row):
            return await admit_queued_request(
                meeting_repo, runtime, row,
                workspace_roles=roles,
                api_keys=keys,
                bot_accounts=getattr(app.state, "bot_accounts", None),
                authority=service_authority,
                redis_grant=bot_redis.grant if bot_redis is not None else None,
            )

        async def _tick():
            await admission_queue.admit_tick(meeting_repo, _admit)

        while True:
            try:
                await _guarded("admission-queue", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("admission-queue tick failed")
            await asyncio.sleep(admission_queue_interval)

    # Google Meet respawn (lifecycle/meet_respawn.py): start the next bot pod for every meeting whose
    # last bot Meet refused, once its wait is over. The row's `next_at` is the schedule; this sweep,
    # single-flighted across replicas, is the only thing that acts on it.
    meet_respawn_interval = float(os.getenv("MEET_RESPAWN_INTERVAL_S", "5"))

    async def _meet_respawn_loop() -> None:
        if meeting_repo is None or runtime is None or not hasattr(meeting_repo, "list_meet_respawns"):
            return
        from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import respawn_due

        async def _tick():
            await respawn_due(
                meeting_repo, runtime,
                authority=service_authority,
                token_secret=os.getenv("MEETING_TOKEN_SECRET") or None,
                redis_url=os.getenv("REDIS_URL"),
                redis_grant=bot_redis.grant if bot_redis is not None else None,
                resolve_account=_signed_in_account,
            )

        async def _signed_in_account(row):
            # The pod after an anonymous refusal joins as a free company Meet account.
            accounts = getattr(app.state, "bot_accounts", None)
            if accounts is None:
                return None

            async def _load(account):
                return await meeting_repo.count_active_by_userdata(f"bot-account:{account['id']}")
            return await accounts.resolve_for_spawn(row["user_id"], row["platform"], "default",
                                                    room="needs_sign_in", load=_load)

        while True:
            try:
                await _guarded("meet-respawn", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("meet-respawn tick failed")
            await asyncio.sleep(meet_respawn_interval)

    # Calendar sync: each sweep discovers every user with a connected ICS feed (admin-api internal
    # edge), fetches it over the SSRF-pinned transport, and upserts planned meetings (one row per
    # calendar UID — next occurrence only). Per-user try/except: one bad feed never stalls the
    # sweep. Unset ADMIN_API_URL/INTERNAL_API_SECRET → no-op (capability degrade, not boot-fail).
    calendar_interval = float(os.getenv("CALENDAR_SYNC_INTERVAL_S", "300"))

    async def _cal_publish(user_id, entry):
        import json as _json
        frame = {"type": "meeting.status", "meeting_id": entry["id"],
                 "native": entry.get("native"), "status": entry.get("status"),
                 "when": entry.get("when")}
        try:
            await redis_client.publish(f"u:{user_id}:meetings", _json.dumps(frame))
        except Exception:
            pass

    async def _calendar_sync_loop() -> None:
        if not (admin_api_url and internal_secret):
            return
        if not hasattr(transcript_store, "create_planned_meeting"):
            return
        from vexa_meeting_api.schedule.calendar_sync import (CalendarConfigsUnavailable, aggregate_stamps, build_ics_client,
                                    fetch_configs, store_stamp)

        async def _tick():
            try:
                configs = await fetch_configs(admin_api_url, internal_secret)
            except CalendarConfigsUnavailable as exc:
                log.warning("calendar sync skipped this tick: %s", exc)
                return
            by_user: dict[int, list[dict]] = {}
            for cfg in configs:
                by_user.setdefault(cfg["user_id"], []).append(cfg)
            if not by_user:
                return
            limit = asyncio.Semaphore(CALENDAR_SYNC_CONCURRENCY)

            async def _one_user(user_id: int, user_configs: list, client) -> None:
                async with limit:
                    try:  # one bad user never stalls the sweep
                        stamps = await _sync_user_calendars(
                            transcript_store, redis_client, user_id, user_configs,
                            publish=_cal_publish, client=client,
                        )
                    except Exception:
                        log.exception("calendar sync failed for user %s", user_id)
                        return
                    if stamps:
                        await store_stamp(redis_client, user_id, aggregate_stamps(stamps))

            # ONE pinned client for the whole tick: every feed fetch shares its connection pool
            # instead of paying a fresh TLS handshake per calendar.
            async with build_ics_client() as client:
                await asyncio.gather(*(
                    _one_user(user_id, user_configs, client)
                    for user_id, user_configs in by_user.items()
                ))

        while True:
            try:
                # #637 (load-bearing): the external ICS/Google fetch has no other dedup, so at
                # replicaCount>1 it doubled outbound provider requests every interval. Single-flight
                # it — the replica that loses the advisory lock skips the whole fetch this tick.
                await _guarded("calendar-sync", _tick)
            except Exception:
                log.exception("calendar sync tick failed")
            await asyncio.sleep(calendar_interval)

    # Captured-signal tape budget (O-TEL-1). Fixture collection is default ON, so the bound lives on
    # the KEEP side: this sweep is the only thing standing between "every prod meeting tapes" and an
    # object store that grows without limit. It deletes ONLY under the `signal/` prefix, and only
    # tapes carrying no PROMOTED marker — recordings are never within its reach.
    signal_janitor_interval = float(os.getenv("SIGNAL_TAPE_JANITOR_INTERVAL_S", "900"))
    signal_min_age_s = float(os.getenv("SIGNAL_TAPE_MIN_AGE_S", "600"))

    async def _signal_tape_janitor_loop() -> None:
        if storage is None:
            return  # no object store wired (Lite without MinIO) → nothing to sweep
        from vexa_meeting_api.outputs.recordings import DEFAULT_BUDGET_BYTES, sweep_signal_tapes

        budget_bytes = int(os.getenv("SIGNAL_TAPE_BUDGET_BYTES") or DEFAULT_BUDGET_BYTES)

        async def _tick():
            await sweep_signal_tapes(
                storage, budget_bytes=budget_bytes, min_age_s=signal_min_age_s,
            )

        while True:
            try:
                # #637: single-flight. The sweep both LISTS a whole prefix (a real S3 cost) and
                # DELETES — two replicas racing would pay the listing twice and could try to delete
                # the same tape's parts concurrently.
                await _guarded("signal-tape-janitor", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("signal tape janitor tick failed")
            await asyncio.sleep(signal_janitor_interval)

    async def _upload_deadline_loop() -> None:
        # An uploaded recording whose job died with its process (a restart, a rollout) is failed ten
        # minutes past the deadline it was accepted with (upload/router.py): a job finishing on another
        # replica's clock is not raced.
        from datetime import datetime, timedelta, timezone

        from vexa_meeting_api.outputs.transcripts import publish_user_meeting_status
        from vexa_meeting_api.machinery.infra.logs import log_event

        async def _tick():
            now = datetime.now(timezone.utc) - timedelta(minutes=10)
            for row in await transcript_store.fail_overdue_uploads(now):
                log_event("meeting_upload_failed", audience="user", level="warning", span="meetings.upload",
                          user_id=row["user_id"], meeting_id=str(row["id"]),
                          fields={"source": "upload", "kind": "interrupted"})
                await publish_user_meeting_status(
                    redis_client, user_id=row["user_id"], meeting_id=row["id"], native_id=row["native_meeting_id"],
                    status="failed", when=row["end_time"], log_event=log_event)

        while True:
            try:
                await _guarded("upload-deadline", _tick)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("upload deadline sweep failed")
            await asyncio.sleep(60)

    async def _ensure_fts_index_once() -> None:
        """MIGRATION-0006 — ``ensure_fts_index`` (adapters.py, ``SqlAlchemyTranscriptStore``)
        built the transcript FTS GIN index and was never called from anywhere: it shipped defined,
        dead, and search ran a sequential scan of ``transcriptions`` from day one with nothing
        reporting the gap.

        A ONE-SHOT task, not a ``while True`` loop like its siblings above: the function's own
        docstring already establishes it is idempotent and cheap to re-check ("safe to call on
        every boot"), so one attempt per process lifetime is the right shape — the loop members
        above poll because their work recurs (new segments, new webhooks); this index does not.
        Fired here rather than folded into meeting-api's synchronous boot path for the same reason
        the docstring gives: ``CREATE INDEX CONCURRENTLY`` cannot run inside admin-api's
        ``ensure_schema`` transaction, and a plain (non-concurrent) build would hold
        ``ACCESS EXCLUSIVE`` on the highest-row-count table for the whole build and stall startup.

        Single-flighted like the other sweeps (not because a concurrent build corrupts anything —
        ``CREATE INDEX CONCURRENTLY IF NOT EXISTS`` is itself safe under a race — but so
        ``replicaCount>1`` does not have every replica open its own AUTOCOMMIT connection and hold
        it for the full build). The guard holds its lock outside any transaction
        (``PgAdvisoryLock``), so the build never waits on its own guard. ``hasattr`` guards a
        fake/Lite transcript_store the same way ``upsert_segments``/``create_planned_meeting`` are
        guarded above — this branch's only real store is ``SqlAlchemyTranscriptStore``, but eval/test
        doubles that construct this function with something else must not crash on a method they
        were never given.
        """
        if not hasattr(transcript_store, "ensure_fts_index"):
            return

        async def _tick():
            result = await transcript_store.ensure_fts_index()
            if isinstance(result, dict) and result.get("status") == "failed":
                log.error(
                    "transcript FTS index NOT built (%s); search uses a sequential scan until the "
                    "next boot retries it. By hand: %s", result.get("reason"), result.get("by_hand"),
                )
            else:
                log.info("transcript FTS index: %s", result)

        try:
            await _guarded("ensure-fts-index", _tick)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception(
                "ensure_fts_index failed — transcript search falls back to a sequential scan "
                "until the next boot retries it"
            )

    from vexa_meeting_api.machinery.infra.env_flags import env_flag as _env_flag
    # MEETING_API_FTS_BOOT_INDEX (default on): whether this process builds the transcript FTS index at
    # boot. Off where the serving role does not own `transcriptions` (prod: CREATE INDEX fails on every
    # boot) and where serving processes run no DDL.
    fts_boot_index = _env_flag("MEETING_API_FTS_BOOT_INDEX", default=True)

    @asynccontextmanager
    async def lifespan(_app):
        tasks = [
            asyncio.create_task(_segment_consumer_loop(), name="segment-consumer"),
            asyncio.create_task(_db_writer_loop(), name="db-writer"),
            asyncio.create_task(_webhook_drain_loop(), name="webhook-drain"),
            *_system_webhook_drain_tasks(),
            asyncio.create_task(_stop_reconcile_loop(), name="stop-reconcile"),
            asyncio.create_task(
                _service_authority_loop(),
                name="service-authority",
            ),
            asyncio.create_task(_auto_join_loop(), name="auto-join"),
            asyncio.create_task(_meet_respawn_loop(), name="meet-respawn"),
            asyncio.create_task(_booking_warm_loop(), name="booking-warm"),
            asyncio.create_task(_admission_queue_loop(), name="admission-queue"),
            asyncio.create_task(_calendar_sync_loop(), name="calendar-sync"),
            asyncio.create_task(_signal_tape_janitor_loop(), name="signal-tape-janitor"),
            asyncio.create_task(_upload_deadline_loop(), name="upload-deadline"),
            *([asyncio.create_task(_bot_redis_restore_loop(), name="bot-redis-restore")]
              if bot_redis is not None else []),
            *([asyncio.create_task(_bot_accounts_reaper_loop(), name="bot-accounts-reaper")]
              if bot_accounts_live else []),
            *([asyncio.create_task(_ensure_fts_index_once(), name="ensure-fts-index")]
              if fts_boot_index else []),
        ]
        if not fts_boot_index:
            log.info("transcript FTS boot index task not started: MEETING_API_FTS_BOOT_INDEX is off "
                     "(the schema owner builds ix_transcription_text_fts; a serving process runs no DDL)")
        log.info("meeting-api background loops started: %s", [t.get_name() for t in tasks])
        try:
            yield
        finally:
            # the system sends still in flight get a short, bounded chance to land (or queue for
            # retry) before the loops stop; a target that hangs past it is cut as before
            try:
                from vexa_meeting_api.events.webhooks import drain_system_sends

                left = await drain_system_sends(float(os.getenv("SYSTEM_WEBHOOK_DRAIN_ON_SHUTDOWN_S", "5")))
                if left:
                    log.warning("system webhook sends still in flight at shutdown: %d", left)
            except Exception:  # noqa: BLE001 — shutdown always proceeds
                pass
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    # FastAPI supports assigning .router.lifespan_context post-construction.
    app.router.lifespan_context = lifespan


# uvicorn ``vexa_meeting_api.__main__:app`` resolves this. Exposed LAZILY via PEP 562 so merely importing
# this module never wires SQLAlchemy/asyncpg/boto3 (NOT in the offline gate venv). The app + loops
# are constructed only when uvicorn touches ``__main__.app`` at boot; the loops start under the
# lifespan, once the event loop is running.
def __getattr__(name: str):
    if name == "app":
        return build_production_app()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")



def _bot_context_fetcher(admin_api_url: str, internal_secret: str):
    """The per-user spawn context from identity for the AUTO-JOIN SWEEP, or None when no identity
    edge is configured.

    The sweep needs its own fetcher because it spawns bots OUTSIDE a request — it stands in for the
    headers the gateway would have injected, and it caches one answer per user across a whole tick.

    NOT USED BY `POST /bots` any more. The direct path used to be handed this same builder so the
    person's default name reached it too, which made that one request fetch
    `/internal/users/{id}/bot-context` TWICE: once here at 10s for the name, once inside
    `bot_spawn/service.request_bot` at 5s for the transcription backend and the capture-signal
    decision — up to +15s on a path a person is waiting on, for one string. `request_bot` reads the
    name out of the context it already has. Both paths still resolve the same value from the same
    door, which is the requirement; there is just one call per spawn.
    """
    if not admin_api_url or not internal_secret:
        return None
    import httpx as _httpx

    async def fetch(user_id: int):
        try:
            async with _httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(
                    f"{admin_api_url}/internal/users/{user_id}/bot-context",
                    headers={"X-Internal-Secret": internal_secret},
                )
            return r.json() if r.status_code == 200 else None
        except Exception:  # noqa: BLE001 — a preference read never stops a bot joining
            return None

    return fetch


def main() -> None:
    import uvicorn

    uvicorn.run(
        build_production_app(),
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8080")),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )


if __name__ == "__main__":
    main()
