"""The retry loop of one operator's target, on its own clock."""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookSink


async def run_system_drain_loop(
    sink: SystemWebhookSink,
    *,
    interval: float,
    guard: Optional[Callable[[str, Callable[[], Awaitable[Any]]], Awaitable[Any]]] = None,
    on_error: Optional[Callable[[SystemWebhookSink], None]] = None,
) -> None:
    """Drain this target's queue forever, every `interval` seconds.

    One loop per target: a dead endpoint costs a full timeout per due entry, and that must not
    delay another target or the customer queue. `guard` runs the sweep on one replica only, under
    the name `system-webhook-drain:{sink.name}`. A failed sweep calls `on_error` and the loop goes on.
    """
    while True:
        try:
            if guard is None:
                await sink.drain()
            else:
                await guard(f"system-webhook-drain:{sink.name}", sink.drain)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — one failed sweep never ends the loop
            if on_error is not None:
                on_error(sink)
        await asyncio.sleep(interval)
