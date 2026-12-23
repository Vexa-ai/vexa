"""gateway-identity.v1 — the identity the gateway resolved, signed with Ed25519, and the door that checks it.

The gateway resolves a bearer (an API key, or a worker's delegation token) through identity's
``/internal/validate`` and forwards the request to a domain service. The services behind it read
WHO is calling from ``x-user-*`` headers. A header is a claim anybody on the network can make, so the
gateway also sends ``X-Vexa-Identity``: the same identity, signed with the gateway's Ed25519 PRIVATE
key, with an issue time and a short expiry. The services behind it hold only the PUBLIC key: they
can check a signature and cannot make one, so no process except the gateway can name a person this
way. A service believes ``x-user-*`` only when the signature verifies, and rewrites the headers from
the signed claims so no code behind the door can read an unsigned one.

There is exactly one other way to assert an identity to agent-api or meeting-api: the INTERNAL TIER.
A service that holds ``INTERNAL_API_SECRET`` (flows, agent-api calling meeting-api, the terminal's
server-side admin routes) presents it as ``X-Internal-Secret`` and names the subject it acts for in
``X-User-Id``. The guard below honours it and nothing weaker. The credential broker does not: an
agent-role call there must carry the gateway's signature itself (credential-broker.v1).

    token   = "v1." + b64u(claims) + "." + b64u(Ed25519_sign(private_key, "v1." + b64u(claims)))
    claims  = see identity.schema.json — sub, iat, exp, plus what the services read

    v2     = "v2." + b64u(claims) + "." + b64u(Ed25519_sign(...)) + "." + b64u(ML-DSA-65_sign(..., domain tag "gateway-identity/v2"))
             both sign the same prefix "v2." + b64u(claims); claims gain ``kid`` (see :func:`pq_kid`); read only when pq_mode is not off

``v1`` fixes the scheme. The token names no algorithm and none is negotiated: a verifier holds an
Ed25519 public key, accepts exactly a 64-byte Ed25519 signature, and refuses every other key type
at load time — so a token MACed with the public key as a secret, or signed with any other scheme,
is refused like a forgery.

Keys are PEM: the signing key PKCS#8 (``openssl genpkey -algorithm ed25519``), the verification
key SubjectPublicKeyInfo (``openssl pkey -pubout``). ``python identity_token.py keygen SIGNING
PUBLIC`` writes a pair, or derives the public half from a signing key that already exists. A key
published as a test vector (``PUBLISHED_TEST_KEYS``) is refused wherever a service loads the key it
is configured with, so no deployment can boot with one.

THIS FILE IS VENDORED, byte for byte, into every package that signs or verifies (the gateway,
agent-api, meeting-api, the credential broker). ``gate:fact-parity`` compares the copies; edit the
canonical copy in ``meetings/shared/contracts/gateway-identity.v1/`` and copy it out. Standard library plus
``cryptography`` (OpenSSL's Ed25519), which every one of those images carries.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import time
from typing import Any, Iterable, Mapping, Optional

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

VERSION = "v1"
TYPE = "vexa-identity"
#: The header the gateway signs into and the guard reads.
HEADER = "x-vexa-identity"
#: An Ed25519 signature is exactly this long; anything else is refused before it is checked.
SIGNATURE_BYTES = 64
#: v2 is hybrid: the same Ed25519 signature plus an ML-DSA-65 one over the same prefix, "v2.<claims>.<ed25519>.<mldsa65>".
PQ_VERSION = "v2"
PQ_SIGNATURE_BYTES = 3309
PQ_DOMAIN = b"gateway-identity/v2"
#: off: v1 only; accept: v1, or v2 with both halves valid; require: v2 only.
MODES = ("off", "accept", "require")
#: How long a signed identity lives. One hop, from the gateway to the service it forwards to.
DEFAULT_TTL_SEC = 60
#: The longest lifetime a verifier accepts, whatever the token says about itself.
MAX_TTL_SEC = 300
#: Clock disagreement tolerated between the signer and the verifier, in seconds.
MAX_SKEW_SEC = 30
#: The prefix every identity header the services read carries.
USER_HEADER_PREFIX = "x-user-"
INTERNAL_SECRET_HEADER = "x-internal-secret"

#: claim -> the header a service reads it from. The ONE mapping, used by the signer to stamp the
#: plain headers it sends beside the token and by the guard to rebuild them from verified claims.
CLAIM_HEADERS = {
    "sub": "x-user-id",
    "email": "x-user-email",
    "scopes": "x-user-scopes",
    "limits": "x-user-limits",
    "workspaces": "x-user-workspaces",
    "writable_workspaces": "x-user-writable-workspaces",
    "webhook_url": "x-user-webhook-url",
    "webhook_secret": "x-user-webhook-secret",
    "webhook_events": "x-user-webhook-events",
    # THE CREDENTIAL CLASS (D13, 0.13.4): `session` (the terminal's signed-in browser), `key` (every
    # other API key) or `delegation` (a worker), as identity's /internal/validate stated it.
    "credential_class": "x-user-credential-class",
}
#: The three credential classes identity answers (identity.v1 ValidateResponse `credential_class`).
#: A value outside them is never carried, so a reader sees one of these words or nothing.
CREDENTIAL_SESSION = "session"
CREDENTIAL_KEY = "key"
CREDENTIAL_DELEGATION = "delegation"
CREDENTIAL_CLASSES = (CREDENTIAL_SESSION, CREDENTIAL_KEY, CREDENTIAL_DELEGATION)
#: The delegation ceiling a worker's token carried, stated to the service so it can refuse a verb
#: that needs a person in the loop. Present only on a delegated identity.
DELEGATION_HEADERS = {
    "regime": "x-user-regime",
    "workspaces": "x-user-delegation-workspaces",
    "target": "x-user-delegation-target",
    # The agent unit (session) the worker runs as — correlation, never a grant (Vexa-ai/vexa#1783).
    "unit": "x-user-delegation-unit",
    "shared": "x-user-delegation-shared",
    # A ROUTINE'S DELEGATED AUTHORITY (delegation.v1 scope.grants + scope.flow, flows phase 0): the
    # unattended verbs its person granted it, comma-joined, and the routine they belong to.
    "grants": "x-user-delegation-grants",
    "flow": "x-user-delegation-flow",
    # A WORKSPACE PRINCIPAL (D2, 0.13.4): a room's turn runs as its workspace's agent, a numeric
    # principal of kind `workspace` (identity's `principals`) — `x-user-id` is that principal's own
    # account, which owns nothing of a person's. These say what it is, which workspace it is the
    # agent of, the person it answered, and the account its spend debits.
    "principal_kind": "x-user-principal-kind",
    "principal_workspace": "x-user-principal-workspace",
    "on_behalf_of": "x-user-delegation-on-behalf-of",
    "bills_to": "x-user-bills-to",
}
#: The one non-person principal kind (delegation.v1 `principal_kind`).
PRINCIPAL_KIND_WORKSPACE = "workspace"

#: The answer a service gives a worker dispatched without a person in the loop when it asks for a
#: verb that needs one. One body everywhere, so a worker reads one refusal whichever service it hit.
#: ``remedy`` is the stable machine field (the one way through: the person asks in chat, where the
#: regime is ``human``); ``tell_your_person`` is the sentence the agent relays to them word for word.
#: Both are additive: ``status``, ``reason`` and ``instruction`` read exactly as before.
REMEDY_ASK_IN_CHAT = "ask_in_chat"
REFUSAL = {
    "status": "refused",
    "reason": "human_session_required",
    "instruction": "This session runs without a person in the loop. Record what you wanted to do "
                   "and stop; do not retry it another way.",
    "remedy": "ask_in_chat",
    "tell_your_person": "This ran without you present (a scheduled routine, a background flow or a "
                        "meeting run), and mail, calendar and connection actions only work when you "
                        "ask in chat. Nothing is wrong with your connection, and signing in again "
                        "will not change it.",
}


def session_of(headers: Mapping[str, str]) -> str:
    """The agent session (unit) a request was made in, from the ``x-user-delegation-unit`` header —
    trustworthy only where the guard rebuilt it from a verified identity, which is the only place a
    service should call this. ``""`` for a person's own request."""
    return (headers.get(DELEGATION_HEADERS["unit"]) or "").strip()


