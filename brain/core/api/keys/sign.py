"""Signing: keys of programs, and asking the Broker. Everybody can read what is signed, nobody can change it."""

import json
from typing import NamedTuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from core.api.keys.as_text import bytes_of, text_of
from core.api.request import outside


class PublicKey(NamedTuple):
    key: Ed25519PublicKey
    purpose: str = ""

    def of(self, purpose: str) -> "PublicKey": return self._replace(purpose=purpose)


class SigningKey(NamedTuple):
    key: Ed25519PrivateKey
    purpose: str = ""

    def of(self, purpose: str) -> "SigningKey":
        """The same for this purpose alone: what was signed for one is not real for another."""
        return self._replace(purpose=purpose)

    def public(self) -> PublicKey: return PublicKey(self.key.public_key(), self.purpose)


def sign(what: dict, key: SigningKey) -> str:
    """Puts a signature on it. `what` carries `until`, seconds since 1970."""
    content = json.dumps(what, separators=(",", ":"), sort_keys=True).encode()
    return text_of(content) + "." + text_of(sign_bytes(_for(key.purpose, content), key))


def check_signed(text: str | None, key: PublicKey) -> dict | None:
    """Is it real, and still in time."""
    try:
        content, signature = (bytes_of(part) for part in text.split("."))
        if not check_bytes(_for(key.purpose, content), signature, key): return None
        what = json.loads(content)
        return what if what["until"] > outside.outside().clock() else None
    except (AttributeError, KeyError, TypeError, ValueError): return None       # not of this form


def sign_bytes(content: bytes, key: SigningKey) -> bytes:
    """The signature alone, over exactly these bytes: it goes beside a body, to the Broker."""
    return key.key.sign(content)


def check_bytes(content: bytes, signature: bytes, key: PublicKey) -> bool:
    try: key.key.verify(signature, content)
    except InvalidSignature: return False
    return True


def _for(purpose, content):
    """What is signed names its purpose. A body for the Broker is JSON and begins otherwise, so neither is ever taken for the other."""
    if not purpose: raise RuntimeError("of(purpose) was forgotten")
    return b"brain " + purpose.encode() + b"\n" + content
