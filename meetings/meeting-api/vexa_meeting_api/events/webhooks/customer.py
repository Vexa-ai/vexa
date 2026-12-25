"""An event to the endpoint a meeting carries: sent, logged, and written to its owner's delivery history."""
from __future__ import annotations

from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

from vexa_meeting_api.events.webhooks.ledger import build_delivery_record
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.sharing import access_list as share_access


async def deliver_to_customer(sink: Any, ledger: Any, row: Optional[dict], envelopes: Iterable[Optional[dict]], *,
                              span: str) -> None:
    """Send each envelope to the address the meeting carries, signed with its secret and filtered by the
    events it asked for. A failure is logged, never raised."""
    if sink is None or row is None:
        return
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    url = data.get("webhook_url")
    if not url or share_access.deleted(data):
        # A deleted meeting's row keeps its address but not the key its webhooks are signed with.
        return
    for envelope in envelopes:
        if envelope is None:
            continue
        try:
            result = await sink.deliver(
                url, envelope, data.get("webhook_secret"),
                events_config=data.get("webhook_events"), label=f"meeting:{row.get('id')}")
            await _tell_outcome(ledger, row, envelope, webhook_target_host(url), result, span)
        except Exception as e:  # noqa: BLE001
            _warn("webhook_deliver_failed", span, e)


async def _tell_outcome(ledger: Any, row: dict, envelope: dict, host: str, result: Any, span: str) -> None:
    """Log each outcome, and write it to the ledger the customer reads: a webhook that was not sent must be
    tellable from one that arrived."""
    log_event("webhook_delivery", audience="system", level=delivery_level(result), span=span, meeting_id=row.get("id"),
              fields={"outcome": result.status, "event_type": envelope.get("event_type"), "target_host": host,
                      "status_code": result.status_code, "error": result.error})
    if ledger is None:
        return
    try:
        await ledger.record(row.get("user_id"), build_delivery_record(
            event_type=envelope.get("event_type"), event_id=envelope.get("event_id"), target_host=host,
            outcome=result.status, status_code=result.status_code, meeting_id=row.get("id")))
    except Exception as e:  # noqa: BLE001
        _warn("webhook_ledger_failed", span, e)


def webhook_target_host(url: str) -> str:
    """The host of a customer's webhook address, the only part that is logged: the path or query can carry a
    token."""
    try:
        return urlsplit(url).hostname or "?"
    except Exception:  # noqa: BLE001
        return "?"


def delivery_level(result: Any) -> str:
    return "info" if result.status == "delivered" else "warning"


def _warn(event: str, span: str, error: Exception) -> None:
    log_event(event, audience="system", level="warning", span=span, fields={"error": str(error)})
