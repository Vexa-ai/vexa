"""A person's account is being erased: their saved sign-ins and their chosen defaults go from the store.

Company accounts are the company's and stay. A store that fails raises, so the caller does not take the
erasure for done."""
from __future__ import annotations

from fastapi import HTTPException

from vexa_meeting_api.bots.bot_accounts.company_policy import owner_of
from vexa_meeting_api.bots.bot_accounts.errors import BrokerError
from vexa_meeting_api.bots.bot_accounts.ports import Ports
from vexa_meeting_api.machinery.infra.logs import log_event


async def forget_person(ports: Ports, user_id: int) -> int:
    """Returns how many saved sign-ins were removed. 409, and no sign-in is removed, while a sign-in browser of
    this person is open: it saves its profile without asking who they are."""
    if ports.broker is None:
        return 0
    if await ports.store.holder(user_id) is not None:
        raise HTTPException(status_code=409, detail="a sign-in browser of this account is open; the deletion goes on when it is closed")
    owner = owner_of(user_id)
    saved = await ports.broker.list([owner], actor=owner)
    for account in saved:
        await ports.broker.delete(account["id"], actor=owner)
    for platform in await ports.broker.defaults(owner, actor=owner):
        await ports.broker.set_default(owner, platform, None, actor=owner)
    if await ports.broker.list([owner], actor=owner):
        raise BrokerError("a saved sign-in is still listed after its delete")
    if saved:
        log_event("bot_accounts_forgotten", audience="system", span="account.erase", user_id=user_id,
                  fields={"accounts": len(saved)})
    return len(saved)
