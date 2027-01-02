"""gateway-identity.v1: the identity the gateway resolved, signed with Ed25519, and how it is checked here.

A name in a header is a claim anybody on the network can make, so the gateway signs whom it found. Only the gateway holds the private
key; the broker holds the public one: it can check a signature and cannot make one.

    token   = "v1." + b64u(claims) + "." + b64u(Ed25519_sign(private_key, "v1." + b64u(claims)))
    claims  = identity.schema.json of the contract: sub, iat, exp, plus what the services read

    v2     = "v2." + b64u(claims) + "." + b64u(Ed25519_sign(...)) + "." + b64u(ML-DSA-65_sign(..., domain tag "gateway-identity/v2"))
             both sign the same prefix "v2." + b64u(claims); claims gain ``kid`` (see :func:`pq_kid`); read only when pq_mode is not off

``v1`` fixes the scheme. The token names no algorithm and none is negotiated: a verifier holds an
Ed25519 public key, accepts exactly a 64-byte Ed25519 signature, and refuses every other key type
at load time, so a token MACed with the public key as a secret, or signed with any other scheme,
is refused like a forgery.

The verification key is PEM, SubjectPublicKeyInfo. A key published as a test vector (``PUBLISHED_TEST_KEYS``) is refused where the
configured key is loaded, so no deployment can start with one.

:func:`sign` and the two functions beside it that give a private key are the gateway's part: the tests play the gateway with them.
The canonical file, with all that the gateway and the other services need, is in ``meetings/shared/contracts/gateway-identity.v1/``;
this one holds only what the broker uses of it, and v2.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from typing import Any, Iterable, Mapping, Optional

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

VERSION = "v1"
TYPE = "vexa-identity"
#: The header the gateway signs into.
HEADER = "x-vexa-identity"
#: An Ed25519 signature is exactly this long; anything else is refused before it is checked.
SIGNATURE_BYTES = 64
#: v2 is hybrid: the same Ed25519 signature plus an ML-DSA-65 one over the same prefix, "v2.<claims>.<ed25519>.<mldsa65>".
PQ_VERSION = "v2"
PQ_SIGNATURE_BYTES = 3309               # of ML-DSA-65, by FIPS 204: always exactly so long
PQ_DOMAIN = b"gateway-identity/v2"
#: off: v1 only; accept: v1, or v2 with both halves valid; require: v2 only.
MODES = ("off", "accept", "require")
#: How long a signed identity lives. One hop, from the gateway to the service it forwards to.
DEFAULT_TTL_SEC = 60
#: The longest lifetime a verifier accepts, whatever the token says about itself.
MAX_TTL_SEC = 300
#: Clock disagreement tolerated between the signer and the verifier, in seconds.
MAX_SKEW_SEC = 30

#: The answer a service gives a worker whose turn other people read (``delegation.shared``) when it
#: asks for something only its person may see: their mail, calendar or other connections, their
#: meetings, transcripts or recordings. One body everywhere.
SHARED_REFUSAL = {
    "status": "refused",
    "reason": "shared_conversation",
    "instruction": "Other people read this conversation, so its answer may use only what every one "
                   "of them can read. Say you cannot use it here, and offer to answer in the "
                   "person's private chat; do not retry it another way.",
}


def claims_shared(claims: Mapping[str, Any]) -> bool:
    """Do other people read what this worker answers? Read off verified claims."""
    dlg = claims.get("delegation") if isinstance(claims, Mapping) else None
    return isinstance(dlg, Mapping) and dlg.get("shared") is True


#: Ed25519 keys published as test vectors, by their public half. The contract's goldens are made
#: with them (RFC 8032 section 7.1 TEST 1 signs every vector; TEST 2 is the "another key" refusal),
#: and anybody can sign with a key whose seed is printed in an RFC, so a deployment configured with
#: one has no key at all. :func:`read_verify_key`, which loads the configured key,
#: refuses them; :func:`load_verify_key` parses any Ed25519 key, these included, so the goldens can be checked.
PUBLISHED_TEST_KEYS = {
    "RFC 8032 section 7.1 TEST 1":
        "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=\n-----END PUBLIC KEY-----\n",
    "RFC 8032 section 7.1 TEST 2":
        "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAPUAXw+hDiVqStwqnTRt+vJyYLM8uxJaMwM1V8Sr0Zgw=\n-----END PUBLIC KEY-----\n",
}

_B64U = re.compile(r"[A-Za-z0-9_-]+")


class IdentityError(Exception):
    """A signed identity was offered and is not acceptable. ``reason`` is safe to return to a caller:
    it names the failure class, never the token or a key."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class KeyUnavailable(ValueError):
    """A key is missing, unreadable, or not the kind this role holds (a configuration fault). The
    message names the fault, never the key material."""


# ── keys ────────────────────────────────────────────────────────────────────────────────────────
def _bytes(pem: "str | bytes") -> bytes:
    return pem.encode("utf-8") if isinstance(pem, str) else bytes(pem or b"")


