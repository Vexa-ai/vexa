"""The `meeting.status_change` envelope, and the typed event some transitions also send (webhook.v1).

Every envelope is checked against the webhook.v1 schema before it leaves this file.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import jsonschema
from referencing import Registry, Resource

from vexa_meeting_api.doors.outbound.stored_text import safe_text
from vexa_meeting_api.bots.lifecycle.sink import StatusChange
from vexa_meeting_api.bots.lifecycle.status import BotStatus

WEBHOOK_API_VERSION = "2026-03-01"
#: The status a meeting row is made in. The state machine starts after it.
REQUESTED_STATUS = "requested"

#: The typed event a move also sends, beside its `meeting.status_change`.
TYPED_EVENT_BY_STATUS: Dict[BotStatus, str] = {
    BotStatus.ACTIVE: "meeting.started",
    BotStatus.COMPLETED: "meeting.completed",
    BotStatus.FAILED: "bot.failed",
    BotStatus.AWAITING_ADMISSION: "bot.waiting_for_admission",
}
#: The meeting's own leave time that bounds a wait in the waiting room, in milliseconds.
WAIT_LIMIT_KEY = "max_wait_for_admission"


def _load_webhook_schema() -> dict:
    rel = Path("meetings") / "shared" / "contracts" / "webhook.v1" / "webhook.schema.json"
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"sealed contract not found by path: {rel}")


_SCHEMA = _load_webhook_schema()
_REGISTRY = Registry().with_resource(_SCHEMA["$id"], Resource.from_contents(_SCHEMA))


def _conforms(obj: Dict[str, Any], shape: str) -> None:
    jsonschema.Draft202012Validator(
        {"$ref": f"{_SCHEMA['$id']}#/$defs/{shape}"}, registry=_REGISTRY
    ).validate(obj)


def derive_event_id(connection_id: Any, event_type: str, new_status: Any) -> str:
    """The stable id of one logical event: a hash of session, event type and new status.

    Delivery is at-least-once; every resend of the same event must carry the same id so a
    receiver can drop the repeat.
    """
    key = f"{connection_id}|{event_type}|{new_status}"
    return "evt_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


def _new_status_value(change: StatusChange) -> Any:
    return change.new_status.value if change.new_status is not None else None


def build_status_change_envelope(
    change: StatusChange,
    *,
    meeting: Optional[Dict[str, Any]] = None,
    event_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """`meeting.status_change` for one move of the state machine.

    Without `meeting`, a minimal block is built from the record, so no database is needed.
    """
    if meeting is None:
        meeting = _minimal_meeting_projection(change)
    envelope = {
        "event_id": event_id
        or derive_event_id(change.record.connection_id, "meeting.status_change", _new_status_value(change)),
        "event_type": "meeting.status_change",
        "api_version": WEBHOOK_API_VERSION,
        "created_at": created_at
        or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "data": {
            "meeting": meeting,
            "status_change": change.to_webhook_payload(),
        },
    }
    _conforms(envelope, "Envelope")
    return envelope


def build_requested_envelope(
    meeting: Dict[str, Any],
    *,
    connection_id: Any,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """`meeting.status_change` -> requested, for the operator's system targets only.

    The state machine never moves into `requested`: a meeting is created in it, so the spawn
    route builds this one.
    """
    ts = created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    envelope = {
        "event_id": derive_event_id(connection_id, "meeting.status_change", REQUESTED_STATUS),
        "event_type": "meeting.status_change",
        "api_version": WEBHOOK_API_VERSION,
        "created_at": ts,
        "data": {
            "meeting": _shown(meeting),
            "status_change": {
                "old_status": None,
                "new_status": REQUESTED_STATUS,
                "reason": None,
                "transition_source": "creation",
            },
        },
    }
    _conforms(envelope, "Envelope")
    return envelope


def build_system_status_envelope(
    meeting: Dict[str, Any],
    *,
    connection_id: Any,
    new_status: str,
    old_status: Optional[str],
    transition_source: str,
    created_at: Optional[str] = None,
) -> Dict[str, Any]:
    """`meeting.status_change` for a status written outside the state machine, for system targets only."""
    ts = created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    envelope = {
        "event_id": derive_event_id(connection_id, "meeting.status_change", new_status),
        "event_type": "meeting.status_change",
        "api_version": WEBHOOK_API_VERSION,
        "created_at": ts,
        "data": {
            "meeting": {**_shown(meeting), "status": new_status},
            "status_change": {
                "old_status": old_status,
                "new_status": new_status,
                "reason": None,
                "transition_source": transition_source,
            },
        },
    }
    _conforms(envelope, "Envelope")
    return envelope


def _shown(meeting: Dict[str, Any]) -> Dict[str, Any]:
    """The meeting with its stored data cleaned: no secret, passcode or bookkeeping leaves with a row."""
    from vexa_meeting_api.events.webhooks import clean_meeting_data  # noqa: PLC0415  webhooks imports this folder

    data = meeting.get("data")
    return {**meeting, "data": clean_meeting_data(data)} if isinstance(data, dict) else meeting


def _minimal_meeting_projection(change: StatusChange) -> Dict[str, Any]:
    """`{connection_id, status, completion_reason, failure_stage, data}` from the record, its
    data cleaned exactly as a delivered payload's is."""
    from vexa_meeting_api.events.webhooks import clean_meeting_data  # noqa: PLC0415  webhooks imports this folder

    rec = change.record
    return {
        "connection_id": rec.connection_id,
        "status": rec.status.value if rec.status is not None else None,
        "completion_reason": (
            rec.completion_reason.value if rec.completion_reason is not None else None
        ),
        "failure_stage": (
            rec.failure_stage.value if rec.failure_stage is not None else None
        ),
        "data": clean_meeting_data(rec.data),
    }


