"""GET /health: the process is up, what it can do, and whether the transcript pipeline is moving.

The pipeline section exists so a consumer loop that hangs inside an await is seen: the live
websocket path keeps flowing on its own, so nothing else would show it.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vexa_meeting_api.capability_rows import CapabilityRows

#: Each Redis question the probe asks is cut off after this long: a probe that hangs is no probe.
PROBE_TIMEOUT_S = 2.0

UNAVAILABLE = "unavailable"


@dataclass
class PipelineWatch:
    """What the background loops hand to /health: one heartbeat per loop, and where to read the
    segment stream's backlog. `boot.wiring` makes it; an app without loops has none."""

    redis: object
    stream: str
    group: str
    tick_stale_s: float = 120.0     # PIPELINE_TICK_STALE_S
    lag_alarm: int = 500            # PIPELINE_LAG_ALARM
    pending_alarm: int = 100        # PIPELINE_PENDING_ALARM
    ticks: dict[str, float] = field(default_factory=dict)

    def beat(self, loop_name: str) -> None:
        """A loop finished one pass, failed or not."""
        self.ticks[loop_name] = time.monotonic()


def build_router(watch: Optional[PipelineWatch] = None) -> APIRouter:
    """The one open route every probe reads. No caller identity."""
    router = APIRouter()
    capability_rows = CapabilityRows()  # reads off the event loop: a row may ask the speech service

    @router.get("/health")
    async def health():
        # `capabilities` never changes `status`: an unconfigured capability costs a feature,
        # not the process.
        body = {"status": "ok", "service": "meeting-api", "capabilities": await capability_rows.read()}
        if watch is not None:
            pipeline, degraded = await pipeline_health(watch)
            body["pipeline"] = pipeline
            if degraded:
                body["status"] = "degraded"
                return JSONResponse(body, status_code=503)
        return body

    return router


async def pipeline_health(watch: PipelineWatch) -> "tuple[dict, bool]":
    """``({loops, redis_reachable, consumer_lag, pending_depth}, degraded)``.

    Degraded when a loop's heartbeat is older than ``tick_stale_s``, the group's lag is over
    ``lag_alarm``, or its delivered-but-unacknowledged depth is over ``pending_alarm``. An unreachable
    Redis is reported and never degrades: reads served from Postgres keep working without it.
    """
    now = time.monotonic()
    loops = {name: round(now - beat, 1) for name, beat in watch.ticks.items()}
    reachable = await _redis_reachable(watch)
    if reachable is False:
        lag = pending = UNAVAILABLE
    else:
        lag = await _consumer_lag(watch)
        pending = await _pending_depth(watch)
    degraded = (
        any(age > watch.tick_stale_s for age in loops.values())
        or (isinstance(lag, int) and lag > watch.lag_alarm)
        or (isinstance(pending, int) and pending > watch.pending_alarm)
    )
    return {"loops": loops, "redis_reachable": reachable,
            "consumer_lag": lag, "pending_depth": pending}, degraded


async def _redis_reachable(watch: PipelineWatch) -> Optional[bool]:
    """A bounded PING. None when the client has no ``ping``: reachability is then unknown and the
    stream is still asked."""
    ping = getattr(watch.redis, "ping", None)
    if ping is None:
        return None
    try:
        await asyncio.wait_for(ping(), timeout=PROBE_TIMEOUT_S)
        return True
    except Exception:  # noqa: BLE001 — any failure is the answer
        return False


async def _consumer_lag(watch: PipelineWatch) -> "int | str | None":
    """Entries the consumer group has not been handed yet, or ``"unavailable"``."""
    try:
        groups = await asyncio.wait_for(watch.redis.xinfo_groups(watch.stream), timeout=PROBE_TIMEOUT_S)
        for group in groups or []:
            name = group.get("name") if isinstance(group, dict) else None
            name = name.decode() if isinstance(name, (bytes, bytearray)) else name
            if name == watch.group:
                return group.get("lag")
        return None
    except Exception:  # noqa: BLE001 — a dead or absent group is itself the answer
        return UNAVAILABLE


async def _pending_depth(watch: PipelineWatch) -> "int | str":
    """Entries handed to a consumer and never acknowledged, or ``"unavailable"``. A replica that died
    mid-batch shows here and nowhere else: its batch is neither lag nor a stale heartbeat on the
    survivor."""
    try:
        summary = await asyncio.wait_for(
            watch.redis.xpending(watch.stream, watch.group), timeout=PROBE_TIMEOUT_S)
        total = _xpending_total(summary)
        return UNAVAILABLE if total is None else total
    except Exception:  # noqa: BLE001
        return UNAVAILABLE


def _xpending_total(summary) -> Optional[int]:
    """The total of an XPENDING summary: redis-py answers a dict, the raw protocol a list."""
    if isinstance(summary, dict):
        total = summary.get("pending")
        return int(total) if isinstance(total, int) else None
    if isinstance(summary, (list, tuple)) and summary:
        try:
            return int(summary[0])
        except (TypeError, ValueError):
            return None
    return None
