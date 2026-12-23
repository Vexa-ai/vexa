"""worker_own_identity_test.py · W3 (the worker's own identity): the worker writes as its own identity (core:worker), run for
real in worker.py (Worker.work, guard, enqueue, kept_place, piece) against an in-memory stand-in of brain-api's get_node, walk, write and
queue. The stand-in answers `ended` on a node read, and its walk leaves ended nodes out unless asked with ended=1, as C6 adds them; with
C6 off it answers neither, as before C6. Runs on W3's worker.py as it lands on W0b's tree (test 6 on W2's kept_place, as
W3 leaves it), with the worker's LIMS and CEILS set from the seeded Limits record, as worker_identity_test.py sets them.

  python3 core/tests/states/worker_own_identity_test.py"""
import copy, json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; WID = seedkeys.key_id(OP, "core:worker")
SINCE = "2026-12-01T00:00:00+00:00"; BEFORE, AFTER = "2026-11-30T00:00:00+00:00", "2026-12-02T00:00:00+00:00"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg=""): super().__init__(msg); s.status = status


class Store:
    """nodes with facts (newest first on read), writes by caller, a queue; C6: `ended` on a read and ended nodes left out of walks"""
    def __init__(s): s.n = {}; s.writes = []; s.filed = []; s.ends = set(); s.c6 = False; s.queue = []; s.done = []; s.fid = 0
    def add(s, nid, body, by=OP, at=BEFORE):
        s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "at": at, "facts": []}; return nid
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404)
        d = copy.deepcopy(s.n[nid]); kinds = (q or {}).get("fact_kinds", [""])[0].split(",") if q and q.get("fact_kinds") else None
        d["facts"] = [f for f in reversed(d["facts"]) if not kinds or (isinstance(f["body"], dict) and f["body"].get("kind") in kinds)]
        if s.c6 and nid in s.ends: d["ended"] = {"at": AFTER}
        return d
    def walk(s, caller, q):
        hide = s.c6 and (q.get("ended") or ["0"])[0] != "1"
        return {"results": [{"id": a} for a in s.filed if not (hide and a in s.ends)]}
    def write(s, caller, ops, pre=None, post=None):
        s.writes.append((caller, ops)); out = []
        for o in ops:
            if o.get("op") == "node":
                nid = seedkeys.key_id(caller, o["key"])
                if nid in s.n: out.append({"id": nid, "existing": True}); continue
                s.add(nid, o["body"], by=caller, at=AFTER); out.append({"id": nid})
            elif o.get("op") == "fact":
                s.fid += 1; s.n[o["node"]]["facts"].append({"id": s.fid, "body": o["body"], "source": o["source"], "by": caller}); out.append({"id": s.fid})
            else: out.append({})
        return out
    def claim(s, caller, a):
        CLAIMS.append(caller)
        left = [i for i in s.queue if i not in s.done]
        return {"item": left[0], "lease": u(9)} if left else None
    def finish(s, caller, a): s.done.append(a["item"]); DONE.append((caller, a["item"], a["result"]))


st = Store(); CLAIMS = []; DONE = []; RAN = []
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP, ALL="x",
                          AGENT=types.SimpleNamespace(v=None), reads=types.SimpleNamespace(walk=st.walk), erased=lambda p: False,
                          flow=types.SimpleNamespace(claim=st.claim, done=st.finish))
import automations as A
import worker as W
import limits as LM   # the seeded Limits record (stand-seed/product/operator/limits.json), as worker_identity_test.py L16
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))
W.setups = lambda op: {}; W.live_ids = lambda op: frozenset(); W.listed = lambda n: True   # every automation here is installed (a live Setup holds its identity)
W.S = S
COLL = seedkeys.key_id(OP, "worker:automations"); SCOPE = st.add(u(0x51), {"kind": "Collection"}); st.add(COLL, {"kind": "Collection"})


def automation(i):
    aid = u(0xA0 + i); idn = W.identity_of(OP, aid)
    st.add(idn, {"kind": "Identity", "automation": aid})
    st.add(aid, {"kind": "Automation", "name": "a%d" % i, "run_as": idn, "scope": SCOPE, "trigger": {"on": "create", "kind": "Meeting"},
                 "steps": [{"action": "write_fact", "on": "record", "body": {"kind": "seen"}}]})
    st.filed.append(aid); return aid, idn


def item(aid, n, by=None, at=AFTER):
    iid = st.add(u(0x1000 + n), {"kind": "Work", "automation": aid, "automation_rev": 1, "trigger": "create/%d" % n, "input": {}, "depth": 1},
                 by=by or WID, at=at)
    st.queue.append(iid); return iid


