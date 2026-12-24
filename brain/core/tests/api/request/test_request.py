"""Request ids, dry runs, patch and the refusal reasons, over HTTP and tools/call (slice C3a, checks 6 to 19).
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. BRAIN_PUBKEY=.. BRAIN_DSN=.. BRAIN_PERSON_KEYS=results/api-keys/persons PSQL=.. .venv/bin/python <this file>
Needs the stand (core/api/stand-up.sh db|api), seeded with seeds/ (tool-keepers:group, tools:shared, operator:group). PSQL (no default: the
file refuses without it) is the stand's superuser psql: read only, never written (the receipts a request id keeps, a meter's use). The open-session refusals
(checks 16 to 19: writes_minute, the node limit, OPEN_OUT, the tool) sign an open person in through the sign-in's own doors, on three brain-api
processes this file starts on the stand's database (BRAIN_DSN, core_app; BRAIN_PUBKEY, the stand's key), as the stand's other
sign-in checks do: the issuer's code exchange is stood in on loopback."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import calls as connections_calls
from core.api.connections import hooks
from core.api.records import keys
from core.api.records import signed as records_signed
from core.api.request import caller_tokens
from core.api.request import errors
from core.api.request import postgres
from core.api.server import web_paths
from core.api.signin import admit
from core.api.signin import config
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import base64, glob, http.client, http.server, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.parse, uuid
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.join(BRAIN, "core", "api")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as SER

C = client.Checks()
OP = keys.OPERATOR
KEYS = os.environ.get("BRAIN_PERSON_KEYS") or "results/api-keys/persons"
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand's superuser psql: there is no default stand")).split()
for v in ("BRAIN_DSN", "BRAIN_PUBKEY"):   # checks 16 to 18 start brain-api on the stand's database (core_app) with the stand's key
    os.environ.get(v) or sys.exit("set %s to your own stand's (no default)" % v)
SEALED = HERE + "/../../shared/contracts/api.v1/"
R = json.load(open(SEALED + "routes.schema.json")); R = next(v for k, v in R.items() if k.startswith("x-"))
RPC = next(v["paths"][0] for v in R.values() if v.get("face") == "http" and len(v.get("paths", [])) == 1
           and "H." + v["paths"][0].strip("/") in v.get("pins", {}))   # the JSON-RPC face: the one route its own-named handler serves
TOOLS = next(j["tools"] for j in (json.load(open(f)) for f in sorted(glob.glob(SEALED + "*.schema.json"))) if "tools" in j)   # the sealed tool schemas
NEW_PERSON = next(n for n, v in TOOLS.items()
                  if "request_id" in v["inputSchema"]["properties"] and "dry_run" not in v["inputSchema"]["properties"]
                  and not v["inputSchema"].get("required"))   # the tool of a new person: request_id alone, nothing required
TWO_PRESS = next(a for a, f in records_signed.ACT_FIELDS.items() if f == ("person", "group"))   # the act over a person and a group
KEEPERS, SHARED, OPS = (keys.sid(k) for k in ("tool-keepers:group", "tools:shared", "operator:group"))
STYLES = (                                            # server.py MERGE_STYLES, the nine stored styles a patch writes back in
    (dict(ensure_ascii=True, separators=(",", ":")), ""), (dict(ensure_ascii=True), ""),
    (dict(ensure_ascii=False, separators=(",", ":")), ""), (dict(ensure_ascii=False), ""),
    (dict(ensure_ascii=True, indent=1), "\n"), (dict(ensure_ascii=False, indent=1), "\n"),
    (dict(ensure_ascii=True, indent=1), ""), (dict(ensure_ascii=False, indent=1), ""),
    (dict(ensure_ascii=False, indent=2), "\n"),
)
os.makedirs(KEYS, exist_ok=True)
_n = [0]


def cred(sub): return caller_tokens.issue(client.key(), sub)
def rid(): return "r-" + uuid.uuid4().hex[:20]
def b64u(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def why(st, r): return st, (r.get("reason") if isinstance(r, dict) else None)


def lit(x): return "'%s'" % str(x).replace("'", "''")


def su(q, *a):
    """one read as the stand's superuser -> its first column, one string a line"""
    r = subprocess.run(PSQL, input=q % tuple(lit(x) for x in a), capture_output=True, text=True); assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def kept(r):
    """the receipts the core keeps under request id r (a tool call's writes are kept under r:1, r:2, ...)"""
    return int(su("SELECT count(*) FROM fact WHERE source = 'core' AND body->>'kind' = 'receipt' AND (body->>'request' = %s OR body->>'request' LIKE %s)",
              r, r + ":%")[0])


def used(n, m="calls"):
    got = su("SELECT used FROM meter WHERE node = %s AND key = %s", n, m); return int(got[0]) if got else 0


def person(name):
    """a fresh person: its node, a credential, and a person key in the stand-in registry (BRAIN_PERSON_KEYS)"""
    pid = str(uuid.uuid4()); t = cred(pid); k = Ed25519PrivateKey.generate()
    with open("%s/%s.pub" % (KEYS, pid), "wb") as f:
        f.write(k.public_key().public_bytes(SER.Encoding.PEM, SER.PublicFormat.SubjectPublicKeyInfo))
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t, k


def press(k, signer, act, **kw):
    content = json.dumps(dict({"v": 1, "act": act, "nonce": str(uuid.uuid4()), "exp": int(time.time()) + 600}, **kw))
    return {"content": content, "signer": signer, "sig": b64u(k.sign(content.encode()))}


def own(t, name, kind="Item"):
    st, r = client.call("POST", "/v1/node", {"body": {"kind": kind, "name": name}}, tok=t); assert st == 201, (st, r); return r["id"]


