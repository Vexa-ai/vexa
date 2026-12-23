"""The minutes a bot ran while the service authority could not be reached, kept in
``meeting.data.service_authority``. One rule for the SQL repository and the in-memory one."""
from __future__ import annotations

from datetime import datetime


def settle_debt_entry(metadata: dict, boundary: str) -> None:
    """Settle the debt entry for ``boundary`` (if any) on the persisted row.

    ``debt_boundaries`` stays on the row (``[]`` once empty), ``debt_open``
    says whether any entry remains, and ``debt_settled_count`` counts every
    entry a real decision has settled.
    """
    debt = metadata.get("debt_boundaries")
    if not isinstance(debt, list):
        return
    remaining = [
        item for item in debt
        if not (isinstance(item, dict) and item.get("boundary") == boundary)
    ]
    settled = len(debt) - len(remaining)
    metadata["debt_boundaries"] = remaining
    metadata["debt_open"] = bool(remaining)
    metadata["debt_settled_count"] = (
        int(metadata.get("debt_settled_count") or 0) + settled
    )


def book_debt_entry(metadata: dict, request) -> bool:
    """Append ``request``'s minute to ``debt_boundaries`` in place.

    Refused for another service identity, a boundary at or before
    ``last_boundary_at``, or one already listed.  Returns whether it is new.
    """
    if metadata.get("service_identity") != request.service_identity:
        return False
    prior = metadata.get("last_boundary_at")
    if prior and datetime.fromisoformat(
        prior.replace("Z", "+00:00")
    ) >= request.boundary_at:
        return False
    boundary = request.boundary_at.isoformat()
    debt = metadata.get("debt_boundaries")
    debt = list(debt) if isinstance(debt, list) else []
    if any(isinstance(i, dict) and i.get("boundary") == boundary for i in debt):
        return False
    debt.append({
        "boundary": boundary,
        "request_id": request.request_id,
        "active_concurrency": request.active_concurrency,
    })
    metadata["debt_boundaries"] = debt
    metadata["debt_open"] = True
    metadata.setdefault("debt_settled_count", 0)
    return True
