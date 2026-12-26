"""The authority over HTTP: the exact request bytes are signed with a timestamp, and the answer is
taken only when it is bound to that request and fresh."""
from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Optional

import httpx

from vexa_meeting_api.bots.authority.config import ServiceAuthorityConfig
from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.errors import (
    ServiceAuthorityNoVerdict,
    ServiceAuthorityUnavailable,
    ServiceAuthorityUnreachable,
)
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest

HEADER_SIGNATURE = "X-Webhook-Signature"     # "sha256=" + HMAC-SHA256 of "<timestamp>.<body>" with the secret
HEADER_TIMESTAMP = "X-Webhook-Timestamp"     # unix seconds

#: Answers that refuse the call itself and say nothing about the customer.
NO_VERDICT_STATUSES = frozenset({401, 403, 404, 429})

logger = logging.getLogger(__name__)


class HttpServiceAuthority:
    configured = True

    def __init__(
        self,
        config: ServiceAuthorityConfig,
        *,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.config = config
        self.mode = config.mode
        self.continue_when_unavailable = config.continuation_on_unavailable == "continue"
        self._client = client

    async def decide(self, request: ServiceAuthorityRequest) -> ServiceAuthorityDecision:
        """Posts the request and parses the decision. No connection, a timeout or a 5xx raises
        ServiceAuthorityUnreachable; 401, 403, 404 or 429 raises ServiceAuthorityNoVerdict; any other failure
        (another status outside 2xx, a body the contract does not allow) raises ServiceAuthorityUnavailable."""
        body = request.to_json_bytes()
        headers = self._signed_headers(body)
        try:
            return self._decision(await self._post(body, headers), request)
        except ServiceAuthorityUnavailable:
            raise
        except httpx.TransportError as exc:      # no connection, a broken one, or a timeout
            raise ServiceAuthorityUnreachable("configured service authority is unreachable") from exc
        except Exception as exc:                 # a refusal of the call, or an answer not to be trusted
            raise ServiceAuthorityUnavailable(
                "configured service authority gave no trustworthy decision"
            ) from exc

    def _signed_headers(self, body: bytes) -> dict[str, str]:
        """Bearer secret, content type, and the timestamped signature of exactly these bytes."""
        timestamp = str(int(time.time()))
        digest = hmac.new(
            self.config.secret.encode("utf-8"),
            timestamp.encode("ascii") + b"." + body,
            hashlib.sha256,
        ).hexdigest()
        return {
            "Authorization": f"Bearer {self.config.secret}",
            "Content-Type": "application/json",
            HEADER_SIGNATURE: f"sha256={digest}",
            HEADER_TIMESTAMP: timestamp,
        }

    async def _post(self, body: bytes, headers: dict[str, str]) -> httpx.Response:
        """One POST within the configured timeout, on the injected client or one of its own."""
        timeout = self.config.timeout_seconds
        if self._client is not None:
            return await self._client.post(self.config.url, content=body, headers=headers, timeout=timeout)
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(self.config.url, content=body, headers=headers)

    def _decision(self, response: httpx.Response, request: ServiceAuthorityRequest) -> ServiceAuthorityDecision:
        """The 2xx body as a decision for ``request``; enforced only in mode "enforce"."""
        if response.status_code >= 500:
            raise ServiceAuthorityUnreachable(f"authority returned HTTP {response.status_code}")
        if response.status_code in NO_VERDICT_STATUSES:
            logger.error("service_authority_call_refused status=%s action=%s: no decision on the customer; "
                         "check the authority's secret, clock and route", response.status_code, request.action)
            raise ServiceAuthorityNoVerdict(f"authority refused the call with HTTP {response.status_code}")
        if not 200 <= response.status_code < 300:
            raise ValueError(f"authority returned HTTP {response.status_code}")
        return ServiceAuthorityDecision.from_wire(
            response.json(),
            request=request,
            now=datetime.now(timezone.utc),
            max_age_seconds=self.config.response_max_age_seconds,
            enforced=self.config.mode == "enforce",
        )
