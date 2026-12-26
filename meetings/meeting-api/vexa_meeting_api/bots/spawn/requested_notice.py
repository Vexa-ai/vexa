"""Tell the operator's system webhook targets that a bot was requested, or that the request waits."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

_FIELDS = ("id", "user_id", "platform", "native_meeting_id", "status", "start_time", "end_time", "created_at", "data")


class RequestedNotice:
    """Sends ``meeting.status_change`` for a new meeting on a task of its own.

    The answer to the caller never waits for it and no fault here reaches them: the bot is already
    started. The envelope carries the time the row was created, so it is never newer than the bot's own
    ``joining``, and a receiver that keeps the newest status never steps back.
    """

    def __init__(self, system_webhook_sink: Any) -> None:
        self._sink = system_webhook_sink if hasattr(system_webhook_sink, "takes") else None
        self._in_flight: set = set()       # held only so the tasks are not collected before they finish

    def requested(self, meeting: dict) -> None:
        """Only for a row that is still ``requested``."""
        if self._sink is None:
            return
        try:
            if not isinstance(meeting, dict) or meeting.get("status") != "requested":
                return
            from vexa_meeting_api.bots.lifecycle.status_webhook import build_requested_envelope

            sessions = (meeting.get("data") or {}).get("sessions") or []
            self._send(meeting, build_requested_envelope(
                {key: meeting.get(key) for key in _FIELDS},
                connection_id=sessions[-1] if sessions else f"meeting:{meeting.get('id')}",
                created_at=_created_at(meeting),
            ))
        except Exception as e:  # noqa: BLE001 — the bot is started; announcing it is best-effort
            logging.getLogger(__name__).warning("system webhook requested not sent: %s", type(e).__name__)

    def queued(self, meeting: dict) -> None:
        """For a request that waits in the admission queue."""
        if self._sink is None:
            return
        try:
            from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope

            self._send(meeting, build_system_status_envelope(
                {key: meeting.get(key) for key in _FIELDS},
                connection_id=f"meeting:{meeting.get('id')}",
                new_status="queued", old_status=None, transition_source="creation",
                created_at=_created_at(meeting),
            ))
        except Exception as e:  # noqa: BLE001 — the request is queued; announcing it is best-effort
            logging.getLogger(__name__).warning("system webhook queued not sent: %s", type(e).__name__)

    def _send(self, meeting: dict, envelope: dict) -> None:
        from vexa_meeting_api.events.webhooks import deliver_pre_active, track_send

        if not self._sink.takes(envelope):
            return
        task = asyncio.ensure_future(deliver_pre_active(
            self._sink, envelope, label=f"meeting:{meeting.get('id')}",
            meeting_id=meeting.get("id"), span="bots.create"))
        self._in_flight.add(task)
        task.add_done_callback(self._in_flight.discard)
        track_send(task)


def _created_at(meeting: dict):
    value = meeting.get("created_at")
    return value if isinstance(value, str) and value else None
