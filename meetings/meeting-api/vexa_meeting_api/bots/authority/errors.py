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
    """It gave no answer at all: no connection, a timeout, or a 5xx. Only this may keep a bot in its
    meeting; an answer that cannot be trusted never does."""


class ServiceAuthorityConfigInvalid(ValueError):
    """The authority's configuration cannot be used. The service does not start."""