def facts(nid, pred=lambda b: True): return [f for f in st.n[nid]["facts"] if isinstance(f["body"], dict) and pred(f["body"])]
def as_caller(c): return [ops for who, ops in st.writes if who == c]


w = W.Worker(OP); w.wid, w.since = WID, SINCE                     # what on() sets: core_worker() and that node's `at` (W3)
w.run = lambda it, ib: (RAN.append(it), {"done": True})[1]       # the run itself is worker_test's; here the guard and the records
w.load()

# ---- 4: an item the operator writes after the switch is refused; one it wrote before runs ---------------------------------------
A1, I1 = automation(1); w.load()
old, new, own = item(A1, 1, by=OP, at=BEFORE), item(A1, 2, by=OP, at=AFTER), item(A1, 3)
w.work()
check("4 the operator's item from before the switch runs, the worker's own runs", old in RAN and own in RAN, RAN)
check("4 the operator's item written after the switch is refused, with a refused record by the worker",
      new not in RAN and [f["body"]["why"] for f in facts(new, lambda b: b.get("op") == "refused") if f["by"] == WID] == ["the work item was not written by the worker"], facts(new))
check("4 every claim and done is the worker's identity", set(CLAIMS) == {WID} and {c for c, _, _ in DONE} == {WID}, (CLAIMS, DONE))

# ---- W8, moved here from shared/deploy/test/worker_test.py: the automation changed after the worker queued its item ----
A6, I6 = automation(6); w.load()
ch = item(A6, 60); st.n[A6]["rev"] = 2; RAN.clear(); w.work()                # the worker's own item, queued at rev 1; the automation is now at rev 2
check("W8 the worker's item, queued before its automation changed, is refused «changed», with a refused record by the worker",
      ch not in RAN and [f["body"]["why"] for f in facts(ch, lambda b: b.get("op") == "refused") if f["by"] == WID]
      == ["the automation changed after this item was queued (rev 2, queued at 1)"], facts(ch))

# ---- 5: a trigger read twice across the switch makes no second item ----------------------------------------------------------
a1 = st.get_node(OP, A1); n0 = len(st.writes)
st.add(seedkeys.key_id(OP, "work:%s/create/77" % A1), {"kind": "Work"}, by=OP, at=BEFORE)      # queued before W3, at the operator's key
w.enqueue(a1, "create/77", {"node": u(0x77)}, 1, W.Worker.fresh("t5/77", OP))   # enqueue's chain: a person's write starts one
check("5 the same trigger, queued before the switch at the operator's key: nothing written", len(st.writes) == n0, st.writes[n0:])
w.enqueue(a1, "create/78", {"node": u(0x78)}, 1, W.Worker.fresh("t5/78", OP))
nw = st.writes[n0:]
check("5 a new trigger: one item at the worker's key, written as the worker", len(nw) == 1 and nw[0][0] == WID
      and seedkeys.key_id(WID, "work:%s/create/78" % A1) in st.n, nw)

# ---- 6: kept_place: the operator's last place until the worker has one, then only the worker's (W2's kept_place) --------------
PO, PW = seedkeys.key_id(OP, "worker:place"), seedkeys.key_id(WID, "worker:place")
st.add(PO, {"kind": "StreamPlace"}); st.add(PW, {"kind": "StreamPlace"}, by=WID)
place = lambda nid, by, lo: (setattr(st, "fid", st.fid + 1), st.n[nid]["facts"].append({"id": st.fid, "body": {"kind": "stream_place", "lo": lo}, "source": "worker", "by": by}))
place(PO, OP, "100")
check("6 before the worker kept a place, the operator's last one is read", w.kept_place() == "100", w.kept_place())
place(PW, WID, "200"); place(PO, OP, "300")
check("6 once the worker kept one, only the worker's is read (a later operator place is not)", w.kept_place() == "200", w.kept_place())

# ---- 9: ended, before and after C6 ----------------------------------------------------------------
def runs(aid): return facts(aid, lambda b: b.get("kind") == "run")
def detail(it): return [f["body"]["reason"] for f in facts(it, lambda b: b.get("op") == "run-detail")]
GENERIC = "the automation is not one of worker:automations' (or no longer valid)"
A2, I2 = automation(2); A3, I3 = automation(3); A4, I4 = automation(4); A5, I5 = automation(5); w.load()
st.ends |= {A2}; RAN.clear()                                      # before C6: an end leaves no field and no hiding
b1 = item(A2, 20); st.filed.remove(A5); w.load(); b2 = item(A5, 21); w.work()   # load() reads A5's removal, as case (d)
check("9 before C6: an item of an automation with an end runs as today (no field to read)", b1 in RAN, RAN)
check("9 before C6: an item whose automation left worker:automations is refused with the generic reason, no last run",
      b2 not in RAN and [f["body"]["why"] for f in facts(b2, lambda b: b.get("op") == "refused")] == [GENERIC] and not runs(A5), facts(b2))
