"""This deployment's calls: its LiveKit server and its rooms, or None when it runs no LiveKit."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from vexa_meeting_api.meeting.calls.http_livekit import RoomService
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig
from vexa_meeting_api.meeting.calls.ports import CallRooms


@dataclass
class Calls:
    config: LiveKitConfig
    rooms: CallRooms

    @classmethod
    def from_env(cls) -> Optional["Calls"]:
        config = LiveKitConfig.from_env()
        return cls(config, RoomService(config)) if config is not None else None
