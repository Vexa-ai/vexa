"""Read one saved account for a person: the same 404 whether it is unknown or somebody else's."""
from __future__ import annotations

from vexa_meeting_api.bots.bot_accounts.company_policy import owner_of, visible
from vexa_meeting_api.bots.bot_accounts.errors import NOT_CONFIGURED, BotAccountRefused, BrokerError, BrokerNotFound
from vexa_meeting_api.bots.bot_accounts.platforms import ACCOUNT_ID
from vexa_meeting_api.bots.bot_accounts.ports import BrokerClient, Ports

NO_SUCH_ACCOUNT = "no such bot account"
#: The actor named to the store for a read or write made for a bot or a check, not for a person.
SERVICE_ACTOR = "meeting-api"


def require_broker(ports: Ports) -> BrokerClient:
    """The store of saved accounts, or 409 `NOT_CONFIGURED`."""
    if ports.broker is None:
        raise BotAccountRefused(409, NOT_CONFIGURED)
    return ports.broker


async def get_account(ports: Ports, account_id: str, *, actor: str) -> tuple[dict, list]:
    """The account and its profile files. 404 for a malformed or unknown id, 503 when the store fails."""
    broker = require_broker(ports)
    if not ACCOUNT_ID.match(account_id or ""):
        raise BotAccountRefused(404, NO_SUCH_ACCOUNT)
    try:
        return await broker.get(account_id, actor=actor)
    except BrokerNotFound:
        raise BotAccountRefused(404, NO_SUCH_ACCOUNT) from None
    except BrokerError as e:
        raise BotAccountRefused(503, str(e)) from None


async def visible_account(ports: Ports, user_id: int, account_id: str) -> dict:
    """The account, when it is this person's or the company's; 404 otherwise."""
    account, _files = await get_account(ports, account_id, actor=owner_of(user_id))
    if not visible(account, user_id):
        raise BotAccountRefused(404, NO_SUCH_ACCOUNT)
    return account
