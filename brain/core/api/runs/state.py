"""What the worker's loops share: who the worker is, its queue and the automations in force.

The worker runs automations, which are data, on threads of the API (worker.py). It runs no code from the brain: an automation is one trigger
or a list of them, a `when`, and steps that are each one of a fixed list of actions, checked by core/api/language/check.py. An automation
that copies sealed records (steps snapshot and put_copies) runs as an identity that holds itself, made by the worker (steps_sealed.py).

Automations run only while the core setting worker_on is exactly true and the operator's Limits record is valid. Otherwise nothing starts,
and what is queued waits. How a run comes about:

  1. loading.py reads the automations: those filed in worker:automations or in a live Setup, each at a revision the operator wrote,
     valid by the contract, and listed in the `holds` of a live Setup (landed on "all" and not ended). Any other is refused with a
     reason, never ended.
  2. The triggers loop reads the stream once per automation identity, AS that identity: an automation is fired only by what its own
     identity may see, never by what the operator may see. The schedules loop looks for slots that came due. Each event or slot gives
     one run in the runs' own table (rows.py), at an id made from the automation and the trigger, so a repeat, or another process, writes
     nothing twice. The item carries its depth (the event's own depth + 1; a person's write is 0) and its chain (below).
  3. The runners claim an item by a lease, check the guard, run the steps, record the run and mark the item done.

Each step runs as run_as, the automation's identity, by the write path every caller uses (core/api/records/batch.py), with core.cause =
{automation, rev, item, event?, depth, chain} on the transaction. So the database checks it as it checks any caller, and every fact it
writes says why. Bookkeeping (runs, leases, and what core_worker_record says of a run, an answer or a cursor) is written by the worker's own identity
and kept apart from the records (core/sql/work/runs.sql); an automation's record shows its last run.

THE GUARD (claim.py). An item runs only if all of this holds; else it is finished {refused: why} and nothing runs:

  * the worker wrote the item (or the operator did, before the worker's own identity was made);
  * its automation is in force, has not ended, and is still at the revision that was queued;
  * the operator wrote that revision, and it is valid by the contract;
  * run_as is the identity made for this automation: the node the operator created at the key automation-identity:<automation id>,
    which nobody else can make or claim; or the identity of another automation that lists this one as sharing it; or, for a sealed
    automation, the identity that holds itself;
  * the automation is within the operator's Limits record, raised by its own `needs` only where the record's ceilings allow.

THE CHAIN. A chain is everything one outside event sets going: a person's write, a hook, a schedule slot. Each starts a fresh chain {id, by,
seen}. Every write of a step carries it in its cause, and an item fired by such a write goes on in that chain. Depth has no limit; these
stop a chain:

  * a set_field that leaves the node as it was writes nothing, so it fires nothing;
  * a loop is refused before it writes: the same step of an automation writing the same value on the same node again along one chain,
    or the same step running again more than chain_revisits times along it, whatever it writes and wherever. Each write is
    fingerprinted into chain.seen (at most chain_seen of them); a piece made anew on each run, {now} or {new}, counts as its template,
    so "the time now" is the same value each time. chain.seen follows the causal path: sibling runs never see each other's writes;
  * work is counted per starter (chain.by: the person who wrote; for a hook, the node it landed on; for a schedule, its automation's
    identity, or with for_each the node the slot runs on). Past chain_work_per_minute items in a minute, an item is not queued;
  * a stop is loud (stop_chain): a refused run fact on the automation, reason word loop or cap, and a stop fact on the node
    chain:<id>, filed in worker:stops, so one read lists them all.

A step that acts for a person (request `as`) needs that person's Grant: written by the person at the key grant:<connection>:<run_as>,
unexpired, its newest state active. Otherwise the step is refused and nothing is sent.

Settings of the process: BRAIN_OPERATOR; WORKER_TICK (seconds, 2 when unset); BRAIN_RUNS_EVERYWHERE; BRAIN_BROKER_URL (unset: every request
is refused); BRAIN_BROKER_SIGNING_KEY (the path of the core's Ed25519 key for the broker) and BRAIN_BROKER_SIGNING_KEY_PQ (optional: its
ML-DSA-65 key, which adds a second signature). The counters C are shown by /readyz through figures.seen()."""

import datetime
import hashlib
import os
import threading
import time

C = {"runs": 0, "done": 0, "failed": 0, "refused": 0, "queued": 0, "ticks": 0, "errors": 0, "requests": 0, "on": 0, "stopped": 0, "limits": 0,
     # when_at_read: events a fact-only `when` turned down before any work item was made; retried: steps run again after a 409
     # stale_revision
     "when_at_read": 0, "retried": 0, "standby": 0, "claims": 0, "released": 0,
     # busy_waits: turns an event waited for a lock or a busy database; busy_given_back: runs busy past every pause, given back to the queue
     "busy_waits": 0, "busy_given_back": 0}
