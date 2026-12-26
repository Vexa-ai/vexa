"""Which age applies to a meeting, and whether the meeting is past it. No database, no clock of its own."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Mapping, Optional

#: A hundred years: past any use, and short enough for the arithmetic of dates.
MAX_DAYS = 36500

#: ``{(scope, target): days}``, scope ``account`` or ``workspace``.
Policies = Mapping[tuple[str, str], int]


def days_for(user_id: int, workspace_id: Optional[str], policies: Policies, default: Optional[int]) -> Optional[int]:
    """The workspace's age, else the account's, else the install's. None: the meeting is kept."""
    if workspace_id and ("workspace", workspace_id) in policies:
        return policies["workspace", workspace_id]
    return policies.get(("account", str(user_id)), default)


def shortest(policies: Policies, default: Optional[int]) -> Optional[int]:
    """The least age anybody set: nothing younger can be past its own. None: no age is set at all."""
    return min([*policies.values(), *([default] if default is not None else [])], default=None)


def is_past(ended: Optional[datetime], days: Optional[int], now: datetime) -> bool:
    """Whether a meeting that ended at ``ended`` is older than ``days``. Without a time or an age it is not."""
    return ended is not None and days is not None and ended < now - timedelta(days=days)
