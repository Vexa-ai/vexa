"""What bot accounts need from outside: the store of saved accounts, the store of open sessions, roles, the screen."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol, runtime_checkable

from vexa_meeting_api.bots.bot_accounts import feature
from vexa_meeting_api.bots.bot_accounts.company_policy import company_bot_use
from vexa_meeting_api.bots.bot_accounts.fakes import FakeAdminOracle, FakeVncUpstream, InMemorySessionStore
from vexa_meeting_api.bots.bot_accounts.settings import Settings
from vexa_shared import outbound_url


@runtime_checkable
class BrokerClient(Protocol):
    """The accounts and their browser profiles, kept encrypted outside this service. `actor` names
    whom meeting-api acts for: `user:<id>`, `company` or `meeting-api`."""

    async def list(self, owners: list[str], *, actor: str) -> list[dict]: ...
    async def get(self, account_id: str, *, actor: str) -> tuple[dict, list[tuple[str, bytes]]]: ...
    async def put(self, account_id: str, *, account: dict, files: list[tuple[str, bytes]],
                  actor: str, if_verified_at: Optional[str] = None) -> dict: ...
    async def state(self, account_id: str, state: str, *, actor: str) -> dict: ...
    async def delete(self, account_id: str, *, actor: str) -> Optional[dict]: ...
    async def defaults(self, owner: str, *, actor: str) -> dict: ...
    async def set_default(self, owner: str, platform: str, account_id: Optional[str], *, actor: str,
                          if_id: Optional[str] = None) -> dict: ...


class SessionStore(Protocol):
    """Short-lived records of open browsers. `kind` is `session` or `check`."""

    async def save(self, kind: str, record_id: str, record: dict, *, ttl_s: int) -> None: ...
    async def load(self, kind: str, record_id: str) -> Optional[dict]: ...
    async def claim_user(self, user_id: int, session_id: str, *, ttl_s: int) -> Optional[str]: ...
    async def release_user(self, user_id: int, session_id: str) -> None: ...
    async def holder(self, user_id: int) -> Optional[str]: ...
    async def index(self, member: str, expires_at: float) -> None: ...
    async def expired(self, now: float) -> list[str]: ...
    async def unindex(self, member: str) -> None: ...
    async def admit(self, member: str, expires_at: float, *, cap: int) -> bool: ...
    async def rate_hit(self, user_id: int, now: float, *, window_s: int, limit: int) -> bool: ...
    async def lock(self, key: str, *, ttl_s: int) -> Optional[str]: ...
    async def unlock(self, key: str, token: str) -> None: ...
    async def put_ticket(self, ticket_hash: str, record: dict, *, ttl_s: int) -> None: ...
    async def take_ticket(self, ticket_hash: str) -> Optional[dict]: ...


class AdminOracle(Protocol):
    async def roles(self, user_id: int) -> dict:
        """`{is_admin, admin_account}`. Any failure answers neither role."""
        ...


class UpstreamSocket(Protocol):
    async def send(self, data: "bytes | str") -> None: ...
    async def recv(self) -> "bytes | str": ...
    async def close(self) -> None: ...


class VncUpstream(Protocol):
    """The browser workload's screen on the bots network."""

    async def fetch(self, url: str) -> tuple[int, str, bytes]: ...
    async def probe(self, url: str) -> bool: ...
    async def connect(self, url: str, *, subprotocols: list[str]) -> tuple[UpstreamSocket, Optional[str]]: ...


@dataclass
class Ports:
    """Everything a flow in this folder is handed. A deployment names every port
    (`build_bot_accounts_from_env`); the defaults serve an app that keeps no accounts."""

    #: `None` on a deployment that keeps no accounts: every route then answers 409 `NOT_CONFIGURED`.
    broker: Optional[BrokerClient]
    #: The runtime client bots are started with (runtime.v1).
    runtime: Any
    store: SessionStore = field(default_factory=InMemorySessionStore)
    admin: AdminOracle = field(default_factory=FakeAdminOracle)
    upstream: VncUpstream = field(default_factory=FakeVncUpstream)
    settings: Settings = field(default_factory=Settings)
    #: How an extra sign-in host is resolved before a session may reach it.
    resolver: Callable[[str], list] = outbound_url.resolve_host
    #: The service authority asked before any bot spawns; a sign-in browser is asked the same question.
    #: None or unconfigured allows, as `POST /bots` does.
    authority: Any = None
    clock: Callable[[], float] = time.time
    #: `company_policy.company_bot_use`, read on every call.
    policy: Callable[[], str] = company_bot_use
    #: `feature.switched_on`, read on every call.
    feature_on: Callable[[], bool] = feature.browser_bots_on

    @property
    def configured(self) -> bool:
        return self.broker is not None
