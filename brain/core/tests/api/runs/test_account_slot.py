"""Automation.v1 rule 23: a for_each {kind: Person, grant: C} schedule files a node in the
slot's own Person's account ({account, of: {copy: node}, grant: C}), on the own-Person exception and no looser. Run for real in
the worker (Worker.run, step, account_in, grant_owner, grant_good, account_checks) against in-memory stand-ins: get_node with rights as
sign-in gives them (no can_change stub: run_as only sees a Person), walk, find, and a write whose rule 23 checks are answered by a
cursor that reads the same store (who sees, changes and created what; the Person's Grant node and its facts, ended or not).

  python3 core/tests/api/runs/test_account_slot.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.language import check as language_check
from core.api.language import clock
from core.api.records import keys
from core.api.limits import limits
from core.api.records import nodes
from core.api.request import context
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import worker
from core.tests.api.stand_in import stand_in
import copy, datetime, itertools, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"
BROKER = "b0000000-0000-4000-8000-000000000001"; ALL = "00000000-0000-0000-0000-000000000001"; CONN = "svc-x"; KEY = "items"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra


class PgError(Exception): pass


NOW = datetime.datetime.now(datetime.timezone.utc)
def iso(t): return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    """nodes (body, by, facts, ended) and `in` links. Rights as sign-in gives them: run_as (ME) sees a Person and never changes it,
    sees no Grant, and holds change on each person's own `items` Collection (a change grant the person wrote); the writer and the
    operator change their own. The write answers rule 23's pre from the same store and records what it wrote"""
    def __init__(s): s.n = {}; s.ins = []; s.fid = itertools.count(1); s.made = []; s.chg = set()
    def add(s, nid, body, by=OP):
        s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": [], "at": iso(NOW)}
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404)
        kind = json.loads(s.n[nid]["body"]).get("kind")
        if caller == ME and kind == "Grant": raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["links"] = []
        x["can_change"] = caller in (OP, x["by"]) or (caller == ME and kind != "Person" and (caller, nid) in s.chg)
        ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None
        x["facts"] = [f for f in reversed(x["facts"]) if ks is None or f["body"].get("kind") in ks]
        return x
    def walk(s, caller, q):
        node = q["node"][0]
        if q["kind"][0] != "in": return {"results": []}
        return {"results": [{"id": d, "depth": 1} for a, d in s.ins if a == node and d in s.n]}
    def find(s, caller, q):
        w = json.loads(q["where"][0]); want = {c["path"][len("record."):]: c["value"] for c in w["all"]}
        ids = [n for n, x in s.n.items() if caller == OP and not x.get("ended") and json.loads(x["body"]).get("kind") == q["kind"][0]
               and all(json.loads(x["body"]).get(k) == v for k, v in want.items())]
        return {"results": [{"id": n, "kind": q["kind"][0], "by": s.n[n]["by"]} for n in ids]}
    def write(s, caller, ops, pre=None, post=None):
        if pre: pre(Cur(s))                                       # rule 23's checks first, in the write's own transaction
        out = []
        for o in ops:
            if o["op"] == "fact":
                f = next(s.fid); s.n[o["node"]]["facts"].append({"id": f, "body": o["body"], "source": o["source"], "by": caller}); out.append({"node": o["node"], "id": f})
            elif o["op"] == "node": s.made.append({"by": caller, "key": o["key"], "body": o["body"], "in": []}); out.append({"id": "n%d" % len(s.made)})
            elif o["op"] == "link" and o["kind"] == "in": s.made[-1]["in"].append(o["dst"]); out.append({})
            else: raise Fail(400, "not here")
        return out


class Cur:
    """rule 23's reads (worker.account_checks), answered from the store as the walls would, per core.caller"""
    def __init__(s, st): s.st, s.me, s.r = st, None, None
    def owner(s, nid):                                            # the Person whose account group or items Collection nid is
        for p, (g, c) in ACCTS.items():
            if nid in (g, c): return p, g, c
        return None, None, None
    def execute(s, sql, p=()):
        st = s.st; n = st.n
        if "core_act(" in sql or "'core.caller'" in sql: s.me = json.loads(p[0])["caller"] if "core_act(" in sql else p[0]; s.r = None; return s
        if sql.startswith("SELECT core_may_see"):
            per, g, c = s.owner(p[0]); s.r = [(p[0] in n and s.me in (ME, per),)]
        elif "core_may_change(id) FOR UPDATE" in sql:
            s.r = [(n[p[0]]["body"],)] if p[0] in n and (s.me, p[0]) in st.chg else []
        elif sql.startswith("SELECT body FROM node WHERE id = %s AND core_may_see(id)"):
            per, g, c = s.owner(p[0]); s.r = [(n[p[0]]["body"],)] if p[0] in n and s.me in (OP, per) else []
        elif "FROM closure WHERE kind = 1 AND anc" in sql: s.r = []
        elif "FROM core_creator" in sql: s.r = [(1,)] if p[0] in n and n[p[0]]["by"] == s.me else []
        elif "FROM link WHERE src = %s AND kind = 5" in sql: s.r = [(0,)]
        elif "FROM link WHERE dst = %s AND kind IN (2, 3)" in sql:
            per, g, c = s.owner(p[0]); s.r = [(g, 3, per), (ME, 3, per)] if (s.me, p[0]) in st.chg else []
        elif "core_may_change(id) UNION ALL" in sql:
            per, g, c = s.owner(p[0]); s.r = [(1,)] if s.me == per else []
        elif "SELECT body, by::text, at, core_ended_at(id) FROM node" in sql:
            x = n.get(p[0]); s.r = [(x["body"], x["by"], x["at"], x.get("ended"))] if x and s.me == OP else []
        elif "FROM fact WHERE node" in sql:
            x = n.get(p[0]); s.r = [(f["body"], f["by"]) for f in x["facts"] if f["body"].get("kind") == "grant"] if x and s.me == OP else []
        else: raise AssertionError("unexpected statement: " + sql)
        return s
    def fetchone(s): return s.r[0] if s.r else None
    def fetchall(s): return list(s.r or [])


