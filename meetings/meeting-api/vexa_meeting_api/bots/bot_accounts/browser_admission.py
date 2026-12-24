"""May this person start a browser now. A sign-in session and a check pass the same four gates."""
from __future__ import annotations

from vexa_meeting_api.bots.bot_accounts import session_records as records
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.bots.bot_accounts.session_records import index_member
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.authority import ServiceAuthorityRequest, ServiceAuthorityUnavailable

SESSIONS_ADMIN_ONLY = "browser sessions are open only to this deployment's admin account"
SESSIONS_ADMINS_ONLY = "browser sessions are open only to this deployment's admins"
BROWSERS_FULL = "every sign-in browser on this deployment is in use — try again in a few minutes"
OPENS_EXHAUSTED = "you have opened {limit} sign-in or check browsers in the last hour — try again later"
OPENS_WINDOW_S = 3600


async def sessions_allowed(ports: Ports, user_id: int) -> None:
    """`VEXA_BROWSER_BOTS_WHO`: with sessions narrowed, anyone outside the named roles is refused 403
    before any workload starts."""
    if ports.settings.sessions_who == "all":
        return
    roles = await ports.admin.roles(user_id)
    if not manages_company(roles, sessions_who=ports.settings.sessions_who):
        raise BotAccountRefused(403, SESSIONS_ADMINS_ONLY if ports.settings.sessions_who == "admins"
                                else SESSIONS_ADMIN_ONLY)


async def admit_browser(ports: Ports, user_id: int, kind: str, record_id: str, *,
                        ttl: int, expires_ts: float, now: float) -> None:
    """Hold a place for one browser, or refuse. Order matters: each gate is cheaper to undo than the
    next, and a refusal leaves nothing held."""
    await _may_start_a_bot(ports, user_id, index_member(kind, record_id))
    await _claim(ports, user_id, record_id, ttl=ttl, now=now)
    await _within_cost_bounds(ports, user_id, record_id, index_member(kind, record_id),
                              expires_ts=expires_ts, now=now)


async def release_browser(ports: Ports, user_id: int, kind: str, record_id: str) -> None:
    """Give the place back: out of the open-browser index, and the person may open another."""
    await ports.store.unindex(index_member(kind, record_id))
    await ports.store.release_user(user_id, record_id)


async def _may_start_a_bot(ports: Ports, user_id: int, record: str) -> None:
    """The bot spend gate, asked as a probe: an admit would write a decision and count as a first
    bot. An enforced deny is the 403 body POST /bots answers; an authority that cannot answer is 503.
    Logs `browser_session_not_allowed`."""
    authority = ports.authority
    if authority is None or not getattr(authority, "configured", False):
        return
    ident = f"bot-account-{record}"
    try:
        # PROBE, not admit: an admit writes a decision row, may bootstrap a billing account and
        # counts as "first bot requested"; a probe asks the same question with none of that.
        decision = await authority.decide(ServiceAuthorityRequest.probe(
            user_id=int(user_id), request_id=f"{ident}:probe", service_identity=ident,
            transcription_provider="none", active_concurrency=0))
    except ServiceAuthorityUnavailable:
        raise BotAccountRefused(503, {"code": "service_authority_unavailable",
                                      "reason": "service_authority_unavailable"}) from None
    if decision.enforced and not decision.allow:
        body = {"code": "service_not_allowed", "reason": decision.reason, "decision_id": decision.decision_id}
        if decision.message is not None:
            body["message"] = decision.message
        if decision.action_url is not None:
            body["action_url"] = decision.action_url
        log_event("browser_session_not_allowed", audience="user", level="info", span="bot_accounts",
                  user_id=user_id, fields={"reason": decision.reason})
        raise BotAccountRefused(403, body)


async def _claim(ports: Ports, user_id: int, record_id: str, *, ttl: int, now: float) -> None:
    """One open browser per person (409). A claim whose record is finished, expired or gone is taken over."""
    held = await ports.store.claim_user(user_id, record_id, ttl_s=ttl)
    if held is None:
        return
    prior = await ports.store.load("session", held)
    open_statuses = records.OPEN_STATUSES
    if prior is None:
        prior, open_statuses = await ports.store.load("check", held), records.CHECK_OPEN
    if prior is not None and prior.get("status") in open_statuses and prior.get("expires_ts", 0) > now:
        raise BotAccountRefused(409, f"you already have an open browser session ({held}) — close it first")
    await ports.store.release_user(user_id, held)
    if await ports.store.claim_user(user_id, record_id, ttl_s=ttl) is not None:
        raise BotAccountRefused(409, "you already have an open browser session — close it first")


async def _within_cost_bounds(ports: Ports, user_id: int, record_id: str, member: str, *,
                              expires_ts: float, now: float) -> None:
    """The deployment's open browsers, then this person's opens per hour; 429 over either. A refusal
    at the ceiling spends none of their hourly opens. Logs `browser_session_ceiling`,
    `browser_session_rate_limited`."""
    if not await ports.store.admit(member, expires_ts, cap=ports.settings.max_browsers):
        await ports.store.release_user(user_id, record_id)
        log_event("browser_session_ceiling", audience="system", level="warning", span="bot_accounts",
                  user_id=user_id, fields={"max_browsers": ports.settings.max_browsers})
        raise BotAccountRefused(429, BROWSERS_FULL)
    if ports.settings.opens_per_hour > 0 and not await ports.store.rate_hit(user_id, now, window_s=OPENS_WINDOW_S,
                                                                          limit=ports.settings.opens_per_hour):
        await ports.store.unindex(member)
        await ports.store.release_user(user_id, record_id)
        log_event("browser_session_rate_limited", audience="system", level="warning", span="bot_accounts",
                  user_id=user_id, fields={"limit": ports.settings.opens_per_hour})
        raise BotAccountRefused(429, OPENS_EXHAUSTED.format(limit=ports.settings.opens_per_hour))
