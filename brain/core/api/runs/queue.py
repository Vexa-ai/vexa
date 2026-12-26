"""The queue: runs that wait are taken and done, on several threads of this process."""

import collections
import datetime
import threading
import time
import traceback

from core.api.language import clock
from core.api.language import triggers as language_triggers
from core.api.records import nodes as records_nodes
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.runs import chain as runs_chain
from core.api.runs import claim
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import state as runs_state
from core.api.runs import steps as runs_steps
from core.api.runs import triggers


def tick(w):
    """One turn of the queue loop: looks whether events wait at the queue's head, and wakes a runner when an item was written or named, and
    every CLAIM_S (RENEW_S when runs are claimed everywhere) for a lease that ran out. The runners take the items."""
    w.waits = w.events_open()
    with w.lk: named, w.queue_named = w.queue_named, False
    if named or w.enq or not w.L.up or time.monotonic() >= w.next_claim:
        w.enq = False; w.kick(); w.next_claim = time.monotonic() + (runs_state.RENEW_S if runs_state.EVERYWHERE else runs_state.CLAIM_S)


def lease(queue):
    """What a claim asks for. When one process claims, a lease outlasts the longest run (10 steps, 3 tries of 20 s each). When every process
    does, it is short and renewed."""
    return {"queue": queue, "seconds": runs_state.LEASE_S, "in_order": True} if runs_state.EVERYWHERE else {"queue": queue, "seconds": 3600}


NOT_OURS = ("23514", "42501")     # core_renew's refusals: done, or another's lease; not to be seen any more


class NotBegun(Exception):
    """the core was busy before the run's first step: nothing of it is written or sent, so it may be tried again"""


class Kept:
    """a claimed item's lease renewed while its run goes on. `lost` once the database says it is no longer this run's, or once it ran out
    unrenewed: the item may be taken again, so this run writes nothing more (steps.py) and its end is refused"""
    def __init__(s, wid, c): s.wid, s.c, s.end, s.lost, s.until = wid, c, threading.Event(), False, time.monotonic() + runs_state.LEASE_S
    def __enter__(s):
        context.LOCAL.kept = s
        if runs_state.EVERYWHERE: threading.Thread(target=s.keep, daemon=True, name="worker-lease").start()
        return s
    def __exit__(s, *a): s.end.set(); context.LOCAL.kept = None
    def keep(s):
        while not s.end.wait(runs_state.RENEW_S):
            asked = time.monotonic()
            try: claim.renew(s.wid, s.c["item"], s.c["lease"], runs_state.LEASE_S); s.until = asked + runs_state.LEASE_S
            except Exception as e:
                s.lost = s.lost or getattr(e, "sqlstate", None) in NOT_OURS or time.monotonic() + runs_state.RENEW_S >= s.until
                if not s.end.is_set(): runs_state.bump("errors"); print("worker: a lease was not renewed (%s)" % type(e).__name__, flush=True)


