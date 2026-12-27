"""Every environment reading of the start, done once. A value that cannot be used refuses the start
naming its variable and never its value; nothing is guessed from a typo.

Modules own how their own values are parsed; this file calls each parser once and holds the answers.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Mapping, Optional
from urllib.parse import quote

from vexa_meeting_api.bots.hot import at_boot
from vexa_meeting_api.bots.lifecycle.meet_respawn.policy import DELAYS_ENV, delays_ms
from vexa_meeting_api.bots.lifecycle.reconcile import default_preactive_grace
from vexa_meeting_api.bots.spawn.auth_session import auth_session_config
from vexa_meeting_api.bots.spawn.auto_join.block_list import BLOCK_ENV, deployment_block
from vexa_meeting_api.bots.spawn.auto_join.sweep import DEFAULT_LEAD_S
from vexa_meeting_api.bots.spawn.env_flags import InvalidDeploymentFlag, capture_signal_default
from vexa_meeting_api.bots.spawn.invocation import MAX_ACTIVE_ENV
from vexa_meeting_api.bots.spawn.meeting_host import MEETING_HOST_ALLOW_ENV, meeting_host_allowance
from vexa_meeting_api.bots.spawn.ports import AuthSessionNotConfigured
from vexa_meeting_api.bots.transcription_language import LanguageRefused, deployment_tier
from vexa_meeting_api.capability_rows import capability_rows
from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.machinery.infra.declared_settings import ConfigError, preflight, settings
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.machinery.infra.removed_config import warn_at_boot
from vexa_meeting_api.outputs.recordings import DEFAULT_BUDGET_BYTES
from vexa_meeting_api.platforms.jitsi_bridge.limits import RATE_ENV as JITSI_RATE_ENV, read_max_messages
from vexa_meeting_api.platforms.jitsi_bridge.servers import ENV as JITSI_SERVERS_ENV, read_servers
from vexa_meeting_api.schedule.calendar_sync.fetch import FEED_ALLOW_ENV, feed_allowance
from vexa_meeting_api.schedule.calendar_sync.changeover import local_time_changeover

log = logging.getLogger("meeting_api.entrypoint")

# What a meeting bot connects to Redis as. `per-workload`: an ACL user of its own, limited to
# its meeting's keys. `shared`: the service's own login.
_REDIS_WORKLOAD_ACL = re.compile(r"^(per-workload|shared)$")

#: The runtime refuses a shorter ``RUNTIME_CALLBACK_SECRET``.
ADVISED_CALLBACK_SECRET_BYTES = 32


@dataclass(frozen=True)
class Stores:
    """Where the service finds its neighbours. Object storage reads its own settings."""

    database_url: str           # DATABASE_URL, or DB_HOST DB_PORT DB_NAME DB_USER DB_PASSWORD
    redis_url: str              # REDIS_URL
    runtime_api_url: str        # RUNTIME_API_URL


@dataclass(frozen=True)
class Credentials:
    """Who the service trusts, and what it proves itself with. One key per purpose: none is read in
    place of another, and two may hold the same value."""

    token_secret: Optional[str]     # MEETING_TOKEN_SECRET: signs the token each bot carries
    bot_redis_secret: str           # BOT_REDIS_PASSWORD_SECRET: each bot's own Redis password
    internal_secret: str            # INTERNAL_API_SECRET: the internal tier
    runtime_callback_secret: str    # RUNTIME_CALLBACK_SECRET: checks the events the runtime sends
    identity_key: object            # VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE, loaded: verifies, cannot sign
    identity_url: str               # ADMIN_API_URL: identity's internal edge
    meeting_token_ttl_s: int        # MEETING_TOKEN_TTL_SECONDS


@dataclass(frozen=True)
class LoopSettings:
    """How often each background loop runs, and the patience of each sweep. Seconds unless named."""

    segment_consumer_interval: float        # SEGMENT_CONSUMER_INTERVAL
    segment_reclaim_every_n_ticks: int      # SEGMENT_RECLAIM_EVERY_N_TICKS
    db_writer_interval: float               # DB_WRITER_INTERVAL_S, else BACKGROUND_TASK_INTERVAL
    db_writer_reconcile_interval: float     # DB_WRITER_RECONCILE_INTERVAL_S
    gap_words_interval: float               # TRANSCRIPT_GAP_WORDS_INTERVAL_S; 0 leaves the gaps
    fts_boot_index: bool                    # MEETING_API_FTS_BOOT_INDEX
    webhook_drain_interval: float           # WEBHOOK_DRAIN_INTERVAL
    waiting_told_again_after: float         # WEBHOOK_WAITING_AGAIN_S; 0 tells once
    system_webhook_drain_on_shutdown: float  # SYSTEM_WEBHOOK_DRAIN_ON_SHUTDOWN_S
    stop_reconcile_interval: float          # STOP_RECONCILE_INTERVAL_S
    stop_grace: float                       # STOP_RECONCILE_GRACE_S
    active_grace: float                     # RECONCILE_ACTIVE_GRACE_S
    preactive_grace: float                  # RECONCILE_PREACTIVE_GRACE_S; default follows the lobby budget
    untracked_grace: float                  # MEETING_UNTRACKED_GRACE_SEC
    end_old_unstarted: bool                 # RECONCILE_END_OLD_UNSTARTED
    service_authority_interval: float       # SERVICE_AUTHORITY_SWEEP_INTERVAL_S
    auto_join_interval: float               # AUTO_JOIN_SWEEP_INTERVAL_S
    auto_join_lead: float                   # AUTO_JOIN_LEAD_S
    auto_join_grace: float                  # AUTO_JOIN_GRACE_S
    auto_join_retry_backoff: float          # AUTO_JOIN_RETRY_BACKOFF_S
    auto_join_allow_uncapped: bool          # AUTO_JOIN_ALLOW_UNCAPPED
    booking_warm_interval: float            # VEXA_BOT_BOOKING_WARM_INTERVAL_S
    admission_queue_interval: float         # VEXA_BOT_ADMISSION_QUEUE_INTERVAL_S
    meet_respawn_interval: float            # MEET_RESPAWN_INTERVAL_S
    calendar_sync_interval: float           # CALENDAR_SYNC_INTERVAL_S
    signal_tape_janitor_interval: float     # SIGNAL_TAPE_JANITOR_INTERVAL_S
    signal_tape_min_age: float              # SIGNAL_TAPE_MIN_AGE_S
    signal_tape_budget_bytes: int           # SIGNAL_TAPE_BUDGET_BYTES
    signal_tape_max_age_days: Optional[int]  # SIGNAL_TAPE_MAX_AGE_DAYS; None: no age
    signal_tape_promoted_max_age_days: Optional[int]  # SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS; None: no age
    signal_tape_keep_days: Optional[int]    # SIGNAL_TAPE_KEEP_DAYS; None: the budget may take any
    retention_days: Optional[int]           # MEETING_RETENTION_DAYS; None: no age of the install's own
    retention_sweep_interval: float         # MEETING_RETENTION_SWEEP_INTERVAL_S
    bot_redis_restore_interval: float       # BOT_REDIS_RESTORE_INTERVAL_S
    bot_accounts_reaper_interval: float     # BOT_ACCOUNTS_REAPER_INTERVAL_S
    pipeline_tick_stale: float              # PIPELINE_TICK_STALE_S
    pipeline_lag_alarm: int                 # PIPELINE_LAG_ALARM
    pipeline_pending_alarm: int             # PIPELINE_PENDING_ALARM


@dataclass(frozen=True)
class ReadLogSettings:
    """Whether reads are written down, and what happens when a row cannot be written."""

    enabled: bool                   # READ_LOG_ENABLED
    strict: bool                    # READ_LOG_STRICT: a read that cannot be written down is refused
    keep_days: Optional[int]        # READ_LOG_KEEP_DAYS; None: no row is ever removed
    database_url: Optional[str]     # READ_LOG_DATABASE_URL, a login that may only add rows; None: the service's own


@dataclass(frozen=True)
class Settings:
    """The deployment as the service read it at its start. A folder that reads a setting of its own
    later reads one that was checked here."""

    stores: Stores
    credentials: Credentials
    loops: LoopSettings
    read_log: ReadLogSettings
    redis_workload_acl: str     # REDIS_WORKLOAD_ACL: per-workload or shared
    auto_join_block: object     # VEXA_AUTO_JOIN_BLOCK, parsed
    waiting_told_by_default: bool = False   # WEBHOOK_WAITING_BY_DEFAULT


def read_settings(env: Mapping[str, str] = os.environ) -> Settings:
    """Read the whole deployment or refuse the start with ``ConfigError``.

    Order matters only for the first line: the declaration names every missing required key and every
    value of the wrong kind at once, before any single reading can fail on one of them.
    """
    require_config(env)
    workload_acl = redis_workload_acl(env)
    check_max_active(env)
    check_respawn_delays(env)
    check_auth_session(env)
    check_capture_signal_default(env)
    check_calendar_feed_allow(env)
    check_calendar_changeover(env)
    block = auto_join_block(env)
    check_meeting_host_allow(env)
    check_transcription_language(env)
    callback_secret = runtime_callback_secret(env)
    check_jitsi_bridge(env)
    check_bot_hot_source()
    warn_at_boot()  # a variable this release does not read is named at every start
    return Settings(
        stores=Stores(
            database_url=database_url(env),
            redis_url=redis_url(env),
            runtime_api_url=env.get("RUNTIME_API_URL", "http://runtime:8090"),
        ),
        credentials=Credentials(
            token_secret=env.get("MEETING_TOKEN_SECRET") or None,
            bot_redis_secret=env.get("BOT_REDIS_PASSWORD_SECRET") or "",
            internal_secret=env.get("INTERNAL_API_SECRET") or "",
            runtime_callback_secret=callback_secret,
            identity_key=identity_key(env),
            identity_url=(env.get("ADMIN_API_URL") or "").rstrip("/"),
            meeting_token_ttl_s=settings.integer("MEETING_TOKEN_TTL_SECONDS", 18000, env),
        ),
        loops=loop_settings(env),
        read_log=read_log_settings(env),
        redis_workload_acl=workload_acl,
        auto_join_block=block,
        waiting_told_by_default=settings.boolean("WEBHOOK_WAITING_BY_DEFAULT", False, env),
    )


# --- checks that hold no value: the module reads its own, the start only proves it can ---

def require_config(env: Mapping[str, str] = os.environ) -> None:
    """Every required key of `config.v1.json` is set and every value reads as its kind, or the start is
    refused with all of them named. The capability rows are logged here and shown on /health; they never
    refuse a start."""
    preflight(env, capability_rows)


def check_max_active(env: Mapping[str, str] = os.environ) -> None:
    """``BOT_MAX_ACTIVE_MS`` written as ``14_400_000`` reads as a number here and as none in the bot, so it
    refuses the start; the declaration checks the rest."""
    if "_" in (env.get(MAX_ACTIVE_ENV) or ""):
        raise ConfigError(f"meeting-api refuses to boot: {MAX_ACTIVE_ENV} must be a number, without underscores")


def check_respawn_delays(env: Mapping[str, str] = os.environ) -> None:
    """``VEXA_MEET_RESPAWN_DELAYS_S``: anything but seconds from 0 to 300, separated by commas, refuses."""
    _parsed(delays_ms, env.get(DELAYS_ENV))


def check_auth_session(env: Mapping[str, str] = os.environ) -> None:
    """With ``BOT_AUTHENTICATED`` on, an incomplete userdata store, or a bots' key pair that reuses a
    storage root key, refuses the start: the same reading a spawn and the session write-back apply."""
    try:
        auth_session_config(env)
    except AuthSessionNotConfigured as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def check_capture_signal_default(env: Mapping[str, str] = os.environ) -> bool:
    """``VEXA_CAPTURE_SIGNAL_DEFAULT``: whether meetings are taped is a data-protection decision, and
    neither side of it may be picked for the operator by a typo."""
    try:
        return capture_signal_default(env.get("VEXA_CAPTURE_SIGNAL_DEFAULT") or "")
    except InvalidDeploymentFlag as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def check_calendar_feed_allow(env: Mapping[str, str] = os.environ):
    """``VEXA_CALENDAR_FEED_ALLOW``: a wildcard, a network overlapping loopback or cloud metadata, or a
    malformed name refuses."""
    return _parsed(feed_allowance, env.get(FEED_ALLOW_ENV) or "")


def check_meeting_host_allow(env: Mapping[str, str] = os.environ):
    """``VEXA_MEETING_HOST_ALLOW``: the refusals of the calendar feed allowance."""
    return _parsed(meeting_host_allowance, env.get(MEETING_HOST_ALLOW_ENV) or "")


def check_jitsi_bridge(env: Mapping[str, str] = os.environ) -> None:
    """``VEXA_JITSI_SERVERS`` and its message limit: an entry that cannot be read refuses, or its server would be turned away in silence."""
    _parsed(read_servers, env.get(JITSI_SERVERS_ENV) or "")
    _parsed(read_max_messages, env.get(JITSI_RATE_ENV) or "")


def check_calendar_changeover(env: Mapping[str, str] = os.environ):
    """``VEXA_CALENDAR_LOCAL_TIME_FROM`` and ``VEXA_CALENDAR_LOCAL_TIME_UNTIL``: a value that is not a
    time with an offset refuses. Set ones are written to the log, so an operator can see that every
    replica holds the same."""
    changeover = _parsed(local_time_changeover, env)
    if changeover is not None:
        begins, ends = changeover
        log_event("calendar_local_time", audience="system", span="boot",
                  fields={"from": begins.isoformat(), "until": ends.isoformat() if ends else None})
    return changeover


def check_transcription_language(env: Mapping[str, str] = os.environ) -> None:
    """A default language transcription-language.v1 refuses stops the start, not the first spawn."""
    try:
        deployment_tier(env)
    except LanguageRefused as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None


def check_bot_hot_source() -> None:
    """``VEXA_BOT_HOT_SOURCE`` that is named and cannot be loaded refuses the start. A source that cannot
    be read later does not: the last good rollout serves. Unset, hot bots are off. It also creates the
    deployment's one HotBots (``hot.at_boot``), which every launch then reads."""
    try:
        at_boot()
    except Exception as e:  # noqa: BLE001 — whatever the named source raises, the service does not start
        raise ConfigError(f"meeting-api refuses to boot: VEXA_BOT_HOT_SOURCE: {type(e).__name__}: {e}") from None


