"""A bot hands back its rotated browser session at teardown: the only way one reaches the store."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Optional

from fastapi import Request

from vexa_meeting_api.bots.lifecycle import CompletionReason
from vexa_meeting_api.bots.session_profile.errors import AccountRefused, ProfileRefused, ProfileStoreFailed
from vexa_meeting_api.bots.session_profile.live_bot import (
    WRITEBACK_GRACE_S,
    ended_within,
    has_ended,
    is_newest,
    newest_session_of_meeting,
)
from vexa_meeting_api.bots.session_profile.ports import AccountProfiles, SessionRows, SessionWriter
from vexa_meeting_api.bots.session_profile.profile import BROWSER_DATA_DIR, MAX_BODY_BYTES
from vexa_meeting_api.bots.session_profile.upload_body import parse_profile_upload, read_capped
from vexa_meeting_api.bots.spawn import (
    AUTH_SESSION_SENTENCE,
    AuthSessionConfig,
    AuthSessionNotConfigured,
    auth_session_config,
)
from vexa_meeting_api.machinery.infra.logs import log_event

#: A bot that ended with this reason found its account signed out: its profile is not written back.
SIGNED_OUT_REASON = CompletionReason.AUTH_SESSION_MISSING.value


@dataclass(frozen=True)
class _Home:
    """Where a meeting's profile lives: a bot account, or the deployment's store. Exactly one is set."""

    account_id: Optional[str] = None
    #: The account's ``verified_at`` recorded when this bot was spawned.
    signed_in_at: Optional[str] = None
    deployment: Optional[AuthSessionConfig] = None


@dataclass
class WriteBack:
    rows: SessionRows
    accounts: Optional[AccountProfiles]
    writer_for: Callable[[AuthSessionConfig], SessionWriter]
    now: Callable[[], datetime]

    async def __call__(self, meeting_id: int, session_uid: str, request: Request) -> dict:
        """Each step refuses before the next does any work. The body is read last: a bot that may not
        write uploads nothing. Answers ``{written, bytes}``."""
        home = await self._home_of(meeting_id)
        self._require_live(await self._latest_session(home, session_uid), session_uid, meeting_id)
        files = parse_profile_upload(await read_capped(request, MAX_BODY_BYTES, what="write-back"))
        if home.account_id:
            await self._store_in_account(home, files)
        else:
            await self._store_in_deployment(home.deployment, files)
        size = sum(len(data) for _, data in files)
        fields: dict[str, Any] = {"files": len(files), "bytes": size}
        if home.account_id:
            fields["bot_account_id"] = home.account_id
        log_event("session_writeback_stored", audience="system", span="session.writeback",
                  meeting_id=str(meeting_id), fields=fields)
        return {"written": len(files), "bytes": size}

    async def _home_of(self, meeting_id: int) -> _Home:
        """A meeting spawned on a bot account: that account; 409 when the bot found it signed out, or
        when bot accounts are not configured. Any other: the deployment's signed-in profile; 409 when
        that mode is off, 503 when it is misconfigured."""
        data: dict[str, Any] = {}
        if self.accounts is not None:
            data = (await self.rows.get_meeting(meeting_id) or {}).get("data") or {}
        account_id = data.get("bot_account_id")
        if not account_id:
            return _Home(deployment=_deployment_profile())
        if (
            (data.get("bot_account") or {}).get("state") == "signed_out"
            or data.get("completion_reason") == SIGNED_OUT_REASON
        ):
            raise ProfileRefused(409, "this bot account is signed out: its profile is not written back",
                                 reason="the bot account is signed out")
        if not self.accounts.configured:
            raise ProfileRefused(409, "bot accounts are not configured on this deployment")
        return _Home(account_id=account_id, signed_in_at=data.get("bot_account_verified_at"))

    async def _latest_session(self, home: _Home, session_uid: str) -> Optional[dict]:
        """The session that may write to this home now: per meeting for an account, which many bots may
        share, and per deployment otherwise."""
        if home.account_id:
            return await newest_session_of_meeting(self.rows, session_uid)
        return await self.rows.latest_auth_session(home.deployment.userdata_path)

    def _require_live(self, latest: Optional[dict], session_uid: str, meeting_id: int) -> None:
        """403 unless this is the newest session, and its meeting runs or ended a moment ago."""
        if not is_newest(latest, session_uid=session_uid, meeting_id=meeting_id):
            raise ProfileRefused(403, "this session is not the live authenticated bot on this deployment",
                                 reason="not the live authenticated session")
        if has_ended(latest) and not ended_within(latest, WRITEBACK_GRACE_S, self.now()):
            raise ProfileRefused(403, f"this session's meeting ended more than {int(WRITEBACK_GRACE_S)}s ago",
                                 reason="meeting ended past the write-back window")

    async def _store_in_account(self, home: _Home, files: list[tuple[str, bytes]]) -> None:
        """One put of the whole profile. Every live bot's profile is a valid sign-in, so the last write
        wins; making one wait would starve an account that is always busy. A bot from an older sign-in
        than the account's present one gets 409 and writes nothing."""
        try:
            await self.accounts.write_back(home.account_id, files, signed_in_at=home.signed_in_at)
        except Exception as e:  # noqa: BLE001 — a 409 is the account's answer; any other is a store failure
            if isinstance(e, AccountRefused) and e.status == 409:
                raise ProfileRefused(409, str(e.detail), reason="not the account's current sign-in",
                                     bot_account_id=home.account_id)
            raise ProfileStoreFailed(written=0, of=len(files), cause=e)

    async def _store_in_deployment(self, store: AuthSessionConfig, files: list[tuple[str, bytes]]) -> None:
        """Each file under ``<userdata path>/browser-data/``, one put each, over what is there; a failure
        part way leaves the files put before it."""
        root = f"{store.userdata_path.strip('/')}/{BROWSER_DATA_DIR}"
        writer = self.writer_for(store)
        written = 0
        try:
            for path, data in files:
                await writer.put(f"{root}/{path}", data)
                written += 1
        except Exception as e:  # noqa: BLE001 — any store failure is one answer
            raise ProfileStoreFailed(written=written, of=len(files), cause=e)


def _deployment_profile() -> AuthSessionConfig:
    """The deployment's signed-in profile, by the same reading as the spawn."""
    try:
        store = auth_session_config()
    except AuthSessionNotConfigured as e:
        log_event("session_profile_not_configured", audience="system", level="error",
                  span="session_profile.put", fields={"reason": str(e)})
        raise ProfileRefused(503, AUTH_SESSION_SENTENCE)
    if store is None:
        raise ProfileRefused(409, "authenticated-bot mode is off: there is no stored session to write")
    return store
