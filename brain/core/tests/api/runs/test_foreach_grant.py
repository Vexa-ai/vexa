"""For_each.grant: a schedule's for_each over the records of every person whose live Grant
on a connection names run_as, on the grant trigger's own consent rule (Worker.grant_owner, grant_good, grant_problem), and an ended
node read as absent when an item runs (require, and a for_each item's own node). Run for real in the worker (Worker.schedules,
for_each_list, for_each_granted, grant_persons, grant_records, run, step, empty_run) against in-memory stand-ins (get_node with
`ended`, walk over `in` links, find over Grants, write).

  python3 core/tests/api/runs/test_foreach_grant.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.language import check as language_check
from core.api.language import clock
from core.api.records import keys
from core.api.limits import limits
from core.api.records import nodes
from core.api.request import context
from core.api.runs import loading
from core.api.runs import triggers
from core.api.runs import worker
from core.tests.api.stand_in import stand_in, library
import copy, datetime, itertools, json, os, sys, types

ROOT = BRAIN

OP = "99999999-9999-4999-8999-999999999999"; ME = "11111111-1111-4111-8111-111111111111"; OTHER = "22222222-2222-4222-8222-222222222222"
BROKER = "b0000000-0000-4000-8000-000000000001"; CONN = "svc-x"; KEY = "records"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra


NOW = datetime.datetime.now(datetime.timezone.utc)
def iso(t): return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    """nodes (body, by, facts, ended), `in` links; run_as (ME) sees every node but a Grant (no rule gives it sight of one); the
    operator sees all. find answers live Grants only (as core_find without ended=1), to the operator"""
    def __init__(s): s.n = {}; s.ins = []; s.fid = itertools.count(1); s.finds = []; s.reads = 0
    def add(s, nid, body, by=OP, at=None):
        s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": [], "at": at or iso(NOW)}
    def end(s, nid): s.n[nid]["ended"] = iso(NOW)
    def get_node(s, caller, nid, q=None):
        s.reads += 1
        if nid not in s.n: raise Fail(404)
        if caller == ME and json.loads(s.n[nid]["body"]).get("kind") == "Grant": raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["links"] = []
        # rights as signin gives them, not a stub: run_as only sees a Person (signin.py: see on the person's own Person) and any node
        # marked see-only; the writer and the operator change their own
        x["can_change"] = caller in (OP, x["by"]) or (caller == ME and not x.pop("see_only", False) and json.loads(x["body"]).get("kind") != "Person")
        x.pop("see_only", None)
        ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None
        x["facts"] = [f for f in reversed(x["facts"]) if ks is None or f["body"].get("kind") in ks]
        return x
    def walk(s, caller, q):
        s.reads += 1
        node, kind, out = q["node"][0], q["kind"][0], (q.get("dir") or ["out"])[0] != "in"
        gone = (q.get("ended") or ["0"])[0] == "1"
        if kind != "in": return {"results": []}
        ids = [d for a, d in s.ins if a == node] if out else [a for a, d in s.ins if d == node]
        return {"results": [{"id": i, "depth": 1} for i in ids if i in s.n and (gone or not s.n[i].get("ended"))]}
    def inside(s, cid):
        out, todo = [], [cid]
        while todo:
            c = todo.pop(0)
            for a, d in s.ins:
                if d == c and a not in out: out.append(a); todo.append(a)
        return out
    def find(s, caller, q):
        s.reads += 1; s.finds.append((caller, q["kind"][0]))
        if "where" in q:
            w = json.loads(q["where"][0]); want = {c["path"][len("record."):]: c["value"] for c in w["all"]}
            ids = [n for n, x in s.n.items() if caller == OP and all(json.loads(x["body"]).get(k) == v for k, v in want.items())]
        else:
            if q["in"][0] not in s.n: raise Fail(404)
            ids = s.inside(q["in"][0])
        ids = [n for n in ids if not s.n[n].get("ended") and json.loads(s.n[n]["body"]).get("kind") == q["kind"][0]
               and not (caller == ME and q["kind"][0] == "Grant")]
        at, lim = int((q.get("cursor") or ["0"])[0]), int(q["lim"][0])
        page = ids[at:at + lim]
        res = {"results": [{"id": n, "kind": q["kind"][0], "by": s.n[n]["by"], "body": s.n[n]["body"]} for n in page]}
        if at + lim < len(ids): res["cursor"] = str(at + lim)
        return res
    def write(s, caller, ops, pre=None, post=None):
        out = []
        for o in ops:
            if o["op"] == "fact":
                f = next(s.fid); s.n[o["node"]]["facts"].append({"id": f, "body": o["body"], "source": o["source"], "by": caller}); out.append({"node": o["node"], "id": f})
            else: raise Fail(400, "only facts here")
        return out


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=keys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None), kind_of=lambda k: k, erased=lambda p: False, stopped=lambda p: False,
                          reads=types.SimpleNamespace(walk=st.walk, find=st.find),
                          connections=types.SimpleNamespace(declared=lambda: {"account.new:" + k: {"body": {"kind": "Collection"}, "rights": []} for k in (KEY, "papers")}))   # what packages declare for every account
sys.path.insert(0, os.path.join(BRAIN, "shared", "stand")); from fixtures.limits import limits_record   # noqa: E402 (brain/shared/stand/)
loading.LIMS, loading.CEILS, _ = limits.check(limits_record())
st.add(keys.key_id(OP, limits.KEY), limits_record(), OP)   # the operator's Limits record, where a real brain keeps it
S.pub_node = lambda nid: (lambda n: (n is not None, n and n["by"], n and n["body"]))(st.n.get(str(nid)))
S.op_member = lambda by: by == OP
stand_in(S)
keys.OPERATOR = OP
w = worker.Worker(OP); w.wid = keys.key_id(OP, "core:worker"); w.vals = {}
w.broker = lambda: BROKER


def person(i, grant=True, automation=ME, records=()):
    """a Person i, their own collection at KEY in their account group's key space (written by them), their records in it, and
    their Grant at grant:<CONN>:<automation> in their key space (active by the broker) -> (person, {kind: [record ids]}, grant id)"""
    p = u(0x100 + i); st.add(p, {"kind": "Person", "name": "p%d" % i}, by=p)
    g = keys.key_id(p, "account-group:" + p); c = keys.space_key_id(g, KEY); st.add(c, {"kind": "Collection"}, by=p)
    recs = {}
    for j, kind in enumerate(records):
        r = u(0x1000 + 16 * i + j); st.add(r, {"kind": kind, "state": "on"}, by=p); st.ins.append((r, c)); recs.setdefault(kind, []).append(r)
    gid = None
    if grant:
        gid = keys.key_id(p, "grant:%s:%s" % (CONN, automation))
        st.add(gid, {"kind": "Grant", "connection": CONN, "person": p, "automation": automation, "expires": iso(NOW + datetime.timedelta(days=30))}, by=p)
        st.n[gid]["facts"].append({"id": next(st.fid), "body": {"kind": "grant", "state": "active"}, "by": BROKER})
    return p, recs, gid


P1, R1, G1 = person(1, records=("Consent", "Note"))
P2, R2, G2 = person(2, records=("Consent",))
P3, R3, G3 = person(3, records=("Consent", "Note")); st.end(G3)            # an ended Grant
P4, R4, G4 = person(4, automation=OTHER, records=("Consent",))             # a Grant naming another identity
P5, R5, G5 = person(5)                                                     # a Grant and no other record of theirs
P6, R6, _ = person(6, grant=False, records=("Consent",))                   # no Grant at all

N = itertools.count(0x5000)
def auto(fe, steps=None):
    aid = u(next(N))
    st.add(aid, {"kind": "Automation", "name": "loop", "run_as": ME, "scope": u(0x51), "trigger": {"every": 3600, "for_each": fe},
                 "steps": steps or [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]})
    a = dict(st.n[aid]); w.autos = {aid: a}; return aid, a

def listed(fe): aid, a = auto(fe); w.fe_pos.pop(aid, None); return worker.Worker.for_each_list(w, a, fe)


# 1. two persons with live Grants naming run_as: both listed; an ended Grant, another identity's Grant, no Grant: not listed
nids, why = listed({"kind": "Consent", "grant": CONN})
check("for_each grant: both persons with live Grants naming run_as are listed", why is None and set(nids) == {R1["Consent"][0], R2["Consent"][0]}, (nids, why))
check("...an ended Grant lists none of that person's nodes", R3["Consent"][0] not in nids)
check("...a Grant naming another identity lists none", R4["Consent"][0] not in nids)
check("...a person with no Grant is not listed", R6["Consent"][0] not in nids)
check("...the Grants were found as the operator (the authority the grant trigger reads them with), records as run_as",
      st.finds and {c for c, k in st.finds if k == "Grant"} == {OP} and {c for c, k in st.finds if k != "Grant"} == {ME}, st.finds)
check("...each listed node is one grant_owner (the grant trigger's rule) names its person for",
      all(w.grant_owner(ME, n, nodes.node_or_none(ME, n), CONN) in (P1, P2) for n in nids))

# 2. any kind: a second kind in the same persons' spaces, and the Person node itself
nids, why = listed({"kind": "Note", "grant": CONN})
check("for_each grant: another kind (Note) is listed the same way", why is None and nids == R1["Note"], (nids, why))
nids, why = listed({"kind": "Person", "grant": CONN})
check("for_each grant: kind Person lists each granting person's own Person node, one with only a Grant included",
      why is None and set(nids) == {P1, P2, P5}, (nids, why))
nids, why = listed({"kind": "Grant", "grant": CONN})
check("for_each grant: a Grant itself is never listed (run_as does not see Grant nodes)", why is None and nids == [], (nids, why))
nids, why = listed({"kind": "Consent", "grant": CONN, "when": {"all": [{"path": "record.state", "op": "eq", "value": "on"}]}})
check("for_each grant: when applies as in the other forms", why is None and len(nids) == 2, nids)

# 3. paging: at most for_each_nodes a slot, the next share next slot, then from the first again
keep = loading.LIMS["for_each_nodes"]; loading.LIMS["for_each_nodes"] = 1
aid, a = auto({"kind": "Consent", "grant": CONN}); fe = nodes.body_of(a)["trigger"]["for_each"]
w.eff.pop(aid, None)
shares = [worker.Worker.for_each_list(w, a, fe)[0] for _ in range(3)]
loading.LIMS["for_each_nodes"] = keep
check("paging: one node a slot, each in turn, then the first again", [len(x) for x in shares] == [1, 1, 1] and shares[0] != shares[1]
      and shares[2] == shares[0] and {shares[0][0], shares[1][0]} == {R1["Consent"][0], R2["Consent"][0]}, shares)

# 4. the slot queues one item per node, each naming its person, on a fresh chain per node
aid, a = auto({"kind": "Consent", "grant": CONN}); Q = []
w.enqueue = lambda a_, key, inp, depth, chain=None: Q.append((key, inp, chain))
w.slots, w.retry_at = {}, {}
w.schedules()
who = {i["node"]: i.get("person") for _, i, _ in Q}
check("schedules: one item per listed node, each with the person its Grant is from", who == {R1["Consent"][0]: P1, R2["Consent"][0]: P2}, who)
check("...each on its own chain, started by its node", all(c and c.get("by") == i["node"] for _, i, c in Q), [c for _, _, c in Q])

# 5. zero matches: no item, and the empty-tick run fact is filed on the automation
aid, a = auto({"kind": "Absent", "grant": CONN}); Q.clear(); w.slots = {}
w.schedules()
runs = [f["body"] for f in st.n[aid]["facts"] if f["body"].get("kind") == "run"]
check("zero matches: no item queued, one done run with items 0", Q == [] and len(runs) == 1 and runs[0].get("items") == 0 and runs[0].get("state") == "done", (Q, runs))
check("...it fits automation.v1's run", runs and language_check.check("automation.schema.json#/$defs/run", runs[0]) is None)


# 6. the consent loop: a person's consent record, for_each over it with require on it; consent present -> acts; ended -> stops,
#    the item already queued included
def run(aid, inp):
    item = u(next(N)); st.add(item, {"kind": "Work"}); w.autos[aid] = dict(st.n[aid])
    ib = {"automation": aid, "automation_rev": 1, "trigger": "every/3600/1/%s" % inp.get("node"), "input": inp, "depth": 1}
    n0 = len(st.n[aid]["facts"])
    context.LOCAL.started, context.LOCAL.writes, context.LOCAL.applied, context.LOCAL.run_as, context.LOCAL.item = clock.now_text(), 0, 0, None, item
    r = w.run(item, ib)
    new = [f["body"] for f in st.n[aid]["facts"][n0:] if f["body"].get("kind") == "run"]
    return r, (new[-1] if new else None)

def seen(n): return [f for f in st.n[n]["facts"] if f["body"].get("kind") == "seen"]

LOOP = [{"action": "require", "on": "record", "field": "state", "value": "on"}, {"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]
aid, a = auto({"kind": "Consent", "grant": CONN}, LOOP); w.eff.pop(aid, None)
C1, C2 = R1["Consent"][0], R2["Consent"][0]
r, f = run(aid, {"slot": 1, "at": 3600, "node": C1, "on": "each", "person": P1})
check("consent present: the loop acts on it (done, one fact written)", r.get("state") == "done" and len(seen(C1)) == 1, (r, f))
QQ = {"slot": 2, "at": 7200, "node": C1, "on": "each", "person": P1}   # queued now, while the consent is live
st.end(C1)
nids, _ = listed({"kind": "Consent", "grant": CONN})
check("the person ends their consent record: the next slot lists it no more", C1 not in nids and C2 in nids, nids)
r, f = run(aid, QQ)
check("an item queued before the end, claimed after it: refused, nothing written, a run fact saying why",
      "refused" in r and len(seen(C1)) == 1 and f and f["state"] == "refused" and "ended" in f.get("reason", "") + json.dumps(r), (r, f))
r, f = run(aid, {"slot": 2, "at": 7200, "node": C2, "on": "each", "person": P2})
check("an unended consent record in the same slot is unchanged: the loop acts", r.get("state") == "done" and len(seen(C2)) == 1, (r, f))
# the Grant ends after the item was queued: the run checks it again and does nothing
st.end(G2)
r, f = run(aid, {"slot": 3, "at": 10800, "node": C2, "on": "each", "person": P2})
check("the Grant ended after queueing: refused at run time, nothing written", "refused" in r and len(seen(C2)) == 1 and f and f["state"] == "refused", (r, f))
st.n[G2].pop("ended")
r, f = run(aid, {"slot": 3, "at": 10800, "node": C2, "on": "each", "person": P1})
check("an item naming another person than the record's: refused", "refused" in r and len(seen(C2)) == 1, r)

# 7. require on an ended node reads as a missing one (any trigger), an unended one is unchanged
D, E = u(0x6001), u(0x6002)
st.add(D, {"kind": "Card", "state": "on"}); st.add(E, {"kind": "Card", "state": "on"}); st.end(D)
REQ = [{"action": "require", "on": "record", "field": "state", "value": "on"}, {"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]
st.add(u(0x6100), {"kind": "Automation", "name": "req", "run_as": ME, "scope": u(0x51), "trigger": {"on": "change", "kind": "Card"}, "steps": REQ})
w.autos = {u(0x6100): dict(st.n[u(0x6100)])}
r, f = run(u(0x6100), {"node": D})
check("require on an ended node: refused as a missing node, nothing written", r.get("state") == "refused" and seen(D) == []
      and f and f["state"] == "refused" and f.get("reason") == "no rights", (r, f))
st.add(u(0x6101), {"kind": "Automation", "name": "req2", "run_as": ME, "scope": u(0x51), "trigger": {"on": "change", "kind": "Card"},
                   "steps": [{"action": "require", "on": {"copy": "record.peer"}, "field": "state", "value": "on"}]})
st.add(u(0x6004), {"kind": "Card", "state": "on", "peer": D}); st.add(u(0x6005), {"kind": "Card", "state": "on", "peer": u(0x6003)})
w.autos = {u(0x6101): dict(st.n[u(0x6101)])}
r1, f1 = run(u(0x6101), {"node": u(0x6004)}); r2, f2 = run(u(0x6101), {"node": u(0x6005)})
check("require naming an ended node fails exactly as one naming a missing node", r1.get("state") == r2.get("state") == "refused"
      and f1 and f2 and f1.get("reason") == f2.get("reason"), (r1, f1, r2, f2))
w.autos = {u(0x6100): dict(st.n[u(0x6100)])}
r, f = run(u(0x6100), {"node": E})
check("require on an unended node is unchanged: done, written", r.get("state") == "done" and len(seen(E)) == 1, (r, f))

# 9. a request step acting AS the item's person, under for_each {kind: Person, grant}: run_as only sees that Person (sign-in's see),
#    so G23 would refuse; see_enough gives for_each.grant exactly the grant trigger's own-Person exception, no looser. Run for real
#    through run(), request() and piece() with a stand-in broker; the Grant is read again in run() (grant_owner) and before each send
SENT = []
def ans(req): SENT.append(req); return {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"n": 1}}
broker.broker_call = ans
def acct(as_=None): return [{"action": "request", "connection": CONN, "call": "account", "as": as_ or {"copy": "node"}}]
def go(aid, node, p):
    SENT.clear(); return run(aid, {"slot": 9, "at": 32400, "node": node, "on": "each", "person": p})
check("rights: run_as only sees a granting person's Person (no can_change stub)", nodes.node_or_none(ME, P1).get("can_change") is False and nodes.node_or_none(P1, P1).get("can_change") is True)
aid, a = auto({"kind": "Person", "grant": CONN}, acct()); w.eff.pop(aid, None)
nids, _ = listed({"kind": "Person", "grant": CONN})
check("...P1's own Person is listed for the slot", P1 in nids, nids)
r, f = go(aid, P1, P1)
check("for_each Person grant, a request as that person on their own Person: allowed, one request sent under their Grant",
      r.get("state") == "done" and len(SENT) == 1 and SENT[0].get("as") == P1 and SENT[0].get("grant") == G1, (r, f, SENT))
aid2, _ = auto({"kind": "Person", "grant": CONN}, acct(P2)); w.eff.pop(aid2, None)
r, f = go(aid2, P1, P1)
check("...the same with `as` naming another person (whose own Grant is good): refused by G23, nothing sent",
      r.get("state") == "refused" and SENT == [] and f and f.get("reason") == "no rights", (r, f, SENT))
NOTE = R1["Note"][0]; st.n[NOTE]["see_only"] = True
aid3, _ = auto({"kind": "Note", "grant": CONN}, acct(P1)); w.eff.pop(aid3, None)
r, f = go(aid3, NOTE, P1)
check("...an item that is not the person's own Person (their record, run_as only sees it), as them: refused, nothing sent",
      r.get("state") == "refused" and SENT == [] and f and f.get("reason") == "no rights", (r, f, SENT))
st.n[NOTE].pop("see_only")
st.end(G1)
r, f = go(aid, P1, P1)
check("...the Grant ended between listing and run: refused at run time, nothing sent", "refused" in r and SENT == [] and f and f["state"] == "refused", (r, f, SENT))
st.n[G1].pop("ended")
calls = []
def brk(req):
    calls.append(req)
    if len(calls) == 1: st.end(G1); return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "busy", "retry_after": 0}
    return ans(req)
broker.broker_call = brk; library("runs", "time", types.SimpleNamespace(sleep=lambda *_: None, time=__import__("time").time))
r, f = go(aid, P1, P1)
check("...the Grant ended between a send and its retry: the retry is refused (still() reads it again)", r.get("state") == "refused" and len(calls) == 1, (r, f, len(calls)))
st.n[G1].pop("ended", None); broker.broker_call = ans
# the rule itself: for_each.grant and the grant trigger answer alike on every input; neither form, nor for_each without grant, is let through
GT, FE, C = {"on": "fact", "kind": "Person", "fact_kind": "order", "grant": CONN}, {"every": 3600, "for_each": {"kind": "Person", "grant": CONN}}, {"trigger": {"person": P1}}
cases = [(P1, C, P1), (P2, C, P2), (P1, C, P2), (NOTE, C, P1), (None, C, P1), (P1, {}, P1), (P1, {"trigger": {"person": P2}}, P1)]
check("see_enough: for_each.grant answers exactly as the grant trigger on each case", [triggers.see_enough(FE, *x) for x in cases] == [triggers.see_enough(GT, *x) for x in cases]
      == [True] + [False] * 6, [triggers.see_enough(FE, *x) for x in cases])
check("see_enough: for_each without grant, or a plain schedule, is never let through", not triggers.see_enough({"every": 3600, "for_each": {"kind": "Person"}}, P1, C, P1)
      and not triggers.see_enough({"every": 3600}, P1, C, P1))

# 8. the cost of one slot: 50 persons x 20 records each; core reads in proportion to the persons visited and the nodes
#    returned, not to every person's every record; the next slot goes on where this one stopped
st = Store(); S.get_node, S.write, S.reads = st.get_node, st.write, types.SimpleNamespace(walk=st.walk, find=st.find)
st.add(keys.key_id(OP, limits.KEY), limits_record(), OP)
PS = [person(0x200 + i, records=("Consent",) * 20) for i in range(50)]
aid, a = auto({"kind": "Consent", "grant": CONN}); fe = nodes.body_of(a)["trigger"]["for_each"]; w.eff.pop(aid, None)
most = loading.LIMS["for_each_nodes"]; st.reads = 0
first = worker.Worker.for_each_list(w, a, fe)[0]; r1 = st.reads
visited = len({w.fe_by[n] for n in first})
check("one slot: for_each_nodes nodes, no more", len(first) == min(most, 1000) and len(set(first)) == len(first), len(first))
check("...its core reads are bounded by the persons it visits and the nodes it returns (not 50 x 20)",
      r1 <= 2 + 6 * (visited + 1) + len(first) // 20 + 2, {"reads": r1, "visited": visited, "returned": len(first)})
st.reads = 0
second = worker.Worker.for_each_list(w, a, fe)[0]
check("the next slot goes on from where it stopped: other nodes, as cheaply", second and not set(second) & set(first)
      and st.reads <= 2 + 6 * (len({w.fe_by[n] for n in second}) + 1) + len(second) // 20 + 2, (len(second), st.reads))
print("worker_foreach_grant: one slot of 50 persons x 20 records: %d core reads for %d nodes" % (r1, len(first)))

print("worker_foreach_grant: %d ok, %d wrong" % (OK[0], len(BAD)))
for b in BAD: print("  WRONG " + b)
sys.exit(1 if BAD else 0)