def is_delegated(headers: Mapping[str, str]) -> bool:
    """Is the caller a worker acting for a person? Any delegation header marks it, an empty
    ``x-user-regime`` included: the identity door writes them only from a signed ``delegation``
    claim, and a person's own credential and the internal tier carry none."""
    return any(name in headers for name in DELEGATION_HEADERS.values())


def credential_class_of(headers: Mapping[str, str]) -> str:
    """The caller's credential class, from ``x-user-credential-class`` — trustworthy only where the
    guard rebuilt it from a verified identity. A delegated identity always reads ``delegation``,
    whatever else it carries; a value outside :data:`CREDENTIAL_CLASSES`, or none (an older
    identity, the internal tier), reads ``""``. A decision that must be a person's own act asks for
    ``session`` and nothing else (positive evidence)."""
    if is_delegated(headers):
        return CREDENTIAL_DELEGATION
    value = (headers.get(CLAIM_HEADERS["credential_class"]) or "").strip().lower()
    return value if value in CREDENTIAL_CLASSES else ""


#: The answer a service gives a worker whose turn other people read (``delegation.shared``) when it
#: asks for something only its person may see: their mail, calendar or other connections, their
#: meetings, transcripts or recordings (ADR-0048 decision 4). One body everywhere, like REFUSAL.
SHARED_REFUSAL = {
    "status": "refused",
    "reason": "shared_conversation",
    "instruction": "Other people read this conversation, so its answer may use only what every one "
                   "of them can read. Say you cannot use it here, and offer to answer in the "
                   "person's private chat; do not retry it another way.",
}


