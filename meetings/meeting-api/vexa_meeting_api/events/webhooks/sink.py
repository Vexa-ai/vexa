"""Delivery to a customer's endpoint: is the event subscribed, is the URL allowed, send, queue on failure."""
from __future__ import annotations

from dataclasses import dataclass
from typing import AbstractSet, Any, Callable, Dict, Optional

from vexa_meeting_api.events.webhooks.attempt import Attempt, Outcome, post_signed
from vexa_meeting_api.events.webhooks.ports import Transport
from vexa_meeting_api.events.webhooks.retry_queue import RetryQueue
from vexa_shared.outbound_url import HostUnresolvedError, SSRFError, validate_url_async

# What a subscriber with no filter configured receives.
DEFAULT_ENABLED_EVENTS = frozenset({"meeting.completed"})
#: What it receives as well where the deployment tells every subscriber that a bot waits to be let in.
WAITING_EVENT = "bot.waiting_for_admission"


@dataclass(frozen=True)
class DeliveryResult:
    status: str  # "delivered" | "queued" | "suppressed" | "blocked" | "failed"
    status_code: Optional[int] = None
    queued: bool = False
    error: Optional[str] = None


class WebhookSink:
    """`scope="per-client"` applies the subscriber's event filter; `scope="system"` sends what it is given.
    `default_events`: what a subscriber gets that chose no events at all."""

    def __init__(self, transport: Transport, queue: Optional[RetryQueue] = None, resolver: Callable | None = None,
                 default_events: AbstractSet[str] = DEFAULT_ENABLED_EVENTS):
        self.transport = transport
        self.queue = queue
        self.default_events = default_events
        self._resolver = resolver

    async def deliver(
        self,
        url: str,
        envelope: Dict[str, Any],
        webhook_secret: Optional[str] = None,
        *,
        scope: str = "per-client",
        events_config: Optional[Dict[str, Any]] = None,
        label: str = "",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> DeliveryResult:
        if scope == "per-client" and not is_event_enabled(
                events_config, envelope.get("event_type", ""), self.default_events):
            return DeliveryResult(status="suppressed")
        try:
            url = (await validate_url_async(url, self._resolver, what="Webhook URL")).url
        except HostUnresolvedError as unresolved:
            # A lookup can fail for a moment. The retry resolves and checks the host again before it dials.
            attempt = Attempt(Outcome.RETRYABLE, exception_text=str(unresolved))
            return await _queue_or_fail(self.queue, attempt, url.strip(), envelope, webhook_secret, label, metadata)
        except SSRFError as refused:
            return DeliveryResult(status="blocked", error=str(refused))
        return await send_or_queue(
            transport=self.transport, queue=self.queue, url=url, envelope=envelope,
            webhook_secret=webhook_secret, label=label, metadata=metadata,
        )


def is_event_enabled(events_config: Optional[Dict[str, Any]], event_type: str,
                     defaults: AbstractSet[str] = DEFAULT_ENABLED_EVENTS) -> bool:
    """The subscriber's `{event_type: bool}` map decides; an event it does not name falls back to the built-in default set.
    `defaults` is for a subscriber without a map: one that picked its events gets no other because a deployment adds it."""
    if not events_config or not isinstance(events_config, dict):
        return event_type in defaults
    enabled = events_config.get(event_type)
    if enabled is not None:
        return bool(enabled)
    return event_type in DEFAULT_ENABLED_EVENTS


async def send_or_queue(
    *,
    transport: Transport,
    queue: Optional[RetryQueue],
    url: str,
    envelope: Dict[str, Any],
    webhook_secret: Optional[str],
    label: str,
    metadata: Optional[Dict[str, Any]],
    passing: AbstractSet[int] = frozenset(),
) -> DeliveryResult:
    """Send to a destination the caller has already allowed; a retryable failure goes to `queue`, and so does a
    refusal whose status is in `passing`.

    Shared by the customer sink and the operator's system sink: which destinations are allowed
    differs, the wire and the retry payload do not.
    """
    attempt = await post_signed(transport, url, envelope, webhook_secret, passing=passing)
    if attempt.outcome is Outcome.DELIVERED:
        return DeliveryResult(status="delivered", status_code=attempt.status_code)
    if attempt.outcome is Outcome.REFUSED:
        return DeliveryResult(status="failed", status_code=attempt.status_code, error=attempt.error)
    return await _queue_or_fail(queue, attempt, url, envelope, webhook_secret, label, metadata)


async def _queue_or_fail(
    queue: Optional[RetryQueue], attempt: Attempt, url: str, envelope: Dict[str, Any],
    webhook_secret: Optional[str], label: str, metadata: Optional[Dict[str, Any]],
) -> DeliveryResult:
    """`queued` when there is a queue to hold it, otherwise `failed`."""
    if queue is None:
        return DeliveryResult(status="failed", status_code=attempt.status_code, error=attempt.exception_text)
    await queue.enqueue(url=url, envelope=envelope, webhook_secret=webhook_secret, label=label, metadata=metadata)
    return DeliveryResult(status="queued", status_code=attempt.status_code, queued=True, error=attempt.exception_text)
