"""What the meeting's row says when a run starts, for each way the row is written."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from vexa_meeting_api.bots.spawn.invocation import MAX_BOT_TIME
from vexa_meeting_api.bots.spawn.steps.hot_choice import HotChoice
from vexa_meeting_api.bots.spawn.steps.leave_times import recorded_leave_times
from vexa_meeting_api.bots.spawn.steps.sign_in import BOT_ACCOUNT_PREFIX, SignIn
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest


@dataclass(frozen=True)
class RunFacts:
    """What this run is, whichever row it starts on."""

    language: dict                          # the transcription language, and which tier chose it
    provider: Optional[str]
    authority: dict
    signed_in: SignIn
    respawn_block: Optional[dict] = None    # the Meet respawn budget a qualifying first start begins with
    hot_record: Optional[dict] = None       # which hot variant this launch is
    hot_used: Optional[dict] = None         # what the row remembers of that variant
    chat_unavailable: Optional[list] = None  # what the request asked for in the chat and this bot cannot do
    leave_times_held: Optional[dict] = None  # the leave times that were shortened, with the value that applies
    sound_host: Optional[str] = None        # the host each participant's live sound is sent to
    in_person: Optional[str] = None         # a voice note's owner's ``in_person`` setting when it started


def run_facts(ask: SpawnRequest, *, language: dict, provider: Optional[str], authority: dict, signed_in: SignIn,
              hot: HotChoice, bot_context: dict, chat_unavailable: Optional[list] = None,
              leave_times_held: Optional[dict] = None, participant_audio: Optional[dict] = None) -> RunFacts:
    """The run's facts, with the Meet respawn budget when this first start may have one. A start with an
    official source never has: the next bot would be a browser nobody asked for."""
    respawn = _respawn()
    block = None
    if ask.respawn_of is None and not ask.no_page and ask.source is None and respawn.qualifies(
            ask.platform, signed_in.authenticated, hot.record):
        block = respawn.initial_block({k: getattr(ask, k) for k in respawn.SPAWN_FIELDS},
                                      rule=(bot_context or {}).get(respawn.POLICY_KEY),
                                      account_choice=ask.bot_account_choice)
    return RunFacts(language=language, provider=provider, authority=authority, signed_in=signed_in,
                    respawn_block=block, hot_record=hot.record, hot_used=hot.used,
                    chat_unavailable=chat_unavailable or None, leave_times_held=leave_times_held or None,
                    sound_host=urlsplit(participant_audio["url"]).hostname if participant_audio else None)


def new_row(ask: SpawnRequest, facts: RunFacts, constructed_url: Optional[str]) -> dict:
    """``data`` of a new row. The workspace and the room are written here only: a later run must not
    move someone's meeting between workspaces."""
    data: dict[str, Any] = {}
    if constructed_url:
        data["constructed_meeting_url"] = constructed_url
    data["transcribe_enabled"] = ask.transcribe_enabled
    data["recording_enabled"] = ask.recording_enabled
    data["transcription_language"] = facts.language
    if ask.is_call:
        data["call"] = dict(ask.call_data)
    if ask.is_voice_note:
        data["voice_note"] = {"max_duration_sec": ask.voice_note_max_sec,
                              **({"in_person": facts.in_person} if facts.in_person else {})}
    if not ask.no_page:
        data["leave_times"] = recorded_leave_times(ask)
    if ask.source is not None:
        data["source"] = ask.source["kind"]
    if (longest := _longest(ask)) is not None:
        data["max_bot_time"] = longest
    if facts.leave_times_held:
        data["leave_times_held"] = facts.leave_times_held
    if facts.provider is not None:
        data["transcription_provider"] = facts.provider
    data["service_authority"] = facts.authority
    if ask.workspace_id:
        data["workspace_id"] = ask.workspace_id
    if ask.voice_agent_enabled:      # the speak route's consent gate reads it; an unarmed row has no field
        data["voice_agent_enabled"] = True
    if ask.chat_notice_first:        # who asked for it, countable before a release that does not know it is put back
        data["chat_notice_first"] = True
    if ask.chat_leave_out_words:     # somebody may be left out of this meeting
        data[LEAVE_OUT_MARK] = True
    if facts.chat_unavailable:
        data["chat_unavailable"] = facts.chat_unavailable
    if ask.room_principal:
        data["room_principal"] = {k: str(ask.room_principal.get(k) or "")
                                  for k in ("principal", "principal_workspace")}
    if facts.signed_in.userdata_path:
        data["auth_userdata_path"] = facts.signed_in.userdata_path
    if facts.signed_in.bot_account_id:
        data["bot_account_id"] = facts.signed_in.bot_account_id
        data["bot_account_verified_at"] = facts.signed_in.bot_account_verified_at
    if facts.respawn_block is not None:
        data[_respawn().KEY] = facts.respawn_block
    if facts.hot_record is not None:
        data["bot_hot"] = facts.hot_record
        data.update(facts.hot_used or {})
    data.update(_sound_hosts(facts, {}))
    data.update(_webhook(ask))
    return data


#: ``meeting.data`` key: a bot of this meeting was sent with words that leave their writer out. Once set it stays for the
#: meeting, also after a later bot without them. The words are kept only where the bot may be started again: a queued
#: request (``admission_queue.REPLAY_FIELDS``) and the restart block (``meet_respawn``).
LEAVE_OUT_MARK = "chat_leave_out_words"


