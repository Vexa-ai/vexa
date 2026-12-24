"""POST /bot-accounts/sessions: open a browser a person signs a bot account in through."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.account_lookup import require_broker, visible_account
from vexa_meeting_api.bots.bot_accounts.browser_admission import (
    admit_browser,
    release_browser,
    sessions_allowed,
)
from vexa_meeting_api.bots.bot_accounts.browser_workload import start_browser
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company, owner_of
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.platforms import ACCOUNT_ID, PLATFORMS
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.bots.bot_accounts.save_profile import room_for_new_account
from vexa_meeting_api.bots.bot_accounts.view_ticket import mint_ticket
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_shared import outbound_url


async def open_session(ports: Ports, user_id: int, body: dict) -> dict:
    """`{platform, display_name?, owner?: me|company, account_id?}` to an open session the person
    watches. `account_id` signs an existing account in again."""
    require_broker(ports)
    await sessions_allowed(ports, user_id)
    asked = await _read_request(ports, user_id, body)

    now = ports.clock()
    session_id = records.new_id()
    timeout = ports.settings.session_timeout_s
    ttl = timeout + records.RECORD_MARGIN_S
    await admit_browser(ports, user_id, "session", session_id, ttl=ttl, expires_ts=now + timeout, now=now)

    try:
        if asked.account_id is None:
            # An early answer for the saved-account cap; the save checks it again under its lock.
            await room_for_new_account(ports, asked.owner, asked.platform)
        token = records.new_token()
        record = _new_record(ports, user_id, session_id, asked, token, expires_ts=now + timeout)
        await ports.store.save("session", session_id, record, ttl_s=ttl)
        await _start(ports, record, token, lifetime_s=ttl)
    except BotAccountRefused:
        await release_browser(ports, user_id, "session", session_id)
        raise

    log_event("browser_session_opened", audience="user", span="bot_accounts", user_id=user_id,
              fields={"session_id": session_id, "platform": asked.platform, "owner": asked.owner})
    return await _opened(ports, record)


@dataclass(frozen=True)
class _Asked:
    """The request once checked: `platform`, `owner` (`user:<id>` or `company`), `display_name`, `account_id`."""

    platform: str
    owner: str
    display_name: Optional[str]
    account_id: Optional[str]


async def _read_request(ports: Ports, user_id: int, body: dict) -> _Asked:
    """422 for a bad platform, name, owner word or account id; 404 for an account that is not theirs;
    422 for an account of another platform; 403 when the owner is the company and they do not manage it."""
    platform = body.get("platform")
    if platform not in PLATFORMS:
        raise BotAccountRefused(422, f"platform must be one of {', '.join(PLATFORMS)}")
    display_name = body.get("display_name")
    if display_name is not None:
        if not isinstance(display_name, str) or not display_name.strip() or len(display_name.strip()) > 120:
            raise BotAccountRefused(422, "display_name must be 1 to 120 characters")
        display_name = display_name.strip()
    owner_word = body.get("owner", "me")
    if owner_word not in ("me", "company"):
        raise BotAccountRefused(422, "owner must be 'me' or 'company'")
    owner = owner_of(user_id) if owner_word == "me" else "company"
    account_id = body.get("account_id")
    if account_id is not None:
        if not isinstance(account_id, str) or not ACCOUNT_ID.match(account_id):
            raise BotAccountRefused(422, "account_id must be a bot account id")
        account = await visible_account(ports, user_id, account_id)
        if account.get("platform") != platform:
            raise BotAccountRefused(422, f"bot account {account_id} is a {account.get('platform')} account")
        owner = account["owner"]
        display_name = display_name or account.get("display_name")
    if owner == "company":
        roles = await ports.admin.roles(user_id)
        if not manages_company(roles, sessions_who=ports.settings.sessions_who):
            raise BotAccountRefused(403, "only the admin account may sign in a company bot account")
    return _Asked(platform=platform, owner=owner, display_name=display_name, account_id=account_id)


def _new_record(ports: Ports, user_id: int, session_id: str, asked: _Asked, token: str, *,
                expires_ts: float) -> dict:
    """The session as stored: status `starting`, workload `bs-<session_id>`, its host, the screen's
    password and the token's hash. The token itself is never stored."""
    workload_id = f"bs-{session_id}"
    return {
        "session_id": session_id, "user_id": int(user_id), "owner": asked.owner, "platform": asked.platform,
        "display_name": asked.display_name, "account_id": asked.account_id, "workload_id": workload_id,
        "host": ports.settings.host_for(workload_id), "status": "starting", "detail": None,
        "vnc_password": records.new_vnc_password(), "token_hash": records.token_hash(token),
        "expires_at": records.iso(expires_ts), "expires_ts": expires_ts,
    }


async def _start(ports: Ports, record: dict, token: str, *, lifetime_s: int) -> None:
    """Start the workload in `signin` mode with where to save the profile. A workload that does not
    start leaves the record `failed` with the reason."""
    session_id = record["session_id"]
    env_payload = {
        "mode": "signin", "session_id": session_id, "platform": record["platform"], "token": token,
        "vnc_password": record["vnc_password"],
        "save_url": f"{ports.settings.callback_base}/internal/bot-accounts/sessions/{session_id}/profile",
        "timeout_ms": ports.settings.session_timeout_s * 1000,
    }
    extra_hosts = _signin_extra_hosts(ports)
    if extra_hosts:
        env_payload["extra_hosts"] = extra_hosts
    try:
        await start_browser(ports, record["workload_id"], env_payload, lifetime_s=lifetime_s)
    except BotAccountRefused as e:
        record.update(status="failed", detail=str(e.detail))
        await ports.store.save("session", session_id, record, ttl_s=lifetime_s)
        raise


def _signin_extra_hosts(ports: Ports) -> list:
    """The operator's extra sign-in hosts this session may reach. Each is resolved now; one that does
    not resolve, or resolves to an internal address, is left out and logged
    (`browser_session_extra_host_refused`)."""
    out = []
    for entry in ports.settings.signin_extra_hosts:
        addrs = ports.resolver(entry)
        if not addrs or any(outbound_url.is_blocked_ip(a) for a in addrs):
            log_event("browser_session_extra_host_refused", audience="system", level="warning",
                      span="bot_accounts",
                      fields={"host": entry, "why": "internal address" if addrs else "does not resolve"})
            continue
        out.append(entry)
    return out


async def _opened(ports: Ports, record: dict) -> dict:
    """`{session_id, status, platform, owner, view_path, ws_path, vnc_password, expires_at, view_ticket}`."""
    session_id = record["session_id"]
    return {
        "session_id": session_id, "status": "starting", "platform": record["platform"], "owner": record["owner"],
        "view_path": f"/bot-accounts/sessions/{session_id}/view/vnc.html",
        "ws_path": f"/bot-accounts/sessions/{session_id}/vnc",
        "vnc_password": record["vnc_password"], "expires_at": record["expires_at"],
        "view_ticket": await mint_ticket(ports, record),
    }
