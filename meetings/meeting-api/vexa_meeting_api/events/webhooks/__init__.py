"""webhooks — outbound webhook delivery (system + per-client) behind a WebhookSink port.

Front door (P6): import from here, never a deep module path.

Derived from the parent meeting-api's `webhook_delivery.py` / `webhook_url.py` /
`webhook_retry_worker.py` / `webhooks.py`, reimplemented clean. The wire shape is sealed
in `meetings/shared/contracts/webhook.v1`.

* ``build_envelope`` / ``sign_payload`` / ``build_headers`` / ``verify_signature`` —
  the envelope + HMAC-over-`ts.payload` scheme (and its verifier).
* ``validate_webhook_url`` / ``SSRFError`` — the SSRF URL-guard (localhost/link-local/
  private CIDRs + internal hostnames).
* ``is_event_enabled`` — the per-client event filter (subscribed events in user.data).
* ``WebhookSink`` — the port: build → SSRF-guard → filter → deliver → enqueue-on-failure.
* ``RetryQueue`` — the fakeredis-backed exponential-backoff retry queue.
* ``drain_retry_queue`` — the retry-worker sweep (the worker loop's one tick).
* ``SystemWebhookSink`` — one boot-frozen operator destination for terminal service facts
  (a named target also gets ``meeting.started`` and the pre-active ``meeting.status_change``
  (requested / joining / awaiting_admission), through the same allow-list).
* ``SystemWebhookFanout`` — several such destinations, each with its own secret and queues.
* ``WEBHOOK_API_VERSION`` / ``RETRY_QUEUE_KEY`` / ``BACKOFF_SCHEDULE`` — frozen constants.
"""
from vexa_meeting_api.events.webhooks.delivery import (
    WEBHOOK_API_VERSION,
    DeliveryResult,
    WebhookSink,
    build_envelope,
    build_headers,
    clean_meeting_data,
    is_event_enabled,
    sign_payload,
    verify_signature,
)
from vexa_meeting_api.events.webhooks.fakes import InMemoryDeliveryLedger
from vexa_meeting_api.events.webhooks.http_transport import pinned_transport
from vexa_meeting_api.events.webhooks.ledger import (
    DEFAULT_MAX_PER_USER,
    RedisDeliveryLedger,
    build_delivery_record,
)
from vexa_meeting_api.events.webhooks.retry import (
    BACKOFF_SCHEDULE,
    MAX_AGE_SECONDS,
    RETRY_QUEUE_KEY,
    RetryQueue,
    drain_retry_queue,
)
from vexa_meeting_api.events.webhooks.ssrf import SSRFError, validate_webhook_url
from vexa_meeting_api.events.webhooks.system.sink import (
    PRE_ACTIVE_STATUSES,
    STATUS_CHANGE_STATUSES,
    SYSTEM_DEAD_LETTER_KEY,
    SYSTEM_PROCESSING_KEY,
    SYSTEM_RETRY_QUEUE_KEY,
    SystemWebhookFanout,
    SystemWebhookSink,
    build_system_webhook_from_env,
    deliver_pre_active,
    drain_system_sends,
    track_send,
    minimal_terminal_envelope,
    run_system_drain_loop,
    system_queue_keys,
    system_target_sinks,
)

__all__ = [
    "WEBHOOK_API_VERSION",
    "DeliveryResult",
    "WebhookSink",
    "build_envelope",
    "build_headers",
    "clean_meeting_data",
    "is_event_enabled",
    "sign_payload",
    "verify_signature",
    "BACKOFF_SCHEDULE",
    "MAX_AGE_SECONDS",
    "RETRY_QUEUE_KEY",
    "RetryQueue",
    "drain_retry_queue",
    "pinned_transport",
    "DEFAULT_MAX_PER_USER",
    "InMemoryDeliveryLedger",
    "RedisDeliveryLedger",
    "build_delivery_record",
    "SSRFError",
    "validate_webhook_url",
    "SYSTEM_DEAD_LETTER_KEY",
    "SYSTEM_PROCESSING_KEY",
    "SYSTEM_RETRY_QUEUE_KEY",
    "SystemWebhookFanout",
    "SystemWebhookSink",
    "build_system_webhook_from_env",
    "system_queue_keys",
    "run_system_drain_loop",
    "minimal_terminal_envelope",
    "system_target_sinks",
    "PRE_ACTIVE_STATUSES",
    "STATUS_CHANGE_STATUSES",
    "deliver_pre_active",
    "drain_system_sends",
    "track_send",
]
