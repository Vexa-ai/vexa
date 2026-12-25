"""Tell everyone who follows a meeting that its status moved: the events API, the operator's targets, the
customer's webhook, live subscribers, and whoever reads the meeting's transcript stream.

Each is best-effort: a recipient that is slow or down never fails the bot's callback.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit

from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.sink import StatusChange
from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope, build_typed_envelope
from vexa_meeting_api.events import bus
from vexa_meeting_api.events.webhooks import (
    build_delivery_record,
    clean_meeting_data,
    deliver_pre_active,
    track_send,
)
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.sharing import access_list as share_access

SPAN = "lifecycle.callback"
#: The events a system sink takes when it names none.
TERMINAL_EVENTS = ("meeting.completed", "bot.failed")


async def announce(parts: CallbackParts, change: StatusChange, status_change: dict, row: Optional[dict]) -> None:
    """Send one real move to every recipient. `row` is None when no row has the session or the store refused
    the write: then only the operator's targets hear of it. A move whose store could not be reached is not sent
    here: the sender sends it again, and it is sent once it is stored."""
    row_data = row.get("data") if row is not None and isinstance(row.get("data"), dict) else None
    typed = build_typed_envelope(change, meeting=meeting_projection(row) if row is not None else None,
                                 row_data=row_data)
    if typed is not None:
        parts.recent.typed.append(typed)
    await _publish_to_events_api(typed, row)

    # Beside the customer's webhook, not before it: a dead operator target must not delay the customer.
    operator_send = asyncio.ensure_future(_deliver_to_operator(parts, change, typed, row))
    _start_operator_status_send(parts, change, row)
    await _deliver_to_customer(parts, (status_change, typed), row)
    if typed is not None and typed.get("event_type") == "meeting.started":
        # Not the last word on the meeting: the bot's answer and the live status do not wait for it.
        _hold(parts, operator_send)
    else:
        # Waited for: the bot does not send its end again, so a crash here must not lose it.
        await operator_send

    if parts.live is not None and row is not None and row.get("id") is not None:
        await _publish_live_status(parts.live, change, row)
        await _mark_transcript_stream(parts.live, change, row)


def meeting_projection(row: dict) -> dict:
    """The meeting block of the typed webhooks: the row's public columns, the reason, stage and provenance
    lifted out of `data`, and `data` without its internal keys."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return {
        "id": row.get("id"),
        "user_id": row.get("user_id"),
        "platform": row.get("platform"),
        "native_meeting_id": row.get("native_meeting_id"),
        "constructed_meeting_url": row.get("constructed_meeting_url"),
        "status": row.get("status"),
        "completion_reason": data.get("completion_reason"),
        "failure_stage": data.get("failure_stage"),
        "service_provenance": data.get("service_provenance"),
        "start_time": _iso(row.get("start_time")),
        "end_time": _iso(row.get("end_time")),
        "data": clean_meeting_data(data),
        "created_at": _iso(row.get("created_at")),
        "updated_at": _iso(row.get("updated_at")),
    }


async def _publish_to_events_api(typed: Optional[dict], row: Optional[dict]) -> None:
    """Hand the start and the completion to the events API for the meeting's owner.

    The event ids are the ones a calendar meeting's own flow uses, so whichever arrives second is dropped
    there. A publish that fails is dropped here, with a warning where an events API is configured: no meeting
    depends on it.
    """
    meeting = (typed.get("data") or {}).get("meeting") if typed is not None and row is not None else None
    if not isinstance(meeting, dict) or meeting.get("user_id") is None:
        return
    who = (meeting.get("id"), meeting.get("native_meeting_id"), meeting.get("platform"), meeting["user_id"])
    event_type = typed.get("event_type")
    try:
        if event_type == "meeting.started":
            landed = await bus.publish_meeting_started(*who)
        elif event_type == "meeting.completed":
            landed = await bus.publish_meeting_completed(*who, meeting.get("completion_reason"))
        else:
            return
    except Exception:  # noqa: BLE001
        landed = False
    if not landed and bus.events_api_configured():
        log_event("events_api_publish_failed", audience="system", level="warning", span=SPAN,
                  meeting_id=str(meeting.get("id")), fields={"event_type": event_type})


async def _deliver_to_operator(parts: CallbackParts, change: StatusChange, typed: Optional[dict],
                               row: Optional[dict]) -> None:
    """Send the typed event to the operator's targets that take it. A send that fails for a while waits in
    that target's own retry queue; it never goes to a customer's address."""
    sink = parts.operator_webhooks
    if sink is None or typed is None or typed.get("event_type") not in getattr(sink, "event_types", TERMINAL_EVENTS):
        return
    meeting_id = row.get("id") if row is not None else None
    label = f"meeting:{meeting_id}" if row is not None else f"session:{change.record.connection_id}"
    try:
        outcome = await sink.deliver(typed, label=label)
        named = outcome if isinstance(outcome, list) else [(getattr(sink, "name", "default"), outcome)]
        for target, result in named:
            if result is None or result.status == "suppressed":
                continue    # this target does not take the event: nothing was sent
            log_event("system_webhook_delivery", audience="system", level=_level(result), span=SPAN,
                      meeting_id=meeting_id,
                      fields={"outcome": result.status, "event_type": typed.get("event_type"),
                              "status_code": result.status_code, "target": target})
    except Exception as e:  # noqa: BLE001
        _operator_failed(e, meeting_id)


