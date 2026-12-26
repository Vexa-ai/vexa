"""This deployment's calls: its LiveKit server and its rooms, or None when it runs no LiveKit."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from vexa_meeting_api.machinery.infra.single_flight import AdvisoryLock, InProcessLock
from vexa_meeting_api.meeting.calls.http_livekit import RoomService
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig
from vexa_meeting_api.meeting.calls.ports import CallRooms


@dataclass
class Calls:
    config: LiveKitConfig
    rooms: CallRooms
    #: Orders the writers of a room's notice (one_writer.py). With several replicas it must be one they share.
    lock: AdvisoryLock = field(default_factory=InProcessLock)

    @classmethod
    def from_env(cls, lock: Optional[AdvisoryLock] = None) -> Optional["Calls"]:
        config = LiveKitConfig.from_env()
        return cls(config, RoomService(config), lock or InProcessLock()) if config is not None else None
