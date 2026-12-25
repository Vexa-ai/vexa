"""Loops that move words: off the bot's stream, into Postgres, and under a search index.

Each function returns one pass for `background.LOOPS` to repeat, or None when there is nothing
for it to do on this deployment.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx

from vexa_meeting_api.boot.parts import BootParts, Pass
from vexa_meeting_api.bots.spawn.language_catalog import transcription_backend
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status
from vexa_meeting_api.outputs.transcribe.gap_words import GapWords
from vexa_meeting_api.outputs.transcripts import stream_worker
from vexa_meeting_api.outputs.transcripts.db_writer import db_writer_tick
from vexa_meeting_api.outputs.upload.audio import asker

log = logging.getLogger("meeting_api.entrypoint")

UPLOAD_DEADLINE_INTERVAL_S = 60
#: How long past its deadline an upload is left alone: a job finishing on another replica's clock is
#: not raced.
UPLOAD_DEADLINE_SLACK = timedelta(minutes=10)
DEFERRED_DELETES_INTERVAL_S = 60


def segment_consumer(parts: BootParts) -> Optional[Pass]:
    """Read the `transcription_segments` stream: store each entry and publish it live.

    Every `segment_reclaim_every_n_ticks` passes it also takes the entries nobody acknowledged: a
    dead replica's, and those that could not be stored. Only entries idle past `RECLAIM_MIN_IDLE_MS`
    are taken, so a live replica's batch is never stolen.
    """
    every_n = parts.settings.loops.segment_reclaim_every_n_ticks
    passes = 0

    async def one_pass() -> None:
        nonlocal passes
        await stream_worker.consume_segments(
            parts.transcript_store, parts.segment_bus, act_results=parts.act_results)
        passes += 1
        if passes % every_n == 0:
            await stream_worker.reclaim_segments(
                parts.transcript_store, parts.segment_bus, act_results=parts.act_results,
                min_idle_ms=stream_worker.RECLAIM_MIN_IDLE_MS)

    return one_pass


def db_writer(parts: BootParts) -> Optional[Pass]:
    """Move segments that will not change again from Redis into the `transcriptions` table.
    Redis is trimmed only after the write is confirmed.

    The first pass, and then one pass per `db_writer_reconcile_interval`, also scans the whole
    keyspace for a meeting the active set lost. Every other pass reads the active set alone: the
    scan on every pass saturates Redis and starves /health. So the time of a scan is stamped even
    when the pass failed, and (`skipped`) when another replica held the lock.
    """
    if not hasattr(parts.transcript_store, "upsert_segments"):
        return None
    reconcile_every = parts.settings.loops.db_writer_reconcile_interval
    last_reconcile = 0.0

    async def one_pass() -> None:
        nonlocal last_reconcile
        now = time.monotonic()
        reconcile = (now - last_reconcile) >= reconcile_every
        try:
            await db_writer_tick(parts.redis, parts.transcript_store, reconcile=reconcile)
        finally:
            if reconcile:
                last_reconcile = now

    def skipped() -> None:
        nonlocal last_reconcile
        now = time.monotonic()
        if (now - last_reconcile) >= reconcile_every:
            last_reconcile = now

    one_pass.skipped = skipped
    return one_pass


def upload_deadline(parts: BootParts) -> Optional[Pass]:
    """Fail an uploaded recording whose job died with its process (a restart, a rollout)."""
    if not hasattr(parts.transcript_store, "fail_overdue_uploads"):
        return None

    async def one_pass() -> None:
        overdue = datetime.now(timezone.utc) - UPLOAD_DEADLINE_SLACK
        for row in await parts.transcript_store.fail_overdue_uploads(overdue):
            log_event("meeting_upload_failed", audience="user", level="warning", span="meetings.upload",
                      user_id=row["user_id"], meeting_id=str(row["id"]),
                      fields={"source": "upload", "kind": "interrupted"})
            await publish_user_meeting_status(
                parts.redis, user_id=row["user_id"], meeting_id=row["id"], native_id=row["native_meeting_id"],
                status="failed", when=row["end_time"], log_event=log_event)

    return one_pass


def deferred_deletes(parts: BootParts) -> Optional[Pass]:
    """Finish a delete asked for while a meeting's bot ran, when the try at the meeting's end failed or no
    bot reported the end."""
    finish = getattr(parts.app.state, "complete_left_deferred", None)
    if finish is None or not hasattr(parts.transcript_store, "deferred_deletes_left"):
        return None

    async def one_pass() -> None:
        await finish()

    return one_pass


def gap_words(parts: BootParts) -> Optional[Pass]:
    """Add the words of sound that was never transcribed live, from the meeting's recording. None when it is
    switched off, or without a recording store or a speech backend of this deployment."""
    # Asked for nobody: a person's own endpoint and credential never come into it.
    url, token, model, _ = transcription_backend({})
    if parts.settings.loops.gap_words_interval <= 0 or not url or parts.storage is None or (
            parts.recording_repo is None):
        return None
    client = httpx.AsyncClient()
    return GapWords(parts.transcript_store, parts.recording_repo, parts.storage,
                    lambda language: asker(client, url, token, model, language))


def ensure_fts_index(parts: BootParts) -> Optional[Pass]:
    """Once at start: make sure the transcript full-text index exists, so search is not a scan of
    every row. It is made concurrently, outside any transaction, so the start never waits on it.

    None when MEETING_API_FTS_BOOT_INDEX is off: the serving role may not own the table, and a
    serving process then runs no DDL.
    """
    if not parts.settings.loops.fts_boot_index:
        log.info("transcript FTS boot index task not started: MEETING_API_FTS_BOOT_INDEX is off "
                 "(the schema owner builds ix_transcription_text_fts; a serving process runs no DDL)")
        return None
    if not hasattr(parts.transcript_store, "ensure_fts_index"):
        return None

    async def one_pass() -> None:
        result = await parts.transcript_store.ensure_fts_index()
        if isinstance(result, dict) and result.get("status") == "failed":
            log.error("transcript FTS index NOT built (%s); search uses a sequential scan until the "
                      "next boot retries it. By hand: %s", result.get("reason"), result.get("by_hand"))
        else:
            log.info("transcript FTS index: %s", result)

    return one_pass