# --- readings ---

def database_url(env: Mapping[str, str] = os.environ) -> str:
    """``DATABASE_URL`` as given, else an asyncpg address assembled from the ``DB_*`` parts."""
    explicit = env.get("DATABASE_URL")
    if explicit:
        return explicit
    host = env.get("DB_HOST", "postgres")
    port = env.get("DB_PORT", "5432")
    name = env.get("DB_NAME", "vexa")
    # Percent-encoded: a password may hold the characters an address reserves (``@ : / ? # %``).
    user = quote(env.get("DB_USER", "postgres"), safe="")
    password = quote(env.get("DB_PASSWORD", ""), safe="")
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{name}"


def redis_url(env: Mapping[str, str] = os.environ) -> str:
    return env.get("REDIS_URL", "redis://redis:6379/0")


def redis_workload_acl(env: Mapping[str, str] = os.environ) -> str:
    """Unset or empty is ``per-workload``. Anything but the two modes refuses the start: ``Shared`` must
    not quietly read as the default."""
    raw = env.get("REDIS_WORKLOAD_ACL")
    value = (raw or "per-workload").strip()
    if not _REDIS_WORKLOAD_ACL.match(value):
        raise ConfigError(
            f"REDIS_WORKLOAD_ACL={raw!r} is not a mode meeting-api knows — set `per-workload` (each "
            "meeting bot its own Redis user, the default) or `shared` (the service connection)")
    return value


