"""The document a bot starts from (invocation.v1), and the workload that carries it (runtime.v1)."""
from __future__ import annotations

import os
import uuid
from typing import Optional

from vexa_meeting_api.bots.spawn.bot_context import capture_signal_from_context
from vexa_meeting_api.bots.spawn.env_flags import notice_with_tape
from vexa_meeting_api.bots.spawn.invocation import (
    build_invocation, build_workload_spec, max_active_env, mint_meeting_token, token_seconds,
)
from vexa_meeting_api.bots.spawn.meeting_host import allowance_entries
from vexa_meeting_api.bots.spawn.steps.hot_choice import HotChoice
from vexa_meeting_api.bots.spawn.steps.leave_times import leave_times
from vexa_meeting_api.bots.spawn.steps.meeting_url import MeetingLink
from vexa_meeting_api.bots.spawn.steps.sign_in import SignIn
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.bots.spawn.steps.transcription import TranscriptionBackend
from vexa_meeting_api.bots.spawn.workload_redis import voice_note_stream

# The least a token lives. A bot that can run longer gets a longer one, or transcription ends mid-meeting.
DEFAULT_MEETING_TOKEN_TTL_SECONDS = 18000


def meeting_token_seconds(ask: SpawnRequest, hot: HotChoice) -> int:
    """How long this launch's MeetingToken lives. Its Redis user is kept an hour longer."""
    configured = int(os.getenv("MEETING_TOKEN_TTL_SECONDS") or DEFAULT_MEETING_TOKEN_TTL_SECONDS)
    if ask.no_page:         # a call and a voice note end by limits of their own
        return configured
    return token_seconds(leave_times(ask), hot.max_active_ms, configured, _host_wait_ms(ask.platform, hot))


def _host_wait_ms(platform: str, hot: HotChoice) -> int:
    """How long the bot waits for a host who has not started the meeting, before the waiting room: Zoom's only."""
    if platform != "zoom":
        return 0
    from vexa_meeting_api.bots.hot import BOUNDS

    name = "hostNotStartedMaxWaitMs"
    return hot.join_policy.get("zoom", {}).get(name, BOUNDS["zoom"][name]["default"])


def bot_invocation(ask: SpawnRequest, *, meeting_id: int, session_uid: str, redis_url: str, link: MeetingLink,
                   backend: TranscriptionBackend, language: dict, signed_in: SignIn, bot_context: dict,
                   token_sec: int, participant_audio: Optional[dict] = None) -> dict:
    """A field an older bot would refuse is sent only when it is set. The token is the bot's only
    credential: its callbacks and uploads present it, and it is bound to this session."""
    return build_invocation(
        meeting_id=meeting_id,
        platform=ask.platform,
        native_meeting_id=ask.native_meeting_id,
        meeting_url=link.join,
        passcode=ask.passcode,
        connection_id=session_uid,
        token=mint_meeting_token(
            meeting_id, ask.user_id, ask.platform, ask.native_meeting_id, secret=ask.token_secret,
            ttl_seconds=token_sec, session_uid=session_uid),
        redis_url=redis_url,
        meeting_api_callback_url=f"{_meeting_api(ask)}/bots/internal/callback/lifecycle",
        bot_name=ask.bot_name or os.getenv("DEFAULT_BOT_NAME") or f"VexaBot-{uuid.uuid4().hex[:6]}",
        task=ask.task,
        voice_agent_enabled=True if ask.voice_agent_enabled else None,
        chat_notice_first=None if ask.no_browser else ask.chat_notice_first,
        chat_stop_words=None if ask.no_browser else ask.chat_stop_words,
        chat_leave_out_words=None if ask.no_browser else ask.chat_leave_out_words,
        participant_audio=participant_audio,
        meeting_host_allow=(allowance_entries() or None) if _reaches_a_given_address(ask) else None,
        # no everyoneLeftTimeout unless the caller set one: the bot has its own default for silence
        automatic_leave=None if ask.no_page else leave_times(ask),
        transcribe_enabled=ask.transcribe_enabled,
        transcription_tier=ask.transcription_tier,
        language=language["language"],
        allowed_languages=language["allowed_languages"],
        transcription_service_url=backend.url,
        transcription_service_token=backend.token,
        transcription_model=backend.model,
        transcription_service_owner=backend.owner,
        **_recording_and_notice(ask, bot_context),
        **_sign_in(ask, signed_in, session_uid),
        voice_note=_voice_note(ask, meeting_id) if ask.is_voice_note else None,
        call=ask.call_invocation if ask.is_call else None,
        source=ask.source,
    )