def read(n, t): return client.call("GET", "/v1/node/%s?facts_limit=50" % n, tok=t)
def inside(coll, t): return [x["id"] for x in client.call("GET", "/v1/walk?node=%s&kind=in&dir=in&lim=50" % coll, tok=t)[1].get("results", [])]
def edit(t, n, **kw): return client.call("PUT", "/v1/node/" + n, kw, tok=t)


def metered(t, lim):
    """an Item with the meter calls: the owner lets the operator change it, the operator declares the limit"""
    n = own(t, "metered")
    assert client.call("POST", "/v1/link", {"src": OP, "dst": n, "kind": "change"}, tok=t)[0] == 201
    assert client.call("POST", "/v1/fact", {"node": n, "body": {"meter": "calls", "limit": lim}, "source": "meter"}, tok=top)[0] == 201
    return n


def tool(name, args, t):
    _n[0] += 1
    st, b = client.call("POST", RPC, {"jsonrpc": "2.0", "id": _n[0], "method": "tools/call", "params": {"name": name, "arguments": args}}, tok=t)
    r = (b or {}).get("result") or {}
    return r.get("isError"), r.get("structuredContent") or (b or {}).get("error")


def consent(who, t, grp):   # step 15 (D4): the person consents, then the group's admin adds them
    u = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
    client.call("POST", "/v1/fact", {"node": who, "source": "consent", "body": {"consent": "member", "group": grp, "until": u}}, tok=t)


top = cred(OP)
A, ta, ka = person("Ada (request ids)")
B, tb, kb = person("Bo (request ids)")

# ---- 6. a batch sent twice under one id applies once ------------------------------------------------------------------------
c6, r6 = own(ta, "c6", "Collection"), rid()
ops6 = [{"op": "node", "as": "$n", "body": {"kind": "Item", "name": "six"}}, {"op": "link", "src": "$n", "dst": c6, "kind": "in"},
        {"op": "fact", "node": "$n", "body": {"said": "six"}, "source": "c3a"}]
s1, a1 = client.call("POST", "/v1/batch", {"ops": ops6, "request_id": r6}, tok=ta)
s2, a2 = client.call("POST", "/v1/batch", {"ops": ops6, "request_id": r6}, tok=ta)
C.add("6 a batch sent twice under one id applies once", s1 == s2 == 200 and len(inside(c6, ta)) == 1 and kept(r6) == 1, (s1, s2, inside(c6, ta)))
C.add("6 the second answer equals the first, each result marked replayed",
      s1 == 200 and a2.get("results") == [dict(x, replayed=True) for x in a1["results"]], (a1, a2))

# ---- 7. the race over HTTP: two clients, one id -----------------------------------------------------------------------------
c7, r7 = own(ta, "c7", "Collection"), rid()
ops7 = [{"op": "node", "as": "$n", "body": {"kind": "Item", "name": "seven"}}, {"op": "link", "src": "$n", "dst": c7, "kind": "in"}]
with ThreadPoolExecutor(2) as ex: got = [f.result() for f in [ex.submit(client.call, "POST", "/v1/batch", {"ops": ops7, "request_id": r7}, ta) for _ in range(2)]]
marks = sorted(bool((r.get("results") or [{}])[0].get("replayed")) for _, r in got)
C.add("7 two clients, one id: one applies, the other answers replayed", [s for s, _ in got] == [200, 200] and marks == [False, True], got)
C.add("7 the store has one write", len(inside(c7, ta)) == 1 and kept(r7) == 1, inside(c7, ta))

# ---- 8. the same id with other ops ------------------------------------------------------------------------------------------
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$n", "body": {"kind": "Item", "name": "other"}},
                                           {"op": "link", "src": "$n", "dst": c6, "kind": "in"}], "request_id": r6}, tok=ta)
C.add("8 the same id with other ops: 409 request_reused, nothing written", why(st, r) == (409, "request_reused") and len(inside(c6, ta)) == 1, (st, r))

# ---- 9. a refused write keeps no receipt ------------------------------------------------------------------------------------
n9, r9 = own(ta, "nine"), rid()
client.call("POST", "/v1/link", {"src": B, "dst": n9, "kind": "see"}, tok=ta)
grant = {"ops": [{"op": "link", "src": B, "dst": n9, "kind": "see"}], "request_id": r9}
st, r = client.call("POST", "/v1/batch", grant, tok=ta)
C.add("9 a refused write (409 exists: the grant is live) leaves no receipt", why(st, r) == (409, "exists") and kept(r9) == 0, (st, r))
client.call("DELETE", "/v1/link", {"src": B, "dst": n9, "kind": "see"}, tok=ta)
st, r = client.call("POST", "/v1/batch", grant, tok=ta)
C.add("9 the same id, sent once the cause is gone, applies", st == 200 and not r["results"][0].get("replayed") and kept(r9) == 1, (st, r))

# ---- 10. dry run --------------------------------------------------------------------------------------------------------------
c10, n10 = own(ta, "c10", "Collection"), own(ta, "ten")
before = read(n10, ta)
dry = [{"op": "node", "as": "$n", "body": {"kind": "Item", "name": "dry"}}, {"op": "link", "src": "$n", "dst": c10, "kind": "in"},
       {"op": "fact", "node": n10, "body": {"said": "dry"}, "source": "c3a"}]
st, r = client.call("POST", "/v1/batch", {"ops": dry, "dry_run": True}, tok=ta)
res = r.get("results") or [{}]
C.add("10 a dry run with a create, a link and a fact answers dry_run on each", st == 200 and len(res) == 3 and all(x.get("dry_run") for x in res), (st, r))
C.add("10 and the store is as before", inside(c10, ta) == [] and read(n10, ta) == before and client.call("GET", "/v1/node/%s" % res[0].get("id"), tok=ta)[0] == 404,
      inside(c10, ta))
