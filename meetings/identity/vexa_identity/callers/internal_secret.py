"""Another service of the same deployment: `X-Internal-Secret` must equal `INTERNAL_API_SECRET`.

There is one check and no way round it. The service does not start without the secret, and the check
reads the setting on every call, so the value in force now is the one compared.
"""
from __future__ import annotations

import hmac
import os

from fastapi import HTTPException, Request, status


def check_internal(request: Request) -> None:
    """Fail closed: no secret configured is 503, a wrong or missing header is 403."""
    secret = internal_secret()
    if not secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="INTERNAL_API_SECRET not configured")
    provided = request.headers.get("X-Internal-Secret", "")
    if not hmac.compare_digest(provided, secret):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Invalid internal secret")


def internal_secret() -> str:
    """The shared secret in force now (`INTERNAL_API_SECRET`), or empty."""
    return os.environ.get("INTERNAL_API_SECRET", "")
