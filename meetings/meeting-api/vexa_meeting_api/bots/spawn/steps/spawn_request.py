"""One request for a bot, as every step of the start reads it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from vexa_meeting_api.bots.spawn import admission_queue
from vexa_meeting_api.bots.spawn.invocation import NO_BROWSER_PLATFORMS, PLATFORM_PROFILES

VOICE_NOTE_PLATFORM = "voice_note"
CALL_PLATFORM = "vexa_call"


@dataclass(frozen=True)
class SpawnRequest:
    """What was asked. Built once by ``request_bot``."""

    user_id: int
    platform: str
    native_meeting_id: str
    recording_enabled: bool = False
    transcribe_enabled: bool = True
    continue_meeting: bool = False
    voice_agent_enabled: bool = False
    workspace_id: Optional[str] = None
    webhook_url: Optional[str] = None
    webhook_secret: Optional[str] = None
    webhook_events: Optional[dict] = None
    call_data: Optional[dict] = None
    voice_note_max_sec: Optional[int] = None
    room_principal: Optional[dict] = None
    respawn_of: Optional[dict] = None
    avoid_nodes: Optional[list] = None
    queue_when_full: bool = False
    admit_queued: Optional[dict] = None
    key_id: Optional[int] = None

    @property
    def is_voice_note(self) -> bool:
        return self.platform == VOICE_NOTE_PLATFORM

    @property
    def is_call(self) -> bool:
        return self.platform == CALL_PLATFORM

    @property
    def no_page(self) -> bool:
        """A voice note and a call have no meeting page: no link, no recording, no lobby, no sign-in."""
        return self.is_voice_note or self.is_call

    @property
    def no_browser(self) -> bool:
        """Nor does a platform whose bot is a service of its own: it joins a room, but opens no page."""
        return self.no_page or self.platform in NO_BROWSER_PLATFORMS

    @property
    def own_login(self) -> bool:
        """A platform joined with a login of the deployment gets no signed-in browser profile."""
        return self.no_page or self.platform in PLATFORM_PROFILES

    @property
    def new_meeting(self) -> bool:
        """Neither a Meet respawn nor a queued start."""
        return self.respawn_of is None and self.admit_queued is None


def may_queue(ask: SpawnRequest, bot_context: Any) -> bool:
    """Whether a start that finds no free seat waits in the admission queue instead of being refused:
    a new meeting with a page, from a person's own API key, with the queue on for the account."""
    return (ask.queue_when_full and ask.admit_queued is None and not ask.no_page
            and ask.key_id is not None and admission_queue.enabled(bot_context))
