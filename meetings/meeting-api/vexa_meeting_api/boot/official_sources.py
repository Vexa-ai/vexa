"""The official ways into a meeting that this deployment offers: the one place each is switched on.

A way without its settings is absent, and a request that names it is refused. Jitsi needs a declared server.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from vexa_meeting_api.bots.spawn.source import SourceGrants
from vexa_meeting_api.platforms.jitsi_bridge import DeclaredServers, RedisExpectedRooms, servers_from_env
from vexa_meeting_api.platforms.jitsi_bridge.door import StartRoom
from vexa_meeting_api.platforms.jitsi_bridge.grants import JitsiBridgeGrants
from vexa_meeting_api.platforms.jitsi_bridge.start import room_starter


@dataclass
class OfficialSources:
    """What the app is given of them."""

    jitsi_rooms: RedisExpectedRooms
    jitsi_servers: DeclaredServers
    grants: dict[str, SourceGrants] = field(default_factory=dict)
    jitsi_start_room: Optional[StartRoom] = None


def official_sources(*, redis: Any, repo: Any, runtime: Any, audio_writer: Any, bot_context: Any,
                     spawn: Mapping[str, Any]) -> OfficialSources:
    """``spawn`` is what every start outside a request takes: authority, token secret, Redis address and grant."""
    servers = servers_from_env()
    made = OfficialSources(jitsi_rooms=RedisExpectedRooms(redis), jitsi_servers=servers)
    if servers:
        made.grants["jitsi_bridge"] = JitsiBridgeGrants(servers, made.jitsi_rooms, audio_writer)
        made.jitsi_start_room = room_starter(repo, runtime, bot_context=bot_context, source_grants=made.grants, **spawn)
    return made
