"""One request for a bot, as every step of the start reads it."""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable, Mapping, Optional

from vexa_meeting_api.bots.spawn import admission_queue
from vexa_meeting_api.bots.spawn.invocation import NO_BROWSER_PLATFORMS, PLATFORM_PROFILES
from vexa_meeting_api.bots.spawn.shared_login import SharedLoginRefused, may_use
from vexa_meeting_api.bots.spawn.source import SourceGrants

VOICE_NOTE_PLATFORM = "voice_note"
CALL_PLATFORM = "vexa_call"


@dataclass(frozen=True)
class SpawnRequest:
    """What was asked, and where the start runs. Its fields are the arguments of ``request_bot``."""

    # the meeting
    user_id: int
    platform: str
    native_meeting_id: str
    meeting_url: Optional[str] = None
    passcode: Optional[str] = None
    teams_base_host: Optional[str] = None
    workspace_id: Optional[str] = None      # the workspace whose members see the meeting; kept by a new row only
    room_principal: Optional[dict] = None   # {"principal", "principal_workspace"} when a room asked; user_id pays

    # what the bot does in it
    bot_name: Optional[str] = None
    language: Optional[str] = None
    allowed_languages: Optional[list] = None
    task: Optional[str] = None
    transcription_tier: str = "realtime"
    recording_enabled: bool = False
    transcribe_enabled: bool = True
    voice_agent_enabled: bool = False       # the bot may speak in the call
    automatic_leave: Optional[dict] = None
    chat_notice: Optional[str] = None       # posted in the chat when the bot is let in
    chat_notice_first: Optional[bool] = None  # True: keep nothing before the notice is posted
    chat_stop_words: Optional[list] = None  # chat lines that make it leave
    chat_leave_out_words: Optional[list] = None  # chat lines that leave their writer out; no recording, no raw copy
    participant_audio: Optional[bool] = None    # send each participant's live sound to the account's saved address
    speaker_name: Optional[str] = None      # who a voice note's words are attributed to
    call_invocation: Optional[dict] = None  # a call's invocation block and its row data; its room exists already
    call_data: Optional[dict] = None
    source: Optional[dict] = None           # an official source: {"kind", "grant"}; None joins with a browser

    # who it joins as: the account the route resolved, and what the caller chose ("none" asks for a guest)
    bot_account: Optional[dict] = None
    bot_account_choice: Optional[str] = None

    # the caller's cap: None checks none, 0 is a used-up quota and never "unlimited"
    max_concurrent: Optional[int] = None
    key_id: Optional[int] = None            # the caller's API key by its id; without one a request never waits
    queue_when_full: bool = False           # over the ceiling, wait as a queued row instead of a refusal

    # which row it runs on, when that is not a new one
    continue_meeting: bool = False
    for_plan: bool = False                  # the plan whose time has come: it serves that plan's occurrence
    respawn_of: Optional[dict] = None       # the row whose last bot Google Meet refused; it stays `joining`
    avoid_nodes: Optional[list] = None      # nodes the refused bots ran on; the runtime prefers others
    admit_queued: Optional[dict] = None     # the queued row this start got a seat for

    # the person's webhook, delivered to by the lifecycle callback from the row
    webhook_url: Optional[str] = None
    webhook_secret: Optional[str] = None
    webhook_events: Optional[dict] = None

    # the deployment
    redis_url: Optional[str] = None
    meeting_api_url: Optional[str] = None
    token_secret: Optional[str] = None
    source_grants: Optional[Mapping[str, SourceGrants]] = None      # how each official source is prepared
    redis_grant: Optional[Callable[[str, int, int], Awaitable[str]]] = None    # defines the bot's own Redis user
    transcript_stream_purge: Optional[Callable[[int], Awaitable[None]]] = None

    voice_note_max_sec: Optional[int] = None     # set by ``checked``
    voice_note_idle_sec: Optional[int] = None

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
        """Nor does an official source, or a platform whose bot is a service of its own: it joins a room, but
        opens no page."""
        return self.no_page or self.source is not None or self.platform in NO_BROWSER_PLATFORMS

    @property
    def own_login(self) -> bool:
        """A platform joined with a login of the deployment, or an official source, gets no signed-in browser
        profile."""
        return self.no_page or self.source is not None or self.platform in PLATFORM_PROFILES

    @property
    def new_meeting(self) -> bool:
        """Neither a Meet respawn nor a queued start."""
        return self.respawn_of is None and self.admit_queued is None

    def checked(self) -> "SpawnRequest":
        """The request with what its platform cannot do taken off. Raises ``SharedLoginRefused`` when the
        platform's one login is not open to this person."""
        if not may_use(self.platform, self.user_id):
            raise SharedLoginRefused(self.platform)
        if self.is_call and (self.call_invocation is None or self.call_data is None):
            raise ValueError("a vexa_call is spawned with its prepared call block")
        if self.is_voice_note:
            from vexa_meeting_api.outputs.voice_notes import idle_timeout_sec, max_duration_sec

            return replace(self, recording_enabled=False, voice_note_max_sec=max_duration_sec(),
                           voice_note_idle_sec=idle_timeout_sec())
        return replace(self, recording_enabled=False) if self.no_browser else self


def may_queue(ask: SpawnRequest, bot_context: Any) -> bool:
    """Whether a start that finds no free seat waits in the admission queue instead of being refused:
    a new meeting with a page, from a person's own API key, with the queue on for the account. A queued row
    does not keep an official source, so such a start is refused rather than queued."""
    return (ask.queue_when_full and ask.admit_queued is None and not ask.no_page and ask.source is None
            and ask.key_id is not None and admission_queue.enabled(bot_context))