def is_shared(headers: Mapping[str, str]) -> bool:
    """A delegated worker whose answer other people read: ``x-user-delegation-shared: 1``, written by
    the identity door only from a signed ``delegation.shared``. A person-wide read refuses it with
    :data:`SHARED_REFUSAL`."""
    return is_delegated(headers) and (headers.get(DELEGATION_HEADERS["shared"]) or "").strip() == "1"


def principal_kind_of(headers: Mapping[str, str]) -> str:
    """``"workspace"`` when a delegated worker runs as a WORKSPACE principal (D2, a room's turn),
    from ``x-user-principal-kind``; ``""`` for a person and a worker that acts as its person."""
    if not is_delegated(headers):
        return ""
    return (headers.get(DELEGATION_HEADERS["principal_kind"]) or "").strip()


def is_workspace_principal(headers: Mapping[str, str]) -> bool:
    """Does a delegated worker run as a WORKSPACE principal rather than as a person? Such a caller
    is shared by construction: the minter refuses a workspace principal without `shared`."""
    return principal_kind_of(headers) == PRINCIPAL_KIND_WORKSPACE


def claims_shared(claims: Mapping[str, Any]) -> bool:
    """The same answer, read off verified claims (a service that holds the claims, not the headers)."""
    dlg = claims.get("delegation") if isinstance(claims, Mapping) else None
    return isinstance(dlg, Mapping) and dlg.get("shared") is True


#: The verbs a routine may be granted (delegation.v1 ``UNATTENDED_GRANTS``): a header naming anything
#: else grants nothing.
UNATTENDED_GRANTS = ("bot.request", "bot.stop", "flow.retire_self")


def grants_of(headers: Mapping[str, str]) -> frozenset:
    """The unattended verbs a delegated routine's identity carries, written by the identity door only
    from a signed ``delegation.grants`` beside a ``delegation.flow``; empty otherwise."""
    if not is_delegated(headers) or not (headers.get(DELEGATION_HEADERS["flow"]) or "").strip():
        return frozenset()
    raw = headers.get(DELEGATION_HEADERS["grants"]) or ""
    return frozenset(g.strip() for g in raw.split(",") if g.strip() in UNATTENDED_GRANTS)


def granted(headers: Mapping[str, str], action: str) -> bool:
    """Did this routine's person grant it ``action`` to run with nobody in the loop?"""
    return action in grants_of(headers)


def refuses(headers: Mapping[str, str], action: str = "") -> bool:
    """Must a verb that needs a person refuse this caller? An unwatched worker, unless the verb is
    ``action`` and the routine it runs for was granted it. The one test every guarded verb asks."""
    return is_unwatched(headers) and not (action and granted(headers, action))


def is_unwatched(headers: Mapping[str, str]) -> bool:
    """A delegated worker whose regime is not ``human``: nobody is in the loop this turn. A verb that
    needs a person refuses it with :data:`REFUSAL`."""
    regime = (headers.get(DELEGATION_HEADERS["regime"]) or "").strip().lower()
    return is_delegated(headers) and regime != "human"

