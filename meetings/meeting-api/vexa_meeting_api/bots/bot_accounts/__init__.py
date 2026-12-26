"""Bot accounts: saved signed-in browser profiles a meeting bot joins as. See README.md."""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.bot_accounts import feature
from vexa_meeting_api.bots.bot_accounts.accounts import BotAccounts
from vexa_meeting_api.bots.bot_accounts.admin_http import HttpAdminOracle
from vexa_meeting_api.bots.bot_accounts.broker_http import HttpBrokerClient, broker_from_env
from vexa_meeting_api.bots.bot_accounts.company_policy import company_bot_use, usable
from vexa_meeting_api.bots.bot_accounts.errors import (
    NOT_CONFIGURED,
    BotAccountRefused,
    BrokerConflict,
    BrokerError,
    BrokerNotConfigured,
    BrokerNotFound,
    BrokerPreconditionFailed,
)
from vexa_meeting_api.bots.bot_accounts.fakes import FakeAdminOracle, FakeBroker, FakeVncUpstream, InMemorySessionStore
from vexa_meeting_api.bots.bot_accounts.feature import BrowserBotsGate
from vexa_meeting_api.bots.bot_accounts.forget_person import forget_person
from vexa_meeting_api.bots.bot_accounts.live_view import view_path_refusal
from vexa_meeting_api.bots.bot_accounts.platforms import MEETING_PLATFORM_ACCOUNT, PLATFORMS, userdata_key
from vexa_meeting_api.bots.bot_accounts.ports import AdminOracle, BrokerClient, SessionStore, VncUpstream
from vexa_meeting_api.bots.bot_accounts.redis_sessions import RedisSessionStore
from vexa_meeting_api.bots.bot_accounts.router import build_router
from vexa_meeting_api.bots.bot_accounts.settings import Settings
from vexa_meeting_api.bots.bot_accounts.vnc_http import HttpVncUpstream


def build_bot_accounts_from_env(runtime: Any, redis: Any = None, env: Optional[dict] = None,
                                authority: Any = None) -> BotAccounts:
    """The production ``BotAccounts``: the broker from ``VEXA_BOT_ACCOUNTS_BROKER_URL`` +
    ``VEXA_BOT_ACCOUNTS_KEY_FILE`` (``None`` when unset — every route then answers 409), sessions in
    meeting-api's Redis, roles from admin-api, the live view over httpx + websockets."""
    return BotAccounts(
        broker=broker_from_env(env),
        runtime=runtime,
        store=RedisSessionStore(redis) if redis is not None else InMemorySessionStore(),
        admin=HttpAdminOracle.from_env(),
        upstream=HttpVncUpstream(),
        settings=Settings.from_env(env),
        authority=authority,
    )


__all__ = [
    "AdminOracle",
    "BotAccountRefused",
    "BotAccounts",
    "BrowserBotsGate",
    "BrokerClient",
    "BrokerConflict",
    "BrokerError",
    "BrokerNotConfigured",
    "BrokerNotFound",
    "BrokerPreconditionFailed",
    "FakeAdminOracle",
    "FakeBroker",
    "FakeVncUpstream",
    "forget_person",
    "HttpAdminOracle",
    "HttpBrokerClient",
    "HttpVncUpstream",
    "InMemorySessionStore",
    "MEETING_PLATFORM_ACCOUNT",
    "NOT_CONFIGURED",
    "PLATFORMS",
    "RedisSessionStore",
    "SessionStore",
    "Settings",
    "VncUpstream",
    "broker_from_env",
    "build_bot_accounts_from_env",
    "build_router",
    "feature",
    "company_bot_use",
    "usable",
    "userdata_key",
    "view_path_refusal",
]
