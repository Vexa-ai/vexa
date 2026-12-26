"""Check that a saved account is still signed in: a browser restores it, looks, and reports."""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.account_lookup import SERVICE_ACTOR, get_account, require_broker, visible_account
from vexa_meeting_api.bots.bot_accounts.browser_admission import (
    admit_browser,
    release_browser,
    sessions_allowed,
)
from vexa_meeting_api.bots.bot_accounts.browser_workload import start_browser
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError, BrokerNotFound
from vexa_meeting_api.bots.bot_accounts.platforms import SESSION_ID
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event


async def verify(ports: Ports, user_id: int, account_id: str) -> dict:
    """Start a check: `{account_id, check_id, status: "checking"}`. A check is a browser too, so it
    passes the same admission as a sign-in session. A company account needs someone who manages
    company accounts (403). Logs `bot_account_check_started`."""
    await sessions_allowed(ports, user_id)
    account = await visible_account(ports, user_id, account_id)
    await _may_check(ports, user_id, account)

    now = ports.clock()
    check_id = records.new_id()
    timeout = ports.settings.check_timeout_s
    ttl = timeout + records.RECORD_MARGIN_S
    await admit_browser(ports, user_id, "check", check_id, ttl=ttl, expires_ts=now + timeout, now=now)
    await _start_check(ports, user_id, check_id, account_id, account, ttl=ttl, expires_ts=now + timeout)
    return {"account_id": account_id, "check_id": check_id, "status": "checking"}


async def check_profile(ports: Ports, check_id: str, token: str) -> list:
    """The account's profile files, for the check browser's restore."""
    rec = await _open_check(ports, check_id, token)
    _account, files = await get_account(ports, rec["account_id"], actor=SERVICE_ACTOR)
    return files


async def check_result(ports: Ports, check_id: str, token: str, body: Any) -> tuple[dict, Optional[str]]:
    """The browser's verdict `{logged_in, detail}` sets the account `ok` or `signed_out`. An account that
    was `ok` when the check started and is still signed in is left as it is: a check is no new sign-in,
    so the sign-in's `verified_at`, which running bots write back under, stays. Returns
    `{account_id, state}` and the workload to stop once the answer is sent. Logs `bot_account_verified`."""
    rec = await _open_check(ports, check_id, token)
    if not isinstance(body, dict) or not isinstance(body.get("logged_in"), bool):
        raise BotAccountRefused(422, "body must be {logged_in: bool, detail: str}")
    detail = body.get("detail")
    detail = detail[:500] if isinstance(detail, str) else None
    state = "ok" if body["logged_in"] else "signed_out"
    try:
        if not (state == "ok" and rec.get("account_state") == "ok"):
            await ports.broker.state(rec["account_id"], state, actor=SERVICE_ACTOR)
    except BrokerNotFound:
        raise BotAccountRefused(404, "no such bot account") from None
    except BrokerError as e:
        raise BotAccountRefused(502, str(e)) from None
    rec.update(status="done", detail=detail)
    ttl = max(1, int(rec["expires_ts"] - ports.clock()) + records.RECORD_MARGIN_S)
    await ports.store.save("check", check_id, rec, ttl_s=ttl)
    await release_browser(ports, rec["user_id"], "check", check_id)
    log_event("bot_account_verified", audience="user", span="bot_accounts", user_id=rec["user_id"],
              fields={"account_id": rec["account_id"], "state": state})
    return {"account_id": rec["account_id"], "state": state}, rec.get("workload_id")


async def _may_check(ports: Ports, user_id: int, account: dict) -> None:
    """A check on a company account starts a browser on the shared pool, so it takes the same right as
    signing one in or deleting it."""
    if account["owner"] == "company":
        roles = await ports.admin.roles(user_id)
        if not manages_company(roles, sessions_who=ports.settings.sessions_who):
            raise BotAccountRefused(403, "only those who manage company bot accounts may check one")


async def _start_check(ports: Ports, user_id: int, check_id: str, account_id: str, account: dict, *,
                       ttl: int, expires_ts: float) -> None:
    """Store the check record (workload `bc-<check_id>`) and start the workload in `verify` mode
    with where to restore from and where to report. A workload that does not start leaves the record
    `failed` and gives the place back."""
    token = records.new_token()
    workload_id = f"bc-{check_id}"
    rec = {"check_id": check_id, "user_id": int(user_id), "account_id": account_id,
           "platform": account["platform"], "account_state": account.get("state"),
           "workload_id": workload_id, "status": "checking",
           "detail": None, "token_hash": records.token_hash(token), "expires_at": records.iso(expires_ts),
           "expires_ts": expires_ts}
    await ports.store.save("check", check_id, rec, ttl_s=ttl)
    base = ports.settings.callback_base
    env_payload = {
        "mode": "verify", "session_id": check_id, "platform": account["platform"], "token": token,
        "restore_url": f"{base}/internal/browser-session-check/{check_id}",
        "result_url": f"{base}/internal/bot-accounts/checks/{check_id}",
        "timeout_ms": ports.settings.check_timeout_s * 1000,
    }
    try:
        await start_browser(ports, workload_id, env_payload, lifetime_s=ttl)
    except BotAccountRefused:
        rec.update(status="failed")
        await ports.store.save("check", check_id, rec, ttl_s=ttl)
        await release_browser(ports, user_id, "check", check_id)
        raise
    log_event("bot_account_check_started", audience="user", span="bot_accounts", user_id=user_id,
              fields={"account_id": account_id, "check_id": check_id})


async def _open_check(ports: Ports, check_id: str, token: str) -> dict:
    """The check this token belongs to: 401 for a wrong token, 409 once it is no longer open."""
    require_broker(ports)
    rec = await ports.store.load("check", check_id) if SESSION_ID.match(check_id or "") else None
    if rec is None or not records.token_matches(token, rec.get("token_hash")):
        raise BotAccountRefused(401, "invalid check token")
    if rec.get("status") not in records.CHECK_OPEN or rec.get("expires_ts", 0) <= ports.clock():
        raise BotAccountRefused(409, "this check is no longer open")
    return rec