def auto_join_block(env: Mapping[str, str] = os.environ):
    """``VEXA_AUTO_JOIN_BLOCK``, parsed. A block list that silently matched nothing would send bots
    where the operator forbade them."""
    return _parsed(deployment_block, env.get(BLOCK_ENV) or "")


def runtime_callback_secret(env: Mapping[str, str] = os.environ) -> str:
    """``RUNTIME_CALLBACK_SECRET``, the secret the runtime's events are signed with. The declaration
    refuses an empty one and the published examples. One under 32 bytes is named in a warning and works:
    an installation may bring a short key of an earlier release."""
    secret = env.get("RUNTIME_CALLBACK_SECRET", "").strip()
    if len(secret.encode("utf-8")) < ADVISED_CALLBACK_SECRET_BYTES:
        log.warning("RUNTIME_CALLBACK_SECRET is shorter than advised: use at least %d bytes, the same "
                    "value as on the runtime", ADVISED_CALLBACK_SECRET_BYTES)
    return secret


def identity_key(env: Mapping[str, str] = os.environ):
    """The gateway's Ed25519 public key (gateway-identity.v1). An unreadable file, or any other kind of
    key, refuses the start. The private key is refused too: a verifier that holds it could sign."""
    try:
        return identity_token.read_verify_key(env.get("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE", ""))
    except identity_token.KeyUnavailable as e:
        raise ConfigError(f"meeting-api refuses to boot: VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE — {e}") from None


