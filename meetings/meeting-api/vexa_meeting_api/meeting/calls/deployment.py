"""This deployment's calls: its LiveKit server and its rooms, or None when it runs no LiveKit."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Optional

from vexa_meeting_api.machinery.infra.single_flight import AdvisoryLock, InProcessLock
from vexa_meeting_api.meeting.calls.http_livekit import RoomService
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig
from vexa_meeting_api.meeting.calls.ports import CallRooms

#: How many notices this process writes at once. Each writer keeps a database connection of the pool that serves
#: every request, for as long as the room service takes to answer.
NOTICES_AT_ONCE = 4


@dataclass
class Calls:
    config: LiveKitConfig
    rooms: CallRooms
    #: Orders the writers of a room's notice (one_writer.py). With several replicas it must be one they share.
    lock: AdvisoryLock = field(default_factory=InProcessLock)
    turns: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(NOTICES_AT_ONCE))

    @classmethod
    def from_env(cls, lock: Optional[AdvisoryLock] = None) -> Optional["Calls"]:
        config = LiveKitConfig.from_env()
        return cls(config, RoomService(config), lock or InProcessLock()) if config is not None else None