st, r = edit(ta, n10, body={"kind": "Item", "name": "x"}, rev=7, dry_run=True)
C.add("10 a dry run that breaks a check answers that refusal (409 stale_revision)", why(st, r) == (409, "stale_revision") and read(n10, ta) == before, (st, r))
st, r = client.call("POST", "/v1/batch", {"ops": dry, "dry_run": True, "request_id": rid()}, tok=ta)
C.add("10 dry_run with request_id is 400", st == 400, (st, r))
m10, r10 = metered(ta, 5), rid()
use10 = lambda **kw: client.call("POST", "/v1/fact", dict({"node": m10, "body": {"meter": "calls", "use": 1}, "source": "c3a"}, **kw), tok=ta)
s1, a1 = use10(request_id=r10); s2, a2 = use10(request_id=r10)
C.add("10 a usage fact with an id stays out of gatebatch: its receipt is kept, the resend answers replayed, one use",
      s1 == s2 == 201 and a2 == dict(a1, replayed=True) and kept(r10) == 1 and used(m10) == 1, (s1, a1, s2, a2, used(m10)))
st, r = use10(dry_run=True)
C.add("10 a usage fact as a dry run stays out of gatebatch: answered dry_run, nothing used", st == 200 and r.get("dry_run") and used(m10) == 1, (st, r))

# ---- 11. patch ------------------------------------------------------------------------------------------------------------------
src = {"kind": "Item", "a": 1, "b": "drop", "t": "one two", "w": "ab ab", "d": "l1\nl2\nl3", "z": {"keep": [1, "ü", None]}}
st, r = client.call("POST", "/v1/node", {"body": json.dumps(src)}, tok=ta); n11 = r["id"]
st, r = edit(ta, n11, rev=1, patch=[{"path": ["a"], "set": 2}, {"path": ["b"], "unset": True}, {"path": ["t"], "old": "two", "new": "2"},
                                    {"path": ["d"], "lines": [2, 2], "text": "L2"}])
want = {"kind": "Item", "a": 2, "t": "one 2", "w": "ab ab", "d": "l1\nL2\nl3", "z": {"keep": [1, "ü", None]}}
C.add("11 patch: set, unset, old/new and lines, each entry shape, in one edit", st == 200 and r.get("rev") == 2 and json.loads(read(n11, ta)[1]["body"]) == want, (st, r))
st, r = edit(ta, n11, rev=2, patch=[{"path": ["w"], "old": "ab", "new": "x"}])
C.add("11 old matching twice is 409 text_mismatch with count 2", why(st, r) == (409, "text_mismatch") and r.get("count") == 2, (st, r))
st, r = edit(ta, n11, rev=2, patch=[{"path": ["z", "nope"], "old": "a", "new": "b"}])
C.add("11 a missing path is 409 path_missing", why(st, r) == (409, "path_missing"), (st, r))
st, r = edit(ta, n11, rev=2, patch=[{"path": ["kind"], "set": "Other"}])
C.add("11 kind on a path is 400", st == 400, (st, r))
st, r = edit(ta, n11, rev=1, patch=[{"path": ["a"], "set": 9}])
C.add("11 a stale rev is 409 stale_revision", why(st, r) == (409, "stale_revision"), (st, r))
same = []
for kw, tail in STYLES:
    st, r = client.call("POST", "/v1/node", {"body": json.dumps(src, **kw) + tail}, tok=ta); n = r["id"]
    edit(ta, n, rev=1, patch=[{"path": ["a"], "set": 3}])
    same.append(read(n, ta)[1]["body"] == json.dumps(dict(src, a=3), **kw) + tail)
C.add("11 untouched fields keep their bytes in each of the nine styles", same == [True] * len(STYLES), same)