def bot_workload(ask: SpawnRequest, row: dict, *, session_uid: str, invocation: dict, hot: HotChoice) -> dict:
    """The workload ``mtg-<meeting>-<session>``. It names the person's account, unless a room asked for the
    bot: that one runs under its payer's account, which must not make it the payer's own."""
    room_bot = ask.room_principal is not None or bool((row.get("data") or {}).get("room_principal"))
    return build_workload_spec(
        workload_id=f"mtg-{row['id']}-{session_uid[:8]}",
        invocation=invocation,
        callback_url=f"{_meeting_api(ask)}/runtime/callback",
        # beside the invocation, never inside it: an older bot ignores a variable it does not know
        extra_env={**hot.env, **({} if ask.no_page else max_active_env(ask.automatic_leave))},
        avoid_nodes=ask.avoid_nodes,
        user_id=None if room_bot else ask.user_id,
    )


def _meeting_api(ask: SpawnRequest) -> str:
    return ask.meeting_api_url or os.getenv("MEETING_API_URL", "http://meeting-api:8080")


def _reaches_a_given_address(ask) -> bool:
    """The bot goes to an address a person gave: a meeting's page, or the LiveKit server of their own."""
    return not ask.no_page or bool(ask.is_call and ask.call_invocation.get("ownServer"))


def _recording_and_notice(ask: SpawnRequest, bot_context: dict) -> dict:
    """The recording, the tape of the captured signal, and the chat notice, which names the tape where the deployment
    has a sentence for it. The tape does not depend on the recording unless there is such a sentence
    (``notice_with_tape``). Both go to one upload route. Both hold everybody's voice, so neither is kept where one
    person can ask to be left out."""
    leaves_out = bool(ask.chat_leave_out_words)
    recording = ask.recording_enabled and not leaves_out
    notice = None if ask.no_browser else ask.chat_notice
    taped = not leaves_out and capture_signal_from_context(bot_context)
    told = notice_with_tape(notice, notice_first=bool(ask.chat_notice_first), recorded=bool(recording)) if taped else None
    return {
        "recording_enabled": recording,
        "capture_modes": ["audio", "video"] if recording else None,
        "capture_signal_enabled": told is not None,
        "chat_notice": told or notice,
        "recording_upload_url": f"{_meeting_api(ask)}/internal/recordings/upload",
    }


def _sign_in(ask: SpawnRequest, signed_in: SignIn, session_uid: str) -> dict:
    """A bot account's profile is read from this service and written back to it (session-profile.v1), so no
    address or key of the profile store is sent. The deployment's session is read from that store."""
    if not signed_in.authenticated:
        return {}
    profile_url = f"{_meeting_api(ask)}/internal/browser-session/{session_uid}"
    own = signed_in.bot_account_id is not None
    return {
        "authenticated": True,
        "userdata_s3_path": None if own else signed_in.userdata_path,
        **signed_in.s3,
        "session_restore_url": profile_url if own else None,
        "session_writeback_url": profile_url,
    }


def _voice_note(ask: SpawnRequest, meeting_id: int) -> dict:
    return {
        "audioStream": voice_note_stream(meeting_id),
        "maxDurationSec": ask.voice_note_max_sec,
        "idleTimeoutSec": ask.voice_note_idle_sec,
        **({"speakerName": ask.speaker_name} if ask.speaker_name else {}),
    }
