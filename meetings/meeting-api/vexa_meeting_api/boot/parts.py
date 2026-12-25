"""The real objects one production process shares between its app and its loops."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from fastapi import FastAPI

from vexa_meeting_api.boot.settings import Settings
from vexa_meeting_api.health import PipelineWatch

#: One pass of a background loop.
Pass = Callable[[], Awaitable[None]]


@dataclass
class BootParts:
    """Built once by `wiring.build_production_app`; read by every loop. A loop whose part is None, or
    lacks what the loop asks of it, is not started."""

    settings: Settings
    app: FastAPI
    watch: PipelineWatch
    redis: object                                   # the one Redis client
    transcript_store: object
    segment_bus: object
    session_factory: Optional[object] = None        # Postgres sessions; None: one replica, no lock
    meeting_repo: Optional[object] = None
    runtime: Optional[object] = None
    storage: Optional[object] = None
    recording_repo: Optional[object] = None
    service_authority: Optional[object] = None
    system_webhook_sink: Optional[object] = None
    bot_accounts: Optional[object] = None
    act_results: Optional[object] = None            # what bots answered to commands they cannot carry out
    read_log: Optional[object] = None               # machinery.read_log.ReadLog
    bot_redis: Optional[object] = None              # None when bots share the service's Redis user

    @property
    def redis_grant(self):
        """How a spawn gives its bot a Redis user of its own, or None."""
        return self.bot_redis.grant if self.bot_redis is not None else None
