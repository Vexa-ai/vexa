"""worker_outcome_test.py · two run outcomes (12 Dec 2026), run for real in worker.py (Worker.run, step, last_run, act) against an
in-memory stand-in core that answers as core/api/server.py write() does (one write, one transaction, all or none; an edit at a revision
that moved on is 409 stale_revision):
  nothing to do   a step's condition not met (require) ends the run there as done, ok true, reason word "nothing to do", wrote 0, no
                  error and no on_fail: Shell's lastRead counts it ok; an every under an hour still files it only on an ok flip or the
                  first run of the hour.
  one retry       a step whose edit is refused 409 stale_revision is read and run again once: once -> done; twice -> refused, reason
                  word "conflict"; any other refusal (a 503, a 409 that is not stale_revision) is never retried.

  python3 core/tests/states/worker_outcome_test.py"""
import copy, itertools, json, os, sys, types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core", "api"))
import seedkeys

OP = "4f889674-9e85-4813-800b-e1ee54a3aa36"; ME = "11111111-1111-4111-8111-111111111111"
OK = [0]; BAD = []
def check(name, c, got=None):
    if c: OK[0] += 1
    else: BAD.append("%s: %s" % (name, json.dumps(got, default=str)[:600]))
def u(i): return "%08x-0000-4000-8000-%012x" % (i, i)


class Fail(Exception):
    def __init__(s, status, msg="", **extra): super().__init__(msg); s.status, s.msg, s.extra = status, msg, extra


class Store:
    """nodes and facts; one write is all or none, as the core's. race: how many edits find their node moved on by another writer
    between the step's read and its write (the other writer's edit lands first, so the step's rev is stale). fail: the status a
    write of an edit answers instead (and its reason)"""
    def __init__(s): s.n = {}; s.fid = itertools.count(1); s.race = 0; s.fail = None; s.edits = 0
    def add(s, nid, body, by=OP): s.n[nid] = {"id": nid, "body": json.dumps(body), "rev": 1, "by": by, "facts": []}
    def get_node(s, caller, nid, q=None):
        if nid not in s.n: raise Fail(404)
        x = copy.deepcopy(s.n[nid]); x["can_change"] = True; x["links"] = []
        ks = q["fact_kinds"][0].split(",") if q and "fact_kinds" in q else None
        x["facts"] = [f for f in reversed(x["facts"]) if ks is None or f["body"].get("kind") in ks]
        return x
    def write(s, caller, ops, pre=None, post=None):
        keep, out = copy.deepcopy(s.n), []
        for o in ops:
            if o["op"] == "fact":
                if o["node"] not in s.n: s.n = keep; raise Fail(404)
                f = next(s.fid); s.n[o["node"]]["facts"].append({"id": f, "body": o["body"], "source": o["source"], "by": caller}); out.append({"node": o["node"], "id": f})
            elif o["op"] == "edit":
                s.edits += 1; n = s.n[o["id"]]
                if s.fail: s.n = keep; raise Fail(s.fail[0], "refused", reason=s.fail[1])
                if s.race:                                        # another writer's edit lands first
                    s.race -= 1; b = json.loads(keep[o["id"]]["body"]); b["other"] = s.edits
                    keep[o["id"]]["body"] = json.dumps(b); keep[o["id"]]["rev"] += 1; n = keep[o["id"]]
                if n["rev"] != o["rev"]:
                    s.n = keep; raise Fail(409, "stale edit: it expects revision %d, the current one is %d" % (o["rev"], n["rev"]), reason="stale_revision")
                n["body"] = json.dumps(o["body"]); n["rev"] += 1; out.append({"id": o["id"], "rev": n["rev"]})
        return out


st = Store()
S = types.SimpleNamespace(get_node=st.get_node, write=st.write, Fail=Fail, seedkeys=seedkeys, op_writer=lambda by: by == OP,
                          AGENT=types.SimpleNamespace(v=None), kind_of=lambda k: k)
import worker as W
import automations as A
import limits as LM
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "installer"))); from pkg.corepath import seed_root   # noqa: E402 (brain/; PKG_SEED: the stand seed)
W.LIMS, W.CEILS, _ = LM.check(json.load(open(os.path.join(seed_root(), "product", "operator", "limits.json"))))
W.S = S
seedkeys.OPERATOR = OP
w = W.Worker(OP)
WID = seedkeys.key_id(OP, "core:worker"); w.wid = WID
CARD, AID = u(1), u(4)
st.add(CARD, {"kind": "Card", "stage": "Queued", "active": False})
N = itertools.count(100)


