"""Every way a bot-account request fails: one refusal the routes answer with, and the faults of the store of accounts."""
from __future__ import annotations

from vexa_meeting_api.bots.session_profile import AccountRefused

#: The answer every bot-account route gives on a deployment that keeps no accounts.
NOT_CONFIGURED = "bot accounts are not configured on this deployment"


class BotAccountRefused(AccountRefused):
    """A request refused by a rule. `status` and `detail` are the HTTP answer, word for word."""


class BrokerError(Exception):
    """The store of saved accounts did not answer, or answered unusably."""


class BrokerNotFound(BrokerError):
    """The store holds no such bot account."""


class BrokerConflict(BrokerError):
    """A put named an account whose owner or platform differs from the stored one."""


class BrokerPreconditionFailed(BrokerError):
    """A write-back named a sign-in the account is no longer at, or the account is not `ok`."""


class BrokerNotConfigured(BrokerError):
    """Only one of the store's URL and its key file is set, or the key file is unusable. Refuses the boot."""