def _leave_out_mark(ask: SpawnRequest) -> dict:
    """The mark for a run sent with leave-out words; nothing for one without, so an earlier run's mark stays."""
    return {LEAVE_OUT_MARK: True} if ask.chat_leave_out_words else {}


def _longest(ask: SpawnRequest) -> Optional[int]:
    """The longest time in the meeting that applies to a caller who set one (ms), told back on the row."""
    return None if ask.no_page else (ask.automatic_leave or {}).get(MAX_BOT_TIME)


def _sound_hosts(facts: RunFacts, before: dict) -> dict:
    """Every host the runs of this meeting were told to send live sound to, so that its owner can tell later
    where the sound went. A later run adds to it and never clears it. It stands under ``outbound_events``, which
    no other reader and no webhook gets, in the version before this one too."""
    sent = before.get("outbound_events") or {}
    if facts.sound_host is None or not isinstance(sent, dict):
        return {}
    known = sent.get("participant_audio_hosts") or []
    if facts.sound_host in known:
        return {}
    return {"outbound_events": {**sent, "participant_audio_hosts": [*known, facts.sound_host]}}


def _webhook(ask: SpawnRequest) -> dict:
    """The person's webhook, which the lifecycle callback delivers to. The secret is never served."""
    if not ask.webhook_url:
        return {}
    return {
        "webhook_url": ask.webhook_url,
        **({"webhook_secret": ask.webhook_secret} if ask.webhook_secret else {}),
        **({"webhook_events": ask.webhook_events} if ask.webhook_events else {}),
    }


def continued_row(ask: SpawnRequest, facts: RunFacts, reused: dict) -> dict:
    """The change to a row that is continued: this run's values. None clears the previous run's, so a
    guest is not taken for an account's bot, nor an unarmed bot for one that can speak."""
    before = reused.get("data") or {}
    patch: dict[str, Any] = {
        "transcription_language": facts.language,
        "transcribe_enabled": ask.transcribe_enabled,
        "recording_enabled": ask.recording_enabled,
        "transcription_provider": facts.provider,
        "service_authority": facts.authority,
        "bot_account_id": facts.signed_in.bot_account_id,
        "bot_account_verified_at": facts.signed_in.bot_account_verified_at,
        "voice_agent_enabled": True if ask.voice_agent_enabled else None,
        "leave_times": recorded_leave_times(ask),
        "max_bot_time": _longest(ask),
        "source": ask.source["kind"] if ask.source is not None else None,
        "leave_times_held": facts.leave_times_held,
        "chat_notice_first": ask.chat_notice_first or None,
        "chat_unavailable": facts.chat_unavailable,
        "bot_hot": facts.hot_record,
        "bot_hot_ran": None,
        # Sound the previous run lost, and how far it was filled in: this run reports its own.
        "transcript_gaps": None,
        "gap_fill": None,
        # The webhook whole: each part of it that this request has none of is cleared.
        "webhook_url": None, "webhook_secret": None, "webhook_events": None,
        **_webhook(ask),
        **(facts.hot_used or {}),
        **_sound_hosts(facts, before),
        **_leave_out_mark(ask),
    }
    if facts.signed_in.userdata_path:
        patch["auth_userdata_path"] = facts.signed_in.userdata_path
    elif str(before.get("auth_userdata_path") or "").startswith(BOT_ACCOUNT_PREFIX):
        patch["auth_userdata_path"] = None      # a guest run must not keep holding the account
    respawn = _respawn()
    prior_block = before.get(respawn.KEY)
    if facts.respawn_block is not None:
        patch[respawn.KEY] = facts.respawn_block
    elif isinstance(prior_block, dict):
        # A run with no budget closes the previous block and keeps its attempts: they are the room's memory.
        patch[respawn.KEY] = {**{k: v for k, v in prior_block.items() if k != "next_at"},
                              "state": respawn.EXHAUSTED}
    return patch


def respawned_row(ask: SpawnRequest, facts: RunFacts, respawn_of: dict) -> dict:
    """The change to a row whose bot is started again: this run's admission, account and hot choice."""
    before = respawn_of.get("data") or {}
    patch: dict[str, Any] = {"service_authority": facts.authority, "leave_times": recorded_leave_times(ask),
                             **_sound_hosts(facts, before), **_leave_out_mark(ask)}
    if (longest := _longest(ask)) is not None:
        patch["max_bot_time"] = longest
    if facts.leave_times_held:
        patch["leave_times_held"] = facts.leave_times_held
    if facts.chat_unavailable or "chat_unavailable" in before:
        patch["chat_unavailable"] = facts.chat_unavailable
    if facts.signed_in.bot_account_id:
        patch.update({"auth_userdata_path": facts.signed_in.userdata_path, "bot_account_id": facts.signed_in.bot_account_id,
                      "bot_account_verified_at": facts.signed_in.bot_account_verified_at})
    if facts.hot_record is not None or "bot_hot" in before:
        patch.update({"bot_hot": facts.hot_record, "bot_hot_ran": None})
    return {**patch, **(facts.hot_used or {})}


def _respawn():
    from vexa_meeting_api.bots.lifecycle.meet_respawn import decision

    return decision
