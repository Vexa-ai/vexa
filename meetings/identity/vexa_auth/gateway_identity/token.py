"""Sign and verify the identity header (gateway-identity.v1).

    token = "v1." + b64u(claims) + "." + b64u(Ed25519_sign(private_key, "v1." + b64u(claims)))

The token names no algorithm and none is negotiated: exactly a 64-byte Ed25519 signature is
accepted, and it is checked before any claim is read.
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Mapping, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from vexa_auth.gateway_identity.claims import claims_from_validation, headers_from_claims

VERSION = "v1"
TYPE = "vexa-identity"
#: The header the gateway signs into and the guard reads.
HEADER = "x-vexa-identity"
#: An Ed25519 signature is exactly this long; anything else is refused before it is checked.
SIGNATURE_BYTES = 64
#: How long a signed identity lives. One hop, from the gateway to the service it forwards to.
DEFAULT_TTL_SEC = 60
#: The longest lifetime a verifier accepts, whatever the token says about itself.
MAX_TTL_SEC = 300
#: Clock disagreement tolerated between the signer and the verifier, in seconds.
MAX_SKEW_SEC = 30
_B64U = re.compile(r"[A-Za-z0-9_-]+")


class IdentityError(Exception):
    """A signed identity was offered and is not acceptable. ``reason`` is safe to return to a caller:
    it names the failure class, never the token or a key."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def verify(verify_key: Ed25519PublicKey, token: str, *, now: Optional[int] = None,
           max_skew_sec: int = MAX_SKEW_SEC) -> dict:
    """The claims of a token the gateway signed, or :class:`IdentityError`.

    The signature is checked BEFORE any claim is read: until it verifies, the payload is text the
    caller wrote. ``verify_key`` is the gateway's public key and nothing else; any other key object
    is a programming error (TypeError), not a refusal."""
    if not isinstance(verify_key, Ed25519PublicKey):
        raise TypeError("an identity is verified with the gateway's Ed25519 public key")
    version, payload, signature = _parts(token)
    _check_signature(verify_key, version, payload, signature)
    claims = _claims(payload)
    _check_lifetime(claims, now, max_skew_sec)
    _check_subject(claims)
    return claims


def sign(signing_key: Ed25519PrivateKey, claims: Mapping[str, Any], *, now: Optional[int] = None,
         ttl_sec: int = DEFAULT_TTL_SEC) -> str:
    """Sign ``claims`` (which must name ``sub``) into a token that expires ``ttl_sec`` from now.
    Only the gateway's private key signs; a public key is refused with TypeError."""
    if not isinstance(signing_key, Ed25519PrivateKey):
        raise TypeError("only the gateway's Ed25519 private key signs an identity")
    if not str(claims.get("sub") or "").strip():
        raise ValueError("an identity names a subject")
    iat = int(now if now is not None else time.time())
    payload = {**claims, "typ": TYPE, "iat": iat, "exp": iat + int(ttl_sec)}
    body = VERSION + "." + _b64u(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    return body + "." + _b64u(signing_key.sign(body.encode("ascii")))


def signed_headers(signing_key: Ed25519PrivateKey, user: Mapping[str, Any], *,
                   now: Optional[int] = None, aud: Optional[str] = None) -> dict:
    """Everything the gateway stamps onto a forward for a resolved ``user``: the plain headers and
    the token that makes them believable. ``aud`` names the one upstream the token is for, where that
    upstream requires it (the hosted account door refuses a token without ``aud: "account"``, so a token
    forwarded to any other upstream cannot be replayed there)."""
    claims = claims_from_validation(user)
    if aud:
        claims["aud"] = str(aud)
    return {**headers_from_claims(claims), HEADER: sign(signing_key, claims, now=now)}


def _parts(token: str) -> "tuple[str, str, str]":
    """The three dot-separated parts of a `v1` token, or IdentityError("malformed")."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != VERSION:
        raise IdentityError("malformed")
    try:
        _unb64u(parts[1])
        _unb64u(parts[2])
    except (ValueError, TypeError):
        raise IdentityError("malformed") from None
    return parts[0], parts[1], parts[2]


def _check_signature(verify_key: Ed25519PublicKey, version: str, payload: str, signature: str) -> None:
    """IdentityError("bad_signature") unless the 64-byte signature covers `version.payload`."""
    raw = _unb64u(signature)
    if len(raw) != SIGNATURE_BYTES:
        raise IdentityError("bad_signature")
    try:
        verify_key.verify(raw, (version + "." + payload).encode("ascii"))
    except InvalidSignature:
        raise IdentityError("bad_signature") from None


def _claims(payload: str) -> dict:
    """The payload as a claims object of this token type, or IdentityError("malformed")."""
    try:
        claims = json.loads(_unb64u(payload))
    except (ValueError, TypeError):
        raise IdentityError("malformed") from None
    if not isinstance(claims, dict) or claims.get("typ") != TYPE:
        raise IdentityError("malformed")
    return claims


def _check_lifetime(claims: dict, now: Optional[int], max_skew_sec: int) -> None:
    """Refuse a lifetime past MAX_TTL_SEC, a token from the future, and an expired one."""
    iat, exp = claims.get("iat"), claims.get("exp")
    if (not isinstance(iat, int) or not isinstance(exp, int) or isinstance(iat, bool)
            or isinstance(exp, bool) or exp <= iat):
        raise IdentityError("malformed")
    if exp - iat > MAX_TTL_SEC:
        raise IdentityError("lifetime_too_long")
    t = int(now if now is not None else time.time())
    if iat > t + max_skew_sec:
        raise IdentityError("not_yet_valid")
    if t >= exp + max_skew_sec:
        raise IdentityError("expired")


def _check_subject(claims: dict) -> None:
    """An identity names a subject, or IdentityError("malformed")."""
    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise IdentityError("malformed")


def _b64u(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64u(text: str) -> bytes:
    """Strict, canonical base64url: the alphabet only, no padding, and the text must be the one
    encoding of what it decodes to — so one signature has one spelling."""
    if not _B64U.fullmatch(text or ""):
        raise ValueError("not base64url")
    raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if _b64u(raw) != text:
        raise ValueError("not canonical base64url")
    return raw
