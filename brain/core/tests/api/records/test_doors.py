"""Put bytes, sign and erase over HTTP, plus the database's derived tables and the append-only wall after erase.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/records/test_doors.py
Needs the stand (core/api/stand-up.sh db|api) with core/sql/13-erase.sql installed. Writes the person keys it makes into the
STAND-IN registry results/api-keys/persons/ (BRAIN_PERSON_KEYS). Reads the owner-only upkeep checks with the stand's superuser
through `docker exec` (PSQL)."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import base64, json, os, subprocess, sys, time, uuid
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as SER

C = client.Checks()
KEYS = os.environ.get("BRAIN_PERSON_KEYS") or "results/api-keys/persons"
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand (no default)")).split()
DSN = os.environ.get("BRAIN_SU_DSN") or sys.exit("set BRAIN_SU_DSN to your own stand (no default)")
os.makedirs(KEYS, exist_ok=True)


def sql(q):
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    return r.returncode, (r.stdout.strip() if r.returncode == 0 else r.stderr.strip())


def b64(b): return base64.b64encode(b).decode()
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def person(name):
    """a fresh person: node (id from "identity"), session token, and a separate person key registered in the stand-in registry"""
    pid = str(uuid.uuid4()); tok = client.token(pid); k = Ed25519PrivateKey.generate()
    with open(os.path.join(KEYS, pid + ".pub"), "wb") as f:
        f.write(k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=tok)[0] == 201
    return pid, tok, k


def press(k, signer, act, **kw):
    content = json.dumps(dict({"v": 1, "act": act, "nonce": str(uuid.uuid4()), "exp": int(time.time()) + 600}, **kw))
    return {"content": content, "signer": signer, "sig": b64u(k.sign(content.encode()))}


A, ta, ka = person("Ada (doors test)")
B, tb, kb = person("Bo (doors test)")
X, tx_, kx = person("Xen (doors test)")

# ---- put bytes ------------------------------------------------------------------------------------------------------------
raw = bytes(range(256)) * 4
st, r = client.call("POST", "/v1/bytes", {"content": b64(raw), "content_type": "application/octet-stream"}, tok=ta); nid = r.get("id")
C.add("put bytes: the owner makes a node holding bytes (201, size, sha256)", st == 201 and r["size"] == 1024 and len(r["sha256"]) == 64, r)
st, g = client.call("GET", "/v1/bytes/" + str(nid), tok=ta, raw=True)
C.add("get bytes: the owner reads them back", st == 200)
import urllib.request
req = urllib.request.Request(os.environ.get("BRAIN_API", "http://127.0.0.1:18640") + "/v1/bytes/" + nid, headers={"Authorization": "Bearer " + ta})
with urllib.request.urlopen(req) as h: got, ct = h.read(), h.headers["Content-Type"]
C.add("get bytes: exactly the bytes put, with their content type", got == raw and ct == "application/octet-stream", (len(got), ct))
st, r2 = client.call("PUT", "/v1/bytes/" + nid, {"content": b64(b"v2"), "content_type": "text/plain", "rev": 1}, tok=ta)
C.add("put bytes: replace at the revision read -> rev 2", st == 200 and r2["rev"] == 2, r2)
C.add("put bytes: a stale revision -> 409", client.call("PUT", "/v1/bytes/" + nid, {"content": b64(b"v3"), "rev": 1}, tok=ta)[0] == 409)
s1, e1 = client.call("GET", "/v1/bytes/" + nid, tok=tb); s2, e2 = client.call("GET", "/v1/bytes/" + str(uuid.uuid4()), tok=tb)
C.add("get bytes: a stranger -> 404, exactly like a missing node", s1 == s2 == 404 and e1 == dict(e2, id=e1.get("id")), (e1, e2))
C.add("put bytes: a stranger -> 404", client.call("PUT", "/v1/bytes/" + nid, {"content": b64(b"x"), "rev": 2}, tok=tb)[0] == 404)
client.call("POST", "/v1/link", {"src": B, "dst": nid, "kind": "see"}, tok=ta)
C.add("get bytes: a granted reader reads them", client.call("GET", "/v1/bytes/" + nid, tok=tb) == (200, "v2"))
st, r = client.call("PUT", "/v1/bytes/" + nid, {"content": b64(b"x"), "rev": 2}, tok=tb)
C.add("put bytes: a reader who cannot change it -> 403", st == 403, (st, r))
st, r = client.call("POST", "/v1/bytes", {"content": b64(b"\0" * ((1 << 20) + 1))}, tok=ta)
C.add("put bytes: over the 1 MiB cap -> 413", st == 413 and r.get("cap") == 1 << 20, (st, r))
C.add("put bytes: content that is not base64 -> 400", client.call("POST", "/v1/bytes", {"content": "no!"}, tok=ta)[0] == 400)

# ---- sign -----------------------------------------------------------------------------------------------------------------
ops = [{"op": "node", "as": "$d", "body": {"kind": "Document", "title": "signed by Ada"}}, {"op": "fact", "node": "$d", "body": {"said": "yes"}, "source": "test"}]
p = press(ka, A, "batch", ops=ops)
st, r = client.call("POST", "/v1/sign", p, tok=tx_)            # relayed with Xen's token: the press is Ada's
C.add("sign: Ada's signature over the exact content runs it (relayed by another session)", st == 200 and len(r["results"]) == 2, r)
did = (r.get("results") or [{}])[0].get("id")
st, n = client.call("GET", "/v1/node/" + str(did), tok=ta)
C.add("sign: the act ran as the signer (by = Ada), not as the relaying session", st == 200 and n["by"] == A, n)
C.add("sign: the relaying session gained nothing (Xen cannot see the node)", client.call("GET", "/v1/node/" + str(did), tok=tx_)[0] == 404)
st, me = client.call("GET", "/v1/node/" + A, tok=ta)
rec = [f for f in me.get("facts", []) if f["source"] == "sign" and f["body"].get("hash") == r.get("hash")]
C.add("sign: a signed-act fact (hash, act, result) is on Ada's node", len(rec) == 1 and rec[0]["body"]["result"] == "done" and rec[0]["by"] == A, rec)
C.add("sign: the same signed content again -> 409 (no replay)", client.call("POST", "/v1/sign", p, tok=ta)[0] == 409)
bad = dict(p, content=p["content"].replace("signed by Ada", "signed by Bo"))
C.add("sign: a changed byte -> 403", client.call("POST", "/v1/sign", bad, tok=ta)[0] == 403)
C.add("sign: a token alone, no signature -> 403", client.call("POST", "/v1/sign", {"content": p["content"], "signer": A}, tok=ta)[0] == 403)
C.add("sign: the session token's own signature is not a person's press -> 403",
      client.call("POST", "/v1/sign", {"content": ta.split(".")[0], "signer": A, "sig": ta.split(".")[1]}, tok=ta)[0] == 403)
C.add("sign: Bo's key cannot sign as Ada -> 403", client.call("POST", "/v1/sign", dict(press(kb, A, "batch", ops=ops)), tok=tb)[0] == 403)
C.add("sign: expired content -> 403", client.call("POST", "/v1/sign", press(ka, A, "batch", ops=ops, exp=int(time.time()) - 5), tok=ta)[0] == 403)
st, r = client.call("POST", "/v1/sign", press(ka, A, "batch", ops=[{"op": "edit", "id": keys.fid(1100), "body": {"kind": "x"}, "rev": 1}]), tok=ta)
C.add("sign: a signature gives no rights the signer lacks (core refuses, 404)", st == 404, (st, r))
C.add("sign: no session token at all -> 401", client.call("POST", "/v1/sign", press(ka, A, "batch", ops=ops))[0] == 401)

# ---- erase ----------------------------------------------------------------------------------------------------------------
m10 = keys.fid(10); t10 = client.token(m10); m10page = keys.fid(1100)
word = "zq" + uuid.uuid4().hex[:10]
st, r = client.call("POST", "/v1/batch", {"ops": [
    {"op": "node", "as": "$p", "body": {"kind": "Document", "title": "private " + word}},
    {"op": "link", "src": m10, "dst": "$p", "kind": "see"},                       # m10 may see Xen's private page
    {"op": "node", "as": "$s", "body": {"kind": "Document", "title": "shared " + word}},
    {"op": "link", "src": m10, "dst": "$s", "kind": "change"},                    # m10 co-owns the shared page
    {"op": "fact", "node": "$s", "body": {"note": "Xen wrote " + word}, "source": "test"}]}, tok=tx_)
priv, shared = r["results"][0]["id"], r["results"][2]["id"]
st, r = client.call("POST", "/v1/link", {"src": m10, "dst": priv, "kind": 150}, tok=t10)     # an act BY another on Xen's node
C.add("erase setup: m10 links to Xen's private page (an act by another person)", st == 201, r)
_, page_before = client.call("GET", "/v1/node/" + m10page, tok=t10)
_, idx_before = sql("SELECT count(*) FROM search_idx WHERE node = '%s'" % priv)
C.add("erase setup: Xen's private page is in the search index", int(idx_before or 0) > 0, idx_before)

C.add("erase: a token alone, no signature -> 403", client.call("POST", "/v1/erase", {"content": json.dumps({"v": 1, "act": "erase", "who": X}), "signer": X}, tok=tx_)[0] == 403)
C.add("erase: a person cannot erase another (Ada signs who = Xen) -> 403", client.call("POST", "/v1/erase", press(ka, A, "erase", who=X), tok=ta)[0] == 403)
st, r = client.call("POST", "/v1/erase", press(kx, X, "erase", who=X), tok=tx_)
rc = r.get("receipt") or {}
C.add("erase: Xen's own signed erase runs and answers its receipt", st == 200 and rc.get("op") == "erase" and rc.get("nodes") == 1, r)
C.add("erase: the receipt keeps the act by m10 (by, op, at) without content",
      any(a["by"] == m10 and a["op"] == "link.add" for a in rc.get("acts_by_others", [])) and word not in json.dumps(rc), rc)
C.add("erase: the private page is gone for m10 (404)", client.call("GET", "/v1/node/" + priv, tok=t10)[0] == 404)
_, n = sql("SELECT count(*) FROM node WHERE id = '%s'" % priv); C.add("erase: the private page's row is gone", n == "0", n)
_, n = sql("SELECT count(*) FROM fact WHERE node = '%s' OR (by = '%s' AND source NOT LIKE 'core%%' AND source <> 'erase')" % (priv, X))
C.add("erase: no fact on it, and none Xen wrote outside the change record", n == "0", n)
_, n = sql("SELECT count(*) FROM search_idx WHERE node = '%s'" % priv); C.add("erase: out of the search index", n == "0", n)
_, n = sql("SELECT count(*) FROM search_idx WHERE term = '%s' AND node IN (SELECT id FROM node WHERE body LIKE '%%private%%')" % word)
C.add("erase: the private word finds nothing private", n == "0", n)
st, w = client.call("GET", "/v1/whoami", tok=t10); C.add("erase: not in m10's list", st == 200 and priv not in [x["id"] for x in w["space"]])
_, chk = sql("SELECT core_closure_check(), core_cgrant_check(), core_search_check()")
C.add("erase: closure, cgrant and the search index equal their rebuild", chk == "0|0|0", chk)
st, s = client.call("GET", "/v1/node/" + shared, tok=t10)
C.add("erase: the shared page m10 co-owns survives", st == 200 and word in s["body"], (st, s))
C.add("erase: Xen's fact on the shared page is gone", st == 200 and not any(f["source"] == "test" for f in s["facts"]), s.get("facts"))
C.add("erase: the change record of Xen's acts on the shared page survives (by = Xen's id)",
      st == 200 and any(f["source"] == "core" and f["by"] == X for f in s["facts"]), s.get("facts"))
_, page_after = client.call("GET", "/v1/node/" + m10page, tok=t10)
C.add("erase: m10's own page untouched", page_after.get("body") == page_before.get("body") and page_after.get("rev") == page_before.get("rev"))
_, tomb = sql("SELECT body FROM node WHERE id = '%s'" % X)
_, rcpt = sql("SELECT count(*) FROM fact WHERE node = '%s' AND source = 'erase'" % X)
_, other = sql("SELECT count(*) FROM fact WHERE node = '%s' AND source <> 'erase'" % X)
C.add("erase: Xen's node is a tombstone holding only the receipt", tomb == '{"kind":"Erased"}' and rcpt == "1" and other == "0", (tomb, rcpt, other))
C.add("erase: a second erase is refused (the erased person is no caller: 401)",
      client.call("POST", "/v1/erase", press(kx, X, "erase", who=X), tok=tx_)[0] == 401)
st, w = client.call("GET", "/v1/whoami", tok=tx_)
C.add("erase: Xen's still-valid token is refused on whoami -> 401", st == 401, (st, w))
st, w = client.call("POST", "/v1/node", {"body": {"kind": "Note", "text": "after erase"}}, tok=client.token(X))
C.add("erase: a freshly minted token for Xen writes nothing -> 401", st == 401, (st, w))
Y, ty, ky = person("Yan (doors test, fakes an erase)")
st, yn = client.call("GET", "/v1/node/" + Y, tok=ty)
st2, _ = client.call("PUT", "/v1/node/" + Y, {"body": {"kind": "Erased"}, "rev": yn.get("rev") if st == 200 else 0}, tok=ty)
C.add("erase: a person who sets their own body to Erased is not erased: still a caller (whoami 200)",
      st2 == 200 and client.call("GET", "/v1/whoami", tok=ty)[0] == 200, (st, st2))
C.add("erase: and can still erase themselves for real", client.call("POST", "/v1/erase", press(ky, Y, "erase", who=Y), tok=ty)[0] == 200)
C.add("erase: after which the token is refused", client.call("GET", "/v1/whoami", tok=ty)[0] == 401)
rc1, out = sql("DELETE FROM fact WHERE node = '%s'" % m10page)
C.add("append-only still refuses every other delete (even the superuser)", rc1 != 0 and "append-only" in out, out)
rc2, out = sql("SET ROLE core_app; SELECT core_erase_self('x')")
C.add("core_erase_self with no caller set is refused", rc2 != 0, out)

# ---- the two-press join (core/sql/14-join.sql) -----------------------------------------------------------------------------
P, tp, kp = person("Pia (join test)"); G, tg, kg = person("Gus (join test, group admin)"); Z, tz, kz = person("Zed (join test)")
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Group", "name": "join test group"}}, tok=tg); grp = r["id"]
client.call("POST", "/v1/link", {"src": grp, "dst": grp, "kind": "see"}, tok=tg)
def jc(**kw): return json.dumps(dict({"v": 1, "act": "join", "person": P, "group": grp, "nonce": str(uuid.uuid4()), "exp": int(time.time()) + 600}, **kw))
def pr(k, who, text): return {"signer": who, "sig": b64u(k.sign(text.encode()))}
groups = lambda: {g["id"] for g in client.call("GET", "/v1/whoami", tok=tp)[1]["groups"]}
C.add("join: a plain member link by either alone is refused by the core",
      client.call("POST", "/v1/link", {"src": P, "dst": grp, "kind": "member"}, tok=tp)[0] in (403, 404) and client.call("POST", "/v1/link", {"src": P, "dst": grp, "kind": "member"}, tok=tg)[0] in (403, 404))
t = jc()
C.add("join: the person's press alone -> 403", client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t)]}, tok=tp)[0] == 403)
C.add("join: the admin's press alone -> 403", client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kg, G, t)]}, tok=tg)[0] == 403)
C.add("join: the person plus a stranger -> 403", client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t), pr(kz, Z, t)]}, tok=tz)[0] == 403)
t2 = jc()
C.add("join: presses over different content -> 403", client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t), pr(kg, G, t2)]}, tok=tp)[0] == 403)
C.add("join: an admin's token without the admin's press -> 403",
      client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t), {"signer": G, "sig": tg.split(".")[1]}]}, tok=tg)[0] == 403)
C.add("join: nothing landed so far", grp not in groups())
st, r = client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t), pr(kg, G, t)]}, tok=tz)
C.add("join: both presses over the same content -> the member link lands (relayed by a third session)", st == 200 and r.get("joined"), (st, r))
C.add("join: the person is now inside the group (whoami)", grp in groups())
_, by = sql("SELECT by FROM link WHERE src = '%s' AND dst = '%s' AND kind = 1" % (P, grp))
C.add("join: the member link is stamped by a signer", by in (P, G), by)
_, tmp = sql("SELECT count(*) FROM link WHERE src = '%s' AND dst = '%s' AND kind = 3" % (G, P))
C.add("join: the temporary grant is gone (the admin holds no change on the person)", tmp == "0", tmp)
st, n = client.call("GET", "/v1/node/" + P, tok=tp)
C.add("join: the admin cannot edit the person's node afterwards", client.call("PUT", "/v1/node/" + P, {"body": {"kind": "x"}, "rev": n["rev"]}, tok=tg)[0] in (403, 404))
_, recs = sql("SELECT string_agg(body->>'op', ',' ORDER BY id) FROM fact WHERE node = '%s' AND source = 'core' AND body->>'kind' = '3' AND by IN ('%s','%s')" % (P, P, G))
C.add("join: the change record keeps the temporary grant's add and remove", (recs or "").endswith("link.add,link.remove"), recs)
C.add("join: the same presses again -> 409", client.call("POST", "/v1/sign", {"content": t, "presses": [pr(kp, P, t), pr(kg, G, t)]}, tok=tp)[0] == 409)
_, tmp = sql("SELECT count(*) FROM link WHERE src = '%s' AND dst = '%s' AND kind = 3" % (G, P))
_, recs2 = sql("SELECT string_agg(body->>'op', ',' ORDER BY id) FROM fact WHERE node = '%s' AND source = 'core' AND body->>'kind' = '3' AND by IN ('%s','%s')" % (P, P, G))
C.add("join: the refused repeat failed midway (after its loan) and rolled all of it back: no loan, no new record", tmp == "0" and recs2 == recs, (tmp, recs, recs2))

# the temporary grant is never observable or usable outside core_join's transaction: hold the loan's search bucket (search_grant
# locks it right after the loan's insert; the door locks 7001 and 7005 before the loan, C3b), so a join stops right after granting
# the loan; then look and act from other sessions while it waits
import threading, psycopg
P2, tp2, kp2 = person("Pia 2 (join race)")
BK = "(hashtext(%s::text || ':' || %s::text) & 255)"                                    # the bucket of the loan G -> P2, as search_grant computes it
blk = psycopg.connect(DSN); blk.execute("SELECT pg_advisory_xact_lock(20261122, " + BK + ")", (G, P2))   # an open transaction holding the bucket
t4 = jc(person=P2); out = {}
th = threading.Thread(target=lambda: out.update(r=client.call("POST", "/v1/sign", {"content": t4, "presses": [pr(kp2, P2, t4), pr(kg, G, t4)]}, tok=tg)))
th.start(); time.sleep(2)
obs = psycopg.connect(DSN, autocommit=True)
waiting = obs.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND classid = 20261122 AND objid = " + BK + "::oid AND objsubid = 2 "
                      "AND NOT granted", (G, P2)).fetchone()[0]
C.add("race: the join is parked mid-transaction, after its loan, waiting on the loan's search bucket", th.is_alive() and waiting >= 1, (th.is_alive(), waiting))
C.add("race: a concurrent reader (superuser, all committed rows) never sees the loan",
      obs.execute("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (G, P2)).fetchone()[0] == 0)
with psycopg.connect(DSN) as ap:
    ap.execute("SET ROLE core_app"); ap.execute("SELECT set_config('core.caller', %s, false)", (G,))
    C.add("race: the admin's own session cannot use it (core_may_change on the person is false)", ap.execute("SELECT core_may_change(%s)", (P2,)).fetchone()[0] is False)
st, n2 = client.call("GET", "/v1/node/" + P2, tok=tp2)
C.add("race: the admin cannot edit the person through the API while the join waits", client.call("PUT", "/v1/node/" + P2, {"body": {"kind": "x"}, "rev": n2["rev"]}, tok=tg)[0] in (403, 404))
blk.rollback(); blk.close(); th.join(30)
C.add("race: released, the join lands", out.get("r", (0,))[0] == 200, out)
C.add("race: and no committed state holds the loan afterwards",
      obs.execute("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3", (G, P2)).fetchone()[0] == 0)
obs.close()
t3 = json.dumps({"v": 1, "act": "join", "person": G, "group": grp, "nonce": "own", "exp": int(time.time()) + 600})
st, r = client.call("POST", "/v1/sign", {"content": t3, "signer": G, "sig": b64u(kg.sign(t3.encode()))}, tok=tg)
C.add("join: one press suffices when the same person holds both rights", st == 200 and r.get("joined"), (st, r))
rc3, out = sql("SET ROLE core_app; SELECT set_config('core.caller', '%s', false); SELECT core_join('%s', '%s', '%s', '%s')" % (Z, P, grp, P, G))
C.add("core_join refuses a caller who is neither signer", rc3 != 0 and "neither signer" in out, out)
_, chk = sql("SELECT core_closure_check(), core_cgrant_check(), core_search_check()")
C.add("join: closure, cgrant and the search index equal their rebuild", chk == "0|0|0", chk)
C.done("doors")
