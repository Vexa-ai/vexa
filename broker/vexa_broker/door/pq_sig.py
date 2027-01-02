"""The ML-DSA-65 half of the core-to-door wire: `Brain-Signature-PQ: mldsa65=<unpadded base64, - and _>` over the same raw body the
Ed25519 `Brain-Signature` signs, domain tag b"brain/request/v2". The Ed25519 header is always required and checked as before.

VEXA_PQ_MODE: off (default, the header is ignored), accept (absent is fine while the door lists no key, present must verify;
once the door lists a key the header is required, so a configured key cannot be downgraded to Ed25519 alone), require
(present and verified). settings.load reads the mode once (mode_of); the doors take it from there.
With no kid on the wire, a signature passes if it verifies under any key the door lists (current and next)."""
from __future__ import annotations

import base64
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa

DOMAIN = b"brain/request/v2"
PREFIX = "mldsa65="
SIGNATURE_BYTES = 3309                  # of ML-DSA-65, by FIPS 204: always exactly so long
MODES = ("off", "accept", "require")


def mode_of(value: str) -> str:
    """the one reader of VEXA_PQ_MODE's value (settings.load passes it): empty is off, spaces are stripped, anything else refuses"""
    m = (value or "off").strip()
    if m not in MODES:
        raise ValueError("VEXA_PQ_MODE must be one of off, accept, require")
    return m


def load_keys(pem: str) -> list:
    """The ML-DSA-65 public keys in `pem` (one or more SubjectPublicKeyInfo blocks); ValueError for none, a private key or another kind."""
    blocks = re.findall(rb"-----BEGIN PUBLIC KEY-----.+?-----END PUBLIC KEY-----", pem.encode("ascii", "replace"), re.S)
    if "PRIVATE KEY" in pem or not blocks:
        raise ValueError("not ML-DSA-65 public keys")
    try:
        keys = [serialization.load_pem_public_key(b) for b in blocks]
    except (ValueError, TypeError):
        raise ValueError("not ML-DSA-65 public keys") from None
    if not all(isinstance(k, mldsa.MLDSA65PublicKey) for k in keys):
        raise ValueError("not ML-DSA-65 public keys")
    return keys


def read_keys(path: str) -> list:
    try:
        with open(path, encoding="ascii") as f:
            return load_keys(f.read())
    except (OSError, UnicodeDecodeError):
        raise ValueError("not a readable key file") from None


def check(mode: str, raw: bytes, header: str, keys) -> None:
    """PermissionError unless the PQ half is acceptable in `mode` for these exact body bytes. In accept mode a door that lists a key
    (`keys` not empty) requires the header, as require does: the request, stream, bytes and held doors all check it here."""
    if mode == "off" or (not header and mode == "accept" and not keys):
        return
    if not header.startswith(PREFIX) or not re.fullmatch(r"[A-Za-z0-9_-]+", header[len(PREFIX):]):
        raise PermissionError
    sig = header[len(PREFIX):]
    try:
        decoded = base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4))
    except ValueError:
        raise PermissionError from None
    if len(decoded) != SIGNATURE_BYTES:
        raise PermissionError
    for k in keys:
        try:
            k.verify(decoded, raw, DOMAIN)
        except InvalidSignature:
            continue
        return
    raise PermissionError