# ---- 12. every reason -----------------------------------------------------------------------------------------------------------
st, r = edit(tb, n9, body={"kind": "Item", "name": "x"}, rev=1)
C.add("12 not_allowed: a caller who sees the node but never had change (403)", why(st, r) == (403, "not_allowed"), (st, r))
n12, n13 = own(ta, "twelve"), own(ta, "thirteen")
soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3))   # a grant whose until passes (DELETE drops the link outright)
client.call("POST", "/v1/link", {"src": B, "dst": n12, "kind": "see"}, tok=ta)
client.call("POST", "/v1/link", {"src": B, "dst": n12, "kind": "change", "until": soon}, tok=ta)
client.call("POST", "/v1/link", {"src": B, "dst": n13, "kind": "see", "until": soon}, tok=ta)
time.sleep(4.5)
st, r = edit(tb, n12, body={"kind": "Item", "name": "x"}, rev=1)
C.add("12 grant_ended, with ended: an edit after its change grant ended, a see grant staying (403)", why(st, r) == (403, "grant_ended") and r.get("ended"), (st, r))
st, r = client.call("POST", "/v1/fact", {"node": n12, "body": {"said": "x"}, "source": "c3a", "request_id": rid()}, tok=tb)
C.add("12 grant_ended on add-fact through write() (403)", why(st, r) == (403, "grant_ended"), (st, r))
grp = own(ta, "group twelve", "Group")
m12 = metered(ta, 5)
client.call("POST", "/v1/link", {"src": grp, "dst": m12, "kind": "change"}, tok=ta); client.call("POST", "/v1/link", {"src": B, "dst": m12, "kind": "see"}, tok=ta)
client.call("POST", "/v1/link", {"src": A, "dst": B, "kind": "change"}, tok=tb); consent(B, tb, grp)
client.call("POST", "/v1/link", {"src": B, "dst": grp, "kind": "member"}, tok=ta)
client.call("DELETE", "/v1/link", {"src": B, "dst": grp, "kind": "member"}, tok=ta)
st, r = client.call("POST", "/v1/fact", {"node": m12, "body": {"meter": "calls", "use": 1}, "source": "c3a"}, tok=tb)
C.add("12 grant_ended on a single usage fact (gatebatch) after a removed membership (403)", why(st, r) == (403, "grant_ended") and used(m12) == 0, (st, r))
st, r = edit(tb, n13, body={"kind": "Item", "name": "x"}, rev=1)
C.add("12 grant_ended, 403 not 404, for a caller whose own see grant ended (G7)", why(st, r) == (403, "grant_ended"), (st, r))
# caller_ended (C16; access coverage G7): an ended caller is refused by name at H.caller, before any door runs, and writer_kept as
# that ended identity still answers. The ended caller is an operator-made automation identity (automation-identity:<aid>, by the
# operator), the one caller core_end can end that also signs: core_end refuses a person (core_identity), and a sealed identity
# signs nothing (401 before not_ended). H.caller's other two returns (the sign-in cookie's and the bearer's) always name a person, so
# no ended caller reaches them on a live stand; 65_ended.py check 16 reads that H.caller calls not_ended on all three.
ALL = "00000000-0000-0000-0000-000000000001"
st, r = client.call("POST", "/v1/node", {"key": "automation-identity:c16-" + uuid.uuid4().hex[:8], "body": {"kind": "Identity", "automation": "c16"}}, tok=top)
assert st == 201, (st, r)
XE = r["id"]; te = cred(XE)
OG = own(top, "owner group twelve", "Group")
assert client.call("POST", "/v1/link", {"src": XE, "dst": OG, "kind": "change"}, tok=top)[0] == 201
pg = own(te, "twelve, by XE")
assert client.call("POST", "/v1/link", {"src": OP, "dst": pg, "kind": "change"}, tok=te)[0] == 201
assert client.call("POST", "/v1/link", {"src": ALL, "dst": pg, "kind": "see"}, tok=top)[0] == 201
def as_xe():
    """the ended caller's three calls: a read door, a write door, whoami"""
    return [client.call("GET", "/v1/node/" + pg, tok=te), client.call("POST", "/v1/fact", {"node": pg, "body": {"said": "x"}, "source": "c16"}, tok=te),
            client.call("GET", "/v1/whoami", tok=te)]
b12 = as_xe()
C.add("12 before its end the automation identity reads, writes and calls whoami (200, 201, 200)", [s for s, _ in b12] == [200, 201, 200], b12)
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "end", "id": XE, "reason": "retired"}]}, tok=top)
C.add("12 the operator writes the automation identity's end (the batch op end)", st == 200 and (r or {}).get("results", [{}])[0].get("end"), (st, r))
a12 = as_xe()
C.add("12 caller_ended: the ended identity's signed read, write and whoami each answer 403 caller_ended",
      [why(s, b) for s, b in a12] == [(403, "caller_ended")] * 3, a12)
from psycopg_pool import ConnectionPool              # on the stand's database as core_app (BRAIN_DSN), one connection
postgres.pool = ConnectionPool(os.environ["BRAIN_DSN"], min_size=0, max_size=1, open=True)
try: kept12 = web_paths.by_owner(pg, OG)
except errors.Fail as e: kept12 = e
C.add("12 writer_kept as that ended identity still answers: by_owner keeps the node it wrote for the owner group", kept12 is True, kept12)
st, r = client.call("POST", "/v1/batch", {"ops": [{"op": "unend", "id": XE, "reason": "retired"}]}, tok=top)
C.add("12 the operator undoes the end (C10's batch op unend)", st == 200 and (r or {}).get("results", [{}])[0].get("unend"), (st, r))
g12 = as_xe()
C.add("12 after C10's undo the same read, write and whoami go through again (200, 201, 200)", [s for s, _ in g12] == [200, 201, 200], g12)
st, r = edit(ta, str(uuid.uuid4()), body={"kind": "Item"}, rev=1)
C.add("12 not_found: an edit of a node that is not there (404)", why(st, r) == (404, "not_found"), (st, r))
st, r = client.call("POST", "/v1/link", {"src": B, "dst": n9, "kind": "see"}, tok=ta)
C.add("12 exists: a live grant added again (409)", why(st, r) == (409, "exists"), (st, r))
n12b = own(ta, "no limit")
st, r = client.call("POST", "/v1/fact", {"node": n12b, "body": {"meter": "calls", "use": 1}, "source": "c3a"}, tok=ta)
C.add("12 refused: a use on a meter with no limit declared (409)", why(st, r) == (409, "refused"), (st, r))
m12b = metered(ta, 1)
st, r = client.call("POST", "/v1/fact", {"node": m12b, "body": {"meter": "calls", "use": 2}, "source": "c3a"}, tok=ta)
C.add("12 limit: a use past the meter's limit (429)", why(st, r) == (429, "limit"), (st, r))
st, r = client.call("POST", "/v1/node", {"body": {"kind": "Item", "name": "x"}}, tok=cred(str(uuid.uuid4())))
C.add("12 not_allowed from _by_fkey: a caller with no person node (403)", why(st, r) == (403, "not_allowed"), (st, r))
st, r = client.call("POST", "/v1/fact", {"node": n12b, "body": {"said": "x"}, "source": "sign"}, tok=ta)
C.add("12 not_allowed from an op: a fact with source sign (403)", why(st, r) == (403, "not_allowed"), (st, r))
st, r = client.call("DELETE", "/v1/link", {"src": B, "dst": n12b, "kind": "see"}, tok=ta)
C.add("12 not_found from end-link: no such link (404)", why(st, r) == (404, "not_found"), (st, r))
K, tk, _ = person("Kip (request ids, tool keeper)")
client.call("POST", "/v1/link", {"src": OP, "dst": K, "kind": "change"}, tok=tk)
consent(K, tk, KEEPERS); client.call("POST", "/v1/link", {"src": K, "dst": KEEPERS, "kind": "member"}, tok=top)
def share(calls, name, t=top):
    body = {"kind": "Tool", "name": name, "calls": calls,
            "input_schema": {"type": "object", "properties": {"t": {"type": "string"}}, "required": [], "additionalProperties": False}}
    return client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$t", "body": body}, {"op": "link", "src": "$t", "dst": SHARED, "kind": "in"}]}, tok=t)
