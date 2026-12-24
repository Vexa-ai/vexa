"""The declared-tool read ops of (get by key/of/space/rev, get_many, find, stream), over /mcp.

  BRAIN_API=http://127.0.0.1:18640 BRAIN_SEED=results/seed.json .venv/bin/python core/tests/api/tools/test_tool_ops.py

Needs a seeded stand (core/api/stand-up.sh seed). The operator writes one Setup with read tools and shows it to two fresh people:
Ana, who makes the nodes, and Cy, who is given nothing of Ana's unless a block says so. Each op has three kinds of fixture:
  allows:  Ana reads her own nodes through the tool;
  refuses: each limit of the op, at write time and at call time;
  never exceeds: Cy calls the same tool on Ana's nodes and gets exactly what the REST read door answers Cy (the old core tool's
           answer: it called the same function), never more.
"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import json, os, sys, time, urllib.error, urllib.request, uuid
ROOT = os.path.join(BRAIN, "core")
ROOT = os.path.abspath(os.path.join(ROOT, ".."))

C = client.Checks()
SEED = json.load(open(os.environ.get("BRAIN_SEED", "results/seed.json")))
RUN = uuid.uuid4().hex[:8]
operator = client.token(SEED["operator"])
people = {name: str(uuid.uuid4()) for name in ("Ana", "Cy")}
tokens = {name: client.token(person) for name, person in people.items()}
for name, person in people.items():
    client.call("POST", "/v1/node", {"id": person, "body": {"kind": "Person", "name": name + " (ops test)"}}, tok=tokens[name])


def rpc(method, params, tok):
    message = {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": method, "params": params}
    request = urllib.request.Request(client.API + "/mcp", data=json.dumps(message).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok})
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            return answer.status, json.loads(answer.read() or b"null")
    except urllib.error.HTTPError as refusal:
        return refusal.code, json.loads(refusal.read() or b"null")


def use(name, arguments, who):
    """-> (refused, structured answer)"""
    status, body = rpc("tools/call", {"name": name, "arguments": arguments}, tokens[who])
    if "result" not in body:
        return True, {"status": status, "body": body}
    return body["result"]["isError"], body["result"]["structuredContent"]


def first(answer):
    return answer["results"][0] if isinstance(answer, dict) and answer.get("results") else answer


def rest(path, who):
    return client.call("GET", path, tok=tokens[who])


def same_refusal(tool_answer, rest_answer):
    """the tool's refusal is the REST door's: the same status and the same body"""
    status, body = rest_answer
    return tool_answer.get("status") == status and {k: v for k, v in tool_answer.items() if k != "status"} == \
        {k: v for k, v in (body or {}).items() if k != "status"}


def tool(name, calls, props, required=()):
    return {"kind": "Tool", "name": name, "description": "ops test " + name, "calls": calls,
            "input_schema": {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}}


S = {"type": "string"}
I = {"type": "integer"}
TOOLS = [
    tool("ops_open_key_%s" % RUN, [{"op": "get", "key": {"$in": "key"}}], {"key": S}, ["key"]),
    tool("ops_open_space_key_%s" % RUN, [{"op": "get", "key": {"$in": "key"}, "space": {"$in": "space"}}], {"key": S, "space": S}, ["key", "space"]),
    tool("ops_read_rev_%s" % RUN, [{"op": "get", "id": {"$in": "id"}, "rev": {"$in": "rev"}}], {"id": S, "rev": I}, ["id", "rev"]),
    tool("ops_read_small_%s" % RUN, [{"op": "get", "id": {"$in": "id"}, "max_bytes": {"$in": "max_bytes"}}], {"id": S, "max_bytes": I}, ["id"]),
    tool("ops_read_many_%s" % RUN, [{"op": "get_many", "ids": {"$in": "ids"}}], {"ids": {"type": "array"}}, ["ids"]),
    tool("ops_read_many_keys_%s" % RUN, [{"op": "get_many", "keys": {"$in": "keys"}}], {"keys": {"type": "array"}}, ["keys"]),
    tool("ops_find_%s" % RUN, [{"op": "find", "kind": {"$in": "kind"}, "where": {"$in": "where"}, "lim": {"$in": "lim"}}],
         {"kind": S, "where": {"type": "object"}, "lim": I}, ["kind"]),
    tool("ops_watch_%s" % RUN, [{"op": "stream", "nodes": {"$in": "nodes"}, "wait": {"$in": "wait"}, "cursor": {"$in": "cursor"}}],
         {"nodes": {"type": "array"}, "wait": {"type": "number"}, "cursor": S}, []),
    tool("ops_count_%s" % RUN, [{"op": "count", "node": {"$in": "node"}, "kind": {"$in": "kind"}, "dir": {"$in": "dir"}}],
         {"node": S, "kind": S, "dir": S}, ["node", "kind"]),
    tool("ops_walk_%s" % RUN, [{"op": "walk", "node": {"$in": "node"}, "kind": {"$in": "kind"}, "dir": {"$in": "dir"}}],
         {"node": S, "kind": S, "dir": S}, ["node", "kind"]),
    tool("ops_sum_%s" % RUN, [{"op": "sum", "node": {"$in": "node"}, "kind": {"$in": "kind"}, "field": {"$in": "field"}, "group": {"$in": "group"}}],
         {"node": S, "kind": S, "field": S, "group": S}, ["node", "kind", "field", "group"]),
    tool("ops_bytes_%s" % RUN, [{"op": "get_bytes", "id": {"$in": "id"}}], {"id": S}, ["id"]),
]
NAME = {t["name"].rsplit("_", 1)[0]: t["name"] for t in TOOLS}

ops = [{"op": "node", "as": "$setup", "body": {"kind": "Setup", "name": "ops test " + RUN, "version": 1, "declares": {}}}]
for number, body in enumerate(TOOLS):
    ops += [{"op": "node", "as": "$t%d" % number, "body": body}, {"op": "link", "src": "$t%d" % number, "dst": "$setup", "kind": "in"}]
for person in people.values():
    ops.append({"op": "link", "src": person, "dst": "$setup", "kind": "see"})
    ops += [{"op": "link", "src": person, "dst": "$t%d" % n, "kind": "see"} for n in range(len(TOOLS))]
status, written = client.call("POST", "/v1/batch", {"ops": ops}, tok=operator)
C.add("the operator writes the setup and its %d read tools" % len(TOOLS), status == 200, written)
# 7.4: only a landing offers a tool, and only the scope's admin lands (F5): each person lands the setup on themselves
setup_id = written["results"][0]["id"] if status == 200 else None
landed = [client.call("POST", "/v1/link", {"src": person, "dst": setup_id, "kind": 110}, tok=tokens[name]) for name, person in people.items()]
C.add("each person lands the setup on themselves", all(st in (200, 201) for st, _ in landed), landed)
status, listed = rpc("tools/list", {}, tokens["Ana"])
names = {t["name"] for t in listed["result"]["tools"]}
C.add("Ana is offered every read tool, each listed with no request_id (a read tool)",
      set(NAME.values()) <= names and all("request_id" not in t["inputSchema"].get("properties", {})
                                          for t in listed["result"]["tools"] if t["name"] in NAME.values()), sorted(names))

# ── write-time refusals: the same batch shape, one bad tool each ──────────────────────────────────────────────────────
bad_tools = [
    ("a stream with another step", [{"op": "stream"}, {"op": "whoami"}]),
    ("a get with id and key", [{"op": "get", "id": people["Ana"], "key": "x"}]),
    ("a get_many of 51 keys", [{"op": "get_many", "keys": ["k%d" % i for i in range(51)]}]),
    ("a find with lim 101", [{"op": "find", "lim": 101}]),
    ("a stream that waits 26 s", [{"op": "stream", "wait": 26}]),
    ("a find that also writes", [{"op": "find", "kind": "Card"}, {"op": "fact", "node": people["Ana"], "body": {"kind": "x"}, "source": "t"}]),
]
for label, calls in bad_tools:
    status, answer = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "body": tool("ops_bad_%s" % RUN, calls, {})}]}, tok=operator)
    C.add("refused when written (400): " + label, status == 400, (status, answer))

# ── Ana's nodes ───────────────────────────────────────────────────────────────────────────────────────────────────────
status, card = client.call("POST", "/v1/node", {"key": "card:ops-%s" % RUN, "body": {"kind": "OpsCard", "title": "one", "n": 1}}, tok=tokens["Ana"])
card_id = card["id"]
status, edited = client.call("POST", "/v1/batch", {"ops": [{"op": "edit", "id": card_id, "rev": 1, "set": {"title": "two"}}]}, tok=tokens["Ana"])
others = [client.call("POST", "/v1/node", {"body": {"kind": "OpsCard", "title": "n%d" % i, "n": i}}, tok=tokens["Ana"])[1]["id"] for i in range(3)]
status, made = client.call("POST", "/v1/batch", {"ops": [{"op": "node", "as": "$g", "body": {"kind": "Group", "name": "ops group " + RUN}},
                                                  {"op": "link", "src": people["Ana"], "dst": "$g", "kind": "member"}]}, tok=tokens["Ana"])
group_id = made["results"][0]["id"] if status == 200 else None
status, spaced = client.call("POST", "/v1/node", {"key": "doc:ops-%s" % RUN, "space": group_id, "body": {"kind": "OpsCard", "title": "in a space"}},
                      tok=tokens["Ana"])
C.add("Ana makes a keyed card (edited to rev 2), three more, a group and a node in its key space",
      card.get("rev") == 1 and isinstance(edited, dict) and edited.get("results") and len(others) == 3 and spaced.get("id"), (card, edited, made, spaced))

# ── get by key ────────────────────────────────────────────────────────────────────────────────────────────────────────
refused, answer = use(NAME["ops_open_key"], {"key": "card:ops-%s" % RUN}, "Ana")
C.add("allows: get by key answers Ana's own keyed node, its head and body", not refused and first(answer).get("id") == card_id, answer)
refused, answer = use(NAME["ops_open_key"], {"key": "card:ops-%s" % RUN}, "Cy")
C.add("never exceeds: Cy's same key names Cy's own key space, where nothing is: 404 as missing, as the REST door answers",
      refused and answer.get("status") == 404, answer)
refused, answer = use(NAME["ops_open_space_key"], {"key": "doc:ops-%s" % RUN, "space": group_id}, "Ana")
C.add("allows: get by key in a group's key space", not refused and first(answer).get("id") == spaced["id"], answer)
refused, answer = use(NAME["ops_open_space_key"], {"key": "doc:ops-%s" % RUN, "space": group_id}, "Cy")
C.add("never exceeds: Cy, not in the group, reads nothing from its key space (404)", refused and answer.get("status") == 404, answer)
C.add("never exceeds: that refusal is exactly the REST door's answer to Cy for the node (status and body)",
      same_refusal(answer, rest("/v1/node/" + spaced["id"], "Cy")), (answer, rest("/v1/node/" + spaced["id"], "Cy")))

# ── get with rev ──────────────────────────────────────────────────────────────────────────────────────────────────────
refused, answer = use(NAME["ops_read_rev"], {"id": card_id, "rev": 1}, "Ana")
C.add("allows: get with rev answers the body as it was at rev 1", not refused and json.loads(first(answer)["body"]).get("title") == "one", answer)
client.call("POST", "/v1/link", {"src": people["Cy"], "dst": card_id, "kind": "see"}, tok=tokens["Ana"])
refused, answer = use(NAME["ops_read_rev"], {"id": card_id, "rev": 1}, "Cy")
C.add("never exceeds: Cy may see the card but not change it: rev is refused as missing (404), as the old get_node with rev",
      refused and answer.get("status") == 404, answer)
C.add("never exceeds: and exactly the REST revision door's answer to Cy (status and body)",
      same_refusal(answer, rest("/v1/node/%s/rev/1" % card_id, "Cy")), (answer, rest("/v1/node/%s/rev/1" % card_id, "Cy")))
C.add("never exceeds: Cy reads the card's current body through REST (the see grant is real)", rest("/v1/node/" + card_id, "Cy")[0] == 200)

# ── read caps ─────────────────────────────────────────────────────────────────────────────────────────────────────────
refused, answer = use(NAME["ops_read_small"], {"id": card_id, "max_bytes": 120}, "Ana")
C.add("allows: a small max_bytes cuts the node and left_out names the cut", not refused and "left_out" in first(answer), answer)
refused, answer = use(NAME["ops_read_small"], {"id": card_id, "max_bytes": 1 << 30}, "Ana")
C.add("refuses: max_bytes over get_bytes is the read door's own 400", refused and answer.get("status") == 400, answer)

# ── get_many ──────────────────────────────────────────────────────────────────────────────────────────────────────────
refused, answer = use(NAME["ops_read_many"], {"ids": others}, "Ana")
C.add("allows: get_many answers Ana's three nodes in order", not refused and [n["id"] for n in first(answer)["nodes"]] == others, answer)
refused, answer = use(NAME["ops_read_many"], {"ids": others}, "Cy")
rest_status, rest_answer = rest("/v1/nodes?ids=" + ",".join(others), "Cy")
C.add("never exceeds: Cy gets every one in missing, exactly as GET /v1/nodes answers Cy",
      not refused and first(answer)["nodes"] == [] and first(answer)["missing"] == rest_answer["missing"] == others, (answer, rest_answer))
refused, answer = use(NAME["ops_read_many"], {"ids": [str(uuid.uuid4()) for _ in range(51)]}, "Ana")
C.add("refuses: get_many of 51 ids (400)", refused and answer.get("status") == 400, answer)
refused, answer = use(NAME["ops_read_many_keys"], {"keys": ["card:ops-%s" % RUN, "card:none-%s" % RUN]}, "Ana")
C.add("allows: get_many by keys: the one that exists, the other in missing",
      not refused and [n["id"] for n in first(answer)["nodes"]] == [card_id] and first(answer)["missing"] == ["card:none-%s" % RUN], answer)

# ── find ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
where = {"all": [{"path": "record.n", "op": "ge", "value": 1}]}
refused, answer = use(NAME["ops_find"], {"kind": "OpsCard", "where": where, "lim": 10}, "Ana")
found = {r["id"] for r in first(answer).get("results", [])} if not refused else set()
C.add("allows: find by kind and where answers Ana's cards with n >= 1", not refused and set(others[1:]) <= found and others[0] not in found, answer)
refused, answer = use(NAME["ops_find"], {"kind": "OpsCard", "where": where, "lim": 10}, "Cy")
cy_found = {r["id"] for r in first(answer).get("results", [])} if not refused else None
C.add("never exceeds: Cy's find holds only what Cy may see (the card Ana shared: n = 1), none of Ana's others",
      cy_found is not None and not (cy_found & set(others)) and cy_found <= {card_id}, answer)
refused, answer = use(NAME["ops_find"], {"kind": "OpsCard", "lim": 500}, "Ana")
C.add("refuses: find with lim 500 (400, naming lim)", refused and answer.get("status") == 400 and "lim" in answer.get("error", ""), answer)
refused, answer = use(NAME["ops_find"], {"kind": "OpsCard", "where": {"all": [{"path": "nope", "op": "eq", "value": 1}]}}, "Ana")
C.add("refuses: a where that is not the grammar is the read door's own 400", refused and answer.get("status") == 400, answer)

# ── stream ────────────────────────────────────────────────────────────────────────────────────────────────────────────
refused, answer = use(NAME["ops_watch"], {"nodes": [others[0]], "wait": 0}, "Ana")
cursor = first(answer).get("cursor") if not refused else None
C.add("allows: stream with no cursor starts now and hands a cursor", bool(cursor), answer)
client.call("POST", "/v1/fact", {"node": others[0], "body": {"kind": "ops", "n": 1}, "source": "ops-test"}, tok=tokens["Ana"])
refused, answer = use(NAME["ops_watch"], {"nodes": [others[0]], "wait": 5, "cursor": cursor}, "Ana")
C.add("allows: a fact on the node comes in on the stream", not refused and "ops-test" in json.dumps(first(answer)), answer)
refused, answer = use(NAME["ops_watch"], {"nodes": [others[0]], "wait": 0, "cursor": cursor}, "Cy")
C.add("never exceeds: Ana's cursor is Ana's: Cy is refused (400), as the stream door answers", refused and answer.get("status") == 400, answer)
refused, answer = use(NAME["ops_watch"], {"nodes": [others[0]], "wait": 0}, "Cy")
cy_cursor = first(answer).get("cursor") if not refused else None
client.call("POST", "/v1/fact", {"node": others[0], "body": {"kind": "ops", "n": 2}, "source": "ops-test-2"}, tok=tokens["Ana"])
refused, answer = use(NAME["ops_watch"], {"nodes": [others[0]], "wait": 2, "cursor": cy_cursor}, "Cy")
C.add("never exceeds: Cy, who may not see the node, hears none of its facts", not refused and "ops-test-2" not in json.dumps(first(answer)), answer)
refused, answer = use(NAME["ops_watch"], {"wait": 30}, "Ana")
C.add("refuses: a wait of 30 s is the stream door's own 400", refused and answer.get("status") == 400 and "wait" in answer.get("error", ""), answer)

# ── count, walk, sum, get_bytes (7.6): each answers what its REST door answers the same caller ──────────────────────
for o in others:
    client.call("POST", "/v1/link", {"src": o, "dst": group_id, "kind": "in"}, tok=tokens["Ana"])
for who in ("Ana", "Cy"):
    refused, answer = use(NAME["ops_count"], {"node": group_id, "kind": "in"}, who)
    rs, ra = rest("/v1/count?node=%s&kind=in" % group_id, who)
    C.add("count as %s: the tool's answer is the REST door's" % who,
          (not refused and rs == 200 and first(answer) == ra) or (refused and same_refusal(answer, (rs, ra))), (answer, rs, ra))
    refused, answer = use(NAME["ops_walk"], {"node": group_id, "kind": "in", "dir": "in"}, who)
    rs, ra = rest("/v1/walk?node=%s&kind=in&dir=in" % group_id, who)
    C.add("walk as %s: the tool's answer is the REST door's" % who,
          (not refused and rs == 200 and first(answer) == ra) or (refused and same_refusal(answer, (rs, ra))), (answer, rs, ra))
    refused, answer = use(NAME["ops_sum"], {"node": group_id, "kind": "in", "field": "n", "group": group_id}, who)
    rs, ra = rest("/v1/sum?node=%s&kind=in&field=n&group=%s&dir=in" % (group_id, group_id), who)
    rs2, ra2 = rest("/v1/sum?node=%s&kind=in&field=n&group=%s" % (group_id, group_id), who)
    C.add("sum as %s: the tool's answer is the REST door's" % who,
          (not refused and rs2 == 200 and first(answer) == ra2) or (refused and same_refusal(answer, (rs2, ra2))), (answer, rs2, ra2))
    refused, answer = use(NAME["ops_bytes"], {"id": card_id}, who)
    C.add("get_bytes as %s: Ana reads her card's bytes, Cy (see grant) too, as the bytes door answers" % who,
          not refused and "content" in first(answer), answer)
refused, answer = use(NAME["ops_count"], {"node": group_id, "kind": "in"}, "Ana")
C.add("allows: Ana counts her three cards in her group", not refused and first(answer).get("count") == 3, answer)

# ── obs: the /mcp line names the tool (a field, never the arguments) ──────────────────────────────────────────────────
log = os.environ.get("BRAIN_API_LOG")
if log:
    time.sleep(0.5)
    lines = [json.loads(x) for x in open(log, encoding="utf-8", errors="replace") if x.startswith("{") and '"call":"mcp"' in x]
    named = [x for x in lines if x.get("tool") == NAME["ops_find"]]
    C.add("obs: the /mcp line of a tools/call carries the tool's name in its own field, and no argument",
          named and all("OpsCard" not in json.dumps(x) for x in named), named[:2])

C.done("read ops (stand)")
