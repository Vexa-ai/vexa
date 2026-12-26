"""DELETE /bot-accounts/{id}: remove a saved account."""
from __future__ import annotations

from vexa_meeting_api.bots.bot_accounts.account_lookup import visible_account
from vexa_meeting_api.bots.bot_accounts.company_policy import manages_company
from vexa_meeting_api.bots.bot_accounts.errors import BotAccountRefused, BrokerError
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event


async def delete_account(ports: Ports, user_id: int, account_id: str) -> dict:
    """`{account_id, deleted: true}`. A company account needs someone who manages company accounts
    (403). Logs `bot_account_deleted`."""
    account = await visible_account(ports, user_id, account_id)
    if account["owner"] == "company":
        roles = await ports.admin.roles(user_id)
        if not manages_company(roles, sessions_who=ports.settings.sessions_who):
            raise BotAccountRefused(403, "only the admin account may delete a company bot account")
    try:
        await ports.broker.delete(account_id, actor=account["owner"])
    except BrokerError as e:
        raise BotAccountRefused(502, str(e)) from None
    log_event("bot_account_deleted", audience="user", span="bot_accounts", user_id=user_id,
              fields={"account_id": account_id, "owner": account["owner"],
                      "platform": account.get("platform")})
    return {"account_id": account_id, "deleted": True}