RUN = uuid.uuid4().hex[:6]
st, r = share([{"op": "node", "as": "$x", "body": {"kind": "Item", "name": "x"}}, {"op": "link", "src": OP, "dst": "$x", "kind": "see"}], "c3a_see_" + RUN)
C.add("12 not_allowed from after_write: a shared tool with a grant in its calls (403)", why(st, r) == (403, "not_allowed") and "grant" in r.get("error", ""), (st, r))
consent(K, tk, OPS); client.call("POST", "/v1/link", {"src": K, "dst": OPS, "kind": "member"}, tok=top)
st, r = share([{"op": "node", "body": {"kind": "Item", "name": {"$in": "t"}}}], "c3a_op_" + RUN, tk)
C.add("12 not_allowed from before_write: a keeper also in the operator's group (403)", why(st, r) == (403, "not_allowed") and "operator's group" in r.get("error", ""), (st, r))
client.call("DELETE", "/v1/link", {"src": K, "dst": OPS, "kind": "member"}, tok=top)
signed = press(ka, A, "batch", ops=[{"op": "node", "body": {"kind": "Item", "name": "signed"}}])
client.call("POST", "/v1/sign", signed, tok=ta)
st, r = client.call("POST", "/v1/sign", signed, tok=ta)
C.add("12 refused from doors.sign's pre(): a signed batch resent with no request_id (409)", why(st, r) == (409, "refused"), (st, r))

# ---- 13. the client hangs up after commit -------------------------------------------------------------------------------------
c13, r13 = own(ta, "c13", "Collection"), rid()
ops13 = [{"op": "node", "as": "$n", "body": {"kind": "Item", "name": "thirteen"}}, {"op": "link", "src": "$n", "dst": c13, "kind": "in"}]
data = json.dumps({"ops": ops13, "request_id": r13}).encode()
u = urllib.parse.urlparse(client.API)
s = socket.create_connection((u.hostname, u.port))
s.sendall(b"POST /v1/batch HTTP/1.1\r\nHost: brain\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n"
          % (ta.encode(), len(data)) + data)
s.close()
for _ in range(50):
    if kept(r13): break
    time.sleep(0.2)
st, r = client.call("POST", "/v1/batch", {"ops": ops13, "request_id": r13}, tok=ta)
C.add("13 a write whose client hung up after commit, sent again, applies once", st == 200 and r["results"][0].get("replayed") and len(inside(c13, ta)) == 1, (st, r))

# ---- 14. tools/call --------------------------------------------------------------------------------------------------------------
name14 = "c3a_two_" + RUN
st, r = share([{"op": "node", "body": {"kind": "Item", "name": {"$in": "t"}}}, {"op": "node", "body": {"kind": "Item", "name": {"$in": "t"}}}], name14)
r14, tag = rid(), "fourteen-" + RUN
e1, o1 = tool(name14, {"t": tag, "request_id": r14}, ta)
e2, o2 = tool(name14, {"t": tag, "request_id": r14}, ta)
made = int(su("SELECT count(*) FROM node WHERE CASE WHEN left(body, 1) = '{' THEN body::jsonb->>'name' END = %s", tag)[0])
C.add("14 a declared tool sent again with its id answers replayed and writes nothing more", st == 200 and not e1 and not e2 and made == 2 and "replayed" in json.dumps(o2), (st, o1, o2, made))
dk = "c3a-doc-" + RUN
tool("brain_document_upsert", {"key": dk, "kind": "plain", "title": "lines", "body": "one\nthree"}, ta)
e, o = tool("brain_object", {"id_or_key": dk}, ta)
r14b = rid(); args = {"key": dk, "base_revision": o["revision"], "edits": [{"lines": [2, 1], "text": "two"}], "request_id": r14b}
e1, o1 = tool("brain_document_edit", args, ta); e2, o2 = tool("brain_document_edit", args, ta)
C.add("14 brain_document_edit with a lines edit, sent again, answers replayed and the text has the edit once",
      not e1 and not e2 and o2.get("replayed") and tool("brain_object", {"id_or_key": dk}, ta)[1]["body"] == "one\ntwo\nthree", (o1, o2))
e, o = tool("get_node", {"id": A, "request_id": rid()}, ta)
C.add("14 request_id on a reading tool (get_node) is 400: has no request_id", e and "has no request_id" in json.dumps(o), o)
r14c = rid(); args = {"content": base64.b64encode(b"bytes").decode(), "content_type": "text/plain", "request_id": r14c}
e1, o1 = tool("put_bytes", args, ta); e2, o2 = tool("put_bytes", args, ta)
C.add("14 put_bytes sent again with its id answers replayed and writes once", not e1 and o2.get("replayed") and o2.get("id") == o1.get("id") and kept(r14c) == 1, (o1, o2))
r14d = rid(); args = {"what": "slow", "tried": ["get_node"], "request_id": r14d}
e1, o1 = tool("report_friction", args, ta); e2, o2 = tool("report_friction", args, ta)
C.add("14 report_friction sent again with its id answers replayed and writes once", not e1 and o2.get("replayed") and kept(r14d) == 1, (o1, o2))
e, o = tool(NEW_PERSON, {"dry_run": True}, ta)
C.add("14 dry_run on the tool that gives a person is 400", e, o)

