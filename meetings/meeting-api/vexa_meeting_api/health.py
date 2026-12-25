"""GET /health: the process is up, what it can do, and whether the transcript pipeline is moving.
GET /ready: it can serve a request now.

/health never asks the database: restarting every process does not bring one back. /ready does, so a
process that cannot serve gets no traffic meanwhile.

The pipeline section exists so a consumer loop that hangs inside an await is seen: the live
websocket path keeps flowing on its own, so nothing else would show it.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from vexa_meeting_api.capability_rows import CapabilityRows
from vexa_meeting_api.machinery.infra.logs import log_event

#: Each question the probes ask is cut off after this long: a probe that hangs is no probe.
PROBE_TIMEOUT_S = 2.0

#: The database's answer to /ready is kept this long: however often and from however many callers /ready is
#: read, one process asks the database at most once in this time, one catalog question on one connection.
DATABASE_ANSWER_KEPT_S = 5.0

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
    over_alarm: set[str] = field(default_factory=set)   # the figures past their alarm at the last look

    def beat(self, loop_name: str) -> None:
        """A loop finished one pass, failed or not."""
        self.ticks[loop_name] = time.monotonic()


def build_router(watch: Optional[PipelineWatch] = None,
                 database_answers: Optional[Callable[[], Awaitable[None]]] = None) -> APIRouter:
    """The open routes every probe reads. No caller identity. ``database_answers`` raises when the database
    does not; an app without one leaves it out."""
    router = APIRouter()
    database = _DatabaseAnswer(database_answers) if database_answers is not None else None
    capability_rows = CapabilityRows()  # reads off the event loop: a row may ask the speech service

    @router.get("/health")
    async def health():
        # `capabilities` never changes `status`: an unconfigured capability costs a feature,
        # not the process.
        body = {"status": "ok", "service": "meeting-api", "capabilities": await capability_rows.read()}
        if database is not None and database.lost is not None:
            body["database"] = f"serving, but writes that ask the legal hold are refused (503): {database.lost}"
        if watch is not None:
            pipeline, degraded = await pipeline_health(watch)
            body["pipeline"] = pipeline
            if degraded:
                body["status"] = "degraded"
                return JSONResponse(body, status_code=503)
        return body

    @router.get("/ready")
    async def ready():
        checks, body = {}, {}
        if database is not None:
            reason = await database.read()
            checks["database"] = reason is None
            if reason is not None:
                body["reason"] = reason
        if watch is not None:
            checks["pipeline"] = not (await pipeline_health(watch))[1]
        ok = all(checks.values())
        return JSONResponse({"status": "ready" if ok else "not_ready", "service": "meeting-api", "checks": checks,
                             **body}, status_code=200 if ok else 503)

    return router


async def _answers(ask: Callable[[], Awaitable[None]]) -> "tuple[Optional[str], bool]":
    """``(None, False)`` when the database answers that this process can serve; otherwise the reason, safe to
    show, and whether the database answered and said what it lacks (``NotReady``). A driver error's text is
    never the reason."""
    from vexa_meeting_api.machinery.infra.db import NotReady  # noqa: PLC0415

    try:
        await asyncio.wait_for(ask(), timeout=PROBE_TIMEOUT_S)
        return None, False
    except NotReady as e:
        return str(e), True
    except asyncio.TimeoutError:
        return "the database did not answer in time", False
    except Exception:  # noqa: BLE001 — any failure is the answer
        return "the database did not answer", False


class _DatabaseAnswer:
    """The last answer, asked again only after ``DATABASE_ANSWER_KEPT_S``, by one caller at a time. A change of
    answer is logged once, with its reason.

    A process that has never been able to serve deletions stays not ready, so a roll stops where it can be seen
    while the processes before it serve. One that has served and then loses what deletions need (a right taken
    away) stays in service for everything else: writes that ask the legal hold are refused (503) on their own
    path, the loss is logged as an error and ``lost`` says it, which /health shows. A database that does not
    answer is not ready either way."""

    def __init__(self, ask: Callable[[], Awaitable[None]]):
        self._ask, self._lock = ask, asyncio.Lock()
        self._at: Optional[float] = None
        self._reason: Optional[str] = None
        self._logged: object = ...
        self._served = False
        self.lost: Optional[str] = None

    async def read(self) -> Optional[str]:
        async with self._lock:
            now = time.monotonic()
            if self._at is None or now - self._at >= DATABASE_ANSWER_KEPT_S:
                reason, lacks = await _answers(self._ask)
                self._at = now
                self._served = self._served or reason is None
                self.lost = reason if (lacks and self._served) else None
                self._reason = None if self.lost else reason
                said = (reason, self.lost is not None)
                if said != self._logged:
                    self._logged = said
                    if reason is None:
                        log_event("ready_database", audience="operator", span="health.ready", fields={"ready": True})
                    elif self.lost:
                        log_event("deletions_refused_database", level="error", audience="operator",
                                  span="health.ready", fields={"ready": True, "legal_hold_writes": "refused",
                                                               "reason": reason})
                    else:
                        log_event("not_ready_database", level="warning", audience="operator", span="health.ready",
                                  fields={"ready": False, "reason": reason})
            return self._reason


async def pipeline_health(watch: PipelineWatch) -> "tuple[dict, bool]":
    """``({loops, redis_reachable, consumer_lag, pending_depth, over_alarm}, degraded)``.

    Degraded only when a loop of this process has a heartbeat older than ``tick_stale_s``: that is the
    one fault a restart of this process mends. The group's lag and its delivered-but-unacknowledged depth
    belong to the stream every replica shares, so they are reported, and ``over_alarm`` names those past
    ``lag_alarm`` or ``pending_alarm``, but they never take a replica out of service. A figure that passes
    its alarm is logged as a warning (``pipeline_over_alarm``), once, and once more when it is back under
    (``pipeline_alarm_cleared``). An unreachable Redis is reported and never degrades: reads served from
    Postgres keep working without it.
    """
    now = time.monotonic()
    loops = {name: round(now - beat, 1) for name, beat in watch.ticks.items()}
    reachable = await _redis_reachable(watch)
    if reachable is False:
        lag = pending = UNAVAILABLE
    else:
        lag = await _consumer_lag(watch)
        pending = await _pending_depth(watch)
    degraded = any(age > watch.tick_stale_s for age in loops.values())
    over_alarm = ([name for name, value, alarm in (("consumer_lag", lag, watch.lag_alarm),
                                                    ("pending_depth", pending, watch.pending_alarm))
                   if isinstance(value, int) and value > alarm])
    _log_alarm_changes(watch, {"consumer_lag": lag, "pending_depth": pending}, over_alarm)
    return {"loops": loops, "redis_reachable": reachable, "consumer_lag": lag, "pending_depth": pending,
            "over_alarm": over_alarm}, degraded


def _log_alarm_changes(watch: PipelineWatch, figures: dict, over_alarm: list) -> None:
    """Log each figure that passed its alarm since the last look, and each one back under it. A figure that
    could not be read changes nothing."""
    alarms = {"consumer_lag": watch.lag_alarm, "pending_depth": watch.pending_alarm}
    for name in sorted(set(over_alarm) - watch.over_alarm):
        log_event("pipeline_over_alarm", audience="system", level="warning", span="health.pipeline",
                  fields={"figure": name, "value": figures[name], "alarm": alarms[name]})
    for name in sorted(watch.over_alarm - set(over_alarm)):
        if not isinstance(figures[name], int):
            continue
        log_event("pipeline_alarm_cleared", audience="system", span="health.pipeline",
                  fields={"figure": name, "value": figures[name], "alarm": alarms[name]})
        watch.over_alarm.discard(name)
    watch.over_alarm |= set(over_alarm)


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
    mid-batch shows here and in the warning past ``pending_alarm``: its batch is neither lag nor a stale
    heartbeat on the survivor."""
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
