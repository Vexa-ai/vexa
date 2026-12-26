"""GET /v1/node/<id>/rev/<rev> and get_node with rev (C5a): checks 8 to 12 of the slice; 1 to 7 run in the database (62_history.py).
  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=<signer key> PSQL="docker exec -i <stand db> psql ..." .venv/bin/python <this file>
BRAIN_API and PSQL name your own stand (no default: the file refuses without either). PSQL (the stand's superuser, as in the walk checks)
writes the one chain the doors cannot make (check 10: a record that keeps no text), as 62_history's 4 does."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.api.request import caller_tokens
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import hashlib, json, os, subprocess, sys, urllib.request, uuid
os.environ.get("BRAIN_API") or sys.exit("set BRAIN_API to your own stand's (no default)")
C = client.Checks()
H = lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand's superuser psql: there is no default stand")).split()


def sql(q):
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    if r.returncode: raise RuntimeError(r.stderr[:300])
    return [l.split("|") for l in r.stdout.strip().splitlines() if l]


def tool(name, args, tok):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    req = urllib.request.Request(client.API + "/mcp", data=json.dumps(msg).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": "Bearer " + tok})
    r = json.loads(urllib.request.urlopen(req).read())["result"]
    return r.get("isError", False), json.loads(r["content"][0]["text"]) if r.get("content") else r


def person():
    p = str(uuid.uuid4()); t = caller_tokens.issue(client.key(), p); client.call("POST", "/v1/node", {"id": p, "body": {"kind": "Person"}}, tok=t); return p, t


ana, ta = person(); bo, tb = person(); cy, tc = person()
first = json.dumps({"kind": "Item", "title": "first"}, separators=(",", ":"))
st, made = client.call("POST", "/v1/node", {"body": {"kind": "Item", "title": "first"}}, tok=ta); it = made["id"]
client.call("PUT", "/v1/node/" + it, {"rev": 1, "body": {"kind": "Item", "title": "second"}}, tok=ta)
client.call("POST", "/v1/link", {"src": bo, "dst": it, "kind": "see"}, tok=ta)

# 8. the door answers the body as it was, with hashlib's sha256
st, r = client.call("GET", "/v1/node/%s/rev/1" % it, tok=ta)
C.add("8. rev 1: 200 {id, rev, body, sha256}, sha256 hashlib's over the body",
      st == 200 and set(r) == {"id", "rev", "body", "sha256"} and r["rev"] == 1 and json.loads(r["body"]) == json.loads(first) and r["sha256"] == H(r["body"]), (st, r))
st2, r2 = client.call("GET", "/v1/node/%s/rev/2" % it, tok=ta); st3, cur = client.call("GET", "/v1/node/" + it, tok=ta)
C.add("...rev 2, the current one, is the current body", st2 == 200 and r2["body"] == cur.get("body") and r2["sha256"] == H(cur.get("body", "")), (st2, r2))

# 9. refusals
def code(path, tok): s, b = client.call("GET", path, tok=tok); return s, b.get("reason") if isinstance(b, dict) else None
C.add("9. a stranger: 404 not_found", code("/v1/node/%s/rev/1" % it, tc) == (404, "not_found"))
C.add("...a see-only reader: 404 not_found, as missing", code("/v1/node/%s/rev/1" % it, tb) == (404, "not_found"))
C.add("...rev above the current: 404 not_found", code("/v1/node/%s/rev/3" % it, ta) == (404, "not_found"))
C.add("...a missing node: 404 not_found", code("/v1/node/%s/rev/1" % uuid.uuid4(), ta) == (404, "not_found"))
C.add("...rev x and rev 0: 400", client.call("GET", "/v1/node/%s/rev/x" % it, tok=ta)[0] == 400 and client.call("GET", "/v1/node/%s/rev/0" % it, tok=ta)[0] == 400)
s, b = client.call("GET", "/v1/node/%s/revs/1" % it, tok=ta)
C.add("...revs instead of rev: 404 no such call", s == 404 and b.get("error") == "no such call", (s, b))

# 10. a record that keeps no text: 410 not_kept with the hash it names
st, k = client.call("POST", "/v1/node", {"body": {"kind": "Item", "title": "one"}}, tok=ta); kn = k["id"]
client.call("PUT", "/v1/node/" + kn, {"rev": 1, "body": {"kind": "Item", "title": "two"}}, tok=ta)
old = client.call("GET", "/v1/node/%s/rev/2" % kn, tok=ta)[1]["body"]; new = json.dumps({"kind": "Item", "title": "three"})
trig = [t for (t,) in sql("SELECT tgname FROM pg_trigger WHERE tgrelid = 'node'::regclass AND tgfoid = 'node_rec'::regproc")]
off = ""
for t in trig: off += "ALTER TABLE node DISABLE TRIGGER %s; " % t
on = off.replace("DISABLE", "ENABLE")
sql("BEGIN; SELECT set_config('core.caller', '%s', true); %s UPDATE node SET body = $b$%s$b$, rev = 3 WHERE id = '%s'; %s SET LOCAL ROLE core_rec; "
    "INSERT INTO fact (node, body, source) VALUES ('%s', $b$%s$b$, 'core'); COMMIT;" % (ana, off, new, kn, on, kn, json.dumps({"op": "node.edit", "rev": 3, "hash": H(old)})))
s, b = client.call("GET", "/v1/node/%s/rev/2" % kn, tok=ta)
C.add("10. a record that keeps no text: 410 {error, reason not_kept, rev, sha256}",
      s == 410 and b.get("reason") == "not_kept" and b.get("rev") == 2 and b.get("sha256") == H(old) and "error" in b and "body" not in b, (s, b))
C.add("...a record below it still answers its body", client.call("GET", "/v1/node/%s/rev/1" % kn, tok=ta)[0] == 200)

# 11. get_node with rev, through the tool door
e, a = tool("get_node", {"id": it, "rev": 1}, ta); door = client.call("GET", "/v1/node/%s/rev/1" % it, tok=ta)[1]
C.add("11. get_node with rev by id: the door's answer", not e and a == door, (a, door))
e, kk = tool("put_node", {"key": "hist-k1", "body": {"kind": "Item", "title": "keyed"}}, ta)
client.call("PUT", "/v1/node/" + kk["id"], {"rev": 1, "body": {"kind": "Item", "title": "keyed later"}}, tok=ta)
e2, a2 = tool("get_node", {"key": "hist-k1", "rev": 1}, ta)
C.add("...by key: the door's answer for the node the key names", not e and not e2 and a2 == client.call("GET", "/v1/node/%s/rev/1" % kk["id"], tok=ta)[1], a2)
wide = "q" * 60000
st, w = client.call("POST", "/v1/node", {"body": {"kind": "Item", "title": "wide", "text": wide}}, tok=ta)
client.call("PUT", "/v1/node/" + w["id"], {"rev": 1, "body": {"kind": "Item", "title": "narrow"}}, tok=ta)
rooms = {}
for room in (None, 5000, 300):
    args = {"id": w["id"], "rev": 1}
    if room: args["max_bytes"] = room
    rooms[room] = tool("get_node", args, ta)
e, g = rooms[None]; full = client.call("GET", "/v1/node/%s/rev/1" % w["id"], tok=ta)[1]
C.add("...a body over the room (default tool_get_bytes): cut as get_node's body, with left_out and fields_bytes, sha256 the door's",
      not e and "body" not in g and g.get("left_out", [{}])[0].get("name") == "body" and "text" in g.get("fields_bytes", {}) and g.get("sha256") == full.get("sha256"), sorted(g))
C.add("...no answer passes its room, left_out aside (default, 5000, 300)",
      all(not rooms[r][0] and len(json.dumps({k: v for k, v in rooms[r][1].items() if k != "left_out"}, default=str)) <= (r or 40000) and "left_out" in rooms[r][1] for r in rooms),
      {r: len(json.dumps(rooms[r][1], default=str)) for r in rooms})
acc, start, n = "", 0, 0
while n < 10:
    e3, s3 = tool("get_node", {"id": w["id"], "rev": 1, "fields": "text", "body_from": start}, ta); n += 1
    if e3 or "body" not in s3: break
    acc += json.loads(s3["body"])["text"]
    if "body_next" not in s3: break
    start = s3["body_next"]
C.add("...fields=text with body_from reads the old text in slices that add up to it", acc == wide and n >= 2, (n, len(acc)))
e, plain = tool("get_node", {"id": it, "max_bytes": 40000}, ta)
C.add("...without rev, the answer is unchanged: the node REST answers", not e and plain == client.call("GET", "/v1/node/%s?max_bytes=40000" % it, tok=ta)[1], sorted(plain))

# 12. the counters
top = caller_tokens.issue(client.key(), keys.fid(1))
def n(d, name): return (d["calls"].get(name) or {}).get("requests", 0)
d0 = client.call("GET", "/ops/counters", tok=top)[1]
client.call("GET", "/v1/node/%s/rev/1" % it, tok=ta); client.call("GET", "/v1/node/" + it, tok=ta)
d1 = client.call("GET", "/ops/counters", tok=top)[1]
C.add("12. a revision read counts as get revision, a node read still as get node (each up by exactly 1)",
      n(d1, "get revision") - n(d0, "get revision") == 1 and n(d1, "get node") - n(d0, "get node") == 1,
      (n(d0, "get revision"), n(d1, "get revision"), n(d0, "get node"), n(d1, "get node")))
C.done("history")