# ---- 15. the doors outside write() ----------------------------------------------------------------------------------------------
def twice(path, b, t):
    r = rid(); return client.call("POST", path, dict(b, request_id=r), tok=t), client.call("POST", path, dict(b, request_id=r), tok=t), r
q = own(ta, "queue", "Queue"); it = own(ta, "work")
client.call("POST", "/v1/link", {"src": it, "dst": q, "kind": "in"}, tok=ta)
(s1, a1), (s2, a2), _ = twice("/v1/claim", {"queue": q, "seconds": 60}, ta)
C.add("15 claim sent twice under one id: one lease, the resend replayed", s1 == s2 == 200 and a2.get("replayed") and a2.get("lease") == a1.get("lease"), (a1, a2))
(s1, d1), (s2, d2), _ = twice("/v1/done", {"item": it, "lease": a1.get("lease"), "result": {"ok": True}}, ta)
C.add("15 done sent twice under one id: done once, the resend replayed", s1 == s2 == 200 and d2.get("replayed"), (d1, d2))
r15e = rid(); st, r = client.call("POST", "/v1/claim", {"queue": own(ta, "empty", "Queue"), "seconds": 60, "request_id": r15e}, tok=ta)
C.add("15 an empty claim (204) keeps no receipt", st == 204 and kept(r15e) == 0, st)
vn = own(top, "vouched")
(s1, v1), (s2, v2), _ = twice("/v1/vouch", {"node": vn, "rev": 1}, top)
C.add("15 vouch sent twice under one id: vouched once, the resend replayed", s1 == s2 == 200 and v2.get("replayed"), (v1, v2))
p15 = press(ka, A, "batch", ops=[{"op": "node", "body": {"kind": "Item", "name": "signed " + RUN}}])
(s1, g1), (s2, g2), _ = twice("/v1/sign", p15, ta)
nsig = int(su("SELECT count(*) FROM node WHERE CASE WHEN left(body, 1) = '{' THEN body::jsonb->>'name' END = %s", "signed " + RUN)[0])
C.add("15 a signed batch sent twice under one id: applied once, the resend replayed", s1 == s2 == 200 and g2.get("replayed") and nsig == 1, (g1, g2, nsig))
P, tp, kp = person("Pia (request ids)"); G, tg, kg = person("Gus (request ids, group admin)")
g15 = own(tg, "group fifteen", "Group"); client.call("POST", "/v1/link", {"src": g15, "dst": g15, "kind": "see"}, tok=tg)
def two(dry=False):
    t = json.dumps({"v": 1, "act": TWO_PRESS, "person": P, "group": g15, "nonce": str(uuid.uuid4()), "exp": int(time.time()) + 600})
    b = {"content": t, "presses": [{"signer": P, "sig": b64u(kp.sign(t.encode()))}, {"signer": G, "sig": b64u(kg.sign(t.encode()))}]}
    return dict(b, dry_run=True) if dry else b
st, r = client.call("POST", "/v1/sign", two(dry=True), tok=tp)
groups = lambda: {g["id"] for g in client.call("GET", "/v1/whoami", tok=tp)[1]["groups"]}
C.add("15 a two-press act as a dry run rolls back: no member link", st == 200 and r.get("dry_run") and g15 not in groups(), (st, r))
(s1, j1), (s2, j2), _ = twice("/v1/sign", two(), tp)
C.add("15 a two-press act sent twice under one id: applied once, the resend replayed", s1 == s2 == 200 and j2.get("replayed") and g15 in groups(), (j1, j2))
for path, b, t in (("/v1/claim", {"queue": q, "seconds": 60}, ta), ("/v1/vouch", {"node": own(top, "dry vouch"), "rev": 1}, top),
                   ("/v1/sign", press(ka, A, "batch", ops=[{"op": "node", "body": {"kind": "Item", "name": "dry " + RUN}}]), ta)):
    client.call("POST", "/v1/link", {"src": own(ta, "more"), "dst": q, "kind": "in"}, tok=ta) if path == "/v1/claim" else None
    st, r = client.call("POST", path, dict(b, dry_run=True), tok=t)
    C.add("15 %s as a dry run answers dry_run and rolls back" % path, st == 200 and r.get("dry_run"), (st, r))
C.add("15 the dry signed batch wrote nothing", int(su("SELECT count(*) FROM node WHERE CASE WHEN left(body, 1) = '{' THEN body::jsonb->>'name' END = %s", "dry " + RUN)[0]) == 0)
C.add("15 the dry claim took no lease: the item is still there to claim", client.call("POST", "/v1/claim", {"queue": q, "seconds": 60}, tok=ta)[0] == 200)
X, tx_, kx = person("Xen (request ids, erases itself)")
st, r = client.call("POST", "/v1/erase", dict(press(kx, X, "erase", who=X), dry_run=True), tok=tx_)
C.add("15 a self-erase as a dry run rolls back: still a caller", st == 200 and r.get("dry_run") and client.call("GET", "/v1/whoami", tok=tx_)[0] == 200, (st, r))
(s1, x1), (s2, x2), r15 = twice("/v1/erase", press(kx, X, "erase", who=X), tx_)
C.add("15 a self-erase sent twice under one id: applied once; the resend is 401 at H.caller (the signer is erased)", s1 == 200 and s2 == 401 and kept(r15) == 1, (s1, s2, x2))

