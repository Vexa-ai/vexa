"""The lifespan: which loops run in production, started together and stopped together.

Every loop is one pass repeated on an interval. What a pass does lives in the three `loops_*`
files; how a pass is repeated, guarded and stopped lives here, once.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Callable, Optional

from vexa_meeting_api.boot import loops_bots, loops_outbound, loops_transcript
from vexa_meeting_api.boot.parts import BootParts, Pass
from vexa_meeting_api.boot.settings import LoopSettings
from vexa_meeting_api.events import webhooks
from vexa_meeting_api.machinery.infra.single_flight import (
    AdvisoryLock,
    PgAdvisoryLock,
    run_single_flight,
    sweep_lock_key,
)

log = logging.getLogger("meeting_api.entrypoint")


@dataclass(frozen=True)
class Loop:
    """One background loop.

    `make` returns the pass, or None when this deployment has nothing for the loop to do.
    `every` reads the interval; None means the pass runs once, at start.
    `single_flight`: the pass runs once per interval across replicas, not once per replica.
    `heartbeat`: /health watches this loop and degrades when it stops finishing passes.
    `failed`: the sentence a failed pass is logged with; operators search for these words.
    """

    name: str
    make: Callable[[BootParts], Optional[Pass]]
    every: Optional[Callable[[LoopSettings], float]]
    single_flight: bool = True
    heartbeat: bool = False
    failed: str = "{name} tick failed"


# A name is the task's name, the key of the lock between replicas and the key of the heartbeat.
LOOPS: tuple[Loop, ...] = (
    # words
    Loop("segment-consumer", loops_transcript.segment_consumer, lambda s: s.segment_consumer_interval,
         # Redis hands each stream entry to one consumer of the group; a lock would only make the
         # replicas read in turn.
         single_flight=False, heartbeat=True, failed="segment consumer tick failed"),
    Loop("db-writer", loops_transcript.db_writer, lambda s: s.db_writer_interval, heartbeat=True),
    Loop("upload-deadline", loops_transcript.upload_deadline, lambda s: loops_transcript.UPLOAD_DEADLINE_INTERVAL_S,
         failed="upload deadline sweep failed"),
    Loop("deferred-deletes", loops_transcript.deferred_deletes,
         lambda s: loops_transcript.DEFERRED_DELETES_INTERVAL_S, failed="deferred delete retry failed"),
    Loop("gap-words", loops_transcript.gap_words, lambda s: s.gap_words_interval,
         failed="gap words tick failed"),
    Loop("ensure-fts-index", loops_transcript.ensure_fts_index, None,
         failed="ensure_fts_index failed — transcript search falls back to a sequential scan "
                "until the next boot retries it"),
    # bots
    Loop("stop-reconcile", loops_bots.reconcile, lambda s: s.stop_reconcile_interval),
    Loop("service-authority", loops_bots.service_authority, lambda s: s.service_authority_interval,
         heartbeat=True, failed="service-authority sweep failed"),
    Loop("auto-join", loops_bots.auto_join, lambda s: s.auto_join_interval),
    Loop("meet-respawn", loops_bots.meet_respawn, lambda s: s.meet_respawn_interval),
    # Every replica counts, so whichever one /metrics is read from answers the same number.
    Loop("booking-warm", loops_bots.booking_warm, lambda s: s.booking_warm_interval,
         single_flight=False, failed="booking warm tick failed"),
    Loop("admission-queue", loops_bots.admission_queue, lambda s: s.admission_queue_interval),
    Loop("bot-redis-restore", loops_bots.bot_redis_restore, lambda s: s.bot_redis_restore_interval,
         single_flight=False, failed="bot redis restore failed"),
    Loop("bot-accounts-reaper", loops_bots.bot_accounts_reaper, lambda s: s.bot_accounts_reaper_interval,
         single_flight=False, failed="bot-accounts reaper failed"),
    # deliveries
    Loop("webhook-drain", loops_outbound.webhook_drain, lambda s: s.webhook_drain_interval,
         failed="webhook retry-drain tick failed"),
    Loop("still-waiting", loops_outbound.still_waiting, lambda s: loops_outbound.STILL_WAITING_INTERVAL_S,
         failed="telling of a bot that still waits failed"),
    Loop("calendar-sync", loops_outbound.calendar_sync, lambda s: s.calendar_sync_interval,
         failed="calendar sync tick failed"),
    Loop("signal-tape-janitor", loops_outbound.signal_tape_janitor, lambda s: s.signal_tape_janitor_interval,
         failed="signal tape janitor tick failed"),
    Loop("retention-sweep", loops_outbound.retention_sweep, lambda s: s.retention_sweep_interval,
         failed="retention sweep failed"),
    Loop("recording-silence", loops_outbound.recording_silence, lambda s: loops_outbound.RECORDING_SILENCE_INTERVAL_S,
         failed="silencing a recording failed"),
    Loop("refused-speakers", loops_outbound.refused_speakers, lambda s: loops_outbound.REFUSED_SPEAKERS_INTERVAL_S,
         failed="erasing what somebody said before they asked to be left out failed"),
    Loop("read-log-expiry", loops_outbound.read_log_expiry, lambda s: loops_outbound.READ_LOG_EXPIRY_INTERVAL_S,
         failed="read log expiry failed"),
)
# One more family is not in the table because its size is the deployment's: a
# `system-webhook-drain:<target>` loop per operator target, so a dead target stalls only itself.


def attach_background_loops(parts: BootParts) -> None:
    """Give the app a lifespan that starts every loop this deployment runs and stops them all."""

    @asynccontextmanager
    async def lifespan(_app):
        # Without Postgres there is one replica, and nothing to lock against.
        lock = PgAdvisoryLock(parts.session_factory) if parts.session_factory is not None else None
        tasks = _start(parts, lock)
        log.info("meeting-api background loops started: %s", [t.get_name() for t in tasks])
        try:
            yield
        finally:
            await _let_system_sends_land(parts)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if lock is not None:
                await lock.close()

    parts.app.router.lifespan_context = lifespan


def _start(parts: BootParts, lock: Optional[AdvisoryLock]) -> list[asyncio.Task]:
    """One task per loop that has a pass here, plus one drain per system webhook target."""
    guard = _single_flight(lock)
    tasks = []
    for loop in LOOPS:
        one_pass = loop.make(parts)
        if one_pass is None:
            log.info("background loop not started: %s has nothing to do on this deployment", loop.name)
            continue
        tasks.append(asyncio.create_task(_run(loop, one_pass, parts, guard), name=loop.name))
    return tasks + loops_outbound.system_webhook_drain_tasks(parts, guard)


async def _run(loop: Loop, one_pass: Pass, parts: BootParts, guard) -> None:
    """Repeat one pass forever. A failed pass is logged and the loop goes on; only cancellation
    ends it. The heartbeat is stamped after a failed pass too: it says the loop is not hung."""
    while True:
        try:
            if loop.single_flight:
                await _guarded(guard, loop.name, one_pass)
            else:
                await one_pass()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("%s: %s", loop.failed.format(name=loop.name), type(e).__name__)
        if loop.heartbeat:
            parts.watch.beat(loop.name)
        if loop.every is None:
            return
        await asyncio.sleep(loop.every(parts.settings.loops))


async def _guarded(guard, name: str, one_pass: Pass) -> None:
    """Run the pass under the guard. When another replica held the lock, tell a pass that asked
    (`one_pass.skipped`) that its turn went by."""
    if not await guard(name, one_pass) and hasattr(one_pass, "skipped"):
        one_pass.skipped()


def _single_flight(lock: Optional[AdvisoryLock]):
    """`guard(loop_name, body)`: run `body` unless another replica holds this loop's advisory lock, and
    say whether it ran. With no lock it always runs."""

    async def guard(loop_name: str, body: Pass) -> bool:
        return await run_single_flight(lock, sweep_lock_key(loop_name), body)

    return guard


async def _let_system_sends_land(parts: BootParts) -> None:
    """At shutdown, operator sends still in flight get a short bounded chance to land or queue for
    retry. A target that hangs past it is cut; shutdown always goes on."""
    try:
        left = await webhooks.drain_system_sends(parts.settings.loops.system_webhook_drain_on_shutdown)
        if left:
            log.warning("system webhook sends still in flight at shutdown: %d", left)
    except Exception as e:
        log.error("system webhook sends could not be drained at shutdown: %s", type(e).__name__)
