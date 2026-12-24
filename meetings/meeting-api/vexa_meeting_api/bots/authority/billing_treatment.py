"""The billing treatment an admission fixes: read off the decision, kept on the meeting, never interpreted."""
from __future__ import annotations

import logging
from typing import Any, Optional

from vexa_meeting_api.bots.authority.contract import BILLING_TREATMENTS

_log = logging.getLogger("meeting_api.service_authority.models")


def clean_billing_treatment(value: Any, *, allow: Any) -> Optional[str]:
    """The admission's billing treatment, or None. A value this service does not know becomes None, and
    the ledger treats the meeting as unresolved, so that a newer deciding service never turns an
    admission into "authority unavailable". A denied decision admits nothing and carries none."""
    if value is None or allow is not True:
        return None
    if isinstance(value, str) and value in BILLING_TREATMENTS:
        return value
    _log.debug("service-authority billing_treatment not understood — ignored")
    return None
