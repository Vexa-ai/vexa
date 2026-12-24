"""python3 installer/pkg/tests/install_after_test.py · install speed (17 Dec 2026), with no brain:
- the unpublish ops (an unlink of "all"'s see) leave the install's batch (wire.deferred, the tail moved to match) and are written
  after it, one a batch (wire.write_after): each fits the core's bound alone, a link already gone counts as done, a failure is
  said and never raised;
- a write the core rolled back for a deadlock or a brain-wide lock wait is sent once more (wire.write_retrying), once only;
- the install lock is first come, first served (hot.Lock's queue), and a dead waiter's ticket never holds the line.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import where  # noqa: F401  (puts brain/ on the path, as every test here)

from pkg import hot, wire

failures = 0


def check(name, ok, why=""):
    global failures
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else ": %s" % (why,)))
    failures += 0 if ok else 1


ALL = wire.EVERYONE
unpub = lambda n: {"op": "unlink", "src": ALL, "dst": "rel%d" % n, "kind": "see"}

# ── deferred ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
ops = [{"op": "node", "key": "a"}, unpub(1), {"op": "node", "key": "b"}, {"op": "node", "key": "release:x@2"}, unpub(2),
       {"op": "node", "key": "installed:x"}]
keep, tail, later = wire.deferred(ops, 3)
check("deferred: the unpublish ops leave the batch, in order", later == [unpub(1), unpub(2)] and len(keep) == 4, (keep, later))
check("deferred: the tail moves by the ones taken before it, so the release and Installed stay last together",
      tail == 2 and keep[tail]["key"] == "release:x@2", tail)
check("deferred: other unlinks stay (an «in» unlink, a see of another holder)",
      wire.deferred([{"op": "unlink", "src": "s", "dst": "d", "kind": "in"}, {"op": "unlink", "src": "g", "dst": "d", "kind": "see"}])[2] == [])
check("deferred: no tail stays None", wire.deferred(ops)[1] is None)


# ── write_retrying ────────────────────────────────────────────────────────────────────────────────────────────────────────
class Answers:
    """a core that answers each batch from a list: an exception text to raise, or None to take it"""
    batch_takes, batch_ops = set(), None

    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def call(self, tool, arguments):
        self.sent.append([op.get("dst") or op.get("key") for op in arguments["ops"]])
        a = self.answers.pop(0) if self.answers else None
        if a:
            raise wire.Refused(a)
        return {"results": [{"ok": True} for _ in arguments["ops"]]}


DEAD = json.dumps({"status": 503, "error": "a conflicting write ran at the same time: retry", "reason": "deadlock"})
WAIT = json.dumps({"status": 503, "error": "another write kept a brain-wide write lock for 3 s: retry", "reason": "lock_wait"})
BOUND = json.dumps({"status": 503, "error": "the transaction ran past the bound (30s): retry smaller", "reason": "bound"})
GONE = json.dumps({"status": 404, "error": "no such link the caller may end", "reason": "not_found"})
OTHER = json.dumps({"status": 403, "error": "refused", "reason": "not_allowed"})

for said, word in ((DEAD, "deadlock"), (WAIT, "lock wait")):
    c, slept = Answers(said, None), []
    wire.write_retrying(c, [{"op": "node", "key": "a"}], sleep=slept.append)
    check("a %s is sent once more, after a short wait" % word, len(c.sent) == 2 and slept == [wire.RETRY_WAIT], (c.sent, slept))
c, slept = Answers(DEAD, DEAD), []
try:
    wire.write_retrying(c, [{"op": "node", "key": "a"}], sleep=slept.append)
    check("a second deadlock stands", False)
except wire.Refused as e:
    check("a second deadlock stands: one retry only", len(c.sent) == 2 and "deadlock" in str(e), c.sent)
c = Answers(OTHER)
try:
    wire.write_retrying(c, [{"op": "node", "key": "a"}], sleep=lambda s: None)
    check("another refusal is not retried", False)
except wire.Refused:
    check("another refusal is not retried", len(c.sent) == 1, c.sent)
c, slept = Answers(DEAD, None), []
wire.write_bounded(c, [{"op": "node", "key": "a"}], sleep=slept.append)
check("write_bounded retries a deadlock too (the install's own batch)", len(c.sent) == 2, c.sent)


# ── write_after ───────────────────────────────────────────────────────────────────────────────────────────────────────────
class Costly:
    """a core where an unpublish op is so dear that two in one batch run past the bound"""
    batch_takes, batch_ops = set(), None

    def __init__(self, gone=(), broken=()):
        self.gone, self.broken, self.batches = set(gone), set(broken), []

    def call(self, tool, arguments):
        dsts = [op["dst"] for op in arguments["ops"]]
        self.batches.append(dsts)
        if len(dsts) > 1:
            raise wire.Refused(BOUND)
        if dsts[0] in self.gone:
            raise wire.Refused(GONE)
        if dsts[0] in self.broken:
            raise wire.Refused(OTHER)
        return {"results": [{"ended": True}]}


c = Costly(gone={"rel3"}, broken={"rel4"})
got = wire.write_after(c, [unpub(i) for i in range(1, 6)], sleep=lambda s: None)
check("write_after: one op a batch, never two together", all(len(b) == 1 for b in c.batches), c.batches)
check("write_after: written, gone and failed counted; a failure said, not raised",
      got["ops"] == 5 and got["written"] == 3 and got["gone"] == 1 and len(got["failed"]) == 1 and "rel4" in got["failed"][0], got)
check("write_after: nothing to write is nothing sent", wire.write_after(Costly(), []) == {"ops": 0, "written": 0, "gone": 0, "failed": []})


# ── a stale ticket: past its own deadline, it no longer holds the line ──────────────────────────────────────────────────────
tmp = tempfile.mkdtemp()
try:
    q = os.path.join(tmp, "brain.test.lock.queue")
    os.makedirs(q)
    stale = "%020d-%d-%d" % (1, int(time.time()) - hot.TICKET_MARGIN - 5, os.getppid())   # a live pid, but long past its wait
    open(os.path.join(q, stale), "w").close()
    open(os.path.join(q, "%020d-junk" % 2), "w").close()                                       # another shape: dropped
    t = time.time()
    with hot.Lock("https://brain.test", "me", wait=3, folder=tmp):
        took = time.time() - t
    check("a ticket past its own deadline (a reused or another user's pid) is dropped: the lock is taken at once", took < 1, took)
    check("a stale ticket and a ticket of another shape are gone", os.listdir(q) == [], os.listdir(q))
finally:
    shutil.rmtree(tmp)


# ── the lock's queue ──────────────────────────────────────────────────────────────────────────────────────────────────────
tmp = tempfile.mkdtemp()
try:
    brain_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    holder = subprocess.Popen([sys.executable, "-c",
                               "import sys, time; sys.path.insert(0, %r)\nfrom pkg.hot import Lock\n"
                               "with Lock('https://brain.test', 'first', folder=%r):\n print('held', flush=True); time.sleep(1.5)"
                               % (brain_dir, tmp)], stdout=subprocess.PIPE, text=True)
    holder.stdout.readline()
    # a dead waiter's ticket, oldest of all: it must not hold the line
    q = os.path.join(tmp, "brain.test.lock.queue")
    os.makedirs(q, exist_ok=True)
    open(os.path.join(q, "%020d-%d-%d" % (1, int(time.time()) + 60, 999999)), "w").close()
    order_file = os.path.join(tmp, "order")
    waiter = ("import sys, time; sys.path.insert(0, %r)\nfrom pkg.hot import Lock\n"
              "with Lock('https://brain.test', sys.argv[1], wait=10, folder=%r):\n"
              " open(%r, 'a').write(sys.argv[1] + '\\n'); time.sleep(0.3)")
    a = subprocess.Popen([sys.executable, "-c", waiter % (brain_dir, tmp, order_file), "A"], stderr=subprocess.DEVNULL)
    time.sleep(0.4)
    b = subprocess.Popen([sys.executable, "-c", waiter % (brain_dir, tmp, order_file), "B"], stderr=subprocess.DEVNULL)
    for p in (a, b, holder):
        p.wait(timeout=20)
    got = open(order_file).read().split()
    check("the lock: waiters go in the order they came, past a dead waiter's ticket", got == ["A", "B"], got)
    check("the lock: no ticket is left behind", os.listdir(q) == [], os.listdir(q))
finally:
    shutil.rmtree(tmp)

print("%d failed" % failures)
sys.exit(1 if failures else 0)
