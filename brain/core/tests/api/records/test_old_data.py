"""core/tests/api/records/test_old_data.py plant|check <state.json> · old-style data written through the API of the previous schema step (an independent run:
F1 filings that outlived a revocation, F4 a Group filed, F5 look-alike sources, F3 a consent by an editor), checked after the
migration to step 17 (shared/deploy/proofs/plantproof.sh runs both sides). BRAIN_API and BRAIN_SIGNER_KEY as for the other API tests."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, uuid
mode, path = sys.argv[1], sys.argv[2]
def tk(p): return client.token(p)
def get(n, p): return client.call("GET", "/v1/node/" + n, tok=tk(p))[0]
if mode == "plant":
    P = {k: str(uuid.uuid4()) for k in ("ana", "ben", "cy", "dee")}
    for p in P.values(): assert client.call("POST", "/v1/node", {"id": p, "body": {"kind": "Person"}}, tok=tk(p))[0] in (200, 201)
    a, b, c, d = (P[k] for k in ("ana", "ben", "cy", "dee"))
    def new(p, body): s, r = client.call("POST", "/v1/node", {"body": body}, tok=tk(p)); assert s in (200, 201), (s, r); return r["id"]
    def link(p, src, dst, kind): return client.call("POST", "/v1/link", {"src": src, "dst": dst, "kind": kind}, tok=tk(p))[0]
    def unlink(p, src, dst, kind): return client.call("DELETE", "/v1/link", {"src": src, "dst": dst, "kind": kind}, tok=tk(p))[0]
    st = dict(P); log = {}
    st["BC"] = new(b, {"kind": "Collection", "name": "Ben's"}); log["BC see Cy"] = link(b, c, st["BC"], "see")
    # F1 record level
    st["X"] = new(a, {"kind": "Note", "text": "x"}); log["grant X"] = link(a, b, st["X"], "change")
    log["file X"] = link(b, st["X"], st["BC"], "in"); log["revoke X"] = unlink(a, b, st["X"], "change")
    # F1 collection level
    st["AC"] = new(a, {"kind": "Collection", "name": "Ana's"}); log["grant AC"] = link(a, b, st["AC"], "change")
    log["file AC"] = link(b, st["AC"], st["BC"], "in"); log["revoke AC"] = unlink(a, b, st["AC"], "change")
    st["I2"] = new(a, {"kind": "Note", "text": "i2"}); log["file I2"] = link(a, st["I2"], st["AC"], "in")
    # a grant Ben wrote on X to Cy through that access, before revocation would be needed: write on a second note W
    st["W"] = new(a, {"kind": "Note", "text": "w"}); log["grant W"] = link(a, b, st["W"], "change")
    log["Ben grants Cy see W"] = link(b, c, st["W"], "see"); log["revoke W"] = unlink(a, b, st["W"], "change")
    # control: Ben still holds change on Y and filed it: must survive
    st["Y"] = new(a, {"kind": "Note", "text": "y"}); log["grant Y"] = link(a, b, st["Y"], "change"); log["file Y"] = link(b, st["Y"], st["BC"], "in")
    # control: Ben's own note filed in his own collection
    st["Z"] = new(b, {"kind": "Note", "text": "z"}); log["file Z"] = link(b, st["Z"], st["BC"], "in")
    # F4: an empty Group filed
    st["G"] = new(b, {"kind": "Group"}); log["file G"] = link(b, st["G"], st["BC"], "in")
    # F5 look-alike sources; F3 consent by an editor
    for s in ("Core", "QUEUE", "queue ", "consent_used"):
        log["fact " + repr(s)] = client.call("POST", "/v1/fact", {"node": st["Z"], "source": s, "body": {"op": "done"}}, tok=tk(b))[0]
    log["grant Dee"] = link(d, b, d, "change")
    log["F3 consent by editor"] = client.call("POST", "/v1/fact", {"node": d, "source": "consent", "body": {"consent": "member", "group": st["G"], "until": "2026-11-23T00:00:00Z"}}, tok=tk(b))[0]
    st["before"] = {k: get(st[n], P[p]) for k, n, p in (("ben X", "X", "ben"), ("cy X", "X", "cy"), ("ben I2", "I2", "ben"), ("cy I2", "I2", "cy"), ("cy W", "W", "cy"), ("cy Y", "Y", "cy"), ("cy Z", "Z", "cy"), ("cy G", "G", "cy"))}
    st["log"] = log; json.dump(st, open(path, "w"), indent=1)
    for k, v in log.items(): print("plant %-28s %s" % (k, v))
    print("before:", st["before"])
else:
    st = json.load(open(path)); ok = 0; n = 0
    def chk(name, cond, got=None):
        global ok, n; n += 1; ok += bool(cond); print(("ok   " if cond else "FAIL ") + name + ("" if cond else "  · %r" % (got,)))
    b4 = st["before"]
    chk("planted at step 16: the F1 access was really there (Ben X, Cy X, Ben I2, Cy I2, Cy W all 200)", all(b4[k] == 200 for k in ("ben X", "cy X", "ben I2", "cy I2", "cy W")), b4)
    for who, node, want in (("ben", "X", 404), ("cy", "X", 404), ("ben", "AC", 404), ("ben", "I2", 404), ("cy", "I2", 404), ("cy", "W", 404),
                            ("ana", "X", 200), ("ana", "I2", 200), ("ana", "W", 200), ("cy", "Y", 200), ("ben", "Y", 200), ("cy", "Z", 200), ("ben", "Z", 200)):
        g = get(st[node], st[who]); chk("after 17: %s reads %s -> %d" % (who, node, want), g == want, g)
    g = get(st["G"], st["cy"]); chk("after 17: the empty Group Ben filed at step 16 is out of his collection: Cy reads it -> 404 (was %d)" % b4["cy G"], g == 404 and b4["cy G"] == 200, g)
    s, r = client.call("POST", "/v1/node", {"body": {"kind": "Group"}}, tok=tk(st["ben"])); g2 = r["id"]
    s = client.call("POST", "/v1/link", {"src": g2, "dst": st["BC"], "kind": "in"}, tok=tk(st["ben"]))[0]; chk("after 17: a new Group filed in a collection is refused", s in (403, 409), s)
    for src in ("Core", "QUEUE", "queue ", "consent_used", "con-sent used"):
        s = client.call("POST", "/v1/fact", {"node": st["Z"], "source": src, "body": {"op": "done"}}, tok=tk(st["ben"]))[0]; chk("after 17: a fact with look-alike source %r is refused" % src, s == 403, s)
    s = client.call("POST", "/v1/fact", {"node": st["dee"], "source": "consent", "body": {"consent": "member", "group": g2, "until": "2026-11-23T00:00:00Z"}}, tok=tk(st["ben"]))[0]
    chk("after 17: a consent written by an editor of the person is refused", s == 403, s)
    s = client.call("POST", "/v1/fact", {"node": st["Z"], "source": "note\x00", "body": {"a": 1}}, tok=tk(st["ben"]))[0]; chk("after 17: NUL in a fact source answers 400", s == 400, s)
    print("planted-upgrade %d/%d" % (ok, n)); sys.exit(0 if ok == n else 1)
