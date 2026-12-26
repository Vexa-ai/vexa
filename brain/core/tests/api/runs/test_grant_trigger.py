"""Grant triggers: who a grant trigger fires for, without a database.
worker.grant_owner, Worker.fire's loop guard and the input person, and run()'s re-check, over a stub of the server:
nodes, `in` links, key spaces and Grants as plain dicts. one line; exit 1 on any failure."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import grants as connections_grants
from core.api.records import nodes as records_nodes
from core.api.runs import loading
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, types

RUN_AS, OP, WID = "f79d8f5b-0000-4000-8000-000000000001", "0e000000-0000-4000-8000-000000000001", "0c000000-0000-4000-8000-000000000001"
A, B = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000001"
SVC = "b0000000-0000-4000-8000-000000000001"
KEYS = ["items", "papers", "records"]


def space_key(group, key): return "space:%s:%s" % (group, key)


class Fail(Exception): pass


def world(grants, nodes, ins, visible=None):
    """grants: persons whose Grant is good; nodes: id -> (body, by); ins: node -> [collections]; visible: ids run_as may see (all if None)"""
    S = types.SimpleNamespace(Fail=Fail)
    def get_node(caller, nid, q=None):
        if nid.startswith("grant:"):
            p = nid.split(":")[1]
            return {"id": nid, "by": p, "body": {"kind": "Grant"}, "facts": []} if p in grants else None
        if nid not in nodes: return None
        if caller == RUN_AS and visible is not None and nid not in visible: return None
        b, by = nodes[nid]
        return {"id": nid, "by": by, "body": b}
    S.get_node = get_node
    S.reads = types.SimpleNamespace(walk=lambda me, q: {"results": [{"id": c} for c in ins.get(q["node"][0], [])
                                                                    if visible is None or me != RUN_AS or c in visible]})
    S.connections = types.SimpleNamespace(new_account=lambda **_k: [{"key": k} for k in KEYS])
    stand_in(S)
    loading.LIMS = {"list_nodes": 100, "scope_hops": 5, "scope_nodes": 100}
    broker.account_group_of = lambda p: "group:" + p
    broker.in_key_space = lambda node, g, k: node == space_key(g, k)
    connections_grants.grant_of = lambda p, conn, me: "grant:%s:%s:%s" % (p, conn, me)
    connections_grants.grant_problem = lambda g, facts, p, conn, me, svc, call=None: None if g else "no grant"
    w = worker.Worker.__new__(worker.Worker); w.op, w.wid = OP, WID
    w.broker = lambda: SVC
    return w


def owner(w, nid):
    return w.grant_owner(RUN_AS, nid, records_nodes.node_or_none(RUN_AS, nid), "svc-x")


bad = []
def ok(cond, what):
    if not cond: bad.append(what)

MA, IT_A, IT_B = space_key("group:" + A, "items"), "item-1", "item-2"
NODES = {MA: ({"kind": "Collection"}, A), space_key("group:" + B, "items"): ({"kind": "Collection"}, B),
         IT_A: ({"kind": "Item"}, RUN_AS), IT_B: ({"kind": "Item"}, RUN_AS),
         A: ({"kind": "Person"}, A), B: ({"kind": "Person"}, B), "stray": ({"kind": "Collection"}, A)}
INS = {IT_A: [MA], IT_B: [MA, space_key("group:" + B, "items")]}

# 1. an Item in A's own collection, A's Grant is good -> fires, for A
ok(owner(world({A}, NODES, INS), IT_A) == A, "1: an Item in A's collection with A's Grant fires for A")
# 2. the same record, only B's Grant -> nothing
ok(owner(world({B}, NODES, INS), IT_A) is None, "2: A's Item with only B's Grant fires nothing")
# 3. a fact on Person A, A's Grant is good -> fires, for A
ok(owner(world({A}, NODES, INS), A) == A, "3: a fact on Person A with A's Grant fires for A")
# 4. a Grant ended or missing -> nothing
ok(owner(world(set(), NODES, INS), IT_A) is None, "4: no Grant fires nothing")
# 5. a node run_as may not see -> nothing
ok(owner(world({A}, NODES, INS, visible={MA, A}), IT_A) is None, "5: a node run_as may not see fires nothing")
# 6. a collection run_as may not see is not followed -> nothing
ok(owner(world({A}, NODES, INS, visible={IT_A, A}), IT_A) is None, "6: a collection run_as may not see is not followed")
# 7. filed in two persons' own collections -> nobody (one owner only)
ok(owner(world({A, B}, NODES, INS), IT_B) is None, "7: a record in two persons' collections fires for nobody")
# 8. a collection written by A that is not one of A's own collections -> nobody
ok(owner(world({A}, NODES, {IT_A: ["stray"]}), IT_A) is None, "8: a collection outside A's own keys is not A's")

# 9. fire(): the loop guard (run_as's, the worker's, the operator's writes) and the input person
def fired(by):
    w = world({A}, NODES, INS)
    auto = {"id": "auto-1", "rev": 1, "body": {"kind": "Automation", "run_as": RUN_AS, "scope": "33333333-3333-4333-8333-333333333333",
            "trigger": {"on": "change", "kind": "Item", "grant": "svc-x"}, "steps": []}}
    w.autos = {"auto-1": auto}; got = []
    w.fresh = lambda cid, who: {"id": cid}
    w.enqueue = lambda a, key, inp, depth, chain: got.append(inp)
    w.in_scope = lambda *a: bad.append("9: a grant trigger walked the scope") or False
    w.fire(RUN_AS, [{"id": 7, "node": IT_A, "by": by, "source": "core", "body": {"op": "node.edit", "prev": "{}"}}])
    return got
ok([i.get("person") for i in fired(A)] == [A], "9: a person's change fires once, the input names A")
ok(fired(RUN_AS) == [] and fired(WID) == [], "9: run_as's and the worker's writes fire nothing")
ok([i.get("person") for i in fired(OP)] == [A], "9: an operator's write fires (the operator is a person too)")
ok([i.get("person") for i in fired("cccccccc-0000-4000-8000-000000000001")] == [A], "9: the loose version: another writer still fires (tightened later)")

# 10. a trigger without grant never names a person and keeps the scope walk
w = world({A}, NODES, INS)
w.autos = {"auto-2": {"id": "auto-2", "rev": 1, "body": {"kind": "Automation", "run_as": RUN_AS, "scope": "33333333-3333-4333-8333-333333333333",
           "trigger": {"on": "change", "kind": "Item"}, "steps": []}}}
got = []; w.fresh = lambda cid, who: {"id": cid}; w.enqueue = lambda a, key, inp, depth, chain: got.append(inp)
w.in_scope = lambda *a: True
w.fire(RUN_AS, [{"id": 8, "node": IT_A, "by": A, "source": "core", "body": {"op": "node.edit", "prev": "{}"}}])
ok(len(got) == 1 and "person" not in got[0], "10: without grant: the scope walk, no person in the input")

# 11. request's still() (G23): `see` is enough only on the matched person's own Person, as that person, under a grant trigger
G, C = {"on": "fact", "kind": "Person", "fact_kind": "order", "grant": "svc-x"}, {"trigger": {"person": A}}
ok(triggers.see_enough(G, A, C, A), "11: the matched person's Person, as them: see is enough")
ok(not triggers.see_enough(G, IT_A, C, A), "11: another node still needs change")
ok(not triggers.see_enough(G, B, C, B), "11: another person's Person still needs change")
ok(not triggers.see_enough(G, A, C, B), "11: as another person: change needed")
ok(not triggers.see_enough(dict(G, grant=None), A, C, A) and not triggers.see_enough({"on": "fact"}, A, {}, A), "11: without a grant trigger: change needed")

print("grant trigger cases: 19 checked, %d wrong%s" % (len(bad), "".join("\n  FAIL " + b for b in bad)))
sys.exit(1 if bad else 0)
