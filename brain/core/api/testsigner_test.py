"""the bearer verifier's v1 (Ed25519) and v2 (Ed25519 + ML-DSA-65) forms under BRAIN_PQ_MODE, and an 8 KB
Authorization header through brain-api's own handler. Offline: no database."""
import http.client, json, os, sys, tempfile, threading, time, uuid
from http.server import ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cryptography.hazmat.primitives.asymmetric import mldsa
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as SER
from client import Checks
import testsigner as T

C = Checks()
ED, ED2, PQ, PQ2, PQX = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate(), mldsa.MLDSA65PrivateKey.generate(), mldsa.MLDSA65PrivateKey.generate(), mldsa.MLDSA65PrivateKey.generate()
SUB = str(uuid.uuid4())
T.PQ.update({T.kid_of(k.public_key()): k.public_key() for k in (PQ, PQ2)})      # current and next; PQX is not listed


def pem(k): return k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo)


def forge(payload, ed=ED, pq=PQ, ctx=T.BEARER_CTX, ed_over=None, pq_over=None):
    """a v2 bearer built by hand: each half over its own bytes, so a case can break one"""
    p = payload if isinstance(payload, bytes) else json.dumps(payload, separators=(",", ":")).encode()
    return T.b64e(p) + "." + T.b64e(ed.sign(ed_over or p)) + "." + T.b64e(pq.sign(pq_over or p, ctx))


def claims(pq=PQ, **kw): return dict({"v": 2, "kid": T.kid_of(pq.public_key()), "sub": SUB, "exp": int(time.time()) + 600}, **kw)


V1 = T.issue(ED, SUB, 600)
V2 = T.issue_v2(ED, PQ, SUB, 600)
OTHER = json.dumps(claims(sub=str(uuid.uuid4())), separators=(",", ":")).encode()
TOK = [("v1", V1, SUB, SUB, None), ("v2", V2, None, SUB, SUB),
       ("v2 next key", T.issue_v2(ED, PQ2, SUB, 600), None, SUB, SUB),
       ("v2 ed25519 half broken", forge(claims(), ed_over=OTHER), None, None, None),
       ("v2 ed25519 key not the issuer's", forge(claims(), ed=ED2), None, None, None),
       ("v2 ml-dsa half broken", forge(claims(), pq_over=OTHER), None, None, None),
       ("v2 halves from two messages", T.b64e(OTHER) + "." + V2.split(".")[1] + "." + V2.split(".")[2], None, None, None),
       ("v2 ml-dsa under another domain string", forge(claims(), ctx=b"brain/press/v2"), None, None, None),
       ("v2 unknown kid (key not listed)", forge(claims(PQX), pq=PQX), None, None, None),
       ("v2 kid names another listed key", forge(claims(PQ2)), None, None, None),
       ("v2 expired", T.issue_v2(ED, PQ, SUB, -5), None, None, None),
       ("v2 with v: 1 inside", forge(claims(v=1)), None, None, None),
       ("v2 with the ml-dsa field empty", V2.rsplit(".", 1)[0] + ".", None, None, None),
       ("v2 payload in the two-field form", V2[:V2.rindex(".")], None, None, None),
       ("four fields", V2 + ".x", None, None, None), ("no dot", "abc", None, None, None), ("empty", "", None, None, None)]
# (name, bearer, ok in off, ok in accept, ok in require)
for name, tok, off, acc, req in TOK:
    for mode, want in (("off", off), ("accept", acc), ("require", req)):
        T.MODE = mode
        C.add("bearer %s, mode %s: %s" % (name, mode, "accepted" if want else "refused"), T.verify(ED.public_key(), tok) == want, T.verify(ED.public_key(), tok))
T.MODE = "accept"
C.add("BRAIN_PQ_MODE is read by one reader that strips: ' accept ' and 'require\\n' read, empty is off",
      (T.mode_of(" accept "), T.mode_of("require\n"), T.mode_of(""), T.mode_of(None)) == ("accept", "require", "off", "off"))
try: T.mode_of("on"); C.add("BRAIN_PQ_MODE on refuses to start", False)
except SystemExit: C.add("BRAIN_PQ_MODE on refuses to start", True)
C.add("a bearer living up to MAX_SECONDS (15 days) is accepted, v1 and v2",
      T.verify(ED.public_key(), T.issue(ED, SUB, T.MAX_SECONDS - 60)) == SUB and T.verify(ED.public_key(), T.issue_v2(ED, PQ, SUB, T.MAX_SECONDS - 60)) == (SUB if T.MODE != "off" else None))