def run(steps, trigger=None, on_fail=None):
    """one claimed item through Worker.run, as work() sets it up -> (what run answers, the run fact it filed or None)"""
    body = {"kind": "Automation", "name": "t", "run_as": ME, "trigger": trigger or {"on": "change", "kind": "Card"}, "steps": steps}
    if on_fail: body["on_fail"] = on_fail
    st.add(AID, body); w.autos[AID] = dict(st.n[AID]); w.eff.pop(AID, None)
    item = u(next(N)); st.add(item, {"kind": "Work"})
    ib = {"automation": AID, "automation_rev": 1, "trigger": "t", "input": {"node": CARD}, "depth": 1}
    n0 = len(st.n[AID]["facts"])
    W.LOCAL.started, W.LOCAL.writes, W.LOCAL.applied, W.LOCAL.run_as, W.LOCAL.item = W.now(), 0, 0, None, item
    r = w.run(item, ib)
    new = [f["body"] for f in st.n[AID]["facts"][n0:] if f["body"].get("kind") == "run"]
    return r, (new[-1] if new else None)


def fits(b): return A.check("automation.schema.json#/$defs/run", b) is None
def last_read_ok(b): return b.get("ok") is True or (b.get("ok") is None and b.get("state") == "done")   # Shell statements.js lastRead


REQ = {"action": "require", "on": "record", "field": "active", "value": True}
SET = {"action": "set_field", "on": "record", "field": "stage", "value": "Doing"}
FACT = {"action": "write_fact", "on": "record", "body": {"kind": "note", "text": "x"}}

# 1. nothing to do: an unmet require ends the run as done, ok, its own word, wrote 0; the steps after it never run; no on_fail
n0, rev0 = len(st.n[CARD]["facts"]), st.n[CARD]["rev"]
r, f = run([REQ, SET], on_fail=[FACT])
check("nothing to do: the run is done and ok", r["state"] == "done" and r["ok"] is True and f and f["state"] == "done" and f["ok"] is True, (r, f))
check("...its reason word is «nothing to do», with no error", f and f.get("reason") == W.NOTHING_WORD == "nothing to do" and "error" not in f, f)
check("...wrote 0 and nothing written: the step after it never ran, on_fail never ran", f and f["wrote"] == 0 and st.n[CARD]["rev"] == rev0
      and len(st.n[CARD]["facts"]) == n0, (f, st.n[CARD]["facts"][n0:]))
check("...the run fact fits automation.v1", f and fits(f), A.check("automation.schema.json#/$defs/run", f or {}))
check("...Shell's lastRead counts it ok", f and last_read_ok(f), f)
check("...the full text stays on the item's run-detail", any(x["body"].get("op") == "run-detail" and x["body"]["reason"].endswith(": nothing done")
      for x in st.n[f["item"]]["facts"]) if f else False)
check("reason_word: «nothing done» is its own word only for a done run (a refused text keeps its word)",
      W.reason_word("active is not true: nothing done", "done") == "nothing to do" and W.reason_word("x does not hold: nothing written", "refused") == "not runnable")
# 1b. an every under an hour: a nothing-to-do run is an ok run for the frequency rule (filed on the first of the hour or an ok flip)
EV = {"every": 60}; w.run_last.pop(AID, None)
r1, f1 = run([REQ], trigger=EV); r2, f2 = run([REQ], trigger=EV)
w.run_last[AID] = (False, w.run_last[AID][1])                       # the run before this one failed
r3, f3 = run([REQ], trigger=EV)
check("every 60: the first nothing-to-do run of the hour is filed, the next is not, the one after a failure (ok flips) is",
      f1 and f1["reason"] == "nothing to do" and f2 is None and f3 and f3["ok"] is True, (f1, f2, f3))

# 2. one retry on a 409 stale_revision: the target moved on between read and write once -> read again, written, done
c0, e0, rev0 = W.C["retried"], st.edits, st.n[CARD]["rev"]; st.race = 1
r, f = run([SET])
b = json.loads(st.n[CARD]["body"])
check("409 once: retried and done", r["state"] == "done" and f and f["ok"] is True and f["wrote"] == 1 and W.C["retried"] == c0 + 1 and st.edits == e0 + 2, (r, f, st.edits - e0))
check("...the retry read the other writer's edit and kept it: both stand", b.get("stage") == "Doing" and "other" in b and st.n[CARD]["rev"] == rev0 + 2, b)
check("...the run fact fits", f and fits(f), f)

# 3. 409 twice: refused, reason word "conflict", one retry only, wrote 0
c0, e0 = W.C["retried"], st.edits; st.race = 2
r, f = run([dict(SET, value="Review")])
check("409 twice: refused «conflict»", r["state"] == "refused" and f and f["reason"] == "conflict" and f["error"] == "conflict" and f["wrote"] == 0 and fits(f), (r, f))
check("...run twice, never a third time", st.edits == e0 + 2 and W.C["retried"] == c0 + 1, st.edits - e0)
check("...nothing written", json.loads(st.n[CARD]["body"]).get("stage") == "Doing")
st.race = 0

