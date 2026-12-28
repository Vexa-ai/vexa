"""Cookies and codes sealed with the sign-in's own keys."""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

CIPHERS: dict = {}   # key -> its AESGCM, made once

# ---- pure ----------------------------------------------------------------------------------------------------------------------
def b64e(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64d(v): return base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))


def cipher(k):
    """AES-256-GCM under a key derived from k: what is sealed can be neither read nor changed without k"""
    c = CIPHERS.get(k)
    if c is None: c = CIPHERS[k] = AESGCM(HKDF(hashes.SHA256(), 32, None, b"brain sign-in seal v1").derive(k))
    return c


def seal(k, d):
    """d sealed with k -> "nonce.ciphertext": whoever holds it, a browser, a connector or a reader of a table, learns nothing from it"""
    n = os.urandom(12)
    return b64e(n) + "." + b64e(cipher(k).encrypt(n, json.dumps(d, separators=(",", ":")).encode(), None))


def unseal(k, v):
    """what seal(k, …) made -> its dict, or None. Until OLD_UNTIL, a session or a connector's token sealed before the encryption opens
    too (opened_old)"""
    try:
        n, ct = v.split(".")
        try: d = json.loads(cipher(k).decrypt(b64d(n), b64d(ct), None))
        except (InvalidTag, ValueError): d = opened_old(k, n, ct)   # ValueError: an old body is longer than a nonce may be
        return d if isinstance(d, dict) else None
    except Exception: return None


# ---- the old signed form, until OLD_UNTIL ---------------------------------------------------------------------------------------
# Sessions and connectors' tokens sealed before the encryption go on opening until they end by themselves (a refresh gives the new
# form), so nobody signs in again for it. Codes, pair and attach rows and sign-in states live minutes: their keys are not listed.
# On OLD_UNTIL this part goes, with tests/api/signin/test_sealed_values.py, which fails from then on.
OLD_UNTIL = 1799625600   # 2027-01-11 00:00 UTC
OLD_KINDS: dict = {}     # key -> what an old value sealed with it must be to open


def old_kinds(k, kind):
    """values sealed with k in the old form open until OLD_UNTIL when kind(value) holds"""
    OLD_KINDS[k] = kind


def opened_old(k, raw, sig):
    """the old form: base64 JSON and its HMAC-SHA256 under k, checked as it always was; None after OLD_UNTIL or for a key not listed"""
    if time.time() >= OLD_UNTIL or k not in OLD_KINDS: return None
    if not hmac.compare_digest(sig, b64e(hmac.new(k, raw.encode(), hashlib.sha256).digest())): return None
    d = json.loads(b64d(raw))
    return d if isinstance(d, dict) and OLD_KINDS[k](d) else None


SAFE_PATH = re.compile(r"/(?![/\\])[A-Za-z0-9\-._~/?=&%+,]*\Z")


def safe_callback(v):
    """only a path on this site -> the path or None. One leading "/", only letters, digits and - . _ ~ / ? = & % + , (no
    scheme, no backslash, "@", space or control character) and no "//"; the same after percent-decoding, as often as it changes (at
    most 4 layers, more is refused)."""
    if not isinstance(v, str) or not 0 < len(v) <= 512: return None
    d = v
    for _ in range(5):
        if not SAFE_PATH.match(d) or "//" in d or "\\" in d or any(ord(c) < 32 or ord(c) == 127 for c in d): return None
        try: n = urllib.parse.unquote(d, errors="strict") if "%" in d else d
        except UnicodeDecodeError: return None
        if n == d: return v
        d = n
    return None
