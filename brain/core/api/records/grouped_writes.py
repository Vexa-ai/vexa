"""Uses of a limit that arrive together are written together.
A usage fact ({"meter": k, "use": n}) on a gated node holds that node's meter row lock until its commit is flushed, so callers on one
hot node go one flush at a time. Here, single usage writes to the SAME node that arrive while one transaction for that node is in
flight are taken together into the next transaction:
  * each write runs in its own SAVEPOINT, with its own caller named (transaction.act_as) and through the same
    op_fact as an unbatched write: the same visibility/right checks, the same gate trigger in the database, the same walls.
    The gate's exactness is the trigger's; batching only changes how many writes share one COMMIT.
  * one write's refusal (VX001 over the limit) or error rolls back only its savepoint; the others go on. A write that waited on the
    node's lock until lock_timeout leaves no time to wait again: the writes after it in the batch get the same error without running,
    so those before it commit.
  * every caller gets its reply only after COMMIT returned (so with synchronous_commit on, only after the flush). If COMMIT fails,
    every caller in that batch gets an error and none is acknowledged.
  * a node with no transaction in flight starts one at once (a batch of 1: no added wait); different nodes never wait on each other.
No rule lives here.
"""

import psycopg
import threading

from core.api.records import needs_above
from core.api.records import operations
from core.api.request import errors
from core.api.request import transaction

MAX = 64                # usage facts written in one transaction
WAIT_S = 30.0           # a waiting write still in the queue after this is taken out and answered 503
WAIT_MAX = 8 * MAX      # writes waiting on one record; one more is answered 503 at once instead of holding a thread

_lock = threading.Lock()
_queues: dict = {}              # node -> list of pending _Item; present while a leader for that node is running
stats = {"batches": 0, "writes": 0}


class _Item:
    __slots__ = ("caller", "op", "done", "result", "error", "lead")
    def __init__(s, caller, op): s.caller, s.op, s.done, s.result, s.error, s.lead = caller, op, threading.Event(), None, None, False


def wants(ops, pre):
    """batch only a single usage fact with no pre-check: everything else is the plain write() path"""
    if pre is not None or len(ops) != 1: return False
    a = ops[0]
    return a.get("op") == "fact" and isinstance(a.get("body"), dict) and "meter" in a["body"] and "use" in a["body"] \
        and isinstance(a.get("node"), str) and not a["node"].startswith("$")


def submit(caller, op):
    """-> op_fact's result, or raises exactly what write() would raise (Fail with the HTTP status)"""
    node = transaction.U(op.get("node"), "node")
    it = _Item(caller, op)
    with _lock:
        q = _queues.get(node)
        if q is not None and len(q) >= WAIT_MAX: raise errors.Fail(503, "busy, retry")   # this record has enough waiting already
        if q is not None: q.append(it); lead = False          # a transaction for this node is in flight: join the next one
        else: _queues[node] = [it]; lead = True
    while True:
        if lead: _lead(node, it)
        if not it.done.wait(WAIT_S):
            with _lock:
                q = _queues.get(node)
                if q is not None and it in q: q.remove(it); raise errors.Fail(503, "busy, retry")   # never run: nothing written
            it.done.wait()                                                    # already in a running batch: its answer comes
        if not it.lead: break
        it.lead = False; it.done.clear(); lead = True                         # handed the node: run the next batch (this item is in it)
    if it.error is not None:
        e = it.error
        if isinstance(e, errors.Fail): raise transaction.refused(caller, e.extra["id"]) if e.status == 0 else e   # op_fact's Fail(0), as write() resolves it
        if isinstance(e, psycopg.Error): raise errors.db_fail(e, caller, [node])
        raise errors.Fail(500, "server error")
    return it.result


def _lead(node, me):
    """run ONE batch for this node (it holds `me`), then hand the node to the first caller still waiting, or release it.
    Handing over (not looping) means a leader's own reply never waits behind later callers' batches."""
    with _lock:
        batch = _queues[node][:MAX]; del _queues[node][:len(batch)]
    _run(batch)
    with _lock:
        q = _queues[node]
        if q: nxt = q[0]; nxt.lead = True; nxt.done.set()
        else: del _queues[node]


def _run(batch):
    res = [None] * len(batch)
    waited = None                                             # a write that waited on the node's lock until lock_timeout
    try:
        with transaction.shared() as c:                       # inside the leading request's bound, cancelled at it
            for i, it in enumerate(batch):
                if waited is not None: res[i] = ("err", waited); continue   # the same lock, and no time left to wait: the same answer
                try:
                    with c.transaction():                 # a savepoint for each caller
                        transaction.act_as(c, it.caller)
                        res[i] = ("ok", operations.op_fact(c, it.op, {})[0])
                except (errors.Fail, psycopg.Error) as e:
                    res[i] = ("err", e)
                    if isinstance(e, psycopg.errors.LockNotAvailable): waited = e
        # COMMIT has returned here (the transaction exited without error)
        stats["batches"] += 1; stats["writes"] += len(batch)
        for it, (k, v) in zip(batch, res, strict=False):
            if k == "ok": it.result = v
            else: it.error = v
    except Exception as e:                                                        # COMMIT (or the connection) failed: nobody is acknowledged
        for it in batch: it.error = e
    finally:
        for it in batch: it.done.set()
