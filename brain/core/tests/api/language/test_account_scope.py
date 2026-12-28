"""account scopes: an automation's scope {account: <key>}, without a database. worker.in_account_scope and
Worker.fire's scope test over a stub of the server: nodes, links and the landed declarations as plain dicts; the ids are the real
derivations (seedkeys.key_id, space_key_id), so the match is by derived key id. automations.check: the new shape and its key.
one line; exit 1 on any failure."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check
from core.api.language import forms
from core.api.records import keys
from core.api.runs import loading
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import os, sys, types

RUN_AS, OTHER, OP, WID = ("f79d8f5b-0000-4000-8000-000000000001", "f79d8f5b-0000-4000-8000-000000000002",
                          "0e000000-0000-4000-8000-000000000001", "0c000000-0000-4000-8000-000000000001")
P, Q = "aaaaaaaa-0000-4000-8000-000000000001", "bbbbbbbb-0000-4000-8000-000000000001"
G = "99999999-0000-4000-8000-000000000001"          # the group an account.right:inbox:<G> names; RUN_AS is its member
KEY = "inbox"
OLD = "33333333-3333-4333-8333-333333333333"


def acct(person, key=KEY): return keys.space_key_id(keys.key_id(person, "account-group:" + person), key)


class Fail(Exception): pass


def world(links, nodes, decl=None):
    """links: [(src, kind, dst)]; nodes: id -> (body, by); decl: the landed declarations"""
    decl = {"account.new:" + KEY: {"body": {"kind": "Collection"}, "rights": []}, "account.right:%s:%s" % (KEY, G): {"kind": "see"}} if decl is None else decl
    S = types.SimpleNamespace(Fail=Fail, seedkeys=keys)
    S.get_node = lambda caller, nid, q=None: ({"id": nid, "by": nodes[nid][1], "body": nodes[nid][0]} if nid in nodes else None)

    def walk(me, q):
        x, k, out, depth = q["node"][0], q["kind"][0], q["dir"][0] == "out", int(q["depth"][0])
        if x == me: raise Fail()   # as live: an Identity's own node is the operator's alone, so a walk from it is refused (404)
        seen, todo, res = set(), [x], []
        for _ in range(depth):
            nxt = []
            for y in todo:
                for s_, kk, d in links:
                    if kk != k: continue
                    z = d if out and s_ == y else s_ if not out and d == y else None
                    if z and z not in seen: seen.add(z); res.append({"id": z}); nxt.append(z)
            todo = nxt
        return {"results": res}
    S.reads = types.SimpleNamespace(walk=walk)

    class Groups:                       # core_groups() read as run_as: itself and every group it is a member of (closure kind 1)
        def __init__(s, me): s.me = me
        def __enter__(s): return s
        def __exit__(s, *a): return False
        def execute(s, sql, args=None):
            mine, todo = {s.me}, [s.me]
            while todo:
                y = todo.pop()
                for a, kk, b in links:
                    if kk == "member" and a == y and b not in mine: mine.add(b); todo.append(b)
            return types.SimpleNamespace(fetchall=lambda: [(g,) for g in mine])
    S.tx = Groups
    S.connections = types.SimpleNamespace(declared=lambda: decl)
    stand_in(S)
    loading.LIMS = {"list_nodes": 100, "scope_hops": 5, "scope_nodes": 100}
    w = worker.Worker.__new__(worker.Worker); w.op, w.wid, w.decl_at, w.decl = OP, WID, None, None
    return w


bad = []
def ok(cond, what):
    if not cond: bad.append(what)

AP, AQ = acct(P), acct(Q)
NODES = {AP: ({"kind": "Collection"}, P), AQ: ({"kind": "Collection"}, Q), "stray": ({"kind": "Collection"}, P),
         "r1": ({"kind": "Item"}, P), "r2": ({"kind": "Item"}, Q), "r3": ({"kind": "Item"}, P), "deep": ({"kind": "Item"}, P),
         "sub": ({"kind": "Collection"}, P), "r4": ({"kind": "Item"}, P)}
RIGHTS = [(G, "see", AP), (G, "see", AQ), (RUN_AS, "member", G)]
LINKS = RIGHTS + [("r1", "in", AP), ("r2", "in", AQ), ("r3", "in", "stray"), ("sub", "in", AP), ("deep", "in", "sub")]

# 1. a record in P's account collection (the account.right grants run_as) fires; filed transitively too
w = world(LINKS, NODES)
ok(w.in_account_scope(RUN_AS, "r1", KEY), "1: a record in P's account collection is in scope")
ok(w.in_account_scope(RUN_AS, "deep", KEY), "1: a record filed in P's account collection through a sub-collection is in scope")
# 2. P's account collection without the account.right link -> not in scope; nor when the right is not declared, or run_as is not in its group
w = world([(G, "see", AQ), (RUN_AS, "member", G), ("r1", "in", AP)], NODES)
ok(not w.in_account_scope(RUN_AS, "r1", KEY), "2: P's collection without the account.right's link is not in scope")
w = world(LINKS, NODES, {"account.new:" + KEY: {"body": {}, "rights": []}})
ok(not w.in_account_scope(RUN_AS, "r1", KEY), "2: no account.right declared on the key: not in scope")
w = world(LINKS, NODES)
ok(not w.in_account_scope(OTHER, "r1", KEY), "2: run_as not a member of the account.right's group: not in scope")
w = world([("99999999-0000-4000-8000-000000000002", "see", AP), (RUN_AS, "member", G), ("r1", "in", AP)], NODES)
ok(not w.in_account_scope(RUN_AS, "r1", KEY), "2: a right from a group the declaration does not name: not in scope")
w = world(LINKS, NODES, {"account.right:%s:%s" % (KEY, G): {"kind": "see"}})
ok(not w.in_account_scope(RUN_AS, "r1", KEY), "2: account.new:<key> not landed: not in scope")
# 3. a record elsewhere -> not in scope: a collection P wrote at no account key, another key, a forged writer
w = world(LINKS + [(G, "see", "stray")], NODES)
ok(not w.in_account_scope(RUN_AS, "r3", KEY), "3: a record in a collection outside P's account key space is not in scope")
ok(not w.in_account_scope(RUN_AS, "r1", "other"), "3: the same record under another key is not in scope")
ok(not w.in_account_scope(RUN_AS, "nothing", KEY), "3: a record filed nowhere is not in scope")
w = world(LINKS, dict(NODES, **{AP: ({"kind": "Collection"}, Q)}))
ok(not w.in_account_scope(RUN_AS, "r1", KEY), "3: the candidate is only a hint: the id must derive from the writer's own key")
# 4. two persons each fire, separately (fire(): one item each, for its own node)
w = world(LINKS, NODES)
ok(w.in_account_scope(RUN_AS, "r1", KEY) and w.in_account_scope(RUN_AS, "r2", KEY), "4: P's and Q's records are each in scope")
auto = {"id": "auto-1", "rev": 1, "body": {"kind": "Automation", "run_as": RUN_AS, "scope": {"account": KEY},
        "trigger": {"on": "create", "kind": "Item"}, "steps": []}}
got = []; w.autos = {"auto-1": auto}; w.fresh = lambda cid, who: {"id": cid}
w.enqueue = lambda a, key, inp, depth, chain: got.append(inp["node"])
w.in_scope = lambda *a: bad.append("4: an account scope walked the old scope") or False
w.fire(RUN_AS, [{"id": i, "node": n, "by": b, "source": "core", "body": {"op": "node.create"}}
                for i, (n, b) in enumerate([("r1", P), ("r2", Q), ("r3", P)], 1)])
ok(got == ["r1", "r2"], "4: fire() queues one item for P's record and one for Q's, none for the stray (%r)" % got)
# 5. the old scope is unchanged: a node id walks in_scope, never the account test
w = world(LINKS + [("r3", "in", OLD)], NODES)
ok(w.in_scope(RUN_AS, "r3", OLD) and not w.in_scope(RUN_AS, "r1", OLD), "5: in_scope is as before")
auto = {"id": "auto-2", "rev": 1, "body": {"kind": "Automation", "run_as": RUN_AS, "scope": OLD, "trigger": {"on": "create", "kind": "Item"}, "steps": []}}
got = []; w.autos = {"auto-2": auto}; w.fresh = lambda cid, who: {"id": cid}
w.enqueue = lambda a, key, inp, depth, chain: got.append(inp["node"])
w.in_account_scope = lambda *a: bad.append("5: an id scope ran the account test") or False
w.fire(RUN_AS, [{"id": 1, "node": "r3", "by": P, "source": "core", "body": {"op": "node.create"}},
                {"id": 2, "node": "r1", "by": P, "source": "core", "body": {"op": "node.create"}}])
ok(got == ["r3"], "5: an id scope fires as before (%r)" % got)

# 6. automations.check: the shape only with a FIELD key, an event trigger, no grant trigger
def checked(scope, trigger=None):
    b = {"kind": "Automation", "name": "t", "run_as": RUN_AS, "scope": scope, "trigger": trigger or {"on": "create", "kind": "Item"},
         "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]}
    try: check._automation(b); return None
    except forms.Bad as e: return str(e)
ok(checked({"account": KEY}) is None, "6: {account: inbox} on an event trigger is accepted")
ok(checked(OLD) is None and checked("@seed:x") is None, "6: an id or @seed: scope is accepted as before")
for bad_key in ("in-box", "", "a:b", "1x", "x" * 65, 7, None):
    ok(checked({"account": bad_key}) is not None, "6: an account key that fails FIELD is refused (%r)" % (bad_key,))
ok(checked({"account": KEY, "of": "x"}) is not None, "6: no other field beside account")
ok(checked({"account": KEY}, {"every": 3600}) is not None, "6: not on a schedule")
ok(checked({"account": KEY}, {"on": "change", "kind": "Item", "grant": "svc"}) is not None, "6: not on a grant trigger")

print("account scope cases: 24 checked, %d wrong%s" % (len(bad), "".join("\n  FAIL " + b for b in bad)))
sys.exit(1 if bad else 0)
