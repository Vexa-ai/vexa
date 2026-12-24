"""doors.verify_press and the two-press act: the v1 (Ed25519) and v2 (Ed25519 + ML-DSA-65, sig_pq) forms under
BRAIN_PQ_MODE, with the person-key registry in a temp directory. Offline: no database."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import signed
from core.api.request import caller_tokens
from core.tests import client
from core.tests.api.stand_in import stand_in
import atexit, base64, json, os, shutil, sys, tempfile, time, types, uuid
from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as SER


class Fail(Exception):
    def __init__(s, status, msg): super().__init__(msg); s.status = status


stand_in(types.SimpleNamespace(Fail=Fail, U=lambda v, n: str(uuid.UUID(v)), once=lambda sa, run, rid, dry, h: (sa, h)))
C = client.Checks()
KEYS = tempfile.mkdtemp(); atexit.register(shutil.rmtree, KEYS, True); os.environ["BRAIN_PERSON_KEYS"] = KEYS
ENR, ENR2, PLAIN = (str(uuid.uuid4()) for _ in range(3))
ED = {p: Ed25519PrivateKey.generate() for p in (ENR, ENR2, PLAIN)}
PQ = {p: mldsa.MLDSA65PrivateKey.generate() for p in (ENR, ENR2)}                   # PLAIN has no ML-DSA key
PQ_OTHER = mldsa.MLDSA65PrivateKey.generate()
PEM = lambda k: k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo)
for p in ED:
    open(KEYS + "/" + p + ".pub", "wb").write(PEM(ED[p]))
    if p in PQ: open(KEYS + "/" + p + ".mldsa65.pub", "wb").write(PEM(PQ[p]))


def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def content(v, act="batch", **kw):
    return json.dumps(dict({"v": v, "act": act, "ops": [], "nonce": uuid.uuid4().hex, "exp": int(time.time()) + 600}, **kw), separators=(",", ":"))


def press(p, v, ed_over=None, pq_over=None, pq_key=None, dom=caller_tokens.PRESS_CTX, pq=True, c=None, **kw):
    """a press of p over content c, each half over its own bytes so a case can break one; pq=False sends no sig_pq"""
    c = c or content(v, **kw)
    a = {"content": c, "signer": p, "sig": b64(ED[p].sign((ed_over or c).encode()))}
    if pq: a["sig_pq"] = b64((pq_key or PQ.get(p) or PQ_OTHER).sign((pq_over or c).encode(), dom))
    return a


def status(f):
    try: f(); return 200
    except Fail as e: return e.status


OTHER = content(2)
# (name, p, press, status in off, in accept, in require)
CASES = [("v1, person without an ML-DSA key", PLAIN, lambda: press(PLAIN, 1, pq=False), 200, 200, 403),
         ("v1, enrolled person sending only Ed25519", ENR, lambda: press(ENR, 1, pq=False), 200, 403, 403),
         ("v2, enrolled, both valid", ENR, lambda: press(ENR, 2), 403, 200, 200),
         ("v2, person without an ML-DSA key", PLAIN, lambda: press(PLAIN, 2), 403, 403, 403),
         ("v2 without sig_pq", ENR, lambda: press(ENR, 2, pq=False), 400, 403, 403),
         ("v2, Ed25519 half over another text", ENR, lambda: press(ENR, 2, ed_over=OTHER), 403, 403, 403),
         ("v2, ML-DSA half over another text", ENR, lambda: press(ENR, 2, pq_over=OTHER), 403, 403, 403),
         ("v2, ML-DSA half under another domain string", ENR, lambda: press(ENR, 2, dom=b"brain/bearer/v2"), 403, 403, 403),
         ("v2, ML-DSA half by another key", ENR, lambda: press(ENR, 2, pq_key=PQ_OTHER), 403, 403, 403),
         ("v2, ML-DSA half of another person", ENR, lambda: press(ENR, 2, pq_key=PQ[ENR2]), 403, 403, 403),
         ("v2, sig_pq not base64", ENR, lambda: dict(press(ENR, 2), sig_pq="!!"), 403, 403, 403),
         ("v2 signatures over v: 1 content", ENR, lambda: press(ENR, 1), 403, 400, 400)]
for name, _p, mk, *want in CASES:
    for mode, w in zip(("off", "accept", "require"), want, strict=False):
        caller_tokens.MODE = mode
        C.add("press %s, mode %s: %s" % (name, mode, w), status(lambda mk=mk: signed.verify_press(mk())) == w, status(lambda mk=mk: signed.verify_press(mk())))
caller_tokens.MODE = "accept"
s, d, h = signed.verify_press(press(ENR, 2))
C.add("a v2 press answers the signer, its content and the hash", s == ENR and d["v"] == 2 and len(h) == 64)

# pair presses, one or two, over the same text
J = content(2, signed.ACTS[2], person=ENR, group=str(uuid.uuid4()))
def jp(*p, **kw): return {"content": J, "presses": [{k: v for k, v in press(w, 2, c=J, **kw).items() if k != "content"} for w in p]}
PAIR = [("two enrolled v2 presses", lambda: jp(ENR, ENR2), "accept", 200), ("one v2 press", lambda: jp(ENR), "accept", 200),
        ("a press without sig_pq among two", lambda: {"content": J, "presses": [jp(ENR)["presses"][0], {"signer": ENR2, "sig": b64(ED[ENR2].sign(J.encode()))}]}, "accept", 403),
        ("a press with a broken ML-DSA half", lambda: jp(ENR, ENR2, pq_over=OTHER), "accept", 403),
        ("v2 presses in mode off", lambda: jp(ENR, ENR2), "off", 403)]
for name, mk, mode, want in PAIR:
    caller_tokens.MODE = mode
    C.add("pair %s, mode %s: %s" % (name, mode, want), status(lambda mk=mk: signed.sign(None, mk())) == want, status(lambda mk=mk: signed.sign(None, mk())))
caller_tokens.MODE = "accept"
C.add("sign of a single pair press passes sig_pq on to the pair", signed.sign(None, press(ENR, 2, c=J))[1] == signed.verify_press(press(ENR, 2, c=J))[2])
C.done("doors press")