def loop_settings(env: Mapping[str, str] = os.environ) -> LoopSettings:
    def number(key: str, default: float) -> float:
        return settings.number(key, default, env)

    def integer(key: str, default: int) -> int:
        return settings.integer(key, default, env)

    def boolean(key: str, default: bool) -> bool:
        return settings.boolean(key, default, env)

    return LoopSettings(
        segment_consumer_interval=number("SEGMENT_CONSUMER_INTERVAL", 0.5),
        # About once a minute at the default interval.
        segment_reclaim_every_n_ticks=max(1, integer("SEGMENT_RECLAIM_EVERY_N_TICKS", 120)),
        db_writer_interval=number("DB_WRITER_INTERVAL_S", number("BACKGROUND_TASK_INTERVAL", 10)),
        db_writer_reconcile_interval=number("DB_WRITER_RECONCILE_INTERVAL_S", 300),
        gap_words_interval=number("TRANSCRIPT_GAP_WORDS_INTERVAL_S", 0),
        fts_boot_index=boolean("MEETING_API_FTS_BOOT_INDEX", True),
        webhook_drain_interval=number("WEBHOOK_DRAIN_INTERVAL", 5),
        waiting_told_again_after=number("WEBHOOK_WAITING_AGAIN_S", 0),
        system_webhook_drain_on_shutdown=number("SYSTEM_WEBHOOK_DRAIN_ON_SHUTDOWN_S", 5),
        stop_reconcile_interval=number("STOP_RECONCILE_INTERVAL_S", 15),
        stop_grace=number("STOP_RECONCILE_GRACE_S", 45),
        active_grace=number("RECONCILE_ACTIVE_GRACE_S", 300),
        # A bot waiting to be let in reports once and is then silent for its whole lobby budget, so the
        # patience here follows that budget: a second number could drift under it.
        preactive_grace=number("RECONCILE_PREACTIVE_GRACE_S", default_preactive_grace()),
        untracked_grace=number("MEETING_UNTRACKED_GRACE_SEC", 600),
        end_old_unstarted=boolean("RECONCILE_END_OLD_UNSTARTED", False),
        service_authority_interval=number("SERVICE_AUTHORITY_SWEEP_INTERVAL_S", 15),
        auto_join_interval=number("AUTO_JOIN_SWEEP_INTERVAL_S", 30),
        auto_join_lead=number("AUTO_JOIN_LEAD_S", DEFAULT_LEAD_S),
        auto_join_grace=number("AUTO_JOIN_GRACE_S", 600),
        auto_join_retry_backoff=number("AUTO_JOIN_RETRY_BACKOFF_S", 300),
        auto_join_allow_uncapped=boolean("AUTO_JOIN_ALLOW_UNCAPPED", False),
        booking_warm_interval=number("VEXA_BOT_BOOKING_WARM_INTERVAL_S", 30),
        admission_queue_interval=number("VEXA_BOT_ADMISSION_QUEUE_INTERVAL_S", 5),
        meet_respawn_interval=number("MEET_RESPAWN_INTERVAL_S", 5),
        calendar_sync_interval=number("CALENDAR_SYNC_INTERVAL_S", 300),
        signal_tape_janitor_interval=number("SIGNAL_TAPE_JANITOR_INTERVAL_S", 900),
        signal_tape_min_age=number("SIGNAL_TAPE_MIN_AGE_S", 600),
        signal_tape_budget_bytes=integer("SIGNAL_TAPE_BUDGET_BYTES", DEFAULT_BUDGET_BYTES),
        signal_tape_max_age_days=integer("SIGNAL_TAPE_MAX_AGE_DAYS", None),
        signal_tape_promoted_max_age_days=integer("SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS", None),
        signal_tape_keep_days=integer("SIGNAL_TAPE_KEEP_DAYS", None),
        retention_days=integer("MEETING_RETENTION_DAYS", None),
        retention_sweep_interval=number("MEETING_RETENTION_SWEEP_INTERVAL_S", 3600),
        bot_redis_restore_interval=number("BOT_REDIS_RESTORE_INTERVAL_S", 1),
        bot_accounts_reaper_interval=number("BOT_ACCOUNTS_REAPER_INTERVAL_S", 30),
        pipeline_tick_stale=number("PIPELINE_TICK_STALE_S", 120),
        pipeline_lag_alarm=integer("PIPELINE_LAG_ALARM", 500),
        pipeline_pending_alarm=integer("PIPELINE_PENDING_ALARM", 100),
    )