def _start_operator_status_send(parts: CallbackParts, change: StatusChange, row: Optional[dict]) -> None:
    """Every status, to the operator's targets that take `meeting.status_change`, with the row's meeting block.

    An envelope apart from the customer's, with the same event id. Started and held, never waited for.
    """
    sink = parts.operator_webhooks
    if sink is None or row is None or not hasattr(sink, "takes"):
        return
    try:
        envelope = build_status_change_envelope(change, meeting=meeting_projection(row))
        if sink.takes(envelope):
            _hold(parts, asyncio.ensure_future(deliver_pre_active(
                sink, envelope, label=f"meeting:{row.get('id')}", meeting_id=row.get("id"), span=SPAN)))
    except Exception as e:  # noqa: BLE001
        _operator_failed(e, row.get("id"))


def _operator_failed(error: Exception, meeting_id: Any) -> None:
    log_event("system_webhook_delivery_failed", audience="system", level="warning", span=SPAN,
              meeting_id=meeting_id, fields={"error_type": type(error).__name__})


def _hold(parts: CallbackParts, send: "asyncio.Future") -> None:
    """Keep a send nothing waits for until it is done, and let the shutdown wait for it."""
    parts.sends_in_flight.add(send)
    send.add_done_callback(parts.sends_in_flight.discard)
    track_send(send)


async def _deliver_to_customer(parts: CallbackParts, envelopes: tuple, row: Optional[dict]) -> None:
    """Send each envelope to the address the meeting carries, signed with its secret and filtered by the
    events it asked for."""
    if parts.webhooks is None or row is None:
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
            result = await parts.webhooks.deliver(
                url, envelope, data.get("webhook_secret"),
                events_config=data.get("webhook_events"), label=f"meeting:{row.get('id')}")
            await _tell_outcome(parts, row, envelope, webhook_target_host(url), result)
        except Exception as e:  # noqa: BLE001
            _warn("webhook_deliver_failed", error=str(e))


async def _tell_outcome(parts: CallbackParts, row: dict, envelope: dict, host: str, result: Any) -> None:
    """Log each outcome, and write it to the ledger the customer reads: a webhook that was not sent must be
    tellable from one that arrived."""
    log_event("webhook_delivery", audience="system", level=_level(result), span=SPAN, meeting_id=row.get("id"),
              fields={"outcome": result.status, "event_type": envelope.get("event_type"), "target_host": host,
                      "status_code": result.status_code, "error": result.error})
    if parts.delivery_ledger is None:
        return
    try:
        await parts.delivery_ledger.record(row.get("user_id"), build_delivery_record(
            event_type=envelope.get("event_type"), event_id=envelope.get("event_id"), target_host=host,
            outcome=result.status, status_code=result.status_code, meeting_id=row.get("id")))
    except Exception as e:  # noqa: BLE001
        _warn("webhook_ledger_failed", error=str(e))


def webhook_target_host(url: str) -> str:
    """The host of a customer's webhook address, the only part that is logged: the path or query can carry a
    token."""
    try:
        return urlsplit(url).hostname or "?"
    except Exception:  # noqa: BLE001
        return "?"


async def _publish_live_status(live: Any, change: StatusChange, row: dict) -> None:
    """A frame on the meeting's channel, and a short one on the owner's and, for a meeting shared into a
    workspace, on the workspace's, which every member listens on. The status is the raw one: a client
    translates it on its side."""
    status, now = change.record.status.value, datetime.now(timezone.utc).isoformat()
    meeting_id, user_id = row["id"], row.get("user_id")
    frame = {
        "type": "meeting.status",
        "meeting": {"id": meeting_id, "platform": row.get("platform"), "native_id": row.get("native_meeting_id")},
        "payload": {"status": status},
        "user_id": user_id,
        "ts": now,
    }
    try:
        await live.publish(f"bm:meeting:{meeting_id}:status", json.dumps(frame))
    except Exception as e:  # noqa: BLE001
        _warn("ws_status_publish_failed", error=str(e))
    if user_id is None:
        return
    short = {"type": "meeting.status", "meeting_id": meeting_id, "native": row.get("native_meeting_id"),
             "status": status, "when": now}
    workspace_id = (row.get("data") or {}).get("workspace_id")
    for channel in (f"u:{user_id}:meetings", *([f"w:{workspace_id}:meetings"] if workspace_id else ())):
        try:
            await live.publish(channel, json.dumps(short))
        except Exception as e:  # noqa: BLE001
            _warn("user_meeting_status_publish_failed", error=str(e), channel=channel)


async def _mark_transcript_stream(live: Any, change: StatusChange, row: dict) -> None:
    """`session_start` on `active` and `session_end` on an end, onto the meeting's own stream (by row id: a
    platform's meeting id is not unique across users).

    The end lets the stream's reader stop at once, also when the bot could not write it. The start tells a
    reader that an earlier run's end, still in the stream, is not this run's.
    """
    status = change.record.status.value
    if not hasattr(live, "xadd") or not (change.record.is_terminal or status == "active"):
        return
    ended = change.record.is_terminal
    meeting_id = row["id"]
    native = row.get("native_meeting_id") or change.record.connection_id
    try:
        await live.xadd(f"tc:meeting:{meeting_id}", {
            "type": "session_end" if ended else "session_start", "session_uid": str(native or meeting_id)})
        if ended:
            log_event("meeting_copilot_reap_signalled", audience="system", span=SPAN,
                      meeting_id=change.record.connection_id,
                      fields={"meeting_row_id": meeting_id, "native": native, "meeting_status": status})
    except Exception as e:  # noqa: BLE001
        _warn("meeting_copilot_reap_failed" if ended else "meeting_session_start_marker_failed",
              meeting_row_id=meeting_id, error=str(e))


def _iso(value: Any) -> Any:
    return value.isoformat() if hasattr(value, "isoformat") else value


def _level(result: Any) -> str:
    return "info" if result.status == "delivered" else "warning"


def _warn(event: str, **fields: Any) -> None:
    log_event(event, audience="system", level="warning", span=SPAN, fields=fields)
