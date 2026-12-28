"""The signed token that names a caller: checked, and made.
check() is the live check of every bearer token (server/caller.py). keygen, issue and mint make tokens
(the mock sign-in, the command line below); a live caller's token is signed by the identity module, not here.
A token is  base64url(payload_json) "." base64url(ed25519 signature over the payload bytes)
payload: {"v": 1, "sub": "<caller node uuid>", "exp": <unix seconds>}  "this caller is <uuid>, until <time>"

  python3 -m core.api.request.caller_tokens keygen <dir>          writes <dir>/signer.key (private, 0600) and <dir>/signer.pub, and the ML-DSA-65 pair signer.mldsa65.key, signer.mldsa65.pub; a pair already there is kept
  python3 -m core.api.request.caller_tokens issue <key> <uuid> [seconds]   prints a token
A v2 bearer is three dotted fields: payload, ed25519 signature, ML-DSA-65 signature (both over the payload bytes), payload {"v": 2, "kid", "sub", "exp"}.
BRAIN_PQ_MODE: off (v1 only, default) | accept (v1 and v2; a v2 needs both signatures) | require (v2 only). kid: sha256(SPKI DER)[:8] hex.
"""

import base64
import hashlib
import json
import os
import re
import sys
import time
import uuid
from cryptography.hazmat.primitives import serialization as S
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

PUB = None
SIGNER = SIGNER_PQ = None   # stands and tests only: the mock sign-in mints tokens with the stand-in signer's keys (v2 with BRAIN_SIGNER_KEY_PQ, when BRAIN_PQ_MODE is not off)

def mode_of(value):
    """the one reader of BRAIN_PQ_MODE (every other file takes MODE from here): empty is off, spaces are stripped"""
    m = (value or "off").strip()
    if m not in ("off", "accept", "require"): raise SystemExit("refused: BRAIN_PQ_MODE is off, accept or require, not %r" % m)
    return m


MODE = mode_of(os.environ.get("BRAIN_PQ_MODE"))

MAX_SECONDS = 15 * 86400                   # the longest a bearer may still have to live when it arrives: it has no revocation, so one
                                           # signed for longer is refused rather than trusted until the key rotates. Whoever mints
                                           # bearers keeps under it and checks that on its own side; this side names none of them
OVER_CAP = "lifetime over the cap"
PQ: dict = {}                                    # kid -> ML-DSA-65 public key (BRAIN_PUBKEY_PQ: current and next)
BEARER_CTX, PRESS_CTX = b"brain/bearer/v2", b"brain/press/v2"


def b64e(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def b64d(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def keygen(d):
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey   # lazy: this file still imports on an older cryptography
    for name, k in (("signer", Ed25519PrivateKey.generate()), ("signer.mldsa65", MLDSA65PrivateKey.generate())):
        p = os.path.join(d, name)
        if os.path.exists(p + ".key"): continue
        with open(os.open(p + ".key", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(k.private_bytes(S.Encoding.PEM, S.PrivateFormat.PKCS8, S.NoEncryption()))
        with open(p + ".pub", "wb") as f:
            f.write(k.public_key().public_bytes(S.Encoding.PEM, S.PublicFormat.SubjectPublicKeyInfo))


def load_key(path):
    with open(path, "rb") as f: return S.load_pem_private_key(f.read(), None)


def load_pub(path):
    with open(path, "rb") as f: return S.load_pem_public_key(f.read())


def kid_of(pub): return hashlib.sha256(pub.public_bytes(S.Encoding.DER, S.PublicFormat.SubjectPublicKeyInfo)).digest()[:8].hex()


def load_pq(path):
    """-> {kid: key} of every ML-DSA-65 public PEM in the file; refuses a file with none or with a key of another kind"""
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey    # lazy, as in keygen
    with open(path, "r") as f: pems = re.findall(r"-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----", f.read(), re.S)
    ks = [S.load_pem_public_key(p.encode()) for p in pems]
    if not ks or not all(isinstance(k, MLDSA65PublicKey) for k in ks): raise SystemExit("refused: %s has no ML-DSA-65 public key, or has a key of another kind" % path)
    return {kid_of(k): k for k in ks}


def configure_pq(path):
    if MODE == "off": return
    if not path: raise SystemExit("refused: BRAIN_PQ_MODE %s needs BRAIN_PUBKEY_PQ (a file of ML-DSA-65 public PEMs)" % MODE)
    PQ.update(load_pq(path))


def pq_ok(pubs, sig, data, ctx):
    """the first of pubs whose ML-DSA-65 signature over data under ctx verifies, or None"""
    for k in pubs:
        try: k.verify(sig, data, ctx); return k
        except Exception: pass


def issue(key, sub, seconds=3600, agent=None):
    """agent: set on tokens minted for code that acts for the identity (the worker and its scripts: agent "worker"); brain-api refuses
    such a token every act that must be the person's own hand (POST /v1/vouch)"""
    sub = str(uuid.UUID(str(sub)))
    d = {"v": 1, "sub": sub, "exp": int(time.time()) + int(seconds)}
    if agent: d["agent"] = str(agent)
    payload = json.dumps(d, separators=(",", ":")).encode()
    return b64e(payload) + "." + b64e(key.sign(payload))


def issue_v2(ed_key, pq_key, sub, seconds=3600, agent=None):
    d = {"v": 2, "kid": kid_of(pq_key.public_key()), "sub": str(uuid.UUID(str(sub))), "exp": int(time.time()) + int(seconds)}
    if agent: d["agent"] = str(agent)
    payload = json.dumps(d, separators=(",", ":")).encode()
    return b64e(payload) + "." + b64e(ed_key.sign(payload)) + "." + b64e(pq_key.sign(payload, BEARER_CTX))


def mint(key, pq_key, sub, seconds=3600, agent=None):
    """a v2 bearer when there is an ML-DSA-65 key, else v1"""
    return issue_v2(key, pq_key, sub, seconds, agent) if pq_key else issue(key, sub, seconds, agent)


def verify(pub: Ed25519PublicKey, token):
    """-> caller uuid string, or None (missing, malformed, forged, expired, living longer than MAX_SECONDS, or a form BRAIN_PQ_MODE does
    not take)"""
    return check(pub, token)[0]


def check(pub: Ed25519PublicKey, signed):
    """-> (caller uuid string, None), or (None, OVER_CAP) for a genuine bearer signed to live longer than MAX_SECONDS, or (None, None)
    for every other refusal (verify's)"""
    try:
        ps = signed.split(".")
        v = len(ps) - 1                                    # two fields: v1, three: v2
        if v not in (1, 2) or (v == 1 and MODE == "require") or (v == 2 and MODE == "off"): return None, None
        payload = b64d(ps[0])
        pub.verify(b64d(ps[1]), payload)
        if v == 2:
            k = pq_ok(PQ.values(), b64d(ps[2]), payload, BEARER_CTX)
            if k is None: return None, None
        d = json.loads(payload)
        left = int(d["exp"]) - time.time()
        if d.get("v") != v or left < 0 or (v == 2 and d.get("kid") != kid_of(k)): return None, None
        if left > MAX_SECONDS: return None, OVER_CAP
        return str(uuid.UUID(d["sub"])), None
    except Exception:
        return None, None


def agent_of(token):
    """the `agent` claim of a token already verified by verify(), or None"""
    try: return json.loads(b64d(token.split(".")[0])).get("agent")
    except Exception: return None


if __name__ == "__main__":
    if sys.argv[1] == "keygen": keygen(sys.argv[2])
    elif sys.argv[1] == "issue": print(issue(load_key(sys.argv[2]), sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 3600))