CL = threading.Lock()


def bump(k, n=1):
    with CL: C[k] += n
# What /readyz shows of the worker, kept in memory as the loops go, never read from the database. SEEN, under CL: how long each phase took
# last time, the last turn of the triggers loop and when it ended, when the last item was claimed and the last run began.
NOW: dict = {}     # the phases under way: name -> when each began
SEEN: dict = {"phase_ms": {}, "tick_ms": None, "tick_at": None, "claim_at": None, "run_at": None}

LOADS = {"loads": 0, "skipped": 0, "ms": None, "reason": None}   # how often the automations were read again (load()); counts only, no ids
INST: list = []   # this process's Worker, for seen()
RUN = {"busy": 0}   # runners claiming or running, under CL


def changers(n):
    """the identities with a live change grant on a node read with get_node (its grants, as its change holder sees them)"""
    t = datetime.datetime.now(datetime.timezone.utc)
    def live(u):
        if u is None: return True
        try: return datetime.datetime.fromisoformat(str(u).replace("Z", "+00:00")) > t
        except ValueError: return True                            # unreadable: counted, never dropped
    return {str(g.get("holder")) for g in n.get("grants") or [] if g.get("kind") in ("change", 3) and live(g.get("until"))}


def sha(t): return hashlib.sha256(t.encode()).hexdigest()


# The queue is claimed, and the stream read, at least this often with nothing named: a lease that ran out is taken again, and a change the
# listener missed waits no longer than this.
CLAIM_S = 60.0
LIM = 500            # events per stream read
AGAIN = [0, int(time.time())]   # the generation of again(): this process's count and its start, so the keys of each pass are new
NEXT_DECLARED = [0.0]   # when the upkeep next looks at the rights connections declare (grants.declared_pass)
NEXT_LIFE = [0.0]          # when the cascade next runs
NEXT_RUNS = [0.0]          # when runs older than their term are next let go
RUNS_END_S = 600.0   # and how long after a look that found few (tuning)
LIFE_ON = [None]   # whether the schema has core_end_cascade(integer): probed once
READS_PER_TICK = 10   # full stream reads in one turn before the triggers loop pauses; the next turn reads on
WORK_S, WORK_ITEMS = 5.0, 200   # work(), the drain on the caller's own thread, claims until either is reached
RUNNERS = 8   # threads that claim and run what is queued (tuning)
POOL_KEEP = 3   # connections of the request pool the runners leave free, for the loops and the API's requests (tuning)
PEEK_S = 5.0   # how often at most the queue's head is read by a dry claim, and only while the runners can take no more (tuning)
HELD_MAX = 8   # how many claimed items may wait behind a runner that holds their order key (tuning)
EVERYWHERE = os.environ.get("BRAIN_RUNS_EVERYWHERE") == "true"   # runs are claimed on every process of the API, not on the leading one alone
LEASE_S, RENEW_S = 60, 20.0      # everywhere: a claim holds this long and is renewed this often, so a killed process's items are free again soon
# What the core refused for now is tried again after each of these pauses (seconds): all of them while a run has not begun its steps, the
# first BUSY_STEP for a read inside a step (tuning).
BUSY_WAITS, BUSY_STEP = (0.5, 1.0, 2.0, 4.0, 8.0, 15.0, 30.0), 3
LOCK_BUSY_S = 110.0   # until when a run's write is begun again while another write keeps a brain-wide lock: longer than any release may take
BUSY_CUT_S = 60.0   # after an item busy past its last pause, how long the next items get only the first BUSY_STEP pauses (tuning)
LIST_BUSY_TRIES = 8   # a minute apart, across slots: how often a schedule's listing may be refused for now before it is said as refused (tuning)
FIRE_BUSY_S = 60.0   # and how long since its first refusal, at least, so an overload of seconds loses no event (tuning)
FIRE_BOUND_S = 85.0   # a read cut off at its bound is left out only past this: the longest a release holds its locks (55 s, request/time_bound.py) and one bound more (tuning)
FIRE_BUSY_TRIES = 8   # turns running that an event may be refused for now for one automation before that automation's run is filed as refused (tuning)
HANDED = object()   # claim_one's answer for an item handed to the runner that holds its order key
LEAVE_S = 12.0   # from SIGTERM to the process's end at most; the pod has 15 s (a grace of 20 s less the 5 s preStop) (tuning)
CALM_S = 0.3   # how long nothing may be running or being answered before the process ends (tuning)


WAKE_GAP_S = 0.05   # the shortest time between two turns of a loop when names keep waking it (tuning)
