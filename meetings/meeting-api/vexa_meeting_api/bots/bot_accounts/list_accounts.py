"""GET /bot-accounts: a person's own accounts and the company's, each marked mine, usable, default."""
from __future__ import annotations

from vexa_meeting_api.bots.bot_accounts.account_lookup import require_broker
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company, owner_of, usable
from vexa_meeting_api.bots.bot_accounts.default_account import chosen_defaults
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError
from vexa_meeting_api.bots.bot_accounts.ports import Ports


async def list_for(ports: Ports, user_id: int) -> dict:
    """`{accounts, company_bot_use, manages_company}`. A company account is listed only to someone
    who may use or manage it. `manages_company` is the one answer the page shows its company buttons
    from, so roles are read even before the first company account exists."""
    broker = require_broker(ports)
    mine = owner_of(user_id)
    try:
        accounts = await broker.list([mine, "company"], actor=mine)
    except BrokerError as e:
        raise BotAccountRefused(503, str(e)) from None
    policy = ports.policy()
    roles = await ports.admin.roles(user_id)
    manager = manages_company(roles, sessions_who=ports.settings.sessions_who)
    # A company account is listed only to someone who may use it or manage it: to everyone
    # else it does not exist, as for another person's account.
    accounts = [a for a in accounts if a.get("owner") != "company"
                or usable(a, user_id=user_id, policy=policy, roles=roles) or manager]
    chosen = await chosen_defaults(ports, mine)
    out = [{**a, "mine": a.get("owner") == mine,
            "usable": usable(a, user_id=user_id, policy=policy, roles=roles),
            "default": chosen.get(a.get("platform")) == a.get("id")} for a in accounts]
    return {"accounts": out, "company_bot_use": policy, "manages_company": manager}
