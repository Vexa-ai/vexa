"""Only you can create your own id (schema step 12), through the REST calls, batch and the MCP face.

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=results/api-keys/signer.key .venv/bin/python core/tests/api/records/test_own_id.py
(The same cases as core_app with plain SQL are in core/tests/08_hostile.py.)
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, urllib.request, uuid
C = client.Checks()


def mcp(tok, name, args):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    req = urllib.request.Request(client.API + "/mcp", data=json.dumps(msg).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok})
    r = json.loads(urllib.request.urlopen(req).read())["result"]
    return r.get("isError", False), json.loads(r["content"][0]["text"]) if r.get("content") else r


dee = str(uuid.uuid4()); td = client.token(dee); eve = str(uuid.uuid4()); te = client.token(eve); fay = str(uuid.uuid4()); tf = client.token(fay)
C.add("Dee creates her own person node", client.call("POST", "/v1/node", {"id": dee, "body": {"kind": "Person"}}, tok=td)[0] == 201)
st_free, a_free = client.call("POST", "/v1/node", {"id": eve, "body": {"kind": "Person", "name": "not Eve"}}, tok=td)
C.add("REST: squat at Eve's future id is refused 403", st_free == 403, (st_free, a_free))
g = client.call("POST", "/v1/node", {"body": {"kind": "Group", "name": "private"}}, tok=td)[1]["id"]
st_hid, a_hid = client.call("POST", "/v1/node", {"id": g, "body": {"kind": "x"}}, tok=tf)
C.add("REST: an existing hidden group's id answers exactly like a free id (no oracle)", (st_hid, a_hid) == (st_free, a_free), (st_hid, a_hid, st_free, a_free))
st, a = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "id": eve, "body": {"kind": "Person"}}, {"op": "link", "src": dee, "dst": eve, "kind": "member"}]}, tok=td)
C.add("batch: squat then member is refused as a whole", st == 403, (st, a))
err, a = mcp(td, "put_node", {"id": eve, "body": {"kind": "Person"}})
C.add("MCP put_node: squat refused the same way", err and a.get("status") == 403, a)
C.add("nothing exists at Eve's id: Eve's own first write creates it", client.call("POST", "/v1/node", {"id": eve, "body": {"kind": "Person", "name": "Eve"}}, tok=te)[0] == 201)
note = client.call("POST", "/v1/node", {"body": {"kind": "Note", "title": "Eve's private"}}, tok=te)[1]["id"]
C.add("Eve holds her node and her note; Dee sees neither", client.call("GET", "/v1/node/" + eve, tok=te)[0] == 200 and client.call("GET", "/v1/node/" + note, tok=td)[0] == 404)
C.add("Dee cannot join Eve (member needs change on Eve's node)", client.call("POST", "/v1/link", {"src": dee, "dst": eve, "kind": "member"}, tok=td)[0] in (403, 404))
s1, k1 = client.call("POST", "/v1/node", {"key": "memo", "body": {"kind": "Note", "t": 1}}, tok=td); s2, k2 = client.call("POST", "/v1/node", {"key": "memo", "body": {"kind": "Note"}}, tok=te)
C.add("two callers, the same key: different nodes, each the caller's derived id", k1["id"] != k2["id"] and k1["id"] == keys.key_id(dee, "memo") and k2["id"] == keys.key_id(eve, "memo"), (k1, k2))
s3, k3 = client.call("POST", "/v1/node", {"key": "memo", "body": {"kind": "Note", "t": 2}}, tok=td)
C.add("a repeat with the same key: the same shape as a create plus existing, nothing written", k3 == {"id": k1["id"], "rev": 1, "existing": True} and "t\":1" in client.call("GET", "/v1/node/" + k1["id"], tok=td)[1]["body"].replace(" ", ""), (k3,))
C.add("Dee cannot write at Eve's derived id by naming it", client.call("POST", "/v1/node", {"id": k2["id"], "body": {"kind": "x"}}, tok=td)[0] == 403)
err, a = mcp(td, "put_node", {"key": "memo", "body": {"kind": "Note"}})
C.add("MCP put_node with a key: the same derived node, nothing written", not err and a.get("existing") is True and a.get("id") == k1["id"], a)
n0 = client.call("GET", "/v1/node/" + k1["id"], tok=td)[1]
st, b = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "key": "memo", "as": "m", "body": {"kind": "Note"}}, {"op": "fact", "node": k1["id"], "body": {"again": 1}, "source": "t"}]}, tok=td)
n1 = client.call("GET", "/v1/node/" + k1["id"], tok=td)[1]
C.add("a batch that repeats a key applies nothing (no half-applied fact) and answers the existing node", st == 200 and b["results"][0].get("existing") is True and len(n1.get("facts", [])) == len(n0.get("facts", [])), (st, b))
col = client.call("POST", "/v1/node", {"body": {"kind": "Collection"}}, tok=te)[1]["id"]
C.add("a collection's id cannot be named by another caller either", client.call("POST", "/v1/node", {"id": col, "body": {"kind": "x"}}, tok=tf)[0] == 403)
C.done("step12")
