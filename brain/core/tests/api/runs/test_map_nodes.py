"""A mapping's nodes: at most two extra nodes per item beside its own node, keyed by their own prefix and the item's
key in node.key's space, their own fields written only to them (also under write facts), an about link to a keyed target resolved as
run_as (skipped and counted when run_as does not see it). No stand: the worker's own step over fakes, as the step's other stand-ins.
Run: python3 core/api/<this file>"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.language import check as language_check
from core.api.records import nodes as records_nodes
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import steps
from core.api.runs import step_values
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, json, os, sys, types

ok = [True]
def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

OP, ME, WID, ITEM, HOOKNODE = "op", "me", "wid", "00000000-0000-4000-8000-0000000000f1", "00000000-0000-4000-8000-0000000000c0"
MID = "00000000-0000-4000-8000-0000000000a1"
COLL = "00000000-0000-4000-8000-0000000000b1"
XCOLL = "00000000-0000-4000-8000-0000000000b2"
GROUP = "00000000-0000-4000-8000-0000000000e1"
ABOUT = 131


class Fail(Exception):
    def __init__(s, status, extra=None): s.status, s.extra, s.msg = status, extra, "core %d" % status


ST = {}
def reset(mapping, nodes=None, may=(ME,), stale=0, refuse_key=None, hidden=()):
    ST.clear(); ST.update(mapping=mapping, nodes=copy.deepcopy(nodes or {}), may=set(may), stale=stale, refuse_key=refuse_key,
                          hidden=set(hidden), writes=[], records=[], links=[])

def nid_of(op): return "id:%s@%s" % (op["key"], op.get("space") or ME)

def fake_act(caller, ops, cause=None, pre=None):
    first = ops[0]
    if first["op"] == "fact" and first.get("source") == "worker":
        ST["records"].append((first["node"], first["body"])); return [{"id": 1}]
    if first["op"] == "node":
        if ST["refuse_key"] and first["key"].startswith(ST["refuse_key"]): raise Fail(400)
        nid = nid_of(first)
        if nid in ST["nodes"]: return [{"id": nid, "existing": True}] + [{} for _ in ops[1:]]   # rolled back whole
        ST["nodes"][nid] = {"body": dict(first["body"]), "rev": 1, "facts": [], "in": [o["dst"] for o in ops[1:] if o["op"] == "link" and o["kind"] == "in"]}
        ST["writes"].append(("create", nid, dict(first["body"]), cause, caller)); return [{"id": nid}] + [{} for _ in ops[1:]]
    if first["op"] == "edit":
        n = ST["nodes"][first["id"]]
        if ST["stale"]:
            ST["stale"] -= 1; n["rev"] += 1
            raise Fail(409, {"reason": "stale_revision"})
        if first["rev"] != n["rev"]: raise Fail(409, {"reason": "stale_revision"})
        n["body"], n["rev"] = dict(first["body"]), n["rev"] + 1
        ST["writes"].append(("edit", first["id"], dict(first["body"]), cause, caller)); return [{"id": first["id"]}]
    if first["op"] == "fact":
        ST["nodes"][first["node"]]["facts"].append(first["body"]); ST["writes"].append(("fact", first["node"], first["body"], cause, caller))
        return [{"id": 2}]
    if first["op"] == "link":
        l = (first["src"], first["dst"], first["kind"])
        if l in ST["links"]: raise Fail(409)
        ST["links"].append(l); ST["writes"].append(("link",) + l + (cause, caller)); return [{}]
    raise AssertionError(first)

def fake_read(caller, nid, kinds=None):
    if nid == MID: return {"id": MID, "by": OP, "body": ST["mapping"]}
    if nid == ITEM:
        return {"id": ITEM, "facts": [{"source": "worker", "body": b} for node, b in ST["records"][::-1] if node == ITEM and (not kinds or b.get("kind") in kinds)]}
    n = ST["nodes"].get(nid)
    if not n or caller not in ST["may"] or nid in ST["hidden"]: return None
    return {"id": nid, "rev": n["rev"], "body": dict(n["body"]), "can_change": True,
            "links": [{"id": d, "dir": "out", "kind": k} for s_, d, k in ST["links"] if s_ == nid] + [{"id": c, "dir": "out", "kind": 5} for c in n.get("in") or []],
            "facts": [{"body": b} for b in n["facts"] if not kinds or b.get("kind") in kinds]}

def kind_of(k):
    if k in ("in", 5): return 5
    if isinstance(k, int): return k
    raise Fail(400)

stand_in(types.SimpleNamespace(Fail=Fail, op_writer=lambda by: by == OP, AGENT=types.SimpleNamespace(v=None), kind_of=kind_of,
                            kind_named=lambda k: ABOUT if k == "about" else kind_of(k),
                            seedkeys=types.SimpleNamespace(key_id=lambda w, k: "key:%s:%s" % (w, k),
                                                           space_key_id=lambda sp, k: "id:%s@%s" % (k, sp))))
steps.act, records_nodes.node_or_none = fake_act, fake_read
loading.LIMS = {"mapping_items_default": 500, "busy_retries": 2, "busy_retries_piece": 20, "request_retries": 2}
s = object.__new__(worker.Worker); s.op, s.wid, s.autos = OP, WID, {}
LIM = {"mapping_items": 1000, "request_pieces": 50, "chain_seen": 1000, "chain_revisits": 50}
HOOK = {"on": "fact", "kind": "Connection", "fact_kind": "hook"}
AB = {"run_as": ME, "trigger": HOOK, "steps": []}
CHAIN = {"id": "hook:1", "by": HOOKNODE, "seen": []}

def run(data, event=41):
    ctx = {"node": HOOKNODE, "run_as": ME, "lim": LIM, "chain": CHAIN, "fact": {"kind": "hook", "body": {"data": data}},
           "fact_source": "broker:svc", "item_body": {"input": {"on": "fact", "node": HOOKNODE, "event": event}}}
    st = {"action": "map", "mapping": MID, "from": {"copy": "fact.body.data"}}
    try: s.step(0, st, ctx, AB, "aut", ITEM, {"automation": "aut", "rev": 1, "item": ITEM, "depth": 1, "event": event}); return "pass"
    except outcomes.Refused as e: return "Refused:" + str(e)
    except outcomes.Failed as e: return "Failed:" + str(e)
    except Fail as f: return "Fail:%d" % f.status

def answer(): return [b for node, b in ST["records"] if node == ITEM and b.get("kind") == "answer"]

XN = {"key": {"prefix": "item_extra"}, "target": XCOLL, "kind": "ItemExtra",
      "fields": {"names": "names", "size": {"op": "len", "args": [{"op": "get", "args": ["names"]}]}},
      "about": {"key": {"copy": "answer.id"}, "space": GROUP, "prefix": "item"}}
FIELDS = {"kind": "Mapping", "key": "id", "each": "recs[*]", "write": "fields",
          "node": {"in": COLL, "kind": "Item", "match": "outside_id", "key": {"space": GROUP, "prefix": "item"}},
          "fields": {"title": "title"}, "nodes": [XN]}
FACTS = dict(copy.deepcopy(FIELDS), write="facts")
PRIM, EXTRA = "id:item:m1@%s" % GROUP, "id:item_extra:m1@%s" % GROUP
SECRET = "zz-secret-value"
REC = {"id": "m1", "title": "T", "names": SECRET}

# 0. the checker
check("a mapping with an extra node fits mapping.v1", language_check.check_mapping(FIELDS) is None, language_check.check_mapping(FIELDS))
check("write facts with an extra node fits mapping.v1", language_check.check_mapping(FACTS) is None, language_check.check_mapping(FACTS))
two = dict(FIELDS, nodes=[XN, dict(XN, key={"prefix": "item_more"}, about={"key": "literal", "space": "@seed:x:y", "prefix": "p"})])
check("two extra nodes fit", language_check.check_mapping(two) is None, language_check.check_mapping(two))
acc = dict(FIELDS, nodes=[dict(XN, target={"account": "items", "of": {"copy": "fact.body.person"}, "grant": "svc"})])
check("an extra node whose target is the target of R23 fits", language_check.check_mapping(acc) is None, language_check.check_mapping(acc))
nokey = copy.deepcopy(FIELDS); del nokey["node"]["key"]
for name, m in (("three extra nodes", dict(FIELDS, nodes=[XN, dict(XN, key={"prefix": "b"}), dict(XN, key={"prefix": "c"})])),
                ("an empty nodes list", dict(FIELDS, nodes=[])),
                ("nodes not a list", dict(FIELDS, nodes=XN)),
                ("nodes without node.key", nokey),
                ("an extra prefix equal to node.key's", dict(FIELDS, nodes=[dict(XN, key={"prefix": "item"})])),
                ("two extra nodes with one prefix", dict(FIELDS, nodes=[XN, dict(XN)])),
                ("a prefix that is no field name", dict(FIELDS, nodes=[dict(XN, key={"prefix": "a:b"})])),
                ("a key with a space of its own", dict(FIELDS, nodes=[dict(XN, key={"prefix": "x", "space": GROUP})])),
                ("a target that is a path", dict(FIELDS, nodes=[dict(XN, target="names")])),
                ("a kind that is no kind name", dict(FIELDS, nodes=[dict(XN, kind="1x")])),
                ("an extra field named kind", dict(FIELDS, nodes=[dict(XN, fields={"kind": "id"})])),
                ("no fields", dict(FIELDS, nodes=[dict(XN, fields={})])),
                ("a field with a filter path", dict(FIELDS, nodes=[dict(XN, fields={"x": "a[0]"})])),
                ("an unknown key in the entry", dict(FIELDS, nodes=[dict(XN, script="x")])),
                ("an about with a hop (via)", dict(FIELDS, nodes=[dict(XN, about=dict(XN["about"], via="f"))])),
                ("an about that is a node id", dict(FIELDS, nodes=[dict(XN, about=COLL)])),
                ("an about whose key copies outside the run's roots", dict(FIELDS, nodes=[dict(XN, about=dict(XN["about"], key={"copy": "item.id"}))]))):
    check("mapping checker refuses %s" % name, language_check.check_mapping(m) is not None, name)

# 1. write fields: the item's own node and the extra node, each with only its own fields; the about link to the item's own node
reset(FIELDS)
r = run({"recs": [REC]})
p, x = ST["nodes"].get(PRIM), ST["nodes"].get(EXTRA)
check("the item's own node has only its own fields", r == "pass" and p and p["body"] == {"kind": "Item", "outside_id": "m1", "title": "T"}, (r, p))
check("the extra node at core_space_key_id(node.key.space, prefix:<item key>), filed in its target, has only its own fields",
      x and x["body"] == {"kind": "ItemExtra", "names": SECRET, "size": len(SECRET)} and x["in"] == [XCOLL], x)
check("the about link: extra node -> the keyed target (here the item's own node), as run_as with the run's cause",
      ST["links"] == [(EXTRA, PRIM, ABOUT)] and all(w[-1] == ME and w[-2].get("automation") == "aut" for w in ST["writes"]), (ST["links"], ST["writes"]))
check("written counts the items; the reason stays clean", answer()[-1]["written"] == 1 and "reason" not in answer()[-1], answer())

# 2. the same item again (another hook): the same nodes are found, nothing is made twice, the link not repeated
nw = len(ST["nodes"])
r = run({"recs": [dict(REC, names="b")]}, event=42)
x = ST["nodes"][EXTRA]
check("a repeat finds the same extra node and edits its fields once at the revision read", r == "pass" and len(ST["nodes"]) == nw
      and x["body"]["names"] == "b" and x["body"]["size"] == 1 and x["rev"] == 2, (r, x))
check("a repeat writes no second about link and counts nothing skipped", ST["links"] == [(EXTRA, PRIM, ABOUT)] and "reason" not in answer()[-1], (ST["links"], answer()))

# 3. a 409 on the extra node's edit is read and tried once more; a second refuses
reset(FIELDS, {EXTRA: {"body": {"kind": "ItemExtra", "names": "old"}, "rev": 3, "facts": [], "in": [XCOLL]}}, stale=1)
r = run({"recs": [REC]}, event=43)
check("a 409 on the extra node: read again and tried once more", r == "pass" and ST["nodes"][EXTRA]["body"]["size"] == len(SECRET), (r, ST["nodes"][EXTRA]))
reset(FIELDS, {PRIM: {"body": {"kind": "Item", "outside_id": "m1", "title": "T"}, "rev": 1, "facts": [], "in": [COLL]},
               EXTRA: {"body": {"kind": "ItemExtra", "names": "old"}, "rev": 3, "facts": [], "in": [XCOLL]}}, stale=2)
r = run({"recs": [REC]}, event=44)
check("a second 409 on the extra node refuses (conflict)", r == "Refused:" + outcomes.STALE and ST["nodes"][EXTRA]["body"]["names"] == "old", r)
reset(FIELDS, {EXTRA: {"body": {"kind": "Other"}, "rev": 1, "facts": [], "in": []}})
r = run({"recs": [REC]}, event=45)
check("an extra node of another kind at the key: refused, its body untouched", r.startswith("Refused:") and SECRET not in r and ST["nodes"][EXTRA]["body"] == {"kind": "Other"}, r)

# 3b. an extra node at the key but filed elsewhere is not edited; the key carries a per_person mapping's person
reset(FIELDS, {EXTRA: {"body": {"kind": "ItemExtra", "names": "theirs"}, "rev": 1, "facts": [], "in": ["another-target"]}})
r = run({"recs": [REC]}, event=52)
check("an extra node at the key filed in another target: refused, its body untouched", r.startswith("Refused:") and "not filed" in r
      and SECRET not in r and ST["nodes"][EXTRA]["body"] == {"kind": "ItemExtra", "names": "theirs"}, (r, ST["nodes"][EXTRA]))
check("extra_key: a per_person mapping's person is in the key, so two people's runs on one outside id get two nodes",
      step_values.extra_key("p", "u1", "k") == "p:u1:k" and step_values.extra_key("p", "u2", "k") == "p:u2:k" and step_values.extra_key("p", None, "k") == "p:k", None)
long = step_values.extra_key("p", "u1", "k" * 300)
check("extra_key past KEY_MAX: the head and h: and a hash, the same on a repeat", len(long) <= step_values.KEY_MAX and long.startswith("p:u1:h:")
      and long == step_values.extra_key("p", "u1", "k" * 300) and long != step_values.extra_key("p", "u2", "k" * 300), long)

# 4. write facts: the mapped fact has the item's own fields only; the extra node's values only on the extra node
reset(FACTS)
r = run({"recs": [REC]}, event=46)
p, x = ST["nodes"].get(PRIM), ST["nodes"].get(EXTRA)
mapped = [f for f in (p or {}).get("facts", []) if f.get("kind") == "mapped"]
check("write facts: one mapped fact with the item's own fields only", r == "pass" and [f["fields"] for f in mapped] == [{"title": "T"}], (r, p))
check("write facts: the extra node has its own fields as its body", x and x["body"] == {"kind": "ItemExtra", "names": SECRET, "size": len(SECRET)}, x)
leak = json.dumps([ST["records"], [w for w in ST["writes"] if w[1] != EXTRA]], default=str)
check("write facts: no extra value in the mapped fact, the answer fact or any record", SECRET not in leak and "names" not in json.dumps(mapped), leak[:300])

# 5. the about target run_as does not see: the link is skipped and counted, not an error, no value in the reason
reset(FIELDS, hidden=(PRIM, "id:item:m2@%s" % GROUP))
r = run({"recs": [REC, dict(REC, id="m2")]}, event=47)
a = answer()[-1]
check("an about target run_as does not see: no link, the step ok, both skips counted", r == "pass" and ST["links"] == [] and a["status"] == "ok"
      and "2 about links skipped" in a.get("reason", ""), (r, a))
check("the reason carries counts only: no key, no value", "m1" not in a["reason"] and "m2" not in a["reason"] and SECRET not in a["reason"], a)
reset(FIELDS)
r = run({"recs": [dict(REC, title=None)]}, event=48)
check("about keyed on the item even when its own node wrote nothing (every field left out): the target is not there, skipped",
      r == "pass" and EXTRA in ST["nodes"] and ST["links"] == [] and "1 about links skipped" in answer()[-1].get("reason", ""), (r, ST["links"], answer()))

# 6. a 400 on the extra node: counted, the piece goes on, the reason has no value
reset(FIELDS, refuse_key="item_extra:")
r = run({"recs": [REC, dict(REC, id="m2")]}, event=49)
a = answer()[-1]
check("a 400 on an extra node: counted, the items' own nodes still written", r == "pass" and a["written"] == 2 and "2 refused (400)" in a.get("reason", "")
      and SECRET not in a["reason"] and "m1" not in a["reason"], (r, a))

# 7. an extra node whose every field is missing is not written; a 400 on the item's own node writes no extra node
reset(FIELDS)
r = run({"recs": [{"id": "m1", "title": "T"}]}, event=50)
check("every extra field missing: no extra node, no link", r == "pass" and EXTRA not in ST["nodes"] and ST["links"] == [], ST["nodes"])
reset(FIELDS, refuse_key="item:")
r = run({"recs": [REC, dict(REC, id="m2")]}, event=51)
check("the item's own node refused (400) for every item: failed, no extra node written", r.startswith("Failed:") and EXTRA not in ST["nodes"], (r, ST["nodes"]))

# 8. a request step: a copied Person in an extra node's target only where node.in may take one
broker.broker_call = lambda req: {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"recs": [REC]}}
language_check.check_request = lambda r: None
reset(acc)
ctx = {"node": HOOKNODE, "run_as": ME, "lim": LIM, "chain": CHAIN, "fact": {}, "fact_source": "", "item_body": {"input": {"on": "fact", "node": HOOKNODE, "event": 60}}}
try:
    s.step(0, {"action": "request", "connection": "svc", "call": "list", "mapping": MID}, ctx,
           {"run_as": ME, "trigger": {"on": "change", "kind": "Item"}, "steps": []}, "aut", ITEM, {"automation": "aut", "rev": 1, "item": ITEM, "depth": 1, "event": 60}); r = "pass"
except outcomes.Refused as e: r = "Refused:" + str(e)
check("request: a copied Person in an extra node's target under another trigger is refused, nothing written",
      r.startswith("Refused:") and "node.in" in r and ST["writes"] == [], (r, ST["writes"]))

print("extra nodes: %s" % ("ok" if ok[0] else "FAILED")); sys.exit(0 if ok[0] else 1)
