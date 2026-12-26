"""Cookies and codes sealed with the sign-in's own keys."""

import base64
import hashlib
import hmac
import json
import re
import urllib.parse

# ---- pure ----------------------------------------------------------------------------------------------------------------------
def b64e(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def seal(k, d):
    raw = b64e(json.dumps(d, separators=(",", ":")).encode())
    return raw + "." + b64e(hmac.new(k, raw.encode(), hashlib.sha256).digest())


def unseal(k, v):
    try:
        raw, sig = v.split(".")
        if not hmac.compare_digest(sig, b64e(hmac.new(k, raw.encode(), hashlib.sha256).digest())): return None
        d = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        return d if isinstance(d, dict) else None
    except Exception: return None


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
