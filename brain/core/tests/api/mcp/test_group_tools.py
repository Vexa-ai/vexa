"""What a landed tool may do for an ordinary person, through MCP (core/sql/68-group-tools.sql, step 58).

  BRAIN_API=http://127.0.0.1:<port> BRAIN_SIGNER_KEY=<signer.key> .venv/bin/python core/tests/api/mcp/test_group_tools.py   (a brain bootstrap.sql made)

A tool the operator wrote and landed on "all" reaches the fixed node its author named, with the caller's own rights only; R2's other
refusals, and every refusal for a tool the operator did not write, stand."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, urllib.request, uuid
C = client.Checks(); ALL = "00000000-0000-0000-0000-000000000001"


def mcp(tok, name, args):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    req = urllib.request.Request(client.API + "/mcp", data=json.dumps(msg).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": "Bearer " + tok})
    r = json.loads(urllib.request.urlopen(req).read()).get("result") or {"isError": True}
    return r.get("isError", False), json.loads(r["content"][0]["text"]) if r.get("content") else r


def person():
    p = str(uuid.uuid4()); t = client.token(p); client.call("POST", "/v1/node", {"id": p, "body": {"kind": "Person"}}, tok=t); return p, t
def node(tok, body): return client.call("POST", "/v1/node", {"body": body}, tok=tok)[1]["id"]
def link(tok, s, d, k): return client.call("POST", "/v1/link", {"src": s, "dst": d, "kind": k}, tok=tok)
def schema(*names): return {"type": "object", "properties": {n: {"type": "string"} for n in names}, "required": list(names)}
def land(tok, scope, name, *tools):
    """a Setup holding the tools, landed on scope, in one batch (a landing on "all" is an install)"""
    ops = [{"op": "install"}] if scope == ALL else []
    ops += [{"op": "node", "as": "s", "body": {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"}}]
    for i, t in enumerate(tools): ops += [{"op": "node", "as": "t%d" % i, "body": t}, {"op": "link", "src": "t%d" % i, "dst": "s", "kind": "in"}]
    if scope == ALL: ops += [{"op": "link", "src": ALL, "dst": n, "kind": "see"} for n in ["s"] + ["t%d" % i for i in range(len(tools))]]
    return client.call("POST", "/v1/batch", {"ops": ops + [{"op": "link", "src": scope, "dst": "s", "kind": 110}]}, tok=tok)


opid = json.loads(urllib.request.urlopen(client.API + "/v1/health").read())["operator"]; op = client.token(opid)
ana, ta = person(); tag = uuid.uuid4().hex[:6]
shelf = node(op, {"kind": "Note", "t": "shelf"}); link(op, ALL, shelf, "see")
private = node(op, {"kind": "Note", "t": "the operator's"})
point = lambda n, d: {"kind": "Tool", "name": n + tag, "input_schema": schema(), "calls": [{"op": "node", "as": "x", "body": {"kind": "Note"}}, {"op": "link", "src": "x", "dst": d, "kind": 103}]}
onto = lambda n: {"kind": "Tool", "name": n + tag, "input_schema": schema("n"), "calls": [{"op": "fact", "node": {"$in": "n"}, "source": "x", "body": {"a": 1}}]}
st, r = land(op, ALL, "base" + tag, point("op_fixed_", shelf), point("op_private_", private), onto("op_fact_"))
C.add("setup: the operator lands its tools on «all»", st in (200, 201), (st, r))
st, r = land(ta, ana, "ana's" + tag, point("ana_fixed_", shelf))
C.add("setup: ana lands her own tool on herself", st in (200, 201), (st, r))

e, a = mcp(ta, "op_fixed_" + tag, {}); C.add("ana runs the operator's tool: its fixed node stands", not e, a)
e, a = mcp(ta, "ana_fixed_" + tag, {}); C.add("ana's own tool with the same fixed node: refused", e and a.get("status") == 403 and "R2" in json.dumps(a), a)
e, a = mcp(ta, "op_private_" + tag, {}); C.add("the operator's tool gives ana no right she lacks: a node she may not see is refused", e and "R2" not in json.dumps(a), a)
e, a = mcp(ta, "op_fact_" + tag, {"n": ana}); C.add("R2 stands for the operator's tool too: not the caller's own identity node", e and a.get("status") == 403 and "own identity node" in json.dumps(a), a)
e, a = mcp(ta, "op_fact_" + tag, {"n": shelf}); C.add("...nor a write where ana has no change (the walls)", e, a)
e, a = mcp(op, "op_fixed_" + tag, {}); C.add("the operator runs it as before", not e, a)
C.done("group tools")