def read_log_settings(env: Mapping[str, str] = os.environ) -> ReadLogSettings:
    """The read log's settings. ``READ_LOG_STRICT`` without the log refuses the start: an operator who asked
    that no read goes unrecorded must not run a service that records none."""
    read_log = ReadLogSettings(
        enabled=settings.boolean("READ_LOG_ENABLED", False, env),
        strict=settings.boolean("READ_LOG_STRICT", False, env),
        keep_days=settings.integer("READ_LOG_KEEP_DAYS", None, env),
        database_url=_asyncpg_address(env.get("READ_LOG_DATABASE_URL") or ""))
    if read_log.strict and not read_log.enabled:
        raise ConfigError("meeting-api refuses to boot: READ_LOG_STRICT is on and READ_LOG_ENABLED is not; "
                          "switch the read log on too, or READ_LOG_STRICT off")
    return read_log


def _asyncpg_address(address: str) -> Optional[str]:
    """``READ_LOG_DATABASE_URL`` with the driver this service uses; the message never quotes the value."""
    scheme, sep, rest = address.strip().partition("://")
    if not scheme:
        return None
    if not sep or scheme not in ("postgresql", "postgres", "postgresql+asyncpg"):
        raise ConfigError("meeting-api refuses to boot: READ_LOG_DATABASE_URL must be a postgresql:// address")
    if "sslmode=" in rest.partition("?")[2]:
        raise ConfigError("meeting-api refuses to boot: READ_LOG_DATABASE_URL takes 'ssl=require', not 'sslmode='")
    return f"postgresql+asyncpg://{rest}"


def _parsed(read, value):
    """`read(value)`; what it refuses, refuses the start in its own words."""
    try:
        return read(value)
    except ValueError as e:
        raise ConfigError(f"meeting-api refuses to boot: {e}") from None
