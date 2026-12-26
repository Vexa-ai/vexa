"""The door a self-hosted Jitsi videobridge sends a meeting's sound to. See the README beside this file."""
from __future__ import annotations

from vexa_meeting_api.platforms.jitsi_bridge.rooms import InMemoryExpectedRooms, RedisExpectedRooms
from vexa_meeting_api.platforms.jitsi_bridge.router import build_router
from vexa_meeting_api.platforms.jitsi_bridge.servers import DeclaredServers, JitsiServer, servers_from_env

__all__ = [
    "DeclaredServers",
    "InMemoryExpectedRooms",
    "JitsiServer",
    "RedisExpectedRooms",
    "build_router",
    "servers_from_env",
]
