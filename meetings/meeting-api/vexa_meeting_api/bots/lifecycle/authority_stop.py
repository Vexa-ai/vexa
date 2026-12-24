"""Why the service authority ended a call. `completion_reason` says `stopped` for that as for a person's own stop."""
from __future__ import annotations

from typing import Any, Optional


def authority_stop_reason(data: Any) -> Optional[str]:
    """The authority's reason code when its decision stopped this run, else None.

    A denied minute replayed after the run had ended (`teardown_skipped`) stopped nothing."""
    decision = data.get("service_authority") if isinstance(data, dict) else None
    if not isinstance(decision, dict) or decision.get("teardown_skipped"):
        return None
    if decision.get("allow") is not False or decision.get("enforced") is not True:
        return None
    if decision.get("stop_scope") != "billable_service":
        return None
    reason = decision.get("reason")
    return reason if isinstance(reason, str) and reason else None
