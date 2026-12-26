"""The worker: started with the API, stopped with it. It runs four loops, each on a thread of its own, and holds no rule of any of them.

  triggers    something changed, or a service called: a run is queued
  schedules   the time came: a run is queued
  queue       a queued run is taken and done, on several threads
  upkeep      what is due by the clock is ended or caught up

So a slow listing holds no event back, and a long cleaning no schedule. A loop's turn is the function `tick` of its file."""

import os
import threading
import time
import traceback
import uuid

from core.api.connections import calls
from core.api.language import clock
from core.api.records import changes
from core.api.records import keys as records_keys
from core.api.records import listener
from core.api.records import nodes as records_nodes
from core.api.records import settings
from core.api.request import context
from core.api.request import time_bound
from core.api.request import transaction
from core.api.runs import agent_step
from core.api.runs import claim
from core.api.runs import fan_out
from core.api.runs import loading
from core.api.runs import queue
from core.api.runs import repeat
from core.api.runs import schedules
from core.api.runs import state as runs_state
from core.api.runs import steps as runs_steps
from core.api.runs import steps_mapping
from core.api.runs import steps_request
from core.api.runs import steps_sealed
from core.api.runs import steps_totals
from core.api.runs import triggers
from core.api.runs import upkeep

LOOPS = {"triggers": triggers.tick, "schedules": schedules.tick, "queue": queue.tick, "upkeep": upkeep.tick}
ALWAYS = ("upkeep",)      # what time ends is ended while automations are switched off too

