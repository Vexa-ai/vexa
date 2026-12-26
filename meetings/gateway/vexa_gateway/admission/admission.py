"""Admission: may the caller of this request reach the row it matched?

The one place where a key is resolved and the signed identity is put on a request. A request that passes
leaves with the headers the service behind the row believes; one that does not leaves with a refusal that
says which rule stopped it.
"""
from __future__ import annotations

import json
from typing import Mapping, Optional, Tuple

from fastapi import Request, Response

from vexa_gateway.admission import identity_token
from vexa_gateway.admission.delegation import (McpReentry, delegated_route_response, is_delegated,
                                               reentry_unlisted_response, shared_delegation,
                                               shared_route_response)
from vexa_gateway.logs import (TRACE_HEADER, get_trace_id, log_event, session_of_validation, set_session,
                               set_user_id)
from vexa_gateway.ports import Authorizer, AuthUnavailable
from vexa_gateway.route_table import Assembly, required_scopes, route_key

Admitted = Tuple[Optional[dict], Optional[Response]]   # (headers to forward, None) or (None, refusal)
Resolved = Tuple[Optional[dict], Optional[Response]]   # (the user, None) or (None, refusal)

# Headers a service reads as authority, which a caller may therefore never send: the resolved identity
# (`x-user-*`) and its signature, the internal tier's secret, and Identity's admin key. Matched by family,
# so a new internal header is stripped without being listed here.
AUTHORITY_HEADER_PREFIXES = ("x-user-", "x-internal-", "x-vexa-internal-")
AUTHORITY_HEADER_EXACT = frozenset({"x-admin-api-key", identity_token.HEADER})

#: Headers of the caller's own connection, which the forward sets anew.
CONNECTION_HEADERS = frozenset({"host", "content-length", "transfer-encoding"})


class Admission:
    """Admits requests against one route table."""

    def __init__(self, authorizer: Authorizer, table: Assembly, *, identity_key=None, rate_limiter=None) -> None:
        self._authorizer = authorizer
        self._table = table
        self._identity_key = identity_key
        self._rate_limiter = rate_limiter
        self._reentry = McpReentry(identity_key)

    async def admit(self, method: str, request: Request, *, api_key: Optional[str] = None) -> Admitted:
        """Admit the caller of ``request``, or refuse.

        ``api_key`` is given by a route whose clients carry the key somewhere other than ``x-api-key`` (MCP
        clients send ``Authorization: Bearer``).
        """
        key = api_key if api_key is not None else request.headers.get("x-api-key")
        user, refusal = await self.resolve(key)
        if refusal is not None:
            return None, refusal
        self.bind_to_trace(user)

        # A valid key could otherwise send unlimited requests: the limit on bots does not bound them.
        if self._rate_limiter is not None and not self._rate_limiter.allow(str(user["user_id"])):
            return None, rate_limited_response()

        refusal = self._refuse_delegation(method, request, key, user) or self._refuse_scope(method, request, user)
        if refusal is not None:
            return None, refusal
        self._log("request_accepted", method, request, user, level="info")
        return self._forwarded_headers(request, key, user), None

    async def resolve(self, api_key: Optional[str]) -> Resolved:
        """The user a key belongs to, as Identity answers it, or the refusal.

        When Identity cannot be reached the answer is a 503 the caller can retry, never a 401 that blames a
        valid key.
        """
        if not api_key:
            return None, _refusal(401, {"detail": "Missing API key"})
        try:
            user = await self._authorizer.resolve(api_key)
        except AuthUnavailable as error:
            return None, auth_unavailable_response(error, span="auth")
        if not user:
            return None, _refusal(401, {"detail": "Invalid API key"})
        return user, None

    @staticmethod
    def bind_to_trace(user: Mapping) -> None:
        """Every later log line of this request carries the user and, for a worker's token, its session."""
        set_user_id(user["user_id"])
        set_session(session_of_validation(user))

    def admits_mcp_reentry(self, request: Request, user: Mapping) -> bool:
        """Is this the MCP calling back into a row its tools call, on a request this gateway admitted?

        Both halves are required: a valid re-entry on any other row is refused.
        """
        return route_key(request) in self._table.mcp_reentry and self._reentry.admits(request, user)

    def refuses_shared(self, request: Request, user: Mapping) -> bool:
        """Is this a delegation whose turn other people read, on a row not declared ``shared: allow``?"""
        return shared_delegation(user) and route_key(request) not in self._table.shared_allow

    def _refuse_delegation(self, method: str, request: Request, key: str, user: dict) -> Optional[Response]:
        """A worker's delegation token reaches a row that says ``delegation``, or one that says
        ``mcp_reentry`` when the MCP itself calls back; if others read the worker's turn, only a row that
        also says ``shared: allow``. The tools a worker is offered are narrowed elsewhere; this is the
        boundary, since a worker can present its token here directly."""
        if not is_delegated(key, user):
            return None
        if route_key(request) not in self._table.delegation and not self.admits_mcp_reentry(request, user):
            if self._reentry.admits(request, user):   # a tool calls a row not listed for tools
                self._log("request_denied_reentry_unlisted", method, request, user)
                return reentry_unlisted_response(method, request.url.path)
            self._log("request_denied_delegated_route", method, request, user)
            return delegated_route_response()
        if self.refuses_shared(request, user):
            self._log("request_denied_shared_route", method, request, user)
            return shared_route_response()
        return None

    def _refuse_scope(self, method: str, request: Request, user: dict) -> Optional[Response]:
        """The key must hold a scope the row requires. A route with no row is refused, not forwarded:
        ``create_app`` already refuses to build one, so this is the second wall."""
        required = required_scopes(request, self._table.scopes)
        if required is None:
            self._log("request_denied_undeclared_route", method, request, user, audience="system", level="error")
            return insufficient_scope_response()
        held = set(user.get("scopes", []))
        if not held & required:
            self._log("request_denied_scope", method, request, user, required=sorted(required))
            return insufficient_scope_response(required, held)
        return None

    def _forwarded_headers(self, request: Request, key: str, user: dict) -> dict:
        """The caller's own headers without any authority header, then the key, the identity and the trace."""
        headers = {name.lower(): value for name, value in request.headers.items()
                   if name.lower() not in CONNECTION_HEADERS and not is_authority_header(name)}
        headers["x-api-key"] = key
        audience = None
        if self._table.owner_of.get(route_key(request)) == "account":
            # The account page's web app reads the person from the signed identity alone: the caller's key
            # and cookie do not travel to it, and the signature names this one upstream.
            audience = "account"
            headers.pop("x-api-key", None)
            headers.pop("cookie", None)
        headers.update(self.identity_headers(user, aud=audience))
        headers[TRACE_HEADER] = get_trace_id() or ""
        return headers

    def identity_headers(self, user: Mapping, *, aud: Optional[str] = None) -> dict:
        """The identity a forward carries: user, verified email, scopes, limits, workspaces, webhook and, for
        a worker, its delegation. Every value comes from Identity's answer, never from the caller."""
        return identity_headers(self._identity_key, user, aud=aud)

    @staticmethod
    def _log(event: str, method: str, request: Request, user: Mapping, *, audience: str = "user",
             level: str = "warning", **more) -> None:
        log_event(event, audience=audience, level=level, span="auth", user_id=user["user_id"],
                  fields={"method": method, "path": request.url.path, **more})


