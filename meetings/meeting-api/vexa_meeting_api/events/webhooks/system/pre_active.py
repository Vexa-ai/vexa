"""Tell the operator's targets a meeting moved before it went live, without the bot's path waiting."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.events.webhooks.system.events import meeting_status
from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
from vexa_meeting_api.events.webhooks.system.targets import DEFAULT_TARGET_NAME
from vexa_meeting_api.machinery.infra.logs import log_event


async def deliver_pre_active(
    sink: "SystemWebhookSink | SystemWebhookFanout",
    envelope: dict,
    *,
    label: str,
    meeting_id: Any,
    span: str,
) -> None:
    """Send one `meeting.status_change` and log each target's outcome. Never raises.

    Run as its own task (see `track_send`). Logs `system_webhook_delivery` per target that took
    the event, `system_webhook_delivery_failed` when the send itself broke.
    """
    try:
        outcome = await sink.deliver(envelope, label=label)
        results = (
            outcome if isinstance(outcome, list)
            else [(getattr(sink, "name", DEFAULT_TARGET_NAME), outcome)]
        )
        for target_name, result in results:
            if result is None or result.status == "suppressed":
                continue
            log_event(
                "system_webhook_delivery",
                audience="system",
                level="info" if result.status == "delivered" else "warning",
                span=span,
                meeting_id=meeting_id,
                fields={
                    "outcome": result.status,
                    "event_type": envelope.get("event_type"),
                    "meeting_status": meeting_status(envelope),
                    "status_code": result.status_code,
                    "target": target_name,
                },
            )
    except Exception as e:  # noqa: BLE001 — a pre-active fact never fails the bot's path
        log_event(
            "system_webhook_delivery_failed",
            audience="system",
            level="warning",
            span=span,
            meeting_id=meeting_id,
            fields={"error_type": type(e).__name__},
        )
