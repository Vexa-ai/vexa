"""How long words wait in Redis before they are stored, and when one replica takes over from another."""
from __future__ import annotations

import os
import socket
from dataclasses import dataclass

from vexa_meeting_api.machinery.infra.declared_settings import settings


@dataclass(frozen=True)
class PipelineSettings:
    #: Seconds a segment must sit unchanged before it is flushed. A lane that refines a line in
    #: place can republish it under a new segment id and withdraw the old one with empty text;
    #: empty text never deletes a row, so a draft flushed before that would stay for good.
    immutability_s: float = 30.0
    #: The hold for a finished Teams per-speaker segment. That lane retracts its drafts by id, which
    #: deletes the row as well, so a finished line there needs no hold.
    immutability_teams_csrc_confirmed_s: float = 0.0
    #: Seconds an acknowledged stream entry is kept before it may be trimmed. One that is not
    #: acknowledged is never trimmed.
    stream_retention_s: float = 3600.0
    #: Unique per replica: with one shared name no replica could tell, or take over, a batch that a
    #: crashed one was handed and never acknowledged. In Kubernetes the hostname is the pod's name.
    consumer: str = f"collector-{socket.gethostname()}"
    #: How long an unacknowledged entry must sit before another replica may take it. A live replica
    #: holds its batch for well under a second, so what idles this long was orphaned.
    reclaim_min_idle_ms: int = 60_000
    #: How long a consumer may be silent before it is removed. Far above the reclaim gate, so a
    #: quiet live replica, which registers again on its next read, is never taken for a dead one.
    consumer_ttl_ms: int = 30 * 60 * 1000

    @classmethod
    def from_env(cls) -> "PipelineSettings":
        """Each setting from the process environment, or that field's default."""
        return cls(
            immutability_s=settings.number("IMMUTABILITY_THRESHOLD", cls.immutability_s),
            immutability_teams_csrc_confirmed_s=settings.number(
                "IMMUTABILITY_THRESHOLD_TEAMS_CSRC_CONFIRMED", cls.immutability_teams_csrc_confirmed_s),
            stream_retention_s=settings.number("STREAM_RETENTION_S", cls.stream_retention_s),
            consumer=os.environ.get("COLLECTOR_CONSUMER_NAME") or cls.consumer,
            reclaim_min_idle_ms=settings.integer("COLLECTOR_RECLAIM_MIN_IDLE_MS", cls.reclaim_min_idle_ms),
            consumer_ttl_ms=settings.integer("COLLECTOR_CONSUMER_TTL_MS", cls.consumer_ttl_ms),
        )


#: This process's settings, read once when the service starts.
SETTINGS = PipelineSettings.from_env()