st = Store(); ACCTS = {}
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP, ALL=ALL,
                          AGENT=types.SimpleNamespace(v=None), kind_of=lambda k: k, erased=lambda p: False, stopped=lambda p: False, psycopg=types.SimpleNamespace(Error=PgError),
                          reads=types.SimpleNamespace(walk=st.walk, find=st.find),
                          connections=types.SimpleNamespace(new_account=lambda **_k: [{"key": KEY}]))
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
st.add(keys.key_id(OP, limits.KEY), limits_record(), OP)   # the operator's Limits record, where a real brain keeps it
S.pub_node = lambda nid: (lambda n: (n is not None, n and n["by"], n and n["body"]))(st.n.get(str(nid)))
S.op_member = lambda by: by == OP
stand_in(S)
keys.OPERATOR = OP
w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.vals = {}
w.broker = lambda: BROKER; w.autos = {}


def person(i, peer=None):
    """a Person i (written by them), their account group and their own `items` Collection in its key space (run_as holds change on it,
    a grant the person wrote), and their Grant grant:<CONN>:<run_as>, active by the broker -> (person, Collection, Grant)"""
    p = u(0x100 + i); st.add(p, dict({"kind": "Person", "name": "p%d" % i}, **({"peer": peer} if peer else {})), by=p)
    g = keys.key_id(p, "account-group:" + p); st.add(g, {"kind": "Group"}, by=p)
    c = keys.space_key_id(g, KEY); st.add(c, {"kind": "Collection"}, by=p); st.chg.add((ME, c)); ACCTS[p] = (g, c)
    gid = keys.key_id(p, "grant:%s:%s" % (CONN, ME))
    st.add(gid, {"kind": "Grant", "connection": CONN, "person": p, "automation": ME, "expires": iso(NOW + datetime.timedelta(days=30))}, by=p)
    st.n[gid]["facts"].append({"id": next(st.fid), "body": {"kind": "grant", "state": "active"}, "by": BROKER})
    return p, c, gid


P2, C2, G2 = person(2)
P1, C1, G1 = person(1, peer=P2)

N = itertools.count(0x5000)
def create(of=None, grant=CONN):
    return [{"action": "create", "in": {"account": KEY, "of": of or {"copy": "node"}, "grant": grant}, "key": "item:1",
             "body": {"kind": "Item", "person": {"copy": "node"}}}]
def auto(trigger, steps):
    aid = u(next(N)); st.add(aid, {"kind": "Automation", "name": "own items", "run_as": ME, "scope": u(0x51), "trigger": trigger, "steps": steps})
    w.autos[aid] = dict(st.n[aid]); w.eff.pop(aid, None); return aid
SLOT = {"every": 3600, "for_each": {"kind": "Person", "grant": CONN}}
def run(aid, inp):
    item = u(next(N)); st.add(item, {"kind": "Work"}); w.autos[aid] = dict(st.n[aid])
    ib = {"automation": aid, "automation_rev": 1, "trigger": "every/3600/1/%s" % inp.get("node"), "input": inp, "depth": 1}
    n0, m0 = len(st.n[aid]["facts"]), len(st.made)
    context.LOCAL.started, context.LOCAL.writes, context.LOCAL.applied, context.LOCAL.run_as, context.LOCAL.item = clock.now_text(), 0, 0, None, item
    r = w.run(item, ib)
    new = [f["body"] for f in st.n[aid]["facts"][n0:] if f["body"].get("kind") == "run"]
    return r, (new[-1] if new else None), st.made[m0:]


# 0. the rights are real: run_as only sees the person's Person (no change), and lists it for the slot
check("rights: run_as sees P1's Person and may not change it (no can_change stub)", nodes.node_or_none(ME, P1).get("can_change") is False and nodes.node_or_none(P1, P1).get("can_change") is True)
aid = auto(SLOT, create())
check("the automation fits automation.v1 (rule 23's for_each.grant form)", language_check.check("automation.schema.json#", nodes.body_of(st.n[aid])) is None)
nids, why = worker.Worker.for_each_list(w, st.n[aid], SLOT["for_each"])
check("...the slot lists both granting persons' own Persons", why is None and set(nids) == {P1, P2}, (nids, why))

