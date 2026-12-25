"""``transcript.speaker_erased``: one person's words were taken out of a finished meeting's transcript."""
from __future__ import annotations

import asyncio
from typing import Any

from vexa_meeting_api.events.webhooks.customer import deliver_to_customer
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.events.webhooks.system.in_flight import track_send

EVENT = "transcript.speaker_erased"


def speaker_erased_envelope(row: dict, *, segment_ids: list, segments: int) -> dict:
    """The meeting and the segments to delete. Whose they were is not said: the receiver needs the ids only."""
    return build_envelope(EVENT, {
        "meeting": {key: row.get(key) for key in ("id", "platform", "native_meeting_id")},
        "segment_ids": segment_ids, "segments_erased": segments})


def announce_speaker_erased(sink: Any, ledger: Any, row: dict, *, segment_ids: list, segments: int) -> None:
    """Start the send to the endpoint the meeting carries; the answer to the erase does not wait for it."""
    envelope = speaker_erased_envelope(row, segment_ids=segment_ids, segments=segments)
    track_send(asyncio.ensure_future(deliver_to_customer(
        sink, ledger, row, (envelope,), span="meetings.speakers.erase")))
