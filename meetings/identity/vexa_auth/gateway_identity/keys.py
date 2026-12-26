"""The gateway's Ed25519 key pair: loading the half a role is allowed to hold, and writing a pair.

A verifier holds the public key only. A key published as a test vector is refused wherever a
deployment loads its configured key, so no service can boot with one.
"""
from __future__ import annotations

import os
from typing import Optional

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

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


class KeyUnavailable(ValueError):
    """A key is missing, unreadable, or not the kind this role holds (a configuration fault). The
    message names the fault, never the key material."""


# -- what a deployment loads --


def read_signing_key(path: "str | os.PathLike") -> Ed25519PrivateKey:
    """The signing key a deployment configured. A published test key is refused."""
    return _configured(load_signing_key(_read(path)))


def read_verify_key(path: "str | os.PathLike") -> Ed25519PublicKey:
    """The verification key a deployment configured. A published test key is refused."""
    return _configured(load_verify_key(_read(path)))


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


def _read(path: "str | os.PathLike") -> bytes:
    if not path:
        raise KeyUnavailable("no identity key file is configured")
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        raise KeyUnavailable("the identity key file is unreadable") from None


# -- parsing any Ed25519 key, test vectors included --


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


def _bytes(pem: "str | bytes") -> bytes:
    return pem.encode("utf-8") if isinstance(pem, str) else bytes(pem or b"")


# -- making a pair --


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
