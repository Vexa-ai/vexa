"""The webhooks routes: a person reads the history of deliveries to their own endpoint."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Header, Query

from vexa_meeting_api.events.webhooks.ports import DeliveryLedger


def build_router(delivery_ledger: DeliveryLedger) -> APIRouter:
    """The router `app.py` mounts. `X-User-Id` is set by the gateway from the resolved key."""
    router = APIRouter()

    @router.get("/webhooks/deliveries")
    async def list_deliveries(
        x_user_id: Optional[str] = Header(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ):
        """`{deliveries: [...]}`, newest first."""
        deliveries = await delivery_ledger.list(x_user_id, limit=limit) if x_user_id else []
        return {"deliveries": deliveries}

    return router
