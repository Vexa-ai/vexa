"""What the callback doors need from outside, and the one bundle it travels in.

Each port names only the calls this folder makes. The store of `bots/spawn` satisfies `LifecycleMeetings`.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, Protocol

from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.bots.lifecycle.stop.ports import Workloads

#: How many recent envelopes the app keeps for inspection. Bounded: a list without an end grows with every
#: callback for the life of the process.
ENVELOPE_LOG_CAP = 256


class LifecycleMeetings(Protocol):
    """The meeting rows, as the callbacks read and write them."""

    async def is_newest_session(self, *, session_uid: str) -> Optional[bool]: ...

    async def get_lifecycle_state_by_session(self, *, session_uid: str) -> Optional[dict]: ...

    async def update_meeting_status(self, *, session_uid: str, status: str, completion_reason: Optional[str] = None,
                                    failure_stage: Optional[str] = None, data: Optional[dict] = None,
                                    only_from: Optional[str] = None,
                                    only_over: Optional[Callable[[Optional[str]], bool]] = None) -> Optional[dict]:
        """Write the status and merge `data`; the row, or None when no row has this session or the row's status
        is not `only_from`, or not one `only_over` takes. Raises `ConnectionError` when the store could not be
        reached, and what the store raises when it refused the write."""
        ...

    async def get_meeting_by_session(self, *, session_uid: str) -> Optional[dict]: ...

    async def merge_meeting_data(self, meeting_id: int, data: dict, *, quiet: bool = False) -> Any: ...

    async def note_start(self, *, bot_container_id: str, heard: str) -> Optional[dict]: ...

    async def find_by_container(self, *, bot_container_id: str) -> Optional[dict]: ...


class CustomerWebhooks(Protocol):
    """Delivery to the endpoint a customer set on their meeting."""

    async def deliver(self, url: str, envelope: dict, secret: Optional[str], *, events_config: Any = None,
                      label: str = "") -> Any:
        """The outcome: `status`, `status_code`, `error`."""
        ...


class OperatorWebhooks(Protocol):
    """Delivery to the operator's targets. A sink that also takes every status has `takes(envelope)`, and one
    that names its events has `event_types`."""

    async def deliver(self, envelope: dict, *, label: str = "") -> Any:
        """One outcome, or a list of (target name, outcome)."""
        ...


class DeliveryLedger(Protocol):
    """What was delivered to a customer, for them to read."""

    async def record(self, user_id: Any, entry: dict) -> None: ...


class LiveBus(Protocol):
    """Redis: status frames out, session markers onto a meeting's transcript stream."""

    async def publish(self, channel: str, message: str) -> Any: ...

    async def xadd(self, stream: str, fields: dict) -> Any: ...


class BotRedisUsers(Protocol):
    """The Redis user each bot connects as."""

    async def revoke(self, session_uid: str) -> Any: ...


#: Writes the meeting's live segments to the database; answers how many the meeting has.
TranscriptFinalizer = Callable[[int], Awaitable[Optional[int]]]
#: Drops a voice note's audio stream.
VoiceNoteDrop = Callable[[int], Awaitable[Any]]
#: Marks the room of a call as ended.
CallEnded = Callable[[dict], Awaitable[Any]]
#: What to merge into a meeting whose bot found its saved account signed out, or None.
BotAccountTerminal = Callable[[dict, Optional[str]], Awaitable[Optional[dict]]]
#: Tells an official source that a run (its session id) of its meeting is over; answers the row without the mark.
SourceEnded = Callable[[dict, str], Awaitable[dict]]
#: Settles the raw copy a run had sent parts of: (the row, its session id, why it ended in the bot's words).
TapeEnded = Callable[[dict, str, Optional[str]], Awaitable[Any]]
#: Finishes a delete that waited for the meeting's end: (user id, meeting id).
MeetingEnded = Callable[[Any, int], Awaitable[Any]]


@dataclass
class RecentEnvelopes:
    """The last envelopes made, kept on `app.state` for inspection. Never the record of a delivery."""

    status_change: deque = field(default_factory=lambda: deque(maxlen=ENVELOPE_LOG_CAP))
    typed: deque = field(default_factory=lambda: deque(maxlen=ENVELOPE_LOG_CAP))


@dataclass
class CallbackParts:
    """Everything one mounted lifecycle needs. Made once by `mount_lifecycle`, passed to each step."""

    sink: LifecycleSink
    meetings: Optional[LifecycleMeetings]
    webhooks: Optional[CustomerWebhooks] = None
    operator_webhooks: Optional[OperatorWebhooks] = None
    live: Optional[LiveBus] = None
    transcript_finalizer: Optional[TranscriptFinalizer] = None
    delivery_ledger: Optional[DeliveryLedger] = None
    bot_redis: Optional[BotRedisUsers] = None
    voice_note_drop: Optional[VoiceNoteDrop] = None
    bot_account_terminal: Optional[BotAccountTerminal] = None
    meeting_ended: Optional[MeetingEnded] = None
    call_ended: Optional[CallEnded] = None
    source_ended: Optional[SourceEnded] = None
    tape_ended: Optional[TapeEnded] = None
    runtime: Optional[Workloads] = None
    recent: RecentEnvelopes = field(default_factory=RecentEnvelopes)
    #: Sends nothing waits on, held so that they are not collected before they finish.
    sends_in_flight: set = field(default_factory=set)
