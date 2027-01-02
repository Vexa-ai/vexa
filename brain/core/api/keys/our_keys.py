"""Our own keys: which this process has, and how they are read from their files when it starts."""

from pathlib import Path
from typing import NamedTuple

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from core.api.keys.as_text import bytes_of
from core.api.keys.encrypted import Key
from core.api.keys.sign import PublicKey, SigningKey


class Keys(NamedTuple):
    """The keys of this process, in request/outside.py. `command key` on the machine has machine_signing, the API all the others."""
    encrypting: Key | None = None
    signing: SigningKey | None = None               # the API's own
    machine: PublicKey | None = None                # what was signed on the machine is checked with it
    machine_signing: SigningKey | None = None       # its private half: the API must never be given it
    broker_person: bytes | None = None              # the Broker has the same: for what a person does with what is theirs. None: no Broker is set up here

    def __repr__(self): return "Keys(%s)" % ", ".join(name for name, key in self._asdict().items() if key)


def keys_from(encrypting: str | None = None, before: str | None = None, signing: str | None = None, machine: str | None = None,
              machine_signing: str | None = None, broker_person: str | None = None) -> Keys:
    """Reads them from files. What is not named is not there. A file that is no key stops the start; what is in it is never said."""
    return Keys(
        Key(_read(encrypting, _secret), _read(before, _secret) if before else None) if encrypting else None,
        SigningKey(_read(signing, _private)) if signing else None,
        PublicKey(_read(machine, _public)) if machine else None,
        SigningKey(_read(machine_signing, _private)) if machine_signing else None,
        _read(broker_person, _shared) if broker_person else None)


def _read(path, form):
    try: return form(Path(path).read_bytes())
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm): pass         # said in the next line, outside of `except`, so that no text of the error goes along
    raise SystemExit("this file is not there or is not a key: %s" % path)


def _secret(content):
    """32 bytes, written in url-safe base64."""
    secret = bytes_of(content.decode().strip().rstrip("="))
    if len(secret) != 32: raise ValueError
    return secret


def _shared(content):
    """The Broker reads the same file: 32 bytes at the least. Never one of the examples in its contract, which everybody can read."""
    secret = content.strip()
    if len(secret) < 32 or b"not-a-deployment-secret" in secret: raise ValueError
    return secret


def _private(content):
    key = serialization.load_pem_private_key(content, None)
    if not isinstance(key, Ed25519PrivateKey): raise ValueError
    return key


def _public(content):
    key = serialization.load_pem_public_key(content)
    if not isinstance(key, Ed25519PublicKey): raise ValueError
    return key