def identity_headers(identity_key, user: Mapping, *, aud: Optional[str] = None) -> dict:
    """The resolved identity as headers, signed when the gateway holds its key.

    Services believe the plain headers only with the signature beside them. ``aud`` names the one upstream
    the signature is for. Without a key (stand-ins behind the gateway) the headers are plain.
    """
    if identity_key is None:
        return dict(identity_token.headers_from_claims(identity_token.claims_from_validation(user)))
    return dict(identity_token.signed_headers(identity_key, user, aud=aud))


def is_authority_header(name: str) -> bool:
    """True for a header a service reads as authority."""
    name = name.lower()
    return name in AUTHORITY_HEADER_EXACT or name.startswith(AUTHORITY_HEADER_PREFIXES)


# The refusals. Each says whose fault it is.

def _refusal(status: int, body: dict, headers: Optional[dict] = None) -> Response:
    return Response(content=json.dumps(body), status_code=status, media_type="application/json", headers=headers)


def auth_unavailable_response(error: Exception, *, span: str) -> Response:
    """503, retryable: Identity gave no verdict. The body says the service is Vexa's own, so a reader does not
    take it for a fault of a connected provider."""
    log_event("auth_infra_unavailable", audience="system", level="error", span=span,
              fields={"reason": type(error).__name__, "detail": str(error)})
    return _refusal(503, {
        "detail": "Authentication temporarily unavailable, retry",
        "code": "auth_unavailable",
        "reason": "vexa_sign_in_unavailable",
        "source": "vexa",
        "retry_after": 1,
        "message": ("Vexa's own sign-in service is briefly unavailable (for example during an update). "
                    "This is not your account and not Google or Microsoft: no provider was asked. "
                    "Retry in a few seconds."),
    }, {"Retry-After": "1"})


def rate_limited_response() -> Response:
    """429: this user's bucket is empty. It refills all the time, so a second is enough."""
    return _refusal(429, {"detail": "Rate limit exceeded"}, {"Retry-After": "1"})


def insufficient_scope_response(required=(), granted=None) -> Response:
    """403. For a declared row it names the scopes the row takes and the ones the key has, so a caller can
    tell which key to use without reading the gateway's log."""
    body = {"detail": "Insufficient scope for this endpoint"}
    if required:
        body.update(required=sorted(required), granted=sorted(granted or ()))
    return _refusal(403, body)
