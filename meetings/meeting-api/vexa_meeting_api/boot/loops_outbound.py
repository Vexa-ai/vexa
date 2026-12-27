"""Loops that deliver: failed webhooks are retried, calendar feeds become planned meetings, signal
tapes are kept inside their storage budget, meetings past their age are erased, people whose words were
erased are silenced in the recording, what somebody said before they asked to be left out is erased, and
rows of the read log past their age are removed.

Each function returns one pass for `background.LOOPS` to repeat, or None when there is nothing
for it to do on this deployment.
"""
from __future__ import annotations

import asyncio
import logging
import sys
import time
from typing import Optional

from vexa_meeting_api.boot.parts import BootParts, Pass
from vexa_meeting_api.boot.status_frames import entry_publisher
from vexa_meeting_api.bots.lifecycle.still_waiting import tell_again
from vexa_meeting_api.events import webhooks
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.record.erase_refused import RefusedErase
from vexa_meeting_api.meeting.retention.sweep import sweep_all
from vexa_meeting_api.outputs import recordings
from vexa_meeting_api.outputs.recordings.sql import SqlAlchemyRecordingRepo
from vexa_meeting_api.outputs.silence import RecordingSilencer
from vexa_meeting_api.schedule import calendar_sync as calendar

log = logging.getLogger("meeting_api.entrypoint")

#: How often the loop asks Redis for a recording to silence, and how often it looks through the table for one
#: whose note Redis lost.
RECORDING_SILENCE_INTERVAL_S = 15
RECORDING_SILENCE_SEARCH_S = 3600
#: The same for what somebody said before they asked to be left out.
REFUSED_SPEAKERS_INTERVAL_S = 60
REFUSED_SPEAKERS_SEARCH_S = 3600
#: An age is a number of days, so an hour is soon enough.
READ_LOG_EXPIRY_INTERVAL_S = 3600
#: How often the waiting rooms are looked through for a wait to tell of again.
STILL_WAITING_INTERVAL_S = 15


def webhook_drain(parts: BootParts) -> Optional[Pass]:
    """Retry customers' failed deliveries that are due, and write each finished one to its owner's delivery
    history."""
    ledger = getattr(parts.app.state, "delivery_ledger", None)
    on_outcome = None
    if ledger is not None and parts.meeting_repo is not None:
        async def owner_of(meeting_id: int):
            row = await parts.meeting_repo.get_meeting(meeting_id)
            return row.get("user_id") if isinstance(row, dict) else None

        on_outcome = webhooks.ledger_writer(ledger, owner_of)

    async def one_pass() -> None:
        await webhooks.drain_retry_queue(parts.redis, webhooks.pinned_transport, on_outcome=on_outcome)

    return one_pass


def still_waiting(parts: BootParts) -> Optional[Pass]:
    """Tell the owner of a bot that still waits to be let in once more. None unless a time is set for it."""
    after_s = parts.settings.loops.waiting_told_again_after
    if after_s <= 0 or not hasattr(parts.meeting_repo, "list_waiting_for_admission"):
        return None

    async def one_pass() -> None:
        await tell_again(parts.meeting_repo, parts.app.state.webhook_sink, parts.app.state.delivery_ledger,
                         after_s=after_s)

    return one_pass


def system_webhook_drain_tasks(parts: BootParts, guard) -> list[asyncio.Task]:
    """One retry loop per operator target, named `system-webhook-drain:<target>`, each with its
    own queue so a dead target never stalls a customer's deliveries or another target's."""

    def on_error(sink) -> None:
        failure = sys.exc_info()[0]
        log.error("system webhook retry-drain tick failed (target=%s): %s",
                  sink.name, failure.__name__ if failure else "unknown")

    return [
        asyncio.create_task(
            webhooks.run_system_drain_loop(
                sink, interval=parts.settings.loops.webhook_drain_interval,
                guard=guard, on_error=on_error),
            name=f"system-webhook-drain:{sink.name}",
        )
        for sink in webhooks.system_target_sinks(parts.system_webhook_sink)
    ]


def calendar_sync(parts: BootParts) -> Optional[Pass]:
    """Sync every person's connected calendars into planned meetings.
    None when identity's internal edge is not configured: there is nowhere to read connections from."""
    creds = parts.settings.credentials
    if not (creds.identity_url and creds.internal_secret) \
            or not hasattr(parts.transcript_store, "create_planned_meeting"):
        return None
    publish = entry_publisher(parts.redis)

    async def one_pass() -> None:
        await calendar.sync_all_users(
            parts.transcript_store, parts.redis,
            identity_url=creds.identity_url, internal_secret=creds.internal_secret, publish=publish)

    return one_pass


def signal_tape_janitor(parts: BootParts) -> Optional[Pass]:
    """Delete the signal tapes past the age somebody set, and the oldest once they exceed the storage budget;
    a tape younger than `signal_tape_min_age` may still be being written and is left alone."""
    if parts.storage is None:
        return None
    s = parts.settings.loops

    async def one_pass() -> None:
        await recordings.sweep_signal_tapes(
            parts.storage, deleting=parts.transcript_store.deleting, budget_bytes=s.signal_tape_budget_bytes, min_age_s=s.signal_tape_min_age,
            max_age_days=s.signal_tape_max_age_days, promoted_max_age_days=s.signal_tape_promoted_max_age_days,
            keep_days=s.signal_tape_keep_days)

    return one_pass


def retention_sweep(parts: BootParts) -> Optional[Pass]:
    """Erase the meetings past the age somebody set, and finish the deletions a legal hold kept waiting. It runs
    without an age of the install's own: an account or a workspace may have one."""
    if parts.session_factory is None:
        return None

    async def one_pass() -> None:
        await sweep_all(parts.transcript_store, parts.app.state.erase_meeting,
                        default_days=parts.settings.loops.retention_days)

    return one_pass


def recording_silence(parts: BootParts) -> Optional[Pass]:
    """Silence, in the recording, the people whose words were erased and for whom that was asked. One at a time in the
    whole deployment: a pass takes the minutes the recording needs, and no other replica begins meanwhile."""
    if parts.storage is None or parts.session_factory is None:
        return None
    silencer = RecordingSilencer(parts.transcript_store, SqlAlchemyRecordingRepo(parts.session_factory), parts.storage)
    searched: Optional[float] = None

    async def one_pass() -> None:
        nonlocal searched
        search = searched is None or time.monotonic() - searched >= RECORDING_SILENCE_SEARCH_S
        if search:
            searched = time.monotonic()
        await silencer.one_pass(search=search)

    return one_pass


def refused_speakers(parts: BootParts) -> Optional[Pass]:
    """After a meeting, erase what somebody had said before they asked in its chat to be left out."""
    if parts.session_factory is None:
        return None
    refused = RefusedErase(parts.transcript_store, parts.app.state.speaker_erase, log_event)
    searched: Optional[float] = None

    async def one_pass() -> None:
        nonlocal searched
        search = searched is None or time.monotonic() - searched >= REFUSED_SPEAKERS_SEARCH_S
        await refused.one_pass(search=search)
        if search:
            searched = time.monotonic()

    return one_pass


def read_log_expiry(parts: BootParts) -> Optional[Pass]:
    """Remove the rows of the read log whose age has passed. It runs with the log off too: rows that were
    written with an age still end."""
    if parts.read_log is None or parts.read_log.rows is None:
        return None

    async def one_pass() -> None:
        removed = await parts.read_log.rows.remove_expired()
        if removed:
            log_event("read_log_expired", audience="operator", span="read_log.expiry", fields={"rows": removed})

    return one_pass