def typed_event_type(change: StatusChange) -> Optional[str]:
    """The typed event this move also sends, or None for a status in between."""
    return TYPED_EVENT_BY_STATUS.get(change.new_status)


def _typed_event_id(change: StatusChange, event_type: str) -> str:
    """One id per logical event. A wait in the waiting room is told once: its id names which wait of the
    session it is, so a resend repeats it and a second wait after the bot asked for help is a new one."""
    if event_type != "bot.waiting_for_admission":
        return derive_event_id(change.record.connection_id, event_type, _new_status_value(change))
    waits = sum(1 for entry in change.record.status_transition
                if entry.get("to") == BotStatus.AWAITING_ADMISSION.value)
    return derive_event_id(change.record.connection_id, event_type,
                           f"{BotStatus.AWAITING_ADMISSION.value}#{max(waits, 1)}")


def _waiting(change: StatusChange, row_data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """`{since, until}`: when the bot reached the waiting room, and the latest it waits there when the meeting
    states its waiting limit; `until` is null otherwise."""
    trail = change.record.status_transition
    since = trail[-1].get("timestamp") if trail and trail[-1].get("to") == change.new_status.value else None
    if not isinstance(since, str):
        since = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"since": since, "until": _wait_ends(since, row_data)}


def _wait_ends(since: str, row_data: Optional[Dict[str, Any]]) -> Optional[str]:
    leave = (row_data or {}).get("leave_times")
    limit_ms = leave.get(WAIT_LIMIT_KEY) if isinstance(leave, dict) else None
    if isinstance(limit_ms, bool) or not isinstance(limit_ms, int) or limit_ms <= 0:
        return None
    try:
        start = datetime.fromisoformat(since.replace("Z", "+00:00"))
    except ValueError:
        return None
    if start.tzinfo is None:
        return None
    end = (start + timedelta(milliseconds=limit_ms)).astimezone(timezone.utc)
    return end.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_typed_envelope(
    change: StatusChange,
    *,
    meeting: Optional[Dict[str, Any]] = None,
    row_data: Optional[Dict[str, Any]] = None,
    event_id: Optional[str] = None,
    created_at: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """`meeting.started`, `meeting.completed`, `bot.failed` or `bot.waiting_for_admission` for the move; None
    when it has none.

    `meeting.completed` carries the meeting alone; the others also carry the move, and
    `bot.waiting_for_admission` also `waiting`, read with `row_data`, the meeting row's stored data.
    """
    event_type = typed_event_type(change)
    if event_type is None:
        return None
    if meeting is None:
        meeting = _minimal_meeting_projection(change)
    ts = created_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    data: Dict[str, Any] = {"meeting": meeting}
    if event_type != "meeting.completed":
        data["status_change"] = {
            "from": change.old_status.value if change.old_status is not None else None,
            "to": change.new_status.value,
            "reason": safe_text(change.reason),
            "timestamp": ts,
            "transition_source": change.transition_source.value,
        }
    if event_type == "bot.waiting_for_admission":
        data["waiting"] = _waiting(change, row_data)
        _conforms(data["waiting"], "Waiting")
    envelope = {
        "event_id": event_id or _typed_event_id(change, event_type),
        "event_type": event_type,
        "api_version": WEBHOOK_API_VERSION,
        "created_at": ts,
        "data": data,
    }
    _conforms(envelope, "Envelope")
    return envelope