class Worker(loading.Loading, triggers.Triggers, schedules.Schedules, fan_out.FanOut, repeat.Repeat, claim.Claiming, queue.Queue, runs_steps.Steps, steps_sealed.SealedSteps, steps_totals.TotalSteps, steps_mapping.MappingSteps, steps_request.RequestSteps, agent_step.AgentStep, upkeep.Upkeep):
    def __init__(s, operator, tick=2.0):
        s.op = operator; s.tick = tick; s.win = None; s.autos = {}; s.stop = False; s.vals = {}; s.known = set(); s.live = None
        s.coll = records_keys.key_id(operator, "worker:automations"); s.queue = records_keys.key_id(operator, "worker:queue")
        # What the change listener named since a loop's last turn (core/api/records/listener.py). Each starts true: the first turn reads
        # all.
        s.changed = s.dirty = s.queue_named = True; s.enq = False; s.next_claim = 0.0; s.slots = {}; s.sched_why = {}; s.retry_at = {}; s.run_failed = {}; s.run_last = {}; s.retried = {}; s.unread = {}; s.restored = set(); s.fe_left = {}; s.fe_pos = {}; s.lk = threading.Lock()
        # more: the last read of the stream stopped before now, so the next turn reads on. next_read: when the stream is read with nothing
        # named.
        s.more = False; s.next_read = 0.0; s.again_due = False
        # fire_busy: (event id, run_as) -> how many turns running it was refused for now, and the automations left out (busy_past)
        s.fire_busy = {}; s.firing = None; s.firing_node = False
        s.busy_cut_till = 0.0   # until then an item refused for now gets only the first BUSY_STEP pauses (queue.run_one)
        s.list_busy = {}   # automation -> how many listings running were refused for now, across slots: not_listed
        # where the operator kept the stream place, read while the worker has kept none of its own
        s.place_op = records_keys.key_id(operator, "worker:place")
        s.place = records_keys.key_id(records_keys.key_id(operator, "core:worker"), "worker:place"); s.place_made = False; s.next_save = 0.0
        s.next_lapse = 0.0; s.clock_named = True; s.held = None   # when the upkeep's clock() next asks the core for lapsed grants
        s.wid = None; s.since = None   # the worker's identity (core_worker()) and when its node was made; set by on()
        # spent: starter -> times of the items queued for it in the last minute (chain_work_per_minute). eff: automation -> its limits
        s.spent = {}; s.eff = {}; s.lim_why = None; s.over = {}; s.pruned = 0.0; s.stop_at = {}
        # key: {id: (rev, ended)} of the automations the last load() read and of their run_as identities; None: unknown, and the next window
        # looks at the facts on them instead. idents: those identities. why: what set dirty. auto_named: an automation or an identity was
        # named since the last window (only counted: the key decides).
        s.key = None; s.idents = set(); s.why = "other"; s.auto_named = False
        # The runners' state. cv and kicks: wake tokens (kick()). claim_lk: one claim at a time in this process, so claims follow the
        # queue's order. holding: order key -> the items handed to the runner that holds it, in claim order. waiting: how many are handed
        # (HELD_MAX at most). open_ev: event items claimed and not done -> their time, for /readyz only. active: runs may be claimed in this
        # process.
        s.wake = threading.Event(); s.cv = threading.Condition(); s.kicks = 0; s.claim_lk = threading.Lock(); s.holding = {}; s.waiting = 0; s.open_ev = {}; s.active = False
        s.load_lk = threading.RLock(); s.pm_lk = threading.Lock(); s.runners = []; s.head = None; s.peek_due = 0.0
        s.reading = threading.Lock()   # held while the stream is read
        s.caught_up = False   # the stream was read to its end: the schedules wait for it, so no slot is queued ahead of an event
        s.put_off = False   # a schedules pass was put off: it is woken when the stream is read to its end
        s.waits = False   # event items wait at the queue's head: the schedules wait for them too
        s.ends_named = True   # a change was named since the upkeep last looked for what ended with it
        s.wakes = {"triggers": s.wake, "schedules": threading.Event(), "queue": threading.Event(), "upkeep": threading.Event()}
        s.begun = set()   # the items whose runs have begun their steps
        s.asked = {}   # when a slot's run may next be looked up, for one that another process ran
        s.lead_lk = threading.Lock(); s.lead_till = 0.0; s.first = False   # first: this process leads

    def is_own(s, n):
        """Whether n is one of the worker's own automations or identities"""
        return n in s.autos or n in s.known or n in s.idents

    def named(s, nodes):
        """The change listener's call, on its thread; it never blocks. Marks which of the worker's reads may be stale. None: any node may
        have changed."""
        with s.lk:
            if nodes is None: s.changed = s.dirty = s.queue_named = s.ends_named = True; s.why = s.why or "other"
            elif not nodes: return
        if nodes is None or s.queue in nodes: s.kick()   # an item was written: a runner claims
        # The loops read what was named at once, not after their sleep. Names of the worker's own automations and identities alone do not
        # wake them: every run writes a fact on its automation, and the loops would wake themselves without end.
        if nodes is None or any(not s.is_own(n) for n in nodes):
            for wake in s.wakes.values(): wake.set()
        if nodes is None: return
        with s.lk:
            s.changed = s.ends_named = True
            s.clock_named = True   # a new grant may end sooner than the time the core gave last
            live = s.live or ()
            # a landing names "all"; a link filed into a live Setup names the Setup
            if loading.EVERYONE in nodes or any(n in live for n in nodes):
                if not s.dirty: s.why = "setup"
                s.dirty = True
            elif s.coll in nodes:
                if not s.dirty: s.why = "other"
                s.dirty = True
            # A named automation or identity is no reason to read them all again: a run fact names its automation on every run. The next
            # window compares revisions (moved()), which a fact never changes.
            if any(s.is_own(n) for n in nodes): s.auto_named = True
            if s.queue in nodes: s.queue_named = True

    def on(s):
        """Whether automations run: the core setting worker_on is exactly true, the operator's Limits record is valid, BRAIN_OPERATOR is the
        database's operator, and the database's worker identity is the operator's seed key core:worker, which can read itself. The
        identities, and that the database has the stream functions the worker reads with (changes.NEEDS), are checked once in a process;
        a mismatch is refused loudly and holds until the process ends. A brain whose worker
        identity is not made yet gets it from core_worker_ensure() first."""
        try: s.vals = {k: settings.core_setting(k) for k in ("worker_on", "broker_identity")}
        except Exception: s.vals = {}; return False
        # core_broker_ok, read again each time: a broker with operator rights counts as none. A check refused for now is no answer: the
        # turn is skipped, so hook events are not held and no hook automation is told the identity is unset
        try:
            if s.vals.get("broker_identity") is not None and not calls.broker_ok_now(s.vals["broker_identity"]): s.vals["broker_identity"] = None
        except Exception: s.vals = {}; return False
        if s.vals.get("worker_on") is not True: return False
        if not s.limits(): return False
        if getattr(s, "op_ok", None) is None:
            with transaction.tx(transaction.ALL) as c:
                if c.execute("SELECT to_regprocedure('core_worker_ensure()') IS NOT NULL").fetchone()[0]: c.execute("SELECT core_worker_ensure()")
                op, w = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END, "
                                  "CASE WHEN to_regprocedure('core_worker()') IS NULL THEN NULL ELSE core_worker() END").fetchone()
                whole = changes.has_needs(c) is not False
            want = records_keys.key_id(s.op, "core:worker")
            n = records_nodes.node_or_none(want, want) if w is not None and str(w) == want else None   # an identity reads itself
            s.op_ok = op is not None and str(op) == s.op and bool(n)
            if s.op_ok: s.wid, s.since = want, n["at"]   # never edited, so `at` is when it was made
            if not s.op_ok: print("worker: REFUSING to run: BRAIN_OPERATOR %s and worker identity %s are not the database's (%s, %s)" % (s.op, want, op, w), flush=True)
            if not whole:   # the window would end inside no transaction: no automation runs rather than some read half
                print("worker: REFUSING to run: the database lacks %s, or this login may not run them; the worker reads the change"
                      " stream with them, so no automation runs"
                      " until a process starts on a database that has them" % " and ".join(changes.NEEDS), flush=True)
                s.op_ok = False
        return s.op_ok

    def leads(s):
        """(this process leads, automations run here). Each loop asks before its turn; the answer is kept for half a tick. One process at a
        time leads, whether the listener is up or down. Runs are claimed only in that process, or in every process when
        runs_state.EVERYWHERE is set."""
        with s.lead_lk:
            now = time.monotonic()
            if now < s.lead_till: return s.first, s.active
            try:
                s.first = s.L.alone(); on = (s.first or runs_state.EVERYWHERE) and s.on()
            except Exception:
                s.active = False   # no runner claims until a later turn finds that runs may be claimed here
                with s.lk: s.changed = s.dirty = s.queue_named = True   # everything is read again
                raise
            s.active = on; s.lead_till = now + s.tick / 2
            with runs_state.CL: runs_state.C["on"], runs_state.C["standby"] = int(on and s.first), int(not s.first)
            return s.first, on

    def turn(s, name):
        """One turn of one loop. The process that leads runs all four, and only the upkeep while automations are off. A process that does
        not lead runs only the queue, and only when runs are claimed everywhere."""
        first, on = s.leads()
        if (first and (on or name in ALWAYS)) or (on and name == "queue"): LOOPS[name](s)
        return first and on

    def repeat_turns(s, name):
        """Turn after turn, every `tick` seconds or as soon as a change is named, WAKE_GAP_S apart at least. A failed turn is counted, and
        the next one is taken."""
        context.AGENT.v = "worker"; wake = s.wakes[name]
        while not s.stop:
            t0 = time.monotonic(); wake.clear(); on = False   # a name that comes during this turn wakes the next one at once
            try: on = s.turn(name)
            except Exception: runs_state.bump("errors"); traceback.print_exc()
            if name == "triggers":
                with runs_state.CL: runs_state.SEEN["tick_ms"], runs_state.SEEN["tick_at"] = round((time.monotonic() - t0) * 1000), clock.now_text()
                if on: runs_state.bump("ticks")
            wake.wait(max(0.0, s.tick - (time.monotonic() - t0)))
            time.sleep(max(0.0, runs_state.WAKE_GAP_S - (time.monotonic() - t0)))

    def loop(s):
        """Starts the runners and the four loops; this thread's own is the triggers. A turn reads what the change listener named, or
        everything while the listener is down. With nothing named, the stream and the queue are still read every CLAIM_S."""
        L = listener.ensure(listener.dsn()); L.subscribe_nodes(s.named); s.L = L
        s.start_runners()
        for name in LOOPS:
            if name != "triggers": threading.Thread(target=s.repeat_turns, args=(name,), daemon=True, name="worker-" + name).start()
        s.repeat_turns("triggers")