def load_verify_key(pem: "str | bytes") -> Ed25519PublicKey:
    """A verifier's key from SubjectPublicKeyInfo PEM. A private key is refused even though the
    public half could be derived from it: a verifier that holds the private key can sign, which is
    the property this key split exists to deny. Any key type but Ed25519 is refused too."""
    data = _bytes(pem)
    if b"PRIVATE KEY" in data:
        raise KeyUnavailable("a verifier holds the identity PUBLIC key only; this is a private key")
    try:
        key = serialization.load_pem_public_key(data)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise KeyUnavailable("the identity verification key is not a PEM public key") from None
    if not isinstance(key, Ed25519PublicKey):
        raise KeyUnavailable("the identity verification key is not an Ed25519 key")
    return key


def pq_kid(key: "mldsa.MLDSA65PublicKey") -> str:
    """The key's name in a v2 identity's ``kid`` claim: sha256 of its SubjectPublicKeyInfo DER, first 8 bytes, hex."""
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).digest()[:8].hex()


def _read(path: "str | os.PathLike") -> bytes:
    if not path:
        raise KeyUnavailable("no identity key file is configured")
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        raise KeyUnavailable("the identity key file is unreadable") from None


def published_test_key(key: "Ed25519PrivateKey | Ed25519PublicKey") -> Optional[str]:
    """The name of the published test vector ``key`` is, or is the private half of; None for any
    other key."""
    pem = public_key_pem(key).decode("ascii")
    return next((name for name, published in PUBLISHED_TEST_KEYS.items() if pem == published), None)


def _configured(key):
    name = published_test_key(key)
    if name:
        raise KeyUnavailable(f"the identity key is {name}, a published test key anybody can sign with; "
                             "generate this deployment's own pair")
    return key


def read_verify_key(path: "str | os.PathLike") -> Ed25519PublicKey:
    """The verification key a deployment configured. A published test key is refused."""
    return _configured(load_verify_key(_read(path)))


def generate_signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def private_key_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def public_key_pem(key: "Ed25519PrivateKey | Ed25519PublicKey") -> bytes:
    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return pub.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


# ── the token ───────────────────────────────────────────────────────────────────────────────────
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


def _segments(text, pq_mode: str) -> tuple:
    seg = (text or "").strip().split(".")
    hybrid = pq_mode != "off" and seg[0] == PQ_VERSION
    if hybrid:
        if len(seg) != 4:
            raise IdentityError("malformed")
    elif len(seg) != 3 or seg[0] != VERSION or pq_mode == "require":
        raise IdentityError("malformed")
    return seg, hybrid


def _signed(verify_key: Ed25519PublicKey, seg: list, hybrid: bool, pq_keys: Iterable) -> tuple:
    """(the payload bytes, the ML-DSA key that verified or None) once every signature checks out"""
    try:
        payload = _unb64u(seg[1])
        sigs = [_unb64u(p) for p in seg[2:]]
    except (ValueError, TypeError):
        raise IdentityError("malformed") from None
    if [len(s) for s in sigs] != [SIGNATURE_BYTES] + [PQ_SIGNATURE_BYTES] * hybrid:
        raise IdentityError("bad_signature")
    prefix = (seg[0] + "." + seg[1]).encode("ascii")
    try:
        verify_key.verify(sigs[0], prefix)
    except InvalidSignature:
        raise IdentityError("bad_signature") from None
    signer = None
    if hybrid:
        for k in pq_keys:
            try:
                k.verify(sigs[1], prefix, PQ_DOMAIN)
            except InvalidSignature:
                continue
            signer = k
            break
        if signer is None:
            raise IdentityError("bad_signature")
    return payload, signer


def _check_window(claims: dict, now: Optional[int], max_skew_sec: int) -> None:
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


def verify(verify_key: Ed25519PublicKey, token: str, *, now: Optional[int] = None,
           max_skew_sec: int = MAX_SKEW_SEC, pq_keys: Iterable = (), pq_mode: str = "off") -> dict:
    """The claims of a token the gateway signed, or :class:`IdentityError`.

    The signature is checked BEFORE any claim is read: until it verifies, the payload is text the
    caller wrote. ``verify_key`` is the gateway's public key and nothing else; any other key object
    is a programming error (TypeError), not a refusal. ``pq_mode`` (see :data:`MODES`) decides whether a v2 identity is read at all;
    a v2 identity needs both signatures valid, the ML-DSA one under one of ``pq_keys`` whose :func:`pq_kid` is the ``kid`` claim."""
    if not isinstance(verify_key, Ed25519PublicKey) or pq_mode not in MODES:
        raise TypeError("an identity is verified with the gateway's Ed25519 public key and a known pq_mode")
    seg, hybrid = _segments(token, pq_mode)
    payload, signer = _signed(verify_key, seg, hybrid, pq_keys)
    try:
        claims = json.loads(payload)
    except (ValueError, TypeError):
        raise IdentityError("malformed") from None
    if not isinstance(claims, dict) or claims.get("typ") != TYPE:
        raise IdentityError("malformed")
    if hybrid and claims.get("kid") != pq_kid(signer):     # the signed kid names the key that verified
        raise IdentityError("bad_signature")
    _check_window(claims, now, max_skew_sec)
    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise IdentityError("malformed")
    return claims
