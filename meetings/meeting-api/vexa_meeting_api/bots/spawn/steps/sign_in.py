"""Whether the bot joins signed in, and as whom: a bot account, the deployment's session, or a guest."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from vexa_meeting_api.bots.spawn.auth_session import auth_session_config
from vexa_meeting_api.bots.spawn.errors import AuthSessionBusy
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