def stop(seconds=5.0):
    """Called by leave() when the API is stopping, before the process ends: each worker gives back what it holds and has not started."""
    for w in list(runs_state.INST):
        try: w.stopping(seconds)
        except Exception: traceback.print_exc()


def leave():
    """A thread of the API that waits for SIGTERM (time_bound.LEAVING) and then ends the process in order. It gives back what is not started
    (stop(), on a thread of its own, so a slow release cannot hold this one) and lets the items the runners have begun and the requests
    being answered (time_bound.REQS) finish. The process ends once all that has been quiet for CALM_S, so that an answer just written gets
    out and a request just accepted is seen, or at LEAVE_S whatever is left. Nothing here waits on a lock.

    It ends with os._exit and does not raise SIGTERM again: in a container python is process 1, and the kernel ignores a SIGTERM there that
    has only its default action, so the process would serve on with its worker stopped until it is killed."""
    while not time_bound.LEAVING[0]: time.sleep(0.1)
    t0 = time.monotonic(); calm, busy, reqs = t0, 0, 0
    try:
        back = threading.Thread(target=stop, args=(5.0,), daemon=True, name="give-back"); back.start()
        while time.monotonic() - t0 < runs_state.LEAVE_S:
            busy, reqs = runs_state.RUN["busy"], len(time_bound.REQS)
            if busy or reqs or back.is_alive(): calm = time.monotonic()
            elif time.monotonic() - calm >= runs_state.CALM_S: break
            time.sleep(0.05)
        print("worker: leaving after %.1f s, %d runner(s) and %d request(s) still busy" % (time.monotonic() - t0, busy, reqs), flush=True)
    finally: os._exit(0)

def start(operator, tick=2.0):
    """Called from the API's main(): the worker's threads start, and do nothing but the upkeep until the core setting worker_on is true."""
    w = Worker(str(uuid.UUID(operator)), tick)
    runs_state.INST[:] = [w]   # for seen()
    threading.Thread(target=w.loop, daemon=True, name="worker").start()
    return w
