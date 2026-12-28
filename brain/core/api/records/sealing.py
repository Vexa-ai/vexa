"""Cursors and pages sealed with this process's key, so a caller cannot change what they name."""

import base64
import json
import os
import sys
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from core.api.request import errors

class Seal:
    """cursors: AES-256-GCM under a key derived from BRAIN_CURSOR_KEY (HKDF-SHA256), "c2." + base64(nonce, ciphertext, tag), the
    read's kind (find, walk, order, stream) as associated data. BRAIN_CURSOR_KEY_PREV opens only (a rotation keeps cursors out there).
    A cursor of any other form is not valid: the caller reads again from the start.
    A key is 32 bytes in url-safe base64 (new_key()). A BRAIN_CURSOR_KEY_PREV of another form (a typo in a rotation) is left out with a
    line on stderr; the API still starts."""
    AD = b"brain/cursor/v2\0"
    def __init__(s, key, prev=None):
        if prev and not is_key(prev):
            print("brain-api: BRAIN_CURSOR_KEY_PREV is not 32 bytes in url-safe base64; it is left out, cursors under it do not open", file=sys.stderr)
            prev = None
        ks = [k.encode() for k in (key, prev) if k]
        s.gcm = [AESGCM(HKDF(hashes.SHA256(), 32, None, b"brain cursor aes-256-gcm v2").derive(k)) for k in ks]
    def seal(s, kind, d):
        n = os.urandom(12)
        return "c2." + base64.urlsafe_b64encode(n + s.gcm[0].encrypt(n, json.dumps(d).encode(), s.AD + kind.encode())).rstrip(b"=").decode()
    def open(s, kind, raw):
        """the cursor's content when it was sealed here for this kind of read, else None"""
        try:
            if raw.startswith("c2."):
                b = base64.urlsafe_b64decode(raw[3:] + "=" * (-len(raw[3:]) % 4))
                for g in s.gcm:
                    try: return json.loads(g.decrypt(b[:12], b[12:], s.AD + kind.encode()))
                    except InvalidTag: pass
        except (ValueError, TypeError): pass
        return None


def new_key(): return base64.urlsafe_b64encode(os.urandom(32)).decode()


def is_key(k):
    try: return len(base64.urlsafe_b64decode(k.encode())) == 32
    except (ValueError, TypeError): return False


SEAL = Seal(os.environ.get("BRAIN_CURSOR_KEY") or new_key(), os.environ.get("BRAIN_CURSOR_KEY_PREV"))


def unseal(raw, qk, what, kind=None):
    """a sealed cursor's content, when it was sealed for this query and caller; else 400. walk and ordered read theirs through it too"""
    cur = SEAL.open(kind or what, raw)
    if not isinstance(cur, dict): raise errors.Fail(400, "cursor is not valid (expired by a restart, or not ours)")
    if cur.get("q") != qk: raise errors.Fail(400, "cursor belongs to another %s or caller" % what)
    return cur
