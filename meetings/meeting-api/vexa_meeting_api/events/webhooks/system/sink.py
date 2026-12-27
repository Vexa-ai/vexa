"""Signed delivery to the operator's targets: one, or several that never wait for each other."""
from __future__ import annotations

import asyncio
from typing import Any, Optional

from vexa_meeting_api.events.webhooks.errors import SystemTargetInvalid
from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_meeting_api.events.webhooks.retry_queue import BACKOFF_SCHEDULE, DAY_LONG_SCHEDULE, RetryQueue
from vexa_meeting_api.events.webhooks.retry_worker import drain_retry_queue
from vexa_meeting_api.events.webhooks.sink import DeliveryResult, send_or_queue
from vexa_meeting_api.events.webhooks.system.envelope import minimal_terminal_envelope
from vexa_meeting_api.events.webhooks.system.events import (
    DEFAULT_TARGET_EVENTS,
    NAMED_TARGET_EVENTS,
    STATUS_CHANGE_STATUSES,
    meeting_status,
)
from vexa_meeting_api.events.webhooks.system.targets import (
    DEFAULT_TARGET_NAME,
    checked_target,
    system_queue_keys,
)


#: Refusals that say something of the operator's service and nothing of the event: its secret is being changed, or
#: it is being replaced and its route is not there yet. They pass, so the event is sent again.
PASSING_REFUSALS = frozenset({401, 403, 404, 408, 425})


class SystemWebhookSink:
    """One target. The default target gets the full body; a named target always gets the allow-listed one."""

    configured = True

    def __init__(
        self,
        *,
        url: str,
        secret: str,
        transport: Transport,
        redis: Any = None,
        allow_private_http: bool = False,
        name: str = DEFAULT_TARGET_NAME,
    ):
        target = checked_target(name=name, url=url, secret=secret, allow_private_http=allow_private_http)
        self.name, self.url, self.secret = target.name, target.url, target.secret
        self.transport = transport
        self.full_body = name == DEFAULT_TARGET_NAME
        self.event_types = DEFAULT_TARGET_EVENTS if self.full_body else NAMED_TARGET_EVENTS
        self.retry_key, self.processing_key, self.dead_letter_key = system_queue_keys(name)
        self.queue = RetryQueue(redis, key=self.retry_key) if redis is not None else None
        self._redis = redis

    def takes(self, envelope: dict) -> bool:
        """Is this event for this target; a `meeting.status_change` only for a status in `STATUS_CHANGE_STATUSES`."""
        event_type = envelope.get("event_type")
        if event_type not in self.event_types:
            return False
        if event_type == "meeting.status_change":
            return meeting_status(envelope) in STATUS_CHANGE_STATUSES
        return True

    async def deliver(self, envelope: dict, *, label: str = "") -> DeliveryResult:
        """`suppressed` when the target does not take it; otherwise send, and queue on a retryable failure."""
        if not self.takes(envelope):
            return DeliveryResult(status="suppressed")
        return await send_or_queue(
            transport=self.transport, queue=self.queue, url=self.url,
            envelope=self._body(envelope),  # the queue never holds more than the target may receive
            webhook_secret=self.secret, label=label, metadata={"scope": "operator-system"},
            passing=PASSING_REFUSALS,
        )

    async def retry_depth(self) -> int:
        """Deliveries waiting for this target; 0 without Redis."""
        return 0 if self.queue is None else await self.queue.depth()

    async def drain(self, *, now: Optional[float] = None) -> int:
        """One sweep of this target's own queue. The default target is told only that a meeting ended, once, so
        that event is tried through the day it may live; the others keep the common schedule."""
        if self._redis is None:
            return 0
        return await drain_retry_queue(
            self._redis, self.transport, now=now,
            entry_filter=self._as_configured, passing=PASSING_REFUSALS,
            schedule=DAY_LONG_SCHEDULE if self.full_body else BACKOFF_SCHEDULE,
            key=self.retry_key, processing_key=self.processing_key, dead_letter_key=self.dead_letter_key,
        )

    def _as_configured(self, entry: dict) -> dict:
        """A stored entry with this target's address and secret of today, which may have changed since it was
        queued, and with the body the target may receive."""
        return {**entry, "url": self.url, "webhook_secret": self.secret, "payload": self._body(entry.get("payload") or {})}

    def _body(self, envelope: dict) -> dict:
        return envelope if self.full_body else minimal_terminal_envelope(envelope)


class SystemWebhookFanout:
    """Several targets behind the same interface, sent to and drained concurrently.

    A target that raises, times out or queues changes nothing for another.
    """

    configured = True

    def __init__(self, sinks: list[SystemWebhookSink]):
        """At least one sink; names unique, else `SystemTargetInvalid`."""
        if not sinks:
            raise SystemTargetInvalid("system webhook fanout needs at least one target")
        names = [sink.name for sink in sinks]
        if len(set(names)) != len(names):
            raise SystemTargetInvalid("system webhook target names must be unique")
        self.sinks = tuple(sinks)
        self.event_types = frozenset().union(*(sink.event_types for sink in sinks))

    def takes(self, envelope: dict) -> bool:
        """Does any target take it."""
        return any(sink.takes(envelope) for sink in self.sinks)

    async def deliver(self, envelope: dict, *, label: str = "") -> list[tuple[str, DeliveryResult]]:
        """One `(target name, result)` per target; a target's exception becomes its own `failed` result."""
        return list(await asyncio.gather(*(self._deliver_one(sink, envelope, label) for sink in self.sinks)))

    async def _deliver_one(
        self,
        sink: SystemWebhookSink,
        envelope: dict,
        label: str,
    ) -> tuple[str, DeliveryResult]:
        try:
            return sink.name, await sink.deliver(envelope, label=label)
        except Exception as exc:  # noqa: BLE001 — contain one target's fault
            return sink.name, DeliveryResult(
                status="failed",
                error=type(exc).__name__,
            )

    async def retry_depth(self) -> int:
        """Deliveries waiting across all targets."""
        return sum(await asyncio.gather(*(sink.retry_depth() for sink in self.sinks)))

    async def drain(self, *, now: Optional[float] = None) -> int:
        """Drain every target; after all have run, the first failure is raised so the loop logs it."""
        results = await asyncio.gather(*(sink.drain(now=now) for sink in self.sinks), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
        return sum(results)


def system_target_sinks(
    sink: SystemWebhookSink | SystemWebhookFanout | None,
) -> list[SystemWebhookSink]:
    """The individual targets behind a configured sink; empty when none is configured."""
    if sink is None:
        return []
    return list(sink.sinks) if isinstance(sink, SystemWebhookFanout) else [sink]
