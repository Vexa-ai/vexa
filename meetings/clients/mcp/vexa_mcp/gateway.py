"""The one way out: a call to the gateway with the caller's key and the identity and trace it came with."""
from __future__ import annotations

from typing import Any, Dict, Optional

import httpx
from fastapi import HTTPException

from . import obs as obs_mod
from . import reentry as reentry_mod
from .register import TOOL_TIMEOUT_S
from .tool_errors import unwrap_detail


class Gateway:
    def __init__(self, base_url: str, transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.base_url = base_url
        self.transport = transport

    def _headers(self, api_key: str) -> Dict[str, str]:
        return {"X-API-Key": api_key, "Content-Type": "application/json", **reentry_mod.headers(),
                **obs_mod.headers()}

    @staticmethod
    def _upstream_failed(method: str, url: str, **outcome: Any) -> None:
        # Method and path only: the query can carry what a caller searched for.
        obs_mod.log_event("upstream_failed", level="warning",
                          fields={"method": method, "path": httpx.URL(url).path, **outcome})

    async def request(
        self,
        method: str,
        url: str,
        api_key: str,
        payload: Optional[dict] = None,
        params: Optional[dict] = None,
        timeout: float = TOOL_TIMEOUT_S,
    ):
        try:
            async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
                response = await client.request(
                    method, url, headers=self._headers(api_key), params=params, json=payload,
                )
                response.raise_for_status()
                if not response.content:
                    return {}
                return response.json()
        except httpx.HTTPStatusError as http_err:
            if http_err.response.status_code >= 500:
                self._upstream_failed(method, url, status=http_err.response.status_code)
            # THE ENVELOPE STOPS DOUBLING HERE. Upstream already answers `{"detail": {…}}`; handing
            # that whole body to `HTTPException(detail=…)` makes THIS service answer
            # `{"detail": {"detail": {…}}}`, and every hop that re-raises adds another layer. Unwrap
            # to the innermost object so the depth is a constant one, whatever the chain did.
            detail: Any
            try:
                detail = unwrap_detail(http_err.response.json())
            except Exception:
                detail = http_err.response.text
            raise HTTPException(status_code=http_err.response.status_code, detail=detail)
        except httpx.TimeoutException as exc:
            self._upstream_failed(method, url, error=type(exc).__name__)
            raise HTTPException(status_code=504, detail="Request timed out")
        except httpx.RequestError as req_err:
            self._upstream_failed(method, url, error=type(req_err).__name__)
            raise HTTPException(status_code=503, detail=f"Request failed: {req_err}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Unexpected error: {e}")