#: Ed25519 keys published as test vectors, by their public half. The contract's goldens are made
#: with them (RFC 8032 section 7.1 TEST 1 signs every vector; TEST 2 is the "another key" refusal),
#: and anybody can sign with a key whose seed is printed in an RFC, so a deployment configured with
#: one has no key at all. :func:`read_signing_key` and :func:`read_verify_key` (what each service
#: loads its configured key with) refuse them; :func:`load_signing_key` and :func:`load_verify_key`
#: parse any Ed25519 key, these included, so the goldens can be checked.
PUBLISHED_TEST_KEYS = {
    "RFC 8032 section 7.1 TEST 1":
        "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA11qYAYKxCrfVS/7TyWQHOg7hcvPapiMlrwIaaPcHURo=\n-----END PUBLIC KEY-----\n",
    "RFC 8032 section 7.1 TEST 2":
        "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAPUAXw+hDiVqStwqnTRt+vJyYLM8uxJaMwM1V8Sr0Zgw=\n-----END PUBLIC KEY-----\n",
}

_B64U = re.compile(r"[A-Za-z0-9_-]+")

log = logging.getLogger("vexa.identity")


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


def load_signing_key(pem: "str | bytes") -> Ed25519PrivateKey:
    """The gateway's signing key from PKCS#8 PEM. Any other key type is refused."""
    try:
        key = serialization.load_pem_private_key(_bytes(pem), password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise KeyUnavailable("the identity signing key is not an unencrypted PEM private key") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise KeyUnavailable("the identity signing key is not an Ed25519 key")
    return key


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


def read_signing_key(path: "str | os.PathLike") -> Ed25519PrivateKey:
    """The signing key a deployment configured. A published test key is refused."""
    return _configured(load_signing_key(_read(path)))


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


def _write(path: str, data: bytes, mode: int) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def write_keypair(signing_path: str, public_path: str) -> bool:
    """Make sure a signing key exists at ``signing_path`` (0600) and its public half at
    ``public_path`` (0644). An existing signing key is kept and its public half rewritten from it,
    so a lost or stale public file heals; a signing key that does not load is an error, never
    silently replaced. True when a new key was generated."""
    generated = not os.path.exists(signing_path)
    if generated:
        key = generate_signing_key()
        _write(signing_path, private_key_pem(key), 0o600)
    else:
        key = read_signing_key(signing_path)
    _write(public_path, public_key_pem(key), 0o644)
    return generated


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


def _delegation_claims(dlg: Mapping[str, Any]) -> dict:
    ws = dlg.get("workspaces")
    out: dict = {
        "regime": str(dlg.get("regime") or ""),
        "workspaces": "*" if ws == "*" else [str(w) for w in (ws or [])],
    }
    if dlg.get("target"):
        out["target"] = str(dlg["target"])
    if dlg.get("unit"):
        out["unit"] = str(dlg["unit"])
    if dlg.get("shared") is True:
        out["shared"] = True
    if dlg.get("principal_kind") == PRINCIPAL_KIND_WORKSPACE:
        out["principal_kind"] = PRINCIPAL_KIND_WORKSPACE
        for k in ("principal_workspace", "on_behalf_of"):
            if dlg.get(k):
                out[k] = str(dlg[k])
        if isinstance(dlg.get("bills_to"), int) and not isinstance(dlg.get("bills_to"), bool):
            out["bills_to"] = int(dlg["bills_to"])
    grants = dlg.get("grants")
    if isinstance(grants, list) and str(dlg.get("flow") or "").strip():
        kept = sorted({str(g) for g in grants if str(g) in UNATTENDED_GRANTS})
        if kept:
            out["grants"] = kept
            out["flow"] = str(dlg["flow"]).strip()
    return out


def claims_from_validation(user: Mapping[str, Any]) -> dict:
    """The claims for a ``/internal/validate`` answer — the shape the gateway already holds.

    Carries every field a service behind the gateway reads, and nothing the services do not."""
    claims: dict = {"sub": str(user["user_id"])}
    if user.get("email"):
        claims["email"] = str(user["email"])
    claims["scopes"] = [str(s) for s in (user.get("scopes") or [])]
    # 0 is a real limit (quota depleted) and an absent field is identity's default of 3; anything
    # that is not a number states no limit at all, which meeting-api reads as "no pre-check".
    limits = user.get("max_concurrent", 3)
    if isinstance(limits, int) and not isinstance(limits, bool):
        claims["limits"] = limits
    if user.get("workspaces"):
        claims["workspaces"] = [str(w) for w in user["workspaces"]]
    # The memberships that may WRITE (contributor or owner) — the set a service checks before it
    # lets the caller put something INTO a workspace, e.g. bind a meeting to it. A subset of
    # `workspaces`; absent when there is none, which reads as "may write nowhere".
    if user.get("writable_workspaces"):
        claims["writable_workspaces"] = [str(w) for w in user["writable_workspaces"]]
    if user.get("webhook_url"):
        claims["webhook_url"] = str(user["webhook_url"])
        if user.get("webhook_secret"):
            claims["webhook_secret"] = str(user["webhook_secret"])
        if user.get("webhook_events"):
            claims["webhook_events"] = user["webhook_events"]
    # The credential class (D13), carried only when it is one of the three words identity answers.
    cc = user.get("credential_class")
    if isinstance(cc, str) and cc in CREDENTIAL_CLASSES:
        claims["credential_class"] = cc
    dlg = user.get("delegation")
    if isinstance(dlg, Mapping):
        claims["delegation"] = _delegation_claims(dlg)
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


def _join(values: Iterable[Any]) -> str:
    return ",".join(str(v) for v in values)


def headers_from_claims(claims: Mapping[str, Any]) -> dict:
    """The plain ``x-user-*`` headers a set of claims stands for, lower-cased names."""
    out: dict = {}
    for claim, header in CLAIM_HEADERS.items():
        if claim not in claims or claims[claim] in (None, "", []):
            continue
        value = claims[claim]
        if claim in ("scopes", "workspaces", "writable_workspaces"):
            out[header] = _join(value)
        elif claim == "webhook_events":
            out[header] = value if isinstance(value, str) else json.dumps(value)
        else:
            out[header] = str(value)
    dlg = claims.get("delegation")
    if isinstance(dlg, Mapping):
        if dlg.get("regime"):
            out[DELEGATION_HEADERS["regime"]] = str(dlg["regime"])
        ws = dlg.get("workspaces")
        if ws == "*":
            out[DELEGATION_HEADERS["workspaces"]] = "*"
        elif isinstance(ws, list):
            out[DELEGATION_HEADERS["workspaces"]] = _join(ws)
        if dlg.get("target"):
            out[DELEGATION_HEADERS["target"]] = str(dlg["target"])
        if dlg.get("unit"):
            out[DELEGATION_HEADERS["unit"]] = str(dlg["unit"])
        if dlg.get("shared") is True:
            out[DELEGATION_HEADERS["shared"]] = "1"
        for k in ("principal_kind", "principal_workspace", "on_behalf_of"):
            if dlg.get(k):
                out[DELEGATION_HEADERS[k]] = str(dlg[k])
        if dlg.get("bills_to") not in (None, ""):
            out[DELEGATION_HEADERS["bills_to"]] = str(dlg["bills_to"])
        if dlg.get("grants") and dlg.get("flow"):
            out[DELEGATION_HEADERS["grants"]] = _join(dlg["grants"])
            out[DELEGATION_HEADERS["flow"]] = str(dlg["flow"])
    return out


def signed_headers(signing_key: Ed25519PrivateKey, user: Mapping[str, Any], *,
                   now: Optional[int] = None) -> dict:
    """Everything the gateway stamps onto a forward for a resolved ``user``: the plain headers and
    the token that makes them believable."""
    claims = claims_from_validation(user)
    return {**headers_from_claims(claims), HEADER: sign(signing_key, claims, now=now)}


# ── the door ────────────────────────────────────────────────────────────────────────────────────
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


def _main(argv: list) -> int:
    """``identity_token.py keygen SIGNING PUBLIC`` — the install-time generator (compose's one-shot,
    the Lite entrypoint). Prints which file it wrote, never a key."""
    if len(argv) != 4 or argv[1] != "keygen":
        print("usage: identity_token.py keygen <signing-key.pem> <public-key.pem>", file=sys.stderr)
        return 2
    try:
        generated = write_keypair(argv[2], argv[3])
    except (KeyUnavailable, OSError) as e:
        print(f"identity keygen: {e}", file=sys.stderr)
        return 1
    print(f"identity keygen: {'generated a new signing key' if generated else 'kept the signing key'};"
          f" public key at {argv[3]}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