st.c6 = True; st.ends.clear(); st.filed.append(A5); w.load(); RAN.clear()
st.ends.add(I3)                                                   # (a) the operator-made run_as ended by core_end
ia = item(A3, 30); n0 = len(as_caller(I3)); w.work()
check("9 (a) run_as ended: refused «run_as has ended», nothing written as it",
      ia not in RAN and facts(ia, lambda b: b.get("op") == "refused")[0]["body"]["why"].startswith("run_as has ended") and len(as_caller(I3)) == n0, facts(ia))
st.ends.add(A2); ib_ = item(A2, 31); w.work()                     # (b) ended after its item was queued, before the next load(): still in s.autos
check("9 (b) ended, still in s.autos: refused with ENDED, a refused record on the item", ib_ not in RAN
      and [f["body"]["why"] for f in facts(ib_, lambda b: b.get("op") == "refused")] == [W.ENDED], facts(ib_))
check("9 (b) ...a last run on the automation, reason word «not runnable», and the full text in the item's run-detail",
      runs(A2) and runs(A2)[-1]["body"]["reason"] == "not runnable" and runs(A2)[-1]["body"]["item"] == ib_ and detail(ib_) == [W.ENDED], (runs(A2)[-1:], detail(ib_)))
st.ends.add(A4); w.load()                                         # (c) the same after load() ran: out of s.autos
check("9 (c) setup: load() left the ended automation out", A4 not in w.autos, list(w.autos))
ic = item(A4, 32); w.work()
check("9 (c) out of s.autos: the same reason, last run and run-detail, not the generic one",
      [f["body"]["why"] for f in facts(ic, lambda b: b.get("op") == "refused")] == [W.ENDED] and runs(A4) and runs(A4)[-1]["body"]["reason"] == "not runnable"
      and detail(ic) == [W.ENDED], (facts(ic), runs(A4)))
st.filed.remove(A5); w.load(); idd = item(A5, 33); nr = len(runs(A5)); w.work()   # (d) live, taken out of worker:automations
check("9 (d) a live automation taken out: the generic reason and no last run",
      [f["body"]["why"] for f in facts(idd, lambda b: b.get("op") == "refused")] == [GENERIC] and len(runs(A5)) == nr, facts(idd))
st.ends.discard(A2); w.load(); RAN.clear()                        # undo (C10): the end is gone
iu = item(A2, 34); w.work()
check("9 undo (C10): an item queued after the undo runs", iu in RAN, RAN)
check("9 ...the refused item stays done: claimed and finished once, never run", ib_ not in RAN and [x for _, x, _ in DONE].count(ib_) == 1, DONE[-4:])

# ---- 10: answers on the Work item (watch-sync with on: record; a Watch node the worker holds no change on) ------------------------
WATCH = st.add(u(0x99), {"kind": "Watch"}, by=I1); IT = item(A1, 40); st.done.append(IT)
CALLS = []
W.broker_call = lambda req: (CALLS.append(req["request_id"]), {"v": 1, "request_id": req["request_id"], "status": "ok", "answer": {"items": []}})[1]
stp = {"action": "request", "connection": "google-calendar", "call": "calendar.events"}
cause = {"automation": A1, "rev": 1, "item": IT, "depth": 1}; rid = u(0x4000); nw0 = len(st.writes)
w.piece(stp, {"run_as": I1}, A1, I1, WATCH, None, None, rid, {}, None, None, cause, IT)
ans = facts(IT, lambda b: b.get("kind") == "answer")
check("10 the run's answer is on the Work item, by the worker; nothing on the Watch node",
      len(ans) == 1 and ans[0]["by"] == WID and ans[0]["source"] == "worker" and ans[0]["body"]["request_id"] == rid and not facts(WATCH), (ans, facts(WATCH)))
w.piece(stp, {"run_as": I1}, A1, I1, WATCH, None, None, rid, {}, None, None, cause, IT)
check("10 a re-claimed item maps the same request once (the repeat test reads the item)",
      len(facts(IT, lambda b: b.get("kind") == "answer")) == 1 and CALLS == [rid, rid], (CALLS, facts(IT)))
check("10 no fact written as the operator", all(o[0].get("op") != "fact" for o in as_caller(OP)), as_caller(OP)[:2])

print("worker own identity: %d ok, %d bad" % (OK[0], len(BAD)))
for b in BAD: print("BAD", b)
sys.exit(1 if BAD else 0)
