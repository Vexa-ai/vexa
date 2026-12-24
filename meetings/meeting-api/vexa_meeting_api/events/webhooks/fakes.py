"""A stand-in for the delivery ledger, so webhooks runs alone: the rows are kept in memory."""
from __future__ import annotations

from typing import Any, Dict, List

from vexa_meeting_api.events.webhooks.ledger import DEFAULT_MAX_PER_USER, only_allowed_fields


class InMemoryDeliveryLedger:
    """In-process per-user ledger (the app-factory / conformance default; no redis)."""

    def __init__(self, max_per_user: int = DEFAULT_MAX_PER_USER):
        self.max_per_user = max_per_user
        self._by_user: Dict[str, List[Dict[str, Any]]] = {}

    async def record(self, user_id: Any, record: Dict[str, Any]) -> None:
        if user_id is None:
            return
        rows = self._by_user.setdefault(str(user_id), [])
        rows.insert(0, only_allowed_fields(record))  # newest first
        del rows[self.max_per_user:]  # cap

    async def list(self, user_id: Any, limit: int = DEFAULT_MAX_PER_USER) -> List[Dict[str, Any]]:
        if user_id is None:
            return []
        return list(self._by_user.get(str(user_id), [])[:limit])
