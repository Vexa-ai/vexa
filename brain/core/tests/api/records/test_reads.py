"""The cursor seal (reads.Seal): AES-256-GCM, bound to its kind of read, a previous key that only opens, and Fernet
cursors of the build before still open. Offline: no database."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import sealing
from core.tests import client
from core.tests.api.stand_in import stand_in
import base64, json, os, sys, types
from cryptography.fernet import Fernet


class Fail(Exception):
    def __init__(s, status, msg): s.status, s.msg = status, msg


stand_in(types.SimpleNamespace(Fail=Fail))
OLD, NEW = Fernet.generate_key().decode(), Fernet.generate_key().decode()
SEAL, ROTATED = sealing.Seal(OLD), sealing.Seal(NEW, OLD)
sealing.SEAL = SEAL
KINDS = ("find", "walk", "order", "stream")
C = client.Checks()


def status(f):
    try: f(); return None
    except Fail as e: return e.status


for k in KINDS:
    d = {"q": ["a", k], "p": [1, "x"]}
    c = SEAL.seal(k, d)
    C.add("%s: a cursor opens to what was sealed, in the c2 form" % k, c.startswith("c2.") and SEAL.open(k, c) == d, c[:12])
    C.add("%s: it does not open as another kind of read" % k, all(SEAL.open(o, c) is None for o in KINDS if o != k))

c = SEAL.seal("find", {"q": "Q", "p": 7})
raw = bytearray(base64.urlsafe_b64decode(c[3:] + "=" * (-len(c[3:]) % 4)))
flips = []
for i in (0, 12, len(raw) - 1):
    b = bytearray(raw); b[i] ^= 1
    flips.append(SEAL.open("find", "c2." + base64.urlsafe_b64encode(bytes(b)).rstrip(b"=").decode()))
C.add("a flipped byte in the nonce, the ciphertext or the tag does not open", flips == [None, None, None])
C.add("unseal: a flipped cursor is a 400", status(lambda: sealing.unseal(c[:-2] + ("AA" if c[-2:] != "AA" else "BB"), "Q", "find")) == 400)
C.add("unseal: another caller's or query's cursor is a 400", status(lambda: sealing.unseal(c, "R", "find")) == 400)
C.add("unseal: a find cursor read as a walk is a 400", status(lambda: sealing.unseal(c, "Q", "walk")) == 400)
C.add("unseal: the order read opens only order cursors",
      status(lambda: sealing.unseal(SEAL.seal("walk", {"q": "Q"}), "Q", "walk", "order")) == 400
      and sealing.unseal(SEAL.seal("order", {"q": "Q", "a": [1]}), "Q", "walk", "order") == {"q": "Q", "a": [1]})
C.add("malformed input opens to nothing", all(SEAL.open("find", x) is None for x in ("", "c2.", "c2.!!", "c2.AAAA", "gAAAAAxyz", "junk")))
C.add("a non-object cursor is a 400, not a crash", status(lambda: sealing.unseal(SEAL.seal("find", [1, 2]), "Q", "find")) == 400)

legacy = Fernet(OLD.encode()).encrypt(json.dumps({"q": "Q", "p": 3}).encode()).decode()
C.add("a Fernet cursor of the build before still opens", SEAL.open("find", legacy) == {"q": "Q", "p": 3})
C.add("a Fernet cursor under an unknown key does not open", sealing.Seal(NEW).open("find", legacy) is None)
import time
stale = Fernet(OLD.encode()).encrypt_at_time(json.dumps({"q": "Q", "p": 4}).encode(), int(time.time()) - sealing.Seal.FERNET_TTL - 60).decode()
C.add("a Fernet cursor older than FERNET_TTL does not open", SEAL.open("find", stale) is None)
import contextlib, io
err = io.StringIO()
with contextlib.redirect_stderr(err): TYPO = sealing.Seal(NEW, "not-a-fernet-key")
C.add("a malformed BRAIN_CURSOR_KEY_PREV is left out with a log line, not a failed start",
      len(TYPO.gcm) == 1 and len(TYPO.old) == 1 and "BRAIN_CURSOR_KEY_PREV" in err.getvalue() and TYPO.open("find", TYPO.seal("find", {"p": 2})) == {"p": 2})

C.add("rotation: a cursor sealed under the previous key opens when it is BRAIN_CURSOR_KEY_PREV", ROTATED.open("find", c) == {"q": "Q", "p": 7})
C.add("rotation: without the previous key it does not", sealing.Seal(NEW).open("find", c) is None)
C.add("rotation: new cursors are sealed under the new key only", SEAL.open("find", ROTATED.seal("find", {"p": 1})) is None)

nonces = {base64.urlsafe_b64decode(x[3:] + "=" * (-len(x[3:]) % 4))[:12] for x in (SEAL.seal("stream", {}) for _ in range(10000))}
C.add("10,000 cursors carry 10,000 different nonces", len(nonces) == 10000, len(nonces))
C.done("reads seal")