C.add("a bearer signed to live longer than MAX_SECONDS is refused, v1 and v2",
      T.verify(ED.public_key(), T.issue(ED, SUB, T.MAX_SECONDS + 60)) is None and T.verify(ED.public_key(), T.issue_v2(ED, PQ, SUB, T.MAX_SECONDS + 60)) is None)
C.add("an over-long genuine bearer is refused as over the cap, a forged one is not told so",
      T.check(ED.public_key(), T.issue(ED, SUB, T.MAX_SECONDS + 60)) == (None, T.OVER_CAP) and
      T.check(Ed25519PrivateKey.generate().public_key(), T.issue(ED, SUB, T.MAX_SECONDS + 60)) == (None, None) and
      T.check(ED.public_key(), T.issue(ED, SUB, 60)) == (SUB, None))
C.add("agent claim of a v2 is read", T.agent_of(T.issue_v2(ED, PQ, SUB, 60, agent="worker")) == "worker")
C.add("kid is the first 8 bytes of sha256(SPKI DER), hex", len(T.kid_of(PQ.public_key())) == 16 and T.kid_of(PQ.public_key()) == claims()["kid"])
for mode in ("off", "accept", "require"):
    T.MODE = mode
    try: T.configure_pq(None); ok = mode == "off"
    except SystemExit: ok = mode != "off"
    C.add("no BRAIN_PUBKEY_PQ: mode %s %s" % (mode, "starts" if mode == "off" else "refuses to start"), ok)
with tempfile.TemporaryDirectory() as d:
    f = d + "/pq.pem"; open(f, "wb").write(pem(PQ) + pem(PQ2))
    C.add("load_pq reads two PEMs by kid", set(T.load_pq(f)) == {T.kid_of(PQ.public_key()), T.kid_of(PQ2.public_key())})
    open(f, "wb").write(pem(ED))
    try: T.load_pq(f); ok = False
    except SystemExit: ok = True
    C.add("load_pq refuses an Ed25519 key", ok)
    T.keygen(d); before = open(d + "/signer.pub", "rb").read(); os.remove(d + "/signer.mldsa65.key"); T.keygen(d)
    C.add("keygen keeps a pair already there and writes only the missing one", open(d + "/signer.pub", "rb").read() == before)
    ek, pk = T.load_key(d + "/signer.key"), T.load_key(d + "/signer.mldsa65.key")
    C.add("keygen writes an Ed25519 and an ML-DSA-65 pair, private files 0600",
          isinstance(ek, Ed25519PrivateKey) and isinstance(pk, mldsa.MLDSA65PrivateKey) and set(T.load_pq(d + "/signer.mldsa65.pub")) == {T.kid_of(pk.public_key())}
          and all(os.stat(d + f).st_mode & 0o777 == 0o600 for f in ("/signer.key", "/signer.mldsa65.key")))
T.MODE = "accept"
C.add("mint: v1 without an ML-DSA key, v2 with one", T.mint(ED, None, SUB).count(".") == 1 and T.verify(ED.public_key(), T.mint(ED, PQ, SUB)) == SUB and T.mint(ED, PQ, SUB).count(".") == 2)

# an 8 KB Authorization header through the real handler (brain-api's H.caller), over a socket
os.environ.setdefault("BRAIN_PQ_MODE", "off")
import server
server.PUB = ED.public_key()
server.sealed_identity, server.worker_identity, server.not_erased, server.not_ended = (lambda c: False), (lambda: None), (lambda c: c), (lambda c: c)


class Probe(server.H):
    def do_GET(s):
        try: s.send(200, {"sub": s.caller(), "agent": len(s._agent or "")})
        except server.Fail as e: s.send(e.status, {"error": str(e)})


srv = ThreadingHTTPServer(("127.0.0.1", 0), Probe)
threading.Thread(target=srv.serve_forever, daemon=True).start()
big = T.issue_v2(ED, PQ, SUB, 600, agent="a" * 3200)


def get(tok):
    c = http.client.HTTPConnection("127.0.0.1", srv.socket.getsockname()[1], timeout=5)
    c.request("GET", "/", headers={"Authorization": "Bearer " + tok}); r = c.getresponse(); return r.status, json.loads(r.read())


C.add("an 8 KB v2 Authorization header (%d bytes) is served and verified" % len(big), len(big) > 8192 and get(big) == (200, {"sub": SUB, "agent": 3200}), get(big))
T.MODE = "off"
C.add("the same header in mode off is a 401", get(big)[0] == 401)
srv.shutdown()
C.done("testsigner")
