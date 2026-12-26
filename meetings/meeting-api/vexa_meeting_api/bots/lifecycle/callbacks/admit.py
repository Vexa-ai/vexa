"""Who may post to each callback door.

A bot presents the MeetingToken made for its own session; the runtime signs its body. A door with no key
refuses everyone, unless it was opened on purpose (`open`), which only the in-process harness does.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound import meeting_token, replay_guard
from vexa_meeting_api.machinery.infra.logs import log_event

NO_CREDENTIAL_CONFIGURED = "no_credential_configured"
UNAUTHENTICATED = "unauthenticated"
REPLAYED = "replayed"


@dataclass
class BotDoor:
    """Admits a bot for its own session, or the internal tier (`x-internal-secret`)."""

    callback_secret: Optional[str]
    internal_secret: Optional[str]
    open: bool = False

    def refusal(self, request: Request, body: object, *, event: str, span: str) -> Optional[JSONResponse]:
        """None when admitted; otherwise the 401, with the reason logged as `event`."""
        reason = self._why_refused(request, body)
        return None if reason is None else _refused("bot session credential required", event, span, reason)

    def _why_refused(self, request: Request, body: object) -> Optional[str]:
        """The bearer token must be signed with the key derived from `callback_secret` and bound to the
        body's `connection_id`."""
        presented = request.headers.get("x-internal-secret") or ""
        if (self.internal_secret and presented
                and hmac.compare_digest(presented.encode(), self.internal_secret.encode())):
            return None
        if not self.callback_secret:
            return None if self.open else NO_CREDENTIAL_CONFIGURED
        scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return UNAUTHENTICATED
        connection_id = body.get("connection_id") if isinstance(body, dict) else None
        try:
            meeting_token.admit_session(token.strip(), session_uid=connection_id, secret=self.callback_secret)
        except meeting_token.InvalidMeetingToken:
            return UNAUTHENTICATED
        return None


@dataclass
class RuntimeDoor:
    """Admits a body the runtime signed for this URL, now, and that was not accepted before."""

    secret: Optional[str]
    open: bool = False

    async def refusal(self, request: Request, body: Any) -> Optional[JSONResponse]:
        """None when admitted; otherwise the 401, with the reason logged."""
        reason = await self._why_refused(request, body)
        return None if reason is None else _refused(
            "runtime signature required", "runtime_callback_rejected", "runtime.callback", reason)

    async def _why_refused(self, request: Request, body: Any) -> Optional[str]:
        if not self.secret:
            return None if self.open else NO_CREDENTIAL_CONFIGURED
        signature = request.headers.get(replay_guard.HEADER) or ""
        reason = replay_guard.check(self.secret, body, signature, str(request.url))
        if reason is not None:
            return reason
        return None if await _guard_of(request).first(signature.strip()) else REPLAYED


def _guard_of(request: Request) -> replay_guard.ReplayGuard:
    """The app's one replay guard. Shared by its replicas when the app has its Redis client."""
    state = request.app.state
    guard = getattr(state, "runtime_replay_guard", None)
    if guard is None:
        guard = state.runtime_replay_guard = replay_guard.ReplayGuard(getattr(state, "pipeline_redis", None))
    return guard


def _refused(detail: str, event: str, span: str, reason: str) -> JSONResponse:
    log_event(event, audience="system", level="warning", span=span, fields={"reason": reason})
    return JSONResponse(status_code=401, content={"status": "error", "detail": detail})
