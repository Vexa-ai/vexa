"""A login, a code, a place in a list: given out so that nobody can read or change it."""

import functools
import hashlib
import json
from typing import NamedTuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.api.keys.as_text import bytes_of, text_of
from core.api.request import outside
from core.api.request.refusal import Refusal

NONCE = 12                  # bytes; a new one each time


class Key(NamedTuple):
    """The key in use, and the one before it, which only opens: so it can be changed without everybody signing in again."""
    in_use: bytes
    before: bytes | None = None
    purpose: str = ""

    def of(self, purpose: str) -> "Key":
        """The same for this purpose alone, such as `login`, `code`, `place`. What was closed for one does not open for another."""
        return self._replace(purpose=purpose)

    def __repr__(self): return "Key(purpose=%r)" % self.purpose        # its bytes reach no log and no message of an error


def encrypt(what: dict, key: Key, until: int) -> str:
    """Closes it. `until`, seconds since 1970, stands inside."""
    nonce = outside.outside().chance(NONCE)
    closed = _cipher(key.in_use, key.purpose).encrypt(nonce, json.dumps([until, what], separators=(",", ":")).encode(), None)
    return text_of(nonce + closed)


def decrypt(text: str | None, key: Key) -> dict | None:
    """Opens it. A broken or late one does not open, nor one of somebody else; which of these it was is not said."""
    if not isinstance(text, str): return None
    try: closed = bytes_of(text)
    except ValueError: return None
    for secret in (key.in_use, key.before):
        if secret is None: continue
        try: until, what = json.loads(_cipher(secret, key.purpose).decrypt(closed[:NONCE], closed[NONCE:], None))
        except (InvalidTag, ValueError): continue           # ValueError: too short to be one
        return what if until > outside.outside().clock() else None
    return None


def encrypt_for(whom, what_for: str, said: dict, seconds: int) -> str:
    """* One that opens for this caller and this question alone: the place where a long answer goes on. It is encrypted, for it may name what the caller does not see.
    whom: whatever tells this caller and this question from any other, as plain data. what_for: the purpose of the key. seconds: how long it opens."""
    return encrypt({"of": _short(whom), **said}, outside.outside().keys.encrypting.of(what_for), int(outside.outside().clock()) + seconds)


def decrypt_for(whom, what_for: str, text) -> dict:
    """* What was put in, for the same caller and the same question. Refuses any other text with 400 `other_place`."""
    said = decrypt(text, outside.outside().keys.encrypting.of(what_for))
    if said is None or said["of"] != _short(whom):
        raise Refusal(400, "other_place", "This place is over, or it belongs to another question. Begin again without it.")
    return said


def _short(whom):
    """All of it inside would make an address too long to be asked."""
    return hashlib.sha256(json.dumps(whom, sort_keys=True).encode()).hexdigest()


@functools.lru_cache(maxsize=64)
def _cipher(secret: bytes, purpose: str) -> AESGCM:
    """AES-256-GCM, with a key made from the secret for this purpose. Without a purpose there is none: whoever forgot it would open everything."""
    if not purpose: raise RuntimeError("Key.of(purpose) was forgotten")
    return AESGCM(HKDF(hashes.SHA256(), 32, None, b"brain " + purpose.encode()).derive(secret))