# ---- 16-18. an open session's refusals: writes_minute and the node limit (server.py's per-write check), OPEN_OUT (open_guard) -----
# The session comes from signin.py's own start and callback doors, as the stand's other sign-in checks sign in: two brain-api
# processes this file starts on the stand's database, with open sign-in on and the issuer's code exchange stood in on loopback.
QUEUE, CID, SPATH = [], "c3a-client", tempfile.mkdtemp(prefix="c3a-")
SEC, SKEY = SPATH + "/s", SPATH + "/k"
open(SEC, "w").write("s\n"); open(SKEY, "wb").write(os.urandom(32))
SETS = [c for c in config.configure.__code__.co_consts if isinstance(c, str)]   # its own setting names and refusals, so this file names none
G = next(c for c in SETS if c.endswith("_CLIENT_ID"))[:-len("CLIENT_ID")]       # the prefix its sign-in settings share
LOOP_AT, LOOP_ON = next((re.match(r"refused: (BRAIN_[A-Z_]+) must be ", a).group(1), re.search(r"(BRAIN_[A-Z_]+)=1", b).group(1))
                        for a, b in zip(SETS, SETS[1:], strict=False) if re.match(r"refused: BRAIN_[A-Z_]+ must be ", a) and re.search(r"BRAIN_[A-Z_]+=1", b))   # the issuer's door on loopback, and the key allowing it
FNS = [f for n, m in sorted(sys.modules.items()) if n.startswith("core.api.signin.") for f in vars(m).values() if callable(f) and hasattr(f, "__code__")]
VER = next(c for f in FNS for c in f.__code__.co_consts if isinstance(c, str) and c.endswith("_verified"))   # the claims signin.py requires
ADDR = VER[:-len("_verified")]
ISSUED = next(c for f in FNS if VER in f.__code__.co_consts for c in f.__code__.co_consts if isinstance(c, str) and c.startswith("id_"))


def free():
    x = socket.socket(); x.bind(("127.0.0.1", 0)); p = x.getsockname()[1]; x.close(); return p


class Issuer(http.server.BaseHTTPRequestHandler):     # the issuer's code exchange on loopback: it answers the claims queued next
    def log_message(s, *a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers["Content-Length"])); c = QUEUE.pop(0) if QUEUE else {}
        b = json.dumps({ISSUED: "e30." + b64u(json.dumps(c).encode()) + ".sig"}).encode()
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)


IP, P1, P2, P3 = free(), free(), free(), free()
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", IP), Issuer).serve_forever, daemon=True).start()
SEEN, FP, P4 = [], free(), free()                     # check 15's far side of connections.py: every call it gets, in order


class FarSide(http.server.BaseHTTPRequestHandler):    # stands in for connections.py's far side on loopback: it keeps each call's path, answers 200
    def log_message(s, *a): pass
    def do_POST(s):
        s.rfile.read(int(s.headers.get("Content-Length") or 0)); SEEN.append(s.path)
        s.send_response(200); s.send_header("Content-Type", "application/json"); s.send_header("Content-Length", "2"); s.end_headers(); s.wfile.write(b"{}")


threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", FP), FarSide).serve_forever, daemon=True).start()
K = connections_calls.configure.__code__.co_consts                  # its own setting names, so this file names none: its origin, then its role key files
FAR = next(c for c in K if isinstance(c, str) and c.startswith("BRAIN_"))
FAR_KEYS = next(c for c in K if isinstance(c, tuple) and len(c) == 3 and all(str(x).endswith("_KEY_FILE") for x in c))[:2]
for i, _f in enumerate(FAR_KEYS): open(SPATH + "/r%d" % i, "w").write(os.urandom(32).hex())


def up(port, **kw):
    """a brain-api on the stand's database with open sign-in, one write a minute for an open person, and a session key both share"""
    e = dict(os.environ, API_PORT=str(port), WEBAPP_PORT="0", BRAIN_OPEN_SIGNIN="1", BRAIN_OPEN_WRITES_MINUTE="1",
             BRAIN_SESSION_KEY_FILE=SKEY, BRAIN_SESSION_EPOCH="c3a")
    e.update(kw)
    e.update({config.ORIGIN_ENV: "http://127.0.0.1:%d" % port})
    e.update({G + k: v for k, v in (("CLIENT_ID", CID), ("SECRET_FILE", SEC), ("HD", "example.com"), ("ALLOW", "op@example.com"))})
    e.update({LOOP_ON: "1", LOOP_AT: "http://127.0.0.1:%d/" % IP})
    e.pop("DEV_MOCK_SIGNIN", None)
    p = subprocess.Popen([sys.executable, "-m", "core.api.server.app"], cwd=BRAIN, env=e, stdout=open(SPATH + "/api.log", "a"), stderr=subprocess.STDOUT)
    for _ in range(150):
        try: socket.create_connection(("127.0.0.1", port), 0.2).close(); break
        except OSError: time.sleep(0.1)
    return p


def at(port, m, path, h=None, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=15); c.request(m, path, body=body, headers=h or {})
    r = c.getresponse(); b = r.read(); hs = r.getheaders(); c.close()
    try: j = json.loads(b)
    except ValueError: j = None
    return r.status, j, hs


def jar(hs): return {v.split("=", 1)[0]: v.split("=", 1)[1].split(";")[0] for k, v in hs if k.lower() == "set-cookie"}
def went(hs): return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(next(v for k, v in hs if k.lower() == "location")).query))


