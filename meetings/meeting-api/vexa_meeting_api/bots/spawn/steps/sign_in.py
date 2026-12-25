"""Whether the bot joins signed in, and as whom: a bot account, the deployment's session, or a guest."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

from vexa_meeting_api.bots.spawn.auth_session import auth_session_config
from vexa_meeting_api.bots.spawn.errors import AuthSessionBusy, ChatConsentRefused
from vexa_meeting_api.bots.spawn.invocation import on_signed_in_profile
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.logs import log_event

BOT_ACCOUNT_PREFIX = "bot-account:"


@dataclass(frozen=True)
class SignIn:
    """A guest unless its fields say otherwise."""

    authenticated: bool = False
    userdata_path: Optional[str] = None             # "bot-account:<id>", or the deployment session's path in its store
    bot_account_id: Optional[str] = None
    # The sign-in this bot starts from: its write-back is stored only while that is still the account's.
    bot_account_verified_at: Optional[str] = None
    s3: dict = field(default_factory=dict)          # the bots' read-only store keys; empty for a bot account


def sign_in(ask: SpawnRequest) -> SignIn:
    """A bot account replaces the deployment's session (``BOT_AUTHENTICATED``), which is then not read at
    all: its store is not where the account's profile is.

    Raises ``AuthSessionNotConfigured`` for a deployment session that is set up by half, before any row
    is written: such a bot would join as a guest and nobody would know.
    """
    if ask.own_login:
        return SignIn()
    account = ask.bot_account or {}
    account_id = account.get("id") or None
    if account_id is not None:
        return SignIn(authenticated=True, userdata_path=BOT_ACCOUNT_PREFIX + account_id, bot_account_id=account_id,
                      bot_account_verified_at=account.get("verified_at") or None)
    session = auth_session_config()
    if session is None:
        return SignIn()
    if ask.respawn_of is not None:
        raise ValueError("a Meet respawn is anonymous or joins as a bot account")
    return SignIn(authenticated=True, userdata_path=session.userdata_path, s3={
        "s3_endpoint": session.s3_endpoint,
        "s3_bucket": session.s3_bucket,
        "s3_access_key": session.s3_access_key,
        "s3_secret_key": session.s3_secret_key,
    })


def chat_the_bot_can_use(ask: SpawnRequest, signed_in: SignIn) -> tuple[SpawnRequest, list[str]]:
    """The request without ``chat_notice`` and ``chat_stop_words`` when the bot runs as the signed-in profile,
    whose image refuses both and would end at its start.

    The caller who names them now is refused (``ChatConsentRefused``). A start with nobody waiting for the
    answer (from the queue, a calendar or a respawn) goes on without them, with a warning in the log; the second
    answer names what it goes without, for the meeting's row. One that asked for the notice first or for people to be
    left out does not start: nobody would be told.
    """
    asked = [name for name in ("chat_notice", "chat_stop_words") if getattr(ask, name) is not None]
    if not asked:
        return ask, []
    if not on_signed_in_profile(ask.platform, signed_in=signed_in.authenticated):
        return ask, []
    row = ask.admit_queued or ask.respawn_of
    if ask.chat_notice_first or ask.chat_leave_out_words or (row is None and not ask.for_plan):
        raise ChatConsentRefused()
    log_event(
        "bot_spawn_chat_consent_dropped", audience="user", level="warning", span="bots.create",
        user_id=ask.user_id, meeting_id=str(row["id"]) if row else None,
        fields={"chat_notice": ask.chat_notice is not None, "chat_stop_words": ask.chat_stop_words is not None},
    )
    return replace(ask, chat_notice=None, chat_stop_words=None), asked


async def refuse_busy_session(repo: MeetingRepo, signed_in: SignIn, reused: Optional[dict], *,
                              user_id: int) -> None:
    """The deployment's one stored session runs one bot at a time: ``AuthSessionBusy`` names the meeting it
    is in, unless that is the one being continued. A bot account may be in any number of meetings."""
    if not signed_in.userdata_path or signed_in.bot_account_id is not None:
        return
    conflict = await repo.find_active_by_userdata(signed_in.userdata_path)
    if conflict is not None and (reused is None or conflict["id"] != reused["id"]):
        log_event(
            "bot_spawn_auth_session_busy", audience="user", level="warning",
            span="bots.create", user_id=user_id,
            fields={"conflicting_meeting_id": conflict["id"]},
        )
        raise AuthSessionBusy(conflict["id"], signed_in.userdata_path)
