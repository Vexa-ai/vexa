"""Who may send audio: a caller that holds the service's one token."""
from __future__ import annotations

import hmac
import logging
from typing import Awaitable, Callable, Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyHeader

logger = logging.getLogger(__name__)

REFUSED = "Invalid or missing API token"
BEARER = "Bearer "


def token_check(token: str) -> Callable[..., Awaitable[None]]:
    """The dependency of the transcription route: 401 unless `X-API-Key` or `Authorization: Bearer`
    carries `token`. An empty `token` lets every request in, with a warning."""

    async def check(request: Request,
                    api_key: Optional[str] = Depends(APIKeyHeader(name="X-API-Key", auto_error=False))) -> None:
        if not token:
            logger.warning("API_TOKEN not configured - allowing all requests")
            return
        authorization = request.headers.get("Authorization", "")
        bearer = authorization.removeprefix(BEARER).strip() if authorization.startswith(BEARER) else None
        if not (_same(api_key, token) or _same(bearer, token)):
            logger.warning(f"Invalid or missing API token - X-API-Key: {api_key is not None}, "
                           f"Authorization: {bool(authorization)}")
            raise HTTPException(status_code=401, detail=REFUSED)

    return check


def _same(presented: Optional[str], token: str) -> bool:
    """Compared in constant time, so the answer's delay says nothing about the token."""
    return bool(presented) and hmac.compare_digest(presented.encode(), token.encode())
