"""11 Dec 2026: every automation run files one run fact on the automation (started, ended, ok, writes, error,
retry), a schedule under an hour files a done run only when ok flips or on its first run in each clock hour, and trigger.retry
queues a failed slot again. No stand: the worker's own methods over fakes."""
import os, sys, types, time
sys.path.insert(0, os.path.dirname(__file__))
import worker as W
import automations as A

facts, queued, ok = [], [], [True]
class Fail(Exception):
    def __init__(s, status): s.status = status
W.S = types.SimpleNamespace(Fail=Fail, write=lambda caller, ops, pre=None: [{"id": "n"}], AGENT=types.SimpleNamespace(v=None))
W.record = lambda op, node, body, cause: facts.append((node, body)) if body.get("kind") == "run" else None
W.body_of = lambda n: n.get("body", {}) if n else {}

def check(name, cond, got=None):
    ok[0] = ok[0] and bool(cond); print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: %r" % (got,)))

s = object.__new__(W.Worker); s.op, s.wid, s.slots, s.run_failed, s.run_last, s.retried, s.restored, s.fe_left = "op", "wid", {}, {}, {}, {}, set(), {}
s.autos = {"slow": {"id": "slow", "rev": 1, "body": {"run_as": "me", "trigger": {"every": 86400, "retry": 600}}},
           "fast": {"id": "fast", "rev": 1, "body": {"run_as": "me", "trigger": {"every": 60}}},
           "evt": {"id": "evt", "rev": 1, "body": {"run_as": "me", "trigger": {"on": "create", "kind": "K"}}}}
ib = {"automation_rev": 1, "input": {}}
I = "00000000-0000-4000-8000-000000000001"

# writes: a run's own writes as run_as are counted, the worker's own are not
W.LOCAL.started, W.LOCAL.writes, W.LOCAL.run_as, W.LOCAL.item = "2026-12-11T22:00:00Z", 0, "me", I
W.act("me", [{"op": "node", "body": {}}, {"op": "link"}, {"op": "edit"}]); W.act("wid", [{"op": "node"}])
s.last_run("evt", ib, I, "done", None, None, {})
b = facts[-1][1]
check("a done run: one run fact on the automation", facts[-1][0] == "evt" and b["kind"] == "run" and b["state"] == "done", facts[-1])
check("it says started, ended, ok true and its writes (nodes and edits as run_as)", b["started"] == "2026-12-11T22:00:00Z" and b["ended"] and b["ok"] is True and b["writes"] == 2 and "error" not in b, b)
check("it fits automation.v1's run", A._run(b) is None, b)
s.last_run("evt", {"automation_rev": 1, "input": {"retry": 3}}, I, "failed", "x.y: the service answered 502", 2, {})
b = facts[-1][1]
check("a failed run: ok false, error is the reason word", b["ok"] is False and b["error"] == b["reason"] and b["retry"] is True and A._run(b) is None, b)

# volume: an every under an hour
n = len(facts)
s.last_run("fast", ib, I, "done", None, None, {}); s.last_run("fast", ib, I, "done", None, None, {})
f1 = len(facts) - n
s.last_run("fast", ib, I, "failed", "x", 0, {}); s.last_run("fast", ib, I, "failed", "x", 0, {})
f2 = len(facts) - n
s.last_run("fast", ib, I, "done", None, None, {})
f3 = len(facts) - n
check("every 60: the first done run of the hour is filed, the next is not", f1 == 1, f1)
check("every 60: each failed run is filed", f2 == 3, f2)
check("every 60: the done run after a failure (ok flips) is filed", f3 == 4, f3)
n = len(facts); s.last_run("evt", ib, I, "done", None, None, {}); s.last_run("evt", ib, I, "done", None, None, {})
check("no every under an hour: each run is filed", len(facts) - n == 2)

# trigger.retry
s.enqueue = lambda a, key, inp, depth, chain: queued.append((a["id"], key, inp))
s.fresh = lambda cid, by: {"id": cid, "by": by}
s.for_each_nodes = lambda a, fe, slot=0: []
for aid in s.autos: s.slots[aid] = (s.autos[aid]["body"]["trigger"].get("every"), int(time.time() // (s.autos[aid]["body"]["trigger"].get("every") or 1)))
s.run_failed = {"slow": time.time() - 700, "fast": time.time() - 7000}
s.schedules()
check("a failed slot with trigger.retry is queued again", [q[0] for q in queued] == ["slow"] and "/retry/" in queued[0][1] and queued[0][2].get("retry") is not None, queued)
s.schedules()
check("once each retry interval", len(queued) == 1, queued)
s.run_failed["slow"] = time.time() - 10; s.retried = {}; s.schedules()
check("not before the interval since the failure", len(queued) == 1, queued)
s.run_failed.clear(); s.retried = {}; s.schedules()
check("no retry once a run is done, and none where none is declared", len(queued) == 1, queued)
for t, want in (({"every": 86400, "retry": 600}, True), ({"every": 86400, "retry": 5}, False), ({"every": 60, "retry": 60, "for_each": {"kind": "K"}}, False)):
    try: A._trigger(t); got = True
    except A.Bad: got = False
    check("trigger %r is %s" % (t, "taken" if want else "refused"), got == want)
# 12 Dec 2026: the broker's own word in the reason; a refused run retries too; a refused run fact is filed on the item
check("reason: the broker's word is kept", W.reason_word("broker: c.list: service_caller_changed", "refused") == "broker refused: service_caller_changed",
      W.reason_word("broker: c.list: service_caller_changed", "refused"))
check("reason: free text from a broker is not", W.reason_word("broker: c.x: Upstream said 500 Oops", "failed") == "broker failed")
s.run_failed.clear(); s.last_run("slow", ib, I, "refused", "broker: c.x: undeclared_connection", 0, {})
check("a refused run arms the retry", "slow" in s.run_failed)
real = W.record
def picky(op, node, body, cause):
    if node == "slow": raise Fail(403)
    facts.append((node, body))
W.record = picky; n = len(facts); s.last_run("slow", ib, I, "refused", "broker: c.x: undeclared_connection", 0, {})
got = [f for f in facts[n:] if f[1].get("kind") == "run"]
check("the automation's node refusing the run fact: it is filed on the item", len(got) == 1 and got[0][0] == I and got[0][1].get("filed_on") == "item", got)
W.record = real
print("ALL PASS" if ok[0] else "SOME FAILED"); sys.exit(0 if ok[0] else 1)