class Queue:

    def kick(s, n=1):
        """Wakes up to n runners to claim. Never blocks; tokens beyond the number of runners are dropped."""
        with s.cv: s.kicks = min(s.kicks + n, s.nrun()); s.cv.notify(n)

    def nrun(s):
        """How many runners this process starts: RUNNERS, but never more than the request pool's maximum less POOL_KEEP, so the loops and
        the API's requests always find a free connection. Raise the pool and the runners follow."""
        if getattr(s, "_nrun", None) is None:
            p = postgres.pool; pmax = getattr(p, "max_size", None)
            s._nrun = runs_state.RUNNERS if not isinstance(pmax, int) else max(1, min(runs_state.RUNNERS, pmax - runs_state.POOL_KEEP))
        return s._nrun

    def start_runners(s):
        """Starts nrun() runner threads, once in a process. They claim only while may_claim()."""
        while len(s.runners) < s.nrun():
            t = threading.Thread(target=s.runner, args=(len(s.runners),), daemon=True, name="worker-runner-%d" % len(s.runners))
            s.runners.append(t); t.start()

    def runner(s, k):
        """One runner thread. Idle, it waits for a kick (an item written, the queue named, or the queue loop's own interval). Woken, it
        claims and runs until the queue gives nothing, and wakes one more runner for each item it takes: a backlog spreads over all runners,
        and an empty queue costs one claim. Leases make claims safe, and claim_lk keeps them in the queue's order. Items of one order key
        run one at a time, in that order."""
        context.AGENT.v = "worker"
        while not s.stop:
            with s.cv:
                while not s.kicks and not s.stop: s.cv.wait(1.0)
                if s.stop: return
                s.kicks -= 1
            if not s.may_claim(): continue
            with runs_state.CL: runs_state.RUN["busy"] += 1
            try:
                while s.may_claim():
                    r = s.claim_one()
                    if not r: break
                    s.kick()   # took one: the next runner claims the next
                    if r is not runs_state.HANDED: s.run_held(*r)
            except Exception:
                with runs_state.CL: figures.PHASES["work"] += 1; runs_state.C["errors"] += 1
                print("worker: runner %d failed (counted); it waits for the next kick" % k, flush=True); traceback.print_exc()
                time.sleep(s.tick)
            finally:
                with runs_state.CL: runs_state.RUN["busy"] -= 1

    def say_queue(s, there):
        """Says once when the worker finds no work queue (worker:queue, which a package makes) and once when it is there again: a brain
        without that package runs no queued work, and that is no fault to print at every claim. Each such claim is still counted in
        errors, since a queue the worker no longer sees answers the same"""
        if getattr(s, "queue_there", True) == there: return
        s.queue_there = there
        print("worker: %s" % ("the work queue is there: queued runs are claimed" if there else
                               "no work queue the worker sees (worker:queue, made by a package; or the worker lost sight of it); nothing is claimed until"
                               " it sees one"), flush=True)

    def may_claim(s):
        """This process may claim now: the last look found it so (s.active) and, while the listener is up, it still holds the lock that
        makes it lead. That is read from memory, so a lock lost between two turns stops the runners at once. With EVERYWHERE the lock is not
        needed."""
        L = getattr(s, "L", None)
        return s.active and not s.stop and (runs_state.EVERYWHERE or L is None or not L.up or bool(L.leader))

    def claim_one(s):
        """One claim, under claim_lk, so claims in this process follow the queue's order -> None (nothing to claim, or HELD_MAX items
        already wait behind held keys), HANDED, or (claim, order key). The order key is serial_of's: the item's trigger node, or a hook
        item's own event; None for a schedule slot without a node. An item whose key another runner holds is handed to that runner, and this
        one claims on, so no runner waits for another. With EVERYWHERE no key is held here: the database's claim keeps the order."""
        context.AGENT.v = "worker"
        with s.claim_lk:
            if s.waiting >= runs_state.HELD_MAX: return None   # bounded, so few leases are held unrun
            try: c = claim.claim(s.wid, lease(s.queue))
            except errors.Fail as f:
                if getattr(f, "claimed", None): s.give_back([f.claimed])   # claimed, and its item not read now
                if getattr(f, "no_queue", False):   # nothing to claim from: said once, and counted at every claim
                    runs_state.bump("errors"); s.say_queue(False); return None
                raise RuntimeError("claim: %s %s" % (f.status, f)) from f
            s.say_queue(True)
            if not c: return None
            with runs_state.CL: runs_state.C["claims"] += 1; runs_state.SEEN["claim_at"] = clock.now_text()
            b = records_nodes.body_of(c); inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            tgt = s.serial_of(b, inp)
            if not language_triggers.is_slot(b.get("trigger")):
                # an event item, open until done, for /readyz only; run_one sets its node's own time
                with runs_state.CL: s.open_ev[c["item"]] = time.time()
            if tgt is None or runs_state.EVERYWHERE: return c, None   # the claim itself keeps a key's items in order
            if tgt in s.holding:
                s.holding[tgt].append(c); s.waiting += 1; return runs_state.HANDED
            s.holding[tgt] = collections.deque(); return c, tgt

    def serial_of(s, b, inp):
        """The key a claimed item runs in order under (triggers.order_of). For an automation not loaded here: its node."""
        return triggers.order_of(s.autos.get(b.get("automation")), inp)

    def next_of(s, tgt):
        """The next item handed to the runner that holds tgt, in claim order. None: none is left, and tgt is let go."""
        if tgt is None: return None
        with s.claim_lk:
            q = s.holding.get(tgt)
            if q: s.waiting -= 1; return q.popleft()
            s.holding.pop(tgt, None); return None

    def run_held(s, c, tgt):
        """Runs a claimed item, then each item handed to this runner for the same key, in claim order, until none is left. A failure in one
        is counted and the next goes on, so no handed item is left behind a failure."""
        while c is not None:
            try:
                with Kept(s.wid, c): s.run_one(c)
            except NotBegun: s.give_back([c])   # the process is stopping: another one runs it
            except Exception:
                with runs_state.CL: figures.PHASES["work"] += 1; runs_state.C["errors"] += 1
                print("worker: an item's run or done failed (counted); its lease runs out and it is claimed again", flush=True); traceback.print_exc()
            finally:
                with runs_state.CL: s.open_ev.pop(c["item"], None)   # done or given up: no longer an open event item
            if s.stop:   # what is handed and not started is given back
                with s.claim_lk:
                    q = s.holding.pop(tgt, None) if tgt is not None else None
                    s.waiting -= len(q or ())
                s.give_back(list(q or ()))
                return
            c = s.next_of(tgt)
            if c is not None: s.kick()   # room under HELD_MAX again: a runner claims on

    def run_one(s, c):
        """One claimed item. While the core is busy and no step of the run has begun, it is tried again after each pause of BUSY_WAITS, by
        the runner that has its key, so the items of one key keep their order; after the last pause it is filed as failed. Once the lease
        is lost it is left to the run that has the item now, which files what happened. Within BUSY_CUT_S of an item that went through
        every pause of BUSY_WAITS before its first step and was still busy (not cut off at its own bound), the core is taken as overloaded:
        an item gets only the first BUSY_STEP pauses, so the runners do not all sleep."""
        waits = runs_state.BUSY_WAITS if time.monotonic() >= getattr(s, "busy_cut_till", 0.0) else runs_state.BUSY_WAITS[:runs_state.BUSY_STEP]
        for wait in waits:
            try: return s.run_once(c)
            except NotBegun:
                runs_state.bump("retried")
                if not s.pause(wait): raise
                if runs_steps.lease_lost(): return
        s.run_once(c, last=True, full=waits is runs_state.BUSY_WAITS)

    def pause(s, wait):
        """Sleeps wait seconds, unless the process stops -> False when it stops."""
        till = time.monotonic() + wait
        while time.monotonic() < till and not s.stop: time.sleep(0.1)
        return not s.stop

    def run_once(s, c, last=False, full=False):
        """One claimed item: guard, run, done. An unexpected error ends the item as failed, so no item is claimed and failed for ever. The
        core busy before the first step: NotBegun, unless this is the last try."""
        context.AGENT.v = "worker"
        item, lease = c["item"], c["lease"]
        # for the run fact (last_run)
        context.LOCAL.started, context.LOCAL.writes, context.LOCAL.applied, context.LOCAL.run_as, context.LOCAL.item, context.LOCAL.auto = clock.now_text(), 0, 0, None, item, None
        context.LOCAL.eff = context.LOCAL.hands = None; context.LOCAL.fact_source = ""   # a run's own state, per thread, fresh for each item
        cause_of = lambda b: runs_chain.item_cause(b.get("automation") or item, b.get("automation_rev"), item, b.get("depth"), chain=b.get("chain"))
        ib = records_nodes.body_of(c) if c.get("body") else {}; cause = cause_of(ib)   # as claimed, until it is read
        try:
            try:
                it = records_nodes.node_or_none(s.op, item); ib = records_nodes.body_of(it) if it else {}; cause = cause_of(ib)
                if it: s.aged(item, it.get("at"))
                why = s.guard(it, ib)
                if why:
                    runs_state.bump("refused"); res = {"refused": why}
                    loading.record(s.wid, item, {"op": "refused", "why": why}, cause)
                    # an ended automation is not in s.autos; its last run still says why
                    if str(ib.get("automation")) in s.autos or why == loading.ENDED:
                        s.last_run(str(ib["automation"]), ib, item, "refused", why, None, cause)
                else:
                    res = s.run(item, ib)
            except Exception as e:
                busy = isinstance(e, errors.Fail) and errors.for_now(e)
                if busy and not (last or item in s.begun): raise NotBegun from e
                if busy and full and item not in s.begun and (getattr(e, "extra", None) or {}).get("reason") != "bound":
                    s.busy_cut_till = time.monotonic() + runs_state.BUSY_CUT_S   # the core itself busy past every pause: the next items wait less
                runs_state.bump("errors"); runs_state.bump("failed"); traceback.print_exc()
                res = {"failed": outcomes.BUSY % e.status if busy else "internal error (%s)" % type(e).__name__}
                # with the lease lost, the run that holds the item now files what happened
                if str(ib.get("automation")) in s.autos and not runs_steps.lease_lost():
                    s.last_run(str(ib["automation"]), ib, item, "failed", res["failed"], None, cause)
            s.done(item, lease, res)
        finally: context.LOCAL.auto = context.LOCAL.eff = context.LOCAL.hands = None; s.begun.discard(item)

    def done(s, item, lease, res):
        """The item's end. Refused for now, it is tried again after each pause of BUSY_WAITS while the lease is this run's: an item left
        open is claimed again and its whole run made again."""
        a = {"item": item, "lease": lease, "result": res}
        for wait in runs_state.BUSY_WAITS:
            try: return claim.done(s.wid, a)
            except errors.Fail as f:
                if not errors.for_now(f) or runs_steps.lease_lost() or not s.pause(wait): raise
        return claim.done(s.wid, a)

    def aged(s, item, at):
        """An open event item's age counts from when its node was made (/readyz)."""
        try: t = datetime.datetime.fromisoformat(str(at).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError): return
        with runs_state.CL:
            if item in s.open_ev: s.open_ev[item] = t

    def give_back(s, items, until=None):
        """Each claimed item not started goes back to the queue (core_release: its lease ends at once), so another worker claims it without
        waiting for the lease. One refused or failing is left to its lease. until: a monotonic deadline, as a stop has only seconds. -> how
        many were given back"""
        n = 0
        for c in items:
            if until is not None and time.monotonic() > until: break
            try:
                if claim.release(s.wid, {"item": c["item"], "lease": c["lease"]}).get("released"): n += 1
            except Exception: traceback.print_exc()
            with runs_state.CL: s.open_ev.pop(c["item"], None)
        with runs_state.CL: runs_state.C["released"] += n
        return n

    def stopping(s, seconds=5.0):
        """The process is stopping: no runner claims or takes a handed item again, and every item handed and not started is given back at
        once. An item a runner has begun is left to its run or its lease."""
        with s.claim_lk:
            s.stop = True
            handed = [c for q in s.holding.values() for c in q]
            for q in s.holding.values(): q.clear()
            s.waiting = 0
        with s.cv: s.cv.notify_all()
        n = s.give_back(handed, time.monotonic() + seconds)
        print("worker: stopping, %d of %d handed items given back" % (n, len(handed)), flush=True)
        return n

    def work(s):
        """Claims and runs queued items on the caller's thread until none is left, or WORK_ITEMS or WORK_S is reached. The loops do not call
        it: the runners do the queue."""
        t0, n = time.monotonic(), 0
        while not s.stop:
            if n >= runs_state.WORK_ITEMS or time.monotonic() - t0 >= runs_state.WORK_S:
                s.enq = True; return
            r = s.claim_one()
            if not r: return
            n += 1
            if r is not runs_state.HANDED: s.run_held(*r)

    def events_open(s):
        """Whether event items wait unclaimed at the queue's head: the runners can take no more (all busy, or HELD_MAX items handed and
        waiting) and the head is an event item. Items claimed and running do not count: under steady hook traffic the schedules would never
        run, and a missed slot is lost, as a schedule queues only its current one. The head is read by a dry claim (rolled back, nothing
        written), at most every PEEK_S and only while the runners can take no more. The oldest open event item is kept for seen() only."""
        with runs_state.CL: ev = list(s.open_ev.values()); busy = runs_state.RUN["busy"]
        if busy < s.nrun() and s.waiting < runs_state.HELD_MAX: s.head = None   # a runner can take more: nothing waits unclaimed
        elif time.monotonic() >= s.peek_due:
            s.peek_due = time.monotonic() + runs_state.PEEK_S
            try:
                with s.claim_lk: c = claim.claim(s.wid, dict(lease(s.queue), seconds=1), dry=True)
                h = None
                if c and not language_triggers.is_slot(records_nodes.body_of(c).get("trigger")):
                    try: h = datetime.datetime.fromisoformat(str((records_nodes.node_or_none(s.op, c["item"]) or {}).get("at")).replace("Z", "+00:00")).timestamp()
                    except (TypeError, ValueError, errors.Fail): h = time.time()   # it waits, whenever it was made
                s.head = h
            except Exception as e:
                runs_state.bump("errors"); print("worker: the queue's head was not read (%s)" % type(e).__name__, flush=True); s.head = None
        ts = ev + ([s.head] if s.head else [])
        with runs_state.CL: figures.QSEEN["event_items_open"], figures.QSEEN["oldest_open_event_at"], figures.QSEEN["at"] = bool(ts), (min(ts) if ts else None), time.time()
        return s.head is not None

    def again(s, word):
        """Called when declared rights were added: each item an automation refused for that reason word (RIGHTS_WORD) is queued once more
        under a new key, its trigger plus /again-<generation>, with its own input and depth. The run checks everything again, as any run
        does. The items are found by each automation's newest run facts. -> how many"""
        gen, n = runs_state.AGAIN[0] + 1, 0   # the count goes on once every item is queued: a pass done again uses the same keys
        for aid, a in list(s.autos.items()):
            last = {}   # per trigger node: the run of its newest event, whose input is still current
            for f in (records_nodes.node_or_none(s.hand(aid), aid, ["run"]) or {}).get("facts", []):
                b = f.get("body") if isinstance(f.get("body"), dict) else {}
                it = b.get("item")
                if not it or any(it == x[1] for x in last.values()): continue
                ib = records_nodes.body_of(records_nodes.node_or_none(s.op, it) or {}) or {}; inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
                if ib.get("automation") != aid or not isinstance(ib.get("trigger"), str) or not isinstance(inp.get("event"), int): continue
                k = inp.get("node")
                if k in last and last[k][0] >= inp["event"]: continue
                last[k] = (inp["event"], it, b, ib)
            # Only a node whose newest event was refused for the word; never an again item, and never a next item, because again() of the
            # first item uses the next keys again. A next item's newer run fact can hide a refused first item from this loop. That is the
            # safer side: running the first item again would write its first records again.
            for k, (ev, it, b, ib) in last.items():
                if b.get("state") != "refused" or b.get("reason") != word or "/again-" in ib["trigger"] or "/next-" in ib["trigger"]: continue
                t = triggers.trigger_of(a, ib.get("input"))
                fs = (records_nodes.node_or_none(s.op, k, [t["fact_kind"]] if t.get("on") == "fact" and t.get("fact_kind") else None) or {}).get("facts") or []
                # The node has a newer fact, perhaps one no run tells of (a false `when` writes none). Its newest fact is the input now,
                # never this one.
                if any(isinstance(f.get("id"), int) and f["id"] > ev for f in fs): continue
                ch = ib.get("chain") if runs_chain.valid_chain(ib.get("chain")) else s.fresh("again:%s" % it, s.op)
                s.enqueue(a, "%s/again-%d-%d" % (ib["trigger"], runs_state.AGAIN[1], gen), ib.get("input") or {}, ib.get("depth") or 1, ch); n += 1
        runs_state.AGAIN[0] = gen
        if n: print("again: %d refused items queued once more (%s)" % (n, word), flush=True)
        return n
