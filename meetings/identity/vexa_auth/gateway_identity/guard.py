"""IdentityGuard: the middleware that admits or refuses a request by who it says it is.

A header is a claim anybody on the network can make. Behind this guard, an `x-user-*` header was
either rebuilt from the gateway's signed identity or sent by a service holding the internal secret.
"""
from __future__ import annotations

import hmac
import json
import logging

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from vexa_auth.gateway_identity.claims import USER_HEADER_PREFIX, headers_from_claims
from vexa_auth.gateway_identity.token import HEADER, IdentityError, verify

INTERNAL_SECRET_HEADER = "x-internal-secret"
log = logging.getLogger("vexa.identity")


class IdentityGuard:
    """ASGI middleware: the service-side door for ``x-user-*``.

    Per request, exactly one of:

    * ``X-Vexa-Identity`` present — verified; every ``x-user-*`` header the caller sent is dropped
      and rebuilt from the signed claims. A token that does not verify is a 401. The verified token
      stays on the request, so a route can forward it unchanged (agent-api to the credential
      broker); any ``X-Vexa-Identity`` a route reads has therefore passed this check.
    * no token, but an ``x-user-*`` header — believed only from the internal tier (a correct
      ``X-Internal-Secret``); otherwise a 401. An unsigned identity is refused, never ignored.
    * neither — the request carries no identity and passes through untouched (health probes,
      callbacks that authenticate themselves, internal-tier routes that name no person).

    The guard holds the gateway's PUBLIC key and refuses to be built with anything else, the private
    key included: a door with no key opens for everybody, and a door holding the signing key could
    mint the identities it is meant to check.
    """

    def __init__(self, app, *, verify_key: Ed25519PublicKey, internal_secret: str = "",
                 service: str = "") -> None:
        if not isinstance(verify_key, Ed25519PublicKey):
            raise TypeError("IdentityGuard holds the gateway's Ed25519 public key and nothing else")
        self.app = app
        self._key = verify_key
        self._internal = internal_secret or ""
        self._service = service or "service"

    async def __call__(self, scope, receive, send):
        if scope.get("type") not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        raw = list(scope.get("headers") or [])
        token = ""
        asserted = False
        internal = ""
        for name, value in raw:
            n = name.decode("latin-1").lower()
            if n == HEADER:
                token = value.decode("latin-1")
            elif n.startswith(USER_HEADER_PREFIX):
                asserted = True
            elif n == INTERNAL_SECRET_HEADER:
                internal = value.decode("latin-1")
        if token:
            try:
                claims = verify(self._key, token)
            except IdentityError as e:
                return await self._refuse(scope, receive, send, f"invalid_identity:{e.reason}")
            kept = [(k, v) for k, v in raw
                    if not k.decode("latin-1").lower().startswith(USER_HEADER_PREFIX)
                    and k.decode("latin-1").lower() != HEADER]
            stamped = [(k.encode("latin-1"), v.encode("latin-1"))
                       for k, v in headers_from_claims(claims).items()]
            stamped.append((HEADER.encode("latin-1"), token.strip().encode("latin-1")))
            scope = {**scope, "headers": kept + stamped}
            return await self.app(scope, receive, send)
        if asserted:
            if self._internal and internal and hmac.compare_digest(
                    internal.encode("latin-1"), self._internal.encode("utf-8")):
                return await self.app(scope, receive, send)
            return await self._refuse(scope, receive, send, "unsigned_identity")
        return await self.app(scope, receive, send)

    async def _refuse(self, scope, receive, send, reason: str):
        log.warning("%s refused a request: %s %s (%s)", self._service, scope.get("method", "WS"),
                    scope.get("path", ""), reason)
        if scope.get("type") == "websocket":
            await receive()  # the websocket.connect a close answers
            await send({"type": "websocket.close", "code": 4401})
            return
        body = json.dumps({"detail": f"identity refused: {reason}"}).encode()
        await send({"type": "http.response.start", "status": 401,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
