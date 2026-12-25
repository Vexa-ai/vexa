"""Loops that deliver: failed webhooks are retried, calendar feeds become planned meetings, and
signal tapes are kept inside their storage budget.

Each function returns one pass for `background.LOOPS` to repeat, or None when there is nothing
for it to do on this deployment.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Optional

from vexa_meeting_api.boot.parts import BootParts, Pass
from vexa_meeting_api.boot.status_frames import entry_publisher
from vexa_meeting_api.events import webhooks
from vexa_meeting_api.outputs import recordings
from vexa_meeting_api.schedule import calendar_sync as calendar

log = logging.getLogger("meeting_api.entrypoint")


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
    """Delete the oldest signal tapes once they exceed the storage budget; a tape younger than
    `signal_tape_min_age` may still be being written and is left alone."""
    if parts.storage is None:
        return None
    s = parts.settings.loops

    async def one_pass() -> None:
        await recordings.sweep_signal_tapes(
            parts.storage, budget_bytes=s.signal_tape_budget_bytes, min_age_s=s.signal_tape_min_age)

    return one_pass