def open_in(port, sub, who):
    """an open person's sign-in through signin.py's start and callback doors -> its session cookie"""
    _, pv, _ = at(port, "GET", "/api/auth/providers")              # the start door, as the providers door names it
    start = urllib.parse.urlsplit(next(v for d in pv.values() for v in d.values() if str(v).startswith("http"))).path
    _, _, hs = at(port, "GET", start); q = went(hs)
    QUEUE[:] = [{"iss": config.ISS[0], "aud": CID, "sub": sub, ADDR: who, VER: True, "nonce": q["nonce"], "exp": int(time.time()) + 600}]
    back = urllib.parse.urlsplit(q["redirect_uri"]).path + "?" + urllib.parse.urlencode({"state": q["state"], "code": "c0de"})
    _, _, hs = at(port, "GET", back, {"Cookie": "brain-signin=" + jar(hs)["brain-signin"]})
    return jar(hs).get("brain-session")


a1, a2 = up(P1), up(P2, BRAIN_OPERATOR=str(uuid.uuid4()))       # the second: another operator, which made no node limit for anyone
a3 = up(P3, BRAIN_OPEN_WRITES_MINUTE="60")                       # the third: as the first, with room for the tool's 9 writes
a4 = up(P4, **dict({FAR: "http://127.0.0.1:%d" % FP}, **{f: SPATH + "/r%d" % i for i, f in enumerate(FAR_KEYS)}))   # the fourth: its far side on loopback
try:
    sub = "c3a-" + uuid.uuid4().hex[:8]; ck = open_in(P1, sub, sub + "@example.org"); pid = admit.open_id(OP, sub)
    def as_open(port): return {"Cookie": "brain-session=%s" % ck, "Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % port}
    st, r, _ = at(P1, "GET", "/v1/whoami", as_open(P1))
    C.add("16 an open person signs in through signin.py's own doors", st == 200 and (r or {}).get("caller") == pid, (st, r))
    two = [{"op": "fact", "node": pid, "body": {"said": n}, "source": "c3a"} for n in (1, 2)]
    st, r, _ = at(P1, "POST", "/v1/batch", as_open(P1), json.dumps({"ops": two}))
    C.add("16 limit: an open session past writes_minute (2 ops, 1 allowed a minute) answers 429", why(st, r) == (429, "limit"), (st, r))
    st, r, _ = at(P2, "POST", "/v1/fact", as_open(P2), json.dumps({"node": pid, "body": {"said": 3}, "source": "c3a"}))
    C.add("17 not_allowed: the same session where the operator made it no node limit (403, sign in again)",
          why(st, r) == (403, "not_allowed") and "sign in again" in (r or {}).get("error", ""), (st, r))
    st, r, _ = at(P1, "POST", "/v1/link", as_open(P1), json.dumps({"src": B, "dst": pid, "kind": "see"}))
    C.add("18 not_allowed from open_guard: an open person may not grant another person see (403 OPEN_OUT)",
          why(st, r) == (403, "not_allowed") and (r or {}).get("error", "").startswith("an open person shares"), (st, r))
    # 19 · the door sent twice under one id (the tool needs a sign-in: signin.owner_cred), as that session
    door19 = "/v1/" + NEW_PERSON.replace("_", "-").rsplit("-", 1)[0]   # the tool's own door (its name less the verb, as write_args names it)
    def made_as_open(r):
        st, b, _ = at(P3, "POST", door19, as_open(P3), json.dumps({"request_id": r})); return st, b or {}
    r19 = rid(); (s1, o1), (s2, o2) = made_as_open(r19), made_as_open(r19)
    secret = [v for v in o1.values() if isinstance(v, str) and v.count(".") == 2]
    kept19 = su("SELECT body::text FROM fact WHERE source = 'core' AND body->>'kind' = 'receipt' AND body->>'request' LIKE %s", r19 + "%")
    C.add("19 the door sent twice under one id gives one person; the resend replayed", s1 == s2 == 201 and o2.get("replayed") and o2.get("person") == o1.get("person"), (s1, s2, o2))
    C.add("19 and its receipt keeps no credential", len(kept19) == 1 and secret and not any(v in kept19[0] for v in secret), len(kept19))
    # 15 (cont.) · erase's dry run leaves the group webhooks: connections.erase_hooks revokes them at the far side, which can't be undone,
    # so a dry run may not call it. On the fourth brain-api (its far side on loopback): Eli alone may change a group with one webhook
    # recorded (connections.record_hook's fact), so a real self-erase revokes exactly that one first
    E, te, ke = person("Eli (request ids, erases itself with a webhook)")
    ge = own(te, "group fifteen b", "Group"); hid = "hk_" + uuid.uuid4().hex
    st, _ = client.call("POST", "/v1/fact", {"node": ge, "body": {"kind": "group-hook", "hook_id": hid}, "source": hooks.HOOK_RECORD}, tok=te)
    as_e = {"Authorization": "Bearer " + te, "Content-Type": "application/json"}
    at(P4, "GET", "/v1/health"); SEEN[:] = []
    sd, rd, _ = at(P4, "POST", "/v1/erase", as_e, json.dumps(dict(press(ke, E, "erase", who=E), dry_run=True)))
    C.add("15 erase's dry run calls no revoke at the far side and leaves Eli a caller", st == 201 and sd == 200 and (rd or {}).get("dry_run")
          and SEEN == [] and client.call("GET", "/v1/whoami", tok=te)[0] == 200, (st, sd, rd, SEEN))
    sx, rx, _ = at(P4, "POST", "/v1/erase", as_e, json.dumps(press(ke, E, "erase", who=E)))
    C.add("15 the real erase revokes that one webhook at the far side, once, then erases", sx == 200 and SEEN == ["/api/hooks/%s/revoke" % hid]
          and client.call("GET", "/v1/whoami", tok=te)[0] == 401, (sx, rx, SEEN))
finally:
    for p in (a1, a2, a3, a4): p.terminate(); p.wait(5)
    shutil.rmtree(SPATH, ignore_errors=True)

C.done("request")