# 1. the person's own account: one node, filed in their own items Collection, rule 23's checks run in the write
r, f, made = run(aid, {"slot": 1, "at": 3600, "node": P1, "on": "each", "person": P1})
check("own account: done, one node filed in P1's own items Collection, as run_as", r.get("state") == "done" and len(made) == 1
      and made[0]["in"] == [C1] and made[0]["by"] == ME and made[0]["body"].get("person") == P1, (r, f, made))

# 2. the Grant ends between listing and run: nothing written (run() finds the person again: grant_owner)
st.end = lambda nid: st.n[nid].__setitem__("ended", iso(NOW))
st.end(G1)
r, f, made = run(aid, {"slot": 2, "at": 7200, "node": P1, "on": "each", "person": P1})
check("the Grant ended between listing and run: refused, nothing written", "refused" in r and made == [] and f and f["state"] == "refused", (r, f, made))
st.n[G1].pop("ended")
# ...and if run() let it by, account_in reads the Grant again, and so does check f in the write
ctx = {"run_as": ME, "node": P1, "trigger": {"person": P1}, "item_body": {"automation": aid, "input": {"on": "each", "node": P1, "person": P1}}}
coll, pre = w.account_in(create()[0]["in"], ctx, ME)
check("account_in: the slot's own Person -> their items Collection", coll == C1, coll)
st.end(G1)
try: w.account_in(create()[0]["in"], ctx, ME); e1 = None
except outcomes.Refused as e: e1 = str(e)
try: pre(Cur(st)); e2 = None
except outcomes.Refused as e: e2 = str(e)
check("...a Grant ended after run() checked it: account_in refuses (grant_good, read again)", e1 and e1.startswith("account target: f:") and outcomes.reason_word(e1, "refused") == "account refused", e1)
check("...and check f in the write's own transaction refuses too", e2 and e2.startswith("account target: f: the grant was revoked or expired"), e2)
st.n[G1].pop("ended")

# 3. another person's account: refused, nothing written
bad = auto(SLOT, create({"copy": "record.peer"}))
check("a schedule copying another Person (record.peer) does not fit automation.v1", language_check.check("automation.schema.json#", nodes.body_of(st.n[bad])) is not None)
r, f, made = run(bad, {"slot": 3, "at": 10800, "node": P1, "on": "each", "person": P1})
check("...run anyway, filing in P2's account from P1's slot: refused at run time, nothing written", r.get("state") == "refused" and made == []
      and f and f["state"] == "refused" and f.get("reason") == "account refused", (r, f, made))
for name, cx in (("trigger.person is another than the item's node", dict(ctx, trigger={"person": P2})),
                 ("the item's node is another Person than trigger.person", dict(ctx, node=P2)),
                 ("no trigger.person (run() did not find them)", {k: v for k, v in ctx.items() if k != "trigger"}),
                 ("an item that is not a for_each item", dict(ctx, item_body={"automation": aid, "input": {"slot": 1, "at": 1}}))):
    try: w.account_in(create()[0]["in"], cx, ME); e = None
    except outcomes.Refused as x: e = str(x)
    check("account_in: %s -> refused" % name, e == "account target: a schedule files only in the slot's own Person's collection, under its for_each grant", e)
other = auto(SLOT, create(grant="svc-y"))
try: w.account_in(create(grant="svc-y")[0]["in"], dict(ctx, item_body={"automation": other, "input": ctx["item_body"]["input"]}), ME); e = None
except outcomes.Refused as x: e = str(x)
check("account_in: an `in` grant other than for_each's -> refused", e and e.startswith("account target: a schedule files only"), e)
plain = auto({"every": 3600, "for_each": {"kind": "Person"}}, create())
try: w.account_in(create()[0]["in"], dict(ctx, item_body={"automation": plain, "input": ctx["item_body"]["input"]}), ME); e = None
except outcomes.Refused as x: e = str(x)
check("account_in: a for_each without grant -> refused", e and e.startswith("account target: a schedule files only"), e)

# 4. the hook fact path is unchanged: a copied Person from the broker's hook fact files in that Person's account
hook = auto({"on": "fact", "kind": "Connection", "fact_kind": "hook"}, create({"copy": "fact.body.person"}))
check("the hook automation fits automation.v1", language_check.check("automation.schema.json#", nodes.body_of(st.n[hook])) is None)
CN = u(0x7000); st.add(CN, {"kind": "Connection"})
fid = next(st.fid); st.n[CN]["facts"].append({"id": fid, "body": {"kind": "hook", "body": {"person": P2}}, "source": "broker:" + CONN, "by": BROKER})
r, f, made = run(hook, {"on": "fact", "node": CN, "event": fid})
check("hook fact: done, one node filed in P2's own items Collection", r.get("state") == "done" and len(made) == 1 and made[0]["in"] == [C2], (r, f, made))

print("worker_account_slot: %d ok, %d wrong" % (OK[0], len(BAD)))
for b in BAD: print("  WRONG " + b)
sys.exit(1 if BAD else 0)
