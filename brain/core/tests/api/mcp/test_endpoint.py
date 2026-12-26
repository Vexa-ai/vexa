"""The MCP face of brain-api (B11), over HTTP JSON-RPC at /mcp.
  BRAIN_API=http://127.0.0.1:18640 BRAIN_SIGNER_KEY=results/api-keys/signer.key BRAIN_SEED=results/seed.json .venv/bin/python core/tests/api/mcp/test_endpoint.py
Needs a seeded stand (core/api/stand-up.sh seed). The declared tools are written here per run by the operator; Ana puts the
setup on herself with a kind 110 link (7.4: only that link puts a tool on a list), so nothing here hangs on the seed's tools."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, re, sys, uuid

C = client.Checks()
S = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
# fresh people per run (20 Nov): the test writes notes as Ana; as the seeded Ana they piled up in her space run after run
P = {n: str(uuid.uuid4()) for n in ("Ana", "Cy")}; P["Ben"] = [p["id"] for p in S["people"] if p["name"] == "Ben"][0]   # Ben is only a target
ta, tc, top = client.token(P["Ana"]), client.token(P["Cy"]), client.token(S["operator"])
for n, t in (("Ana", ta), ("Cy", tc)): client.call("POST", "/v1/node", {"id": P[n], "body": {"kind": "Person", "name": n + " (mcp test)"}}, tok=t)
GENERIC = {"whoami", "get_node", "get_nodes", "find", "walk", "batch"}   # 7.5: only these core calls are listed
NOT_OFFERED = ("put_node", "put_link", "add_fact", "count", "get_bytes", "put_bytes", "sign", "erase", "search", "stream", "claim", "done", "brain_object")
RUN = uuid.uuid4().hex[:8]
W, F, R = "write_" + RUN, "file_" + RUN, "report_" + RUN   # tool names, fresh per run
_n = [0]


def rpc(method, params=None, tok=None):
    _n[0] += 1
    return client.call("POST", "/mcp", {"jsonrpc": "2.0", "id": _n[0], "method": method, "params": params or {}}, tok=tok)


def tool(name, args, tok):
    st, b = rpc("tools/call", {"name": name, "arguments": args}, tok)
    r = b["result"]; return r["isError"], r["structuredContent"]


def names(tok): return {t["name"]: t for t in rpc("tools/list", tok=tok)[1]["result"]["tools"]}


# transport and identity
st, b = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "mcp_test", "version": "0"}}, ta)
C.add("initialize answers protocol 2025-06-18 with the tools capability", st == 200 and b["result"]["protocolVersion"] == "2025-06-18" and "tools" in b["result"]["capabilities"], b)
st, b = client.call("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"}, tok=ta, raw=True)
C.add("notifications/initialized is accepted with no answer (202)", st == 202, (st, b))
C.add("no token -> 401, like REST", rpc("tools/list")[0] == 401)
C.add("forged token -> 401", rpc("tools/list", tok=ta[:-4] + "AAAA")[0] == 401)
C.add("expired token -> 401", rpc("tools/list", tok=client.token(P["Ana"], -5))[0] == 401)

# declared tools written per run: a writer and a filer on Ana (kind 110), and a report only on the operator's group
def tool_body(name, calls, props):
    return {"kind": "Tool", "name": name, "calls": calls,
            "input_schema": {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}}
T_ = {"type": "string"}
ops = [{"op": "node", "as": "$s", "body": {"kind": "Setup", "name": "run " + RUN, "version": 1, "declares": {}}},
       {"op": "node", "as": "$w", "body": tool_body(W, [{"op": "node", "body": {"kind": "Document", "title": {"$in": "title"}, "text": {"$in": "text"}}}], {"title": T_, "text": T_})},
       {"op": "node", "as": "$f", "body": tool_body(F, [{"op": "node", "as": "$n", "body": {"kind": "Document", "title": {"$in": "title"}}},
                                                         {"op": "link", "src": "$n", "dst": S["global"], "kind": "in"}], {"title": T_})},
       {"op": "link", "src": "$w", "dst": "$s", "kind": "in"}, {"op": "link", "src": "$f", "dst": "$s", "kind": "in"},
       {"op": "link", "src": P["Ana"], "dst": "$s", "kind": "see"}, {"op": "link", "src": P["Ana"], "dst": "$w", "kind": "see"},
       {"op": "link", "src": P["Ana"], "dst": "$f", "kind": "see"},
       {"op": "node", "as": "$o", "body": {"kind": "Setup", "name": "run operator " + RUN, "version": 1, "declares": {}}},
       {"op": "node", "as": "$r", "body": tool_body(R, [{"op": "node", "body": {"kind": "Document", "title": "report", "text": {"$in": "text"}}}], {"text": T_})},
       {"op": "link", "src": "$r", "dst": "$o", "kind": "in"}, {"op": "link", "src": S["operator_group"], "dst": "$o", "kind": 110},
       {"op": "link", "src": S["operator_group"], "dst": "$s", "kind": 110}]   # the operator's group runs the filer too
st, made = client.call("POST", "/v1/batch", {"ops": ops}, tok=top)
C.add("the operator writes both setups and their tools, each on its group by kind 110", st == 200, made)
ids = [x.get("id") for x in made.get("results", [])] if st == 200 else [None] * 3
SETUP, TID = ids[0], ids[1]
st, r = client.call("POST", "/v1/link", {"src": P["Ana"], "dst": SETUP, "kind": 110}, tok=ta)
C.add("Ana puts the setup on herself (kind 110)", st in (200, 201), (st, r))

# tools/list
L = names(ta)
C.add("tools/list for Ana: the six core calls, and none of the others", GENERIC <= set(L) and not set(NOT_OFFERED) & set(L), sorted(L))
C.add("tools/list for Ana: her landed writer, with its input schema (C3a: a declared tool writes, so it lists request_id and dry_run)",
      W in L and set(L[W]["inputSchema"]["properties"]) == {"title", "text", "request_id", "dry_run"}, sorted((L.get(W) or {}).get("inputSchema", {}).get("properties", {})))
C.add("tools/list for Ana: not the operator-only report", R not in L)
C.add("tools/list for the operator: the report shows (its setup is landed on the operator's group)", R in names(top))
C.add("tools/list for Cy, with no kind 110 link: none of these tools (seeing them lists nothing)", not {W, F, R} & set(names(tc)))
for n in NOT_OFFERED:
    e, r = tool(n, {}, ta)
    C.add("%s is not listed (REST keeps it): 404 no such tool" % n, e and r.get("status") == 404 and "no such tool" in r.get("error", ""), r)

# a generic tool and REST give the same answer
e, w = tool("whoami", {}, ta); st, rw = client.call("GET", "/v1/whoami", tok=ta)
C.add("generic whoami == GET /v1/whoami", not e and w == rw)

# a declared tool
e, r = tool(W, {"title": "From MCP", "text": "written through a declared tool"}, ta)
nid = (r.get("results") or [{}])[0].get("id")
C.add("tools/call of the writer creates a node", not e and nid, r)
st, n = client.call("GET", "/v1/node/" + str(nid), tok=ta)
C.add("the node is stamped by Ana (by = her signed identity)", st == 200 and n["by"] == P["Ana"] and json.loads(n["body"])["title"] == "From MCP", n)
e, r = tool(W, {"title": "x"}, ta); C.add("a missing input is refused before any write", e and r["status"] == 400, r)
e, r = tool(W, {"title": "x", "text": "y", "by": P["Ben"]}, ta); C.add("an undeclared input is refused (no way to pass by)", e and r["status"] == 400, r)
e, r = tool("batch", {"ops": [{"op": "edit", "id": P["Ben"], "rev": 1, "body": {"kind": "Person", "name": "not Ben"}}]}, ta)
C.add("Ana cannot write over Ben through the batch call (core refuses)", e and r["status"] in (403, 404) and "no such tool" not in r.get("error", ""), r)
st, b = client.call("GET", "/v1/node/" + P["Ben"], tok=client.token(P["Ben"]))
C.add("... and Ben's node is unchanged", st == 200 and json.loads(b["body"]).get("name") == "Ben", b)

# Cy cannot read Ana's node; the core's not-found comes back unchanged
e, r = tool("get_node", {"id": nid}, tc); st, rest = client.call("GET", "/v1/node/" + nid, tok=tc)
C.add("Cy's get_node on Ana's node: 404, the same body REST gives", e and r.pop("status") == 404 and r == rest, (r, rest))
e2, r2 = tool("get_node", {"id": str(uuid.uuid4())}, tc)
C.add("... and the same answer as for a missing node", e2 and r2["error"] == rest["error"])

# a declared tool cannot exceed the caller's rights: the core's refusal, unchanged
e, r = tool(F, {"title": "sneak"}, ta)
ops = [{"op": "node", "as": "$n", "body": {"kind": "Document", "title": "sneak"}}, {"op": "link", "src": "$n", "dst": S["global"], "kind": "in"}]
st, rest = client.call("POST", "/v1/batch", {"ops": ops}, tok=ta)
U = lambda x: re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", json.dumps(x, sort_keys=True))
C.add("the filer as Ana is refused with the core's own error, as REST refuses the same ops",
      e and r.pop("status") == st and st in (403, 404) and U(r) == U(rest), (r, st, rest))
e, r = tool(F, {"title": "by the operator"}, top)
C.add("... while the operator, who holds global, may run it", not e, r)

# editing the Tool node changes tools/list on the next call, no restart
tid = TID
st, t = client.call("GET", "/v1/node/" + tid, tok=top); body = json.loads(t["body"])
st, ed = client.call("PUT", "/v1/node/" + tid, {"body": dict(body, description="Edited live"), "rev": t["rev"]}, tok=top)
C.add("the operator edits the Tool node through the API", st == 200, ed)
C.add("tools/list for Ana shows the new description with no restart", names(ta)[W]["description"] == "«Edited live»")   # D3: quoted data
client.call("PUT", "/v1/node/" + tid, {"body": t["body"], "rev": ed["rev"]}, tok=top)   # restore the tool's text
C.add("Ana cannot edit the Tool node herself", client.call("PUT", "/v1/node/" + tid, {"body": body, "rev": ed["rev"] + 1}, tok=ta)[0] == 403)
# put_bytes, get_bytes and sign are REST only since 7.5 (asserted not offered above); a declared read tool reads bytes
# (the read-ops stand checks, tool_ops, read get_bytes as Ana and as Cy)
# get by key and by pieces through the tool door (C2b)
C.add("tools/list: get_nodes is a tool", "get_nodes" in L)
e, kn = tool("batch", {"ops": [{"op": "node", "key": "tool-k1", "body": {"kind": "Item", "title": "keyed here"}}]}, ta)
kid = (kn.get("results") or [{}])[0].get("id")
e2, byk = tool("get_node", {"key": "tool-k1"}, ta); st, byid = client.call("GET", "/v1/node/%s?max_bytes=40000" % kid, tok=ta)
C.add("get_node by key answers the node REST answers by id (at the tool door's room)", not e and not e2 and kid and byk == byid, (kn, byk.get("id")))
big = "q" * 60000
e, bn = tool("batch", {"ops": [{"op": "node", "body": {"kind": "Document", "name": "wide", "text": big}}]}, ta)
bn = (bn.get("results") or [{}])[0]
e2, g = tool("get_node", {"id": bn.get("id")}, ta)
C.add("get_node on a node with a 60,000-byte field: within tool_get_bytes plus left_out, with fields_bytes",
      not e2 and len(json.dumps({k: v for k, v in g.items() if k != "left_out"}, default=str)) <= 40000 and "left_out" in g and "text" in g.get("fields_bytes", {}), sorted(g))
acc, start, n = "", 0, 0
while n < 10:
    e3, s3 = tool("get_node", {"id": bn["id"], "include": "body", "fields": "text", "body_from": start}, ta); n += 1
    if e3 or "body" not in s3: break
    acc += json.loads(s3["body"])["text"]
    if "body_next" not in s3: break
    start = s3["body_next"]
C.add("...fields=text with body_from reads it in slices that add up to it", acc == big and n >= 2, (n, len(acc)))
C.done("mcp")
