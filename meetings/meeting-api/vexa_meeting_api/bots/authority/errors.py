"""How asking the authority fails."""
from __future__ import annotations

from typing import Any, Optional

from vexa_meeting_api.bots.authority.caller_words import caller_fields


class ServiceAuthorityDenied(Exception):
    """A configured authority returned an enforced deny. It carries the deciding service's own words so
    the HTTP edge can hand them to the caller."""

    def __init__(
        self,
        reason: str,
        decision_id: str,
        message: Optional[str] = None,
        action_url: Optional[str] = None,
    ) -> None:
        self.reason = reason
        self.decision_id = decision_id
        self.message = message
        self.action_url = action_url
        super().__init__(reason)

    def caller_fields(self) -> dict[str, Any]:
        """The message and action URL that are present."""
        return caller_fields(self.message, self.action_url)


class ServiceAuthorityUnavailable(Exception):
    """A configured authority could not return a trustworthy decision."""


class ServiceAuthorityUnreachable(ServiceAuthorityUnavailable):
    """It gave no answer at all: no connection, a timeout, or a 5xx. A bot already in its meeting may
    stay through this, where the deployment says so; an answer that cannot be trusted never keeps it."""


class ServiceAuthorityNoVerdict(ServiceAuthorityUnavailable):
    """It refused the call itself (401, 403, 404 or 429): a wrong secret, a clock out of step, a missing
    route or a rate limit, and no decision on the customer. A bot already in its meeting is treated as
    when the authority cannot be reached; a new bot is refused, as for any answer without a decision."""


class ServiceAuthorityConfigInvalid(ValueError):
    """The authority's configuration cannot be used. The service does not start."""