# 4. no retry on any other refusal: a 503, a 409 that is not stale_revision
for status, why in ((503, "busy"), (409, "refused")):
    c0, e0 = W.C["retried"], st.edits; st.fail = (status, why)
    r, f = run([dict(SET, value="Elsewhere")]); st.fail = None
    check("a %d %s: never retried" % (status, why), st.edits == e0 + 1 and W.C["retried"] == c0 and r["state"] == ("failed" if status == 503 else "refused")
          and f and f["reason"] != "conflict", (r, f, st.edits - e0))

# 5. no retry once a write of the step committed: a stale 409 after it is refused as before (the step could double-apply)
def two_acts(s, me, nid, st_, ctx, cause, aid):                   # a step of two acts: a fact commits, then a stale edit
    W.act(me, [{"op": "fact", "node": nid, "body": {"kind": "note"}, "source": "t"}], cause)
    n = W.read(me, nid); W.act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": {"kind": "Card", "x": 1}}], cause)
orig = W.Worker.set_field; W.Worker.set_field = two_acts
c0, e0, n0 = W.C["retried"], st.edits, len(st.n[CARD]["facts"]); st.race = 1
r, f = run([SET]); W.Worker.set_field = orig; st.race = 0
check("a step that already committed a write: a stale 409 after it is not retried", st.edits == e0 + 1 and W.C["retried"] == c0
      and r["state"] == "refused" and f and f["reason"] != "conflict" and len([x for x in st.n[CARD]["facts"][n0:] if x["body"].get("kind") == "note"]) == 1, (r, f))

# 6. the retry starts from ctx as it was before the first try: a step that changes a ctx dict (at depth) and then hits a 409 reads,
# on its retry, the original value, not the one its first try left
SEEN = []
def mutating(s, me, nid, st_, ctx, cause, aid):
    SEEN.append(ctx["record"].get("stage")); ctx["record"]["stage"] = "changed by the first try"; ctx.setdefault("extra", {})["n"] = 1
    return orig(s, me, nid, st_, ctx, cause, aid)
W.Worker.set_field = mutating
c0 = W.C["retried"]; st.race = 1
r, f = run([dict(SET, value="Again")]); W.Worker.set_field = orig; st.race = 0
check("a step that changed ctx then hit a 409: its retry sees the original ctx value", r["state"] == "done" and W.C["retried"] == c0 + 1
      and len(SEEN) == 2 and SEEN[0] == SEEN[1] != "changed by the first try", (r, SEEN))

# 7. the snapshot is taken only for a step that can retry: an OUTSIDE step (fetch_url) takes no copy of ctx, a set_field takes one
COPIES = [0]; keep_dc, keep_fetch = W.deepcopy, W.FETCH.fetch_url
W.deepcopy = lambda x: (COPIES.__setitem__(0, COPIES[0] + 1), keep_dc(x))[1]
W.FETCH.fetch_url = lambda loc: {"status": 200, "body": "x" * 1000}
r1, _ = run([{"action": "fetch_url", "url": "https://example.invalid/a"}]); n_fetch = COPIES[0]
r2, _ = run([dict(SET, value="Once more")]); n_set = COPIES[0] - n_fetch
W.deepcopy, W.FETCH.fetch_url = keep_dc, keep_fetch
check("an OUTSIDE step takes no copy of ctx; a step that can retry takes one", r1["state"] == "done" and n_fetch == 0 and n_set == 1, (r1, n_fetch, n_set))

# 8. a ctx value that cannot be copied: the run does not fail on the snapshot; the step is not retried and a 409 is refused "conflict"
class Uncopyable:
    def __deepcopy__(s, memo): raise TypeError("not copyable")
keep_run = W.Worker.step
def first_step_odd(s, i, st_, ctx, ab, aid, item, cause):
    if i == 0: ctx["odd"] = Uncopyable()                         # the first step leaves a value in ctx that deepcopy refuses
    return keep_run(s, i, st_, ctx, ab, aid, item, cause)
W.Worker.step = first_step_odd
c0, e0 = W.C["retried"], st.edits; st.race = 1
r, f = run([FACT, dict(SET, value="Odd")]); W.Worker.step = keep_run; st.race = 0
check("an uncopyable ctx value: the run does not fail, the step is not retried, the 409 is refused «conflict»",
      r["state"] == "refused" and f and f["reason"] == "conflict" and W.C["retried"] == c0 and st.edits == e0 + 1, (r, f, st.edits - e0))

print("\n".join(BAD))
print("worker outcome: %d green, %d red" % (OK[0], len(BAD)))
sys.exit(1 if BAD else 0)
