"""worker.py · the worker: automations as data, run as fixed actions, a thread inside brain-api (contracts automation.v1,
mapping.v1, broker.v1, sealed 24 Nov 2026). It runs no code from the brain: an automation is a trigger, a `when` and
up to 10 steps from the fixed actions (write_fact, set_field, create, link, unlink, request, tally, check_states, project,
snapshot, put_copies, verify), checked by automations.py; write_fact and set_field may fan out over one link kind (each_linked, read
as run_as: fanout()). A sealed automation (snapshot or put_copies) runs as a self-held identity the worker creates itself (sealed()).

Loop, every tick, only while the core setting worker_on is true (core_setting, set by an operator; absent or anything else: off):
  1. read the automations (`in` worker:automations, written by the operator at their current revision, valid automation.v1, and
     its identity in the `holds` of a live Setup, landed on "all" and not ended: Worker.listing; otherwise refused, never ended);
  2. read the stream's next window once per automation identity, AS that identity (run_as; worker identities, 28 Nov 2026):
     an automation is fired only by what its own identity may see, never by what the operator may see, so the operator
     needs no membership of the groups whose records the automations watch. For each event an automation's trigger names (create,
     change, fact on a node of its kind inside its scope, each read as run_as) and each schedule slot that came due, write one work
     item `in` worker:queue at a key derived from (automation, trigger), so a repeat or a second replica writes nothing twice. The
     item carries depth = the event's cause.depth + 1 (a person's write is 0) and its chain (below);
  3. claim (lease), check the guard, run the steps as the automation's identity, record the run, done.

Each step runs as run_as: brain-api's own write path (server.write) with core.caller = run_as, the agent claim "worker", and
core.cause = {automation, rev, item, event?, depth} on the transaction, so the database checks it as it checks any caller and every
fact it writes carries why (core/sql/30-cause.sql). Bookkeeping (queue items, leases, run, answer and cursor facts) is the operator's,
source `worker` (core_worker_record).

THE GUARD (until the run pass exists). An item runs only if all hold, else it is finished {refused: why} and nothing runs:
  * the item was written by the operator; its automation is one of worker:automations' at the revision queued;
  * the automation's current revision was written by the operator (op_writer) and fits automation.v1;
  * run_as is the identity derived for this automation: the node the operator created at key automation-identity:<automation id>
    (so the automation's id comes first: the operator writes it at a key too), which nobody else can make or claim;
  * the automation fits the operator's Limits record (limits.py; automations.within), raised by its own `needs` only where the
    record's ceilings allow. With no valid Limits record the worker starts nothing at all (on()): work waits, queued.

THE CHAIN (replaces the fixed depth cap of 3). A chain is everything one
outside event sets going: a person's write, a hook, a schedule slot. Each starts a fresh chain {id, by, seen}; every write a step
carries it in its cause (core.cause.chain), and an item fired by such a write goes on in that chain. There is no length limit:
  * a set_field that leaves the node as it was writes nothing, so it fires nothing;
  * a loop is the same automation's same step writing the same value on the same node again along one chain (every writing step
    is fingerprinted into chain.seen; a piece minted anew on each run, {now} or {new}, counts as its template, so "the time now" is the
    same value each time), or the same automation step running again more than chain_revisits times along it (Limits
    record), whatever it writes and on whichever node: either is stopped before the write. So chain.seen is bounded by the
    automations' steps times chain_revisits along a path, and a chain of distinct automations has no length limit. chain.seen follows the causal path, so sibling runs in one
    chain never see each other's writes;
  * work is counted per starter (chain.by: the person who wrote, or for a hook the node it landed on, or for a schedule its
    automation's identity, or with for_each the node the slot runs on): at most chain_work_per_minute items queued a minute
    (Limits record); past that cap the item is not queued;
  * every stop is loud (stop_chain): a refused run fact on the automation (reason word loop or cap), and a stop fact on the
    chain's node chain:<id>, filed in worker:stops, so one read lists them all.
A step that names a person (request `as`) needs that person's Grant (broker.v1): written by the person at key
grant:<connection>:<run_as>, unexpired, newest state active. Otherwise the step is refused and nothing is sent.

Env: BRAIN_OPERATOR; WORKER_TICK (s, default 2); BRAIN_BROKER_URL (broker.v1 POST /request; unset: every request is refused
"no broker"); BRAIN_BROKER_SIGNING_KEY (PEM path of the core's Ed25519 key for broker.v1); the same name + _PQ (optional, its ML-DSA-65 key: adds Brain-Signature-PQ). Counters: worker.C, in /healthz.
"""
import base64, collections, re, datetime, hashlib, heapq, json, os, threading, time, traceback, urllib.error, urllib.request, uuid
from copy import deepcopy

import automations as A
import fetch as FETCH
import states as ST

S = None                      # server module, set by start()
ALL = "00000000-0000-0000-0000-000000000001"   # "all" (server.ALL): reads the Setups landed on it
NS = uuid.UUID("0b2c6a1e-5d47-5f3a-9e1c-7a4d2b8c9e10")
C = {"runs": 0, "done": 0, "failed": 0, "refused": 0, "queued": 0, "ticks": 0, "errors": 0, "requests": 0, "on": 0, "stopped": 0, "limits": 0,
     "when_at_read": 0, "retried": 0, "standby": 0, "claims": 0, "released": 0}   # W1: fact events a fact-only when turned down before any work item; retried: a step run again after a 409 stale_revision
CL = threading.Lock()
REFUSED_BY: dict = {}   # readyz-refused (17 Dec, upkeep): refused runs by their reason word (REASONS' fixed words), at most REFUSED_WORDS of them
REFUSED_WORDS = 40
ENQUEUE_WAITS = (0.25, 0.5, 1.0)   # enqueue-retry: seconds before each further try of a work item's write after a lock_wait (tuning)
LOCAL = threading.local()


def bump(k, n=1):
    with CL: C[k] += n


PHASES = {"triggers": 0, "schedules": 0, "work": 0, "connections": 0}   # worker-priority: failures a tick's phase caught, by phase
# worker-seen (15 Dec 2026): what /readyz shows of the worker, kept in memory as the loop goes (never a database read). TICK: the tick
# under way (its start, the phase running and since when, the ms each phase took so far); SEEN: the last finished tick's ms per phase
# and its total, and when the last tick ended, the last item was claimed and the last run began. Under CL.
TICK: dict = {"t0": None, "phase": None, "since": None, "ms": {}}
SEEN: dict = {"phase_ms": {}, "tick_ms": None, "tick_at": None, "claim_at": None, "run_at": None}
SCHED: dict = {"ms": None, "at": None, "running": False}   # sched-thread: the last schedules pass, run off the tick
TRIG = {"windows": 0, "events": 0, "outside": 0, "fired": 0, "reads": 0, "ms": {"top": 0, "prep": 0, "read": 0, "fire": 0}}   # trigger-seen: the last tick's triggers phase, under CL
def trig_ms(tc, k, t0):
    """trigger-seen: add the ms since t0 to this tick's triggers breakdown (tc: the tick thread's own, written to TRIG once a tick)"""
    tc["ms"][k] = tc["ms"].get(k, 0) + int((time.monotonic() - t0) * 1000)

def new_tc():
    """trigger-seen: an empty triggers breakdown"""
    return {"windows": 0, "events": 0, "outside": 0, "fired": 0, "dropped": 0, "reads": 0,
            "ms": {"top": 0, "prep": 0, "held": 0, "read": 0, "fire": 0, "place": 0}}


ON_OP = {"create": "node.create", "change": "node.edit", "end": "node.end", "unlink": "link.remove"}   # prefilter-fire: the op each on reads


def fire_key(ev):
    """prefilter-fire: what an event can be matched by, as fire() matches it: ("op", the core op) for a core fact, ("fact", its kind)
    for any other; None for one no automation can fire on (B1: the worker's and the queue's own facts, but an answer)"""
    b = ev["body"] if isinstance(ev.get("body"), dict) else {}
    if ev.get("source") in ("worker", "queue") and b.get("kind") != "answer": return None   # B1, as in fire()
    k = b.get("op") if ev.get("source") == "core" else b.get("kind")
    if not isinstance(k, str): return None                       # every key fire() matches is a string: any other value (a list, a dict:
    return ("op" if ev.get("source") == "core" else "fact", k)    # body is free jsonb) matches nothing, and is never hashed


def fire_index(autos):
    """prefilter-fire (15 Dec 2026): derived from the loaded automations, never listed by hand: the event keys some
    evented automation can match, and "always" when one's trigger is not one of the ons fire() checks (it then sees every event).
    Conservative: a key here only means fire() is called; fire() still decides"""
    keys, always = set(), False
    for a in autos.values():
        t = body_of(a).get("trigger") or {}
        if "on" not in t: continue
        on = t.get("on")
        if on in ON_OP: keys.add(("op", ON_OP[on]))
        elif on == "fact" and isinstance(t.get("fact_kind"), str): keys.add(("fact", t["fact_kind"]))
        else: always = True
    return keys, always

LOADS = {"loads": 0, "skipped": 0, "ms": None, "reason": None}   # load-key: the automations read again (load()), counts only, no ids
INST: list = []                     # the process's Worker (start()), for seen()
RUN = {"busy": 0}             # queue-first: runners claiming or running now (under CL)
QSEEN = {"event_items_open": None, "oldest_open_event_at": None, "at": None}   # queue-first: the tick's last look at the queue (under CL)


def phase(name, fn):
    """worker-priority (14 Dec 2026): one phase of a tick, its failure caught, printed and counted (PHASES, in /readyz
    worker_phase_errors, and errors), so a failed phase never skips the next: an enqueue refused 503 on the brain-wide lock 7005 in
    triggers() no longer aborts the tick before work(). worker-seen: its time goes into TICK (ms). queue-first: schedules is its own phase, no
    longer inside triggers; the queue is no tick phase (the runners; PHASES work counts a runner's failure). -> True when it ran through"""
    t0 = time.monotonic()
    with CL: outer = TICK["phase"], TICK["since"]; TICK["phase"], TICK["since"] = name, t0
    try: fn(); return True
    except Exception:
        with CL: PHASES[name] += 1; C["errors"] += 1
        print("worker: the %s phase failed (counted: %d); the tick goes on" % (name, PHASES[name]), flush=True); traceback.print_exc()
        return False
    finally:
        with CL: TICK["ms"][name] = TICK["ms"].get(name, 0) + round((time.monotonic() - t0) * 1000); TICK["phase"], TICK["since"] = outer


def seen():
    """worker-seen (15 Dec 2026): the worker as this process sees it, for /readyz (info, never judged; no database read): on or
    standby, ticks, the last finished tick's ms per phase, the tick under way (its phase and for how long), claims and runs since
    start, behind (s.more), when the last item was claimed and the last run began, and oldest_unprocessed_event_age_s: the age of the
    current window's lower edge (every event below it is fired, so nothing older waits); None before the first window. Caught up,
    it stays within about one stream read interval (a change named, or CLAIM_S); growing, the worker is behind or stuck. sight: the
    last sight net pass (connections.SIGHT_SEEN: at, found, dropped, failed, skipped, left, ms), None without one. load-key: loads (the
    automations read again since start), last_load_ms, last_load_reason (automation: a rev or an end; setup: a Setup landed or ended,
    or a change on "all" or a live Setup; identity: a run_as identity's rev or end; other: the first read, worker:automations, the
    Limits record, a failed tick) and loads_skipped (windows where only the worker's own writes, its run facts, named an automation:
    no read). Counts and words only, no ids. queue-first: runners
    (n, busy, idle: claiming or running now) and queue (from the tick's last events_open, never read here: whether the queue has an
    open event item, the oldest one's age, and how long ago the tick looked)."""
    mono = time.monotonic(); w = INST[0] if INST else None
    with CL: c = dict(C); rb = dict(REFUSED_BY); sn = dict(SEEN, phase_ms=dict(SEEN["phase_ms"])); tk = dict(TICK, ms=dict(TICK["ms"])); ld = dict(LOADS); busy = RUN["busy"]; qs = dict(QSEEN); sc = dict(SCHED); tg = dict(TRIG, ms=dict(TRIG["ms"]))
    win = w.win if w else None; age = None
    try:
        if win and win.get("t"):
            t = datetime.datetime.fromisoformat(str(win["t"]).replace("Z", "+00:00"))
            age = round((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds(), 1)
    except Exception: age = None
    return {"on": bool(c["on"]), "standby": bool(c["standby"]), "ticks": c["ticks"], "errors": c["errors"],
            "claims": c["claims"], "runs": c["runs"], "done": c["done"], "failed": c["failed"], "refused": c["refused"], "refused_by": rb, "queued": c["queued"],
            "behind": bool(w.more) if w else None, "last_tick_ms": sn["phase_ms"], "last_tick_total_ms": sn["tick_ms"],
            "last_tick_at": sn["tick_at"], "last_claim_at": sn["claim_at"], "last_run_at": sn["run_at"],
            "tick_now": None if tk["t0"] is None else {"s": round(mono - tk["t0"], 1), "phase": tk["phase"],
                                                       "phase_s": round(mono - tk["since"], 1) if tk["since"] else None, "ms": tk["ms"]},
            "oldest_unprocessed_event_age_s": age,
            "loads": ld["loads"], "last_load_ms": ld["ms"], "last_load_reason": ld["reason"], "loads_skipped": ld["skipped"],
            "runners": {"n": len(w.runners) if w else 0, "busy": busy, "idle": max(0, (len(w.runners) if w else 0) - busy)},   # queue-first
            "queue": {"event_items_open": qs["event_items_open"],          # queue-first: the tick's last look (events_open), no read here
                      "oldest_open_event_age_s": round(time.time() - qs["oldest_open_event_at"], 1) if qs["oldest_open_event_at"] else None,
                      "checked_s_ago": round(time.time() - qs["at"], 1) if qs["at"] else None},
            "schedules": {"running": sc["running"], "last_ms": sc["ms"], "last_at": sc["at"]},   # sched-thread
            "triggers": tg,                                               # trigger-seen: the last tick's triggers phase (counts, ms by step)
            "sight": dict(getattr(getattr(S, "connections", None), "SIGHT_SEEN", None) or {}) or None}   # sight-bound: the last sight net pass


def phase_errors():
    with CL: return dict(PHASES)


def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def body_of(n):
    try: b = json.loads(n["body"]) if isinstance(n.get("body"), str) else n.get("body")
    except (ValueError, TypeError): return {}
    return b if isinstance(b, dict) else {}


def changers(n):
    """the identities with a live change grant on a node read with get_node (its grants, as its change holder sees them)"""
    t = datetime.datetime.now(datetime.timezone.utc)
    def live(u):
        if u is None: return True
        try: return datetime.datetime.fromisoformat(str(u).replace("Z", "+00:00")) > t
        except ValueError: return True                            # unreadable: counted, never dropped
    return {str(g.get("holder")) for g in n.get("grants") or [] if g.get("kind") in ("change", 3) and live(g.get("until"))}


def text_of(n):
    return n["body"] if isinstance(n.get("body"), str) else json.dumps(n.get("body"), separators=(",", ":"))


def sha(t): return hashlib.sha256(t.encode()).hexdigest()


class Refused(Exception):
    pass


class Failed(Exception):
    pass


class NothingDone(Refused):        # a step's condition is not met (require): the run stops there, ok, nothing written, nothing failed
    pass


NOTHING = ": nothing done"         # the last words of a NothingDone's text; its run's reason word is NOTHING_WORD
NOTHING_WORD = "nothing to do"
def resume_kind(node, mid):        # next.resume: the kind of the cursor fact kept per (automation, for_each node, mapping)
    return "cursor:%s:%s" % (node, mid)
REDUCE_BATCH = 50                 # server.NODES_MAX: ids in one get_nodes read
ONE_CALL = {"request": "request", "map": "map_hook", "reduce": "reduce_step"}   # actions run by one method of the Worker
OUTSIDE = ("request", "fetch_url", "keep_file_from")   # steps that reach outside the brain: not run twice on a 409
STALE = "conflict: the target's revision changed between the step's read and its write, twice"   # reason word "conflict"


def stale(f):
    """a write refused because the node it edits has a newer revision than the step read (server.db_fail / merge: 409 stale_revision)"""
    return getattr(f, "status", None) == 409 and (getattr(f, "extra", None) or {}).get("reason") == "stale_revision"


# ---- acting: as the operator (bookkeeping) or as an automation's identity (steps) ----------------------------------------
def act(caller, ops, cause=None, pre=None):
    """S.write as caller, agent "worker", with core.cause on the transaction when given; pre(c): a check run first in the same
    transaction (rule 23's account checks)"""
    S.AGENT.v = "worker"; LOCAL.cause = json.dumps(cause) if cause else None
    try: r = S.write(caller, ops, pre=pre or (_same_tx if cause else None))   # pre: never gatebatch's own connection (no cause there)
    finally: LOCAL.cause = None
    LOCAL.commits = getattr(LOCAL, "commits", 0) + 1         # any committed write, by any caller: run() retries a step only past none
    if caller is not None and caller == getattr(LOCAL, "run_as", None):   # a run's own writes (its steps, as run_as): counted for its run fact
        LOCAL.writes = getattr(LOCAL, "writes", 0) + sum(1 for o in ops if isinstance(o, dict) and o.get("op") in ("node", "edit"))
        LOCAL.applied = getattr(LOCAL, "applied", 0) + applied(ops, r)
    return r


def applied(ops, r):
    """how many of ops the core applied, from write()'s answer (a refused write raises before it). A node at a key
    that is there already answers one result marked existing and the whole batch is rolled back: 0. An end of a node already
    ended (end null) or an unend of one not ended (unend null) wrote nothing. Every other op of a committed batch changed
    something (a node made, an edit, a link made or renewed, a link ended, a fact)."""
    if not isinstance(r, list) or len(r) != len(ops) or any(isinstance(x, dict) and x.get("existing") for x in r): return 0
    return sum(1 for o, x in zip(ops, r, strict=False) if isinstance(x, dict) and not (o.get("op") in ("end", "unend") and x.get(o["op"]) is None))


def _same_tx(c): return None


def item_cause(aid, rev, item, depth, event=None, chain=None):
    """the cause of every write made for one work item, the worker's bookkeeping included (B1: no write of a run starts depth anew);
    chain: the item's chain {id, by, seen} (a write's own fingerprint is added by Worker.wrote)"""
    c = {"automation": str(aid), "rev": rev if A.is_int(rev) and rev >= 1 else 1, "item": str(item),
         "depth": depth if A.is_int(depth) and depth >= 1 else 1}
    if A.is_int(event): c["event"] = event
    if valid_chain(chain): c["chain"] = {"id": chain["id"], "by": chain["by"], "seen": list(chain["seen"])}
    return c


def valid_chain(ch): return isinstance(ch, dict) and A.check_chain(ch) is None


def fingerprint(aid, node, what):
    """one write in a chain: (automation, node, what it writes) -> 16 hex; the same again in one chain is a loop"""
    return sha("%s|%s|%s" % (aid, node, json.dumps(what, sort_keys=True, separators=(",", ":"), default=str)))[:16]


def stable(tpl, val, ctx=None):
    """what a fingerprint compares: the written value, with each piece the step mints anew on every run ({now}, {new}) kept as its
    template, so a write of "the time now" or "a fresh id" is the same value each time it repeats; an op tree that reads the clock
    keeps its template and its data part (the tree on a fixed clock, A.fingerprint_value), so a changed copy in it is still a new write"""
    if isinstance(tpl, dict) and (A.is_now(tpl) or A.is_new(tpl)): return {"template": tpl}
    if A.automations_ops.uses_clock(tpl): return {"template": tpl, "data": A.fingerprint_value(tpl, ctx or {})}
    if isinstance(tpl, dict) and isinstance(val, dict) and not A.is_copy(tpl) and not A.automations_ops.is_op(tpl): return {k: stable(tpl.get(k), v, ctx) for k, v in val.items()}
    if isinstance(tpl, list) and isinstance(val, list) and len(tpl) == len(val): return [stable(t, v, ctx) for t, v in zip(tpl, val, strict=False)]
    return val


when_true = A.holds    # a when over ctx (record, prev, fact, answer, failure)


def when_at_read(when, fact):
    """a fact-only when (A.fact_only) read with the event, before any work item exists. The event's body is the stored fact's whole
    body, the one run() reads again (trigger_fact). On an error the item is made and its run decides, as before W1."""
    try: return when_true(when, {"fact": fact})
    except (Refused, S.Fail, TypeError, ValueError): return True


class Loop(Refused):              # a loop is a refusal of the step: the run is refused, reason word loop
    pass


LIMS, CEILS = None, None   # the operator's Limits record (limits.py), read every tick by Worker.on(); None: nothing starts


def read(caller, nid, kinds=None):
    """a node as caller (None when it may not see it); kinds: only facts whose body.kind is one of them, newest 200"""
    q = {"facts_limit": ["200"], "fact_kinds": [",".join(kinds)]} if kinds else None
    try: return S.get_node(caller, str(nid), q)
    except S.Fail: return None


ENDED = "the automation has ended, and its identity with it: an ended identity has no rights (C16), so nothing runs as it"   # W3: the guard's ended reason, on both paths


def by_operator(n):
    """the node's current revision was written by the operator (or its group): read by the worker as the operator, then the same
    writer test the web routes use (server.op_writer)."""
    return bool(n) and S.op_writer(n.get("by"))


HELD: list = [frozenset()]   # the union of `holds` over the live Setups, read again by every load()


def listed(n):
    """a live Setup has the automation's identity (body.run_as) in `holds`, or the automation itself: a sealed
    automation's identity is self-held, so no lander may change it and b2_land_decls refuses it in `holds`; its Setup lists the
    Automation node instead"""
    return body_of(n).get("run_as") in HELD[0] or n.get("id") in HELD[0]


def unfit(n):
    """why the worker will not load this automation (None: it loads), as its run fact's reason text: the body fails the checker, the
    current revision is not the operator's, or it is over the operator's Limits record. load() writes each once per revision."""
    bad = A.check_automation(body_of(n))
    if bad: return "contract refused: %s" % bad
    if not by_operator(n): return "not the operator's: its current revision was written by another identity"
    if not listed(n): return UNINSTALLED                    # only an automation a live Setup lists runs
    over = A.within(body_of(n), LIMS, CEILS)
    return "limits: %s" % over if over else None


def record(op, node, body, cause):
    """a bookkeeping fact, source worker, by the worker's own identity (core_worker_record), under the item's cause"""
    act(op, [{"op": "fact", "node": node, "body": body, "source": "worker"}], cause)


def live_ids(op):
    """the ids of the live Setups (landed on "all", not ended), one small read: what the tick compares, since a landing's
    notice names the Setup, not "all", and one landing batch may file its automations in the same transaction"""
    with S.tx(op) as c:
        return frozenset(str(x[0]) for x in c.execute(
            "SELECT d.setup FROM landed d WHERE d.scope = %s AND NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = d.setup)", (ALL,)).fetchall())


def setups(op):
    """the live Setups, in one transaction as the operator (RLS: a Setup it may not see gives it nothing). Two small reads:
    landed on "all" (keyed by scope and name, one a name) and those Setup nodes by id (node's key), never a scan of node.
    -> {setup id: body}"""
    with S.tx(op) as c:
        ids = [str(x[0]) for x in c.execute(
            "SELECT d.setup FROM landed d WHERE d.scope = %s AND NOT EXISTS (SELECT 1 FROM node_end e WHERE e.node = d.setup)", (ALL,)).fetchall()]
        return {str(i): b for i, b in c.execute("SELECT n.id, n.body FROM node n WHERE n.id = ANY (%s::uuid[])", (ids,)).fetchall()} if ids else {}


def load_key(op, ids):
    """load-key: {id: (rev, ended)} of the nodes given that the operator may see, one small read by key. What load() depends on is
    each automation's revision (and end) and each run_as identity's; a fact on a node (the worker's run fact) changes neither."""
    if not ids: return {}
    with S.tx(op) as c:
        return {str(r[0]): (int(r[1]), bool(r[2])) for r in c.execute(
            "SELECT n.id, n.rev, EXISTS (SELECT 1 FROM node_end e WHERE e.node = n.id) FROM node n WHERE n.id = ANY (%s::uuid[])",
            (sorted(ids),)).fetchall()}


def identity_of(op, aid): return S.seedkeys.key_id(op, "automation-identity:%s" % aid)


def grant_of(person, connection, run_as): return S.seedkeys.key_id(person, "grant:%s:%s" % (connection, run_as))


def resolve(t, ctx, op):
    """a target (record | copy | @seed: | id) -> node id; Refused when it names nothing"""
    if t == "record":
        if not ctx.get("node"): raise Refused("the step names the trigger node and this trigger has none")
        return ctx["node"]
    if A.is_copy(t):
        ok, v = A.value(t, ctx)
        if not ok or not isinstance(v, str) or not A.UUID.match(v): raise Refused("%s holds no node id" % t["copy"])
        return v
    if A.is_keyed(t):                                         # the node at prefix:key in the space identity's key space
        ok, v = A.value(t["key"], ctx)
        if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise Refused("the key's path is missing")
        nid = S.seedkeys.space_key_id(resolve(t["space"], ctx, op), "%s:%s" % (t["prefix"], v))
        if "via" not in t: return nid
        n = read(ctx.get("run_as") or op, nid)                   # one hop: the node id that node carries in its `via` field
        if n and "by" in t:                                       # rule 19 (27 Nov 2026): only that node's revision by exactly this identity
            if str(n.get("by")) != t["by"]: raise Refused("hop writer: the %s:%s node was last written by another than the named identity" % (t["prefix"], str(v)[:64]))
        elif n and n.get("by") not in (ctx.get("run_as") or op, op):   # review core-fg #2: a hop only through a node run_as or the operator wrote last
            raise Refused("the %s:%s node was last written by someone else" % (t["prefix"], str(v)[:64]))
        x = body_of(n).get(t["via"]) if n else None
        if not isinstance(x, str) or not A.UUID.match(x): raise Refused("no %s:%s to follow" % (t["prefix"], str(v)[:64]))
        return x
    if t.startswith("@seed:"): return S.seedkeys.key_id(op, t[6:])
    return t


def is_fanout(t): return isinstance(t, dict) and "each_linked" in t


NEXT_CURSOR = re.compile(r"^(in|out):[0-9]{3,5}:[0-9a-f-]{36}$")   # a next item's links_after (fanout's cursor)


def next_step(ab, pg, lim):
    """a next item's input.next {step, after, n} -> the step index it runs, or None: a write_fact or set_field step of this automation
    fanned out with items >= n (2 <= n, and n within the Limits record's fanout_items), and a cursor of fanout's own shape
    (dir:kind:uuid), or "" (from the first link)"""
    if not isinstance(pg, dict) or not A.is_int(pg.get("step")) or not 0 <= pg["step"] < len(ab.get("steps") or []): return None
    x = ab["steps"][pg["step"]]
    if x.get("action") not in ("write_fact", "set_field") or not is_fanout(x.get("on")): return None
    el = x["on"]["each_linked"]
    if not (A.is_int(pg.get("n")) and 2 <= pg["n"] <= min(el.get("items", 1), (lim or {}).get("fanout_items", 1))): return None
    if not (isinstance(pg.get("after"), str) and (pg["after"] == "" or NEXT_CURSOR.fullmatch(pg["after"]))): return None
    return pg["step"]


def fanout(me, t, ctx, op, cap=None, after=None):
    """each_linked {to, link, direction, kind, where?, items?} -> (ids, note, large, cursor): the nodes linked to `to` by that
    link kind in that direction whose body has that kind and every `where` field equal (a literal, compared as `when` compares eq).
    Read as run_as (get_node with
    ends): a link or an end run_as may not see is never listed, so the fan-out reaches only what run_as itself may see; each write on
    them is checked by the core like any other (run_as needs change there). In link order, each node once, at most `cap` (default:
    the Limits record's fanout_nodes), starting after the link cursor `after` (a next item of a step with items > 1). note: None,
    "capped" (more matched than cap) or "unread" (fanout_reads reads of links and more links left). cursor: where the next item
    starts (the last link taken when capped, the next unread link when unread), else None. large: ends too large to read in one
    answer (node_too_large), never written."""
    cap = LIMS["fanout_nodes"] if cap is None else cap
    e = t["each_linked"]; src = resolve(e["to"], ctx, op)
    q = {"ends": ["1"], "link_kind": [str(e["link"])], "ends_kinds": [e["kind"]], "links_limit": ["200"], "facts_limit": ["1"]}
    out, large = [], []
    for _ in range(LIMS["fanout_reads"]):
        if after: q["links_after"] = [after]
        try: n = S.get_node(me, str(src), q)
        except S.Fail as f:
            if f.status == 404: raise Refused("run_as may not see the each_linked node") from f
            raise                                                 # 5xx: the run fails; another 4xx: the core refused
        for l in n.get("links") or []:
            if l.get("kind") != e["link"] or l.get("dir") != e["direction"] or l["id"] in out: continue
            if l.get("node_too_large"):
                if l["id"] not in large: large.append(l["id"])
                continue
            b = body_of(l.get("node") or {})
            if b.get("kind") != e["kind"] or not all(k in b and A._cmp("eq", b[k], v) for k, v in (e.get("where") or {}).items()): continue
            out.append(l["id"])
            if len(out) > cap:
                return out[:cap], "capped", large, "%s:%s:%s" % (e["direction"], e["link"], out[cap - 1])
        after = n.get("links_next")
        if not after: return out, None, large, None
    return out, "unread", large, after


UNINSTALLED = "not installed: no live Setup holds its identity"   #
REASONS = (("not installed:", "not installed"),           # first, before any word its text has
           ("contract refused:", "contract refused"), ("not the operator's:", "not the operator's"),   # W1: why load() skips (a checker text may say "grant")
           ("account target:", "account refused"), ("hop writer:", "hop refused"),   # rule 23, rule 19's by (27 Nov 2026): first, before "grant"
           ("grant was revoked or expired", "grant ended"), ("grant expired", "grant ended"), ("grant", "no grant"),
           ("loop:", "loop"), ("cap:", "cap"), ("limits:", "limits"), ("changed after", "changed after queued"), ("schedule has no trigger", "schedule reads the trigger"),
           ("broker:", None), ("the core refused", "core refused"), ("internal error", "internal"), ("mapping", "mapping refused"),
           ("may not see", "no rights"), ("may not change", "no rights"), ("drift", "drift"), ("self-held", "identity not self-held"),
           ("only run_as", "not handed over"), ("in a collection", "not handed over"), ("copy", "copy refused"),
           ("conflict:", "conflict"))
SCHEDULE_WORDS = ("limits", "walk_failed", "not_member", "scope")   # a refused listing's error word (else the exception's type name)
NOT_LISTED = "the schedule could not list its nodes: "   # S5: a for_each slot whose listing is refused, said on the automation
EMPTY_RUN_SECONDS = 3600   # 12 Dec 2026: a for_each slot that finds no node files a run (items 0) unless the newest run is one younger than this
RIGHTS_WORD = REASONS[3][1]   # what again() queues once more: the fourth entry's word now (the third from W1)


def own_groups(me):
    """run_as (me) and every group it is a member of, at any depth, as the walls read them (core_groups(), read as me): set of ids.
    Not a walk from me's own node: an Identity may not see its own node (only the operator has a grant on it), and a walk from a
    node the caller may not see answers 404. Empty for an ended run_as (C16), so nothing is a member then"""
    with S.tx(me) as c:
        return {str(r[0]) for r in c.execute("SELECT unnest(core_groups())").fetchall()}


def reason_word(text, state):
    """a run record's reason, one fixed word: viewers of an automation learn how its run went, never what the outside service, a
    person's grant or another node said"""
    head = text.split(";")[0]
    if state == "done" and head.endswith(NOTHING): return NOTHING_WORD   # a condition not met: its own word, not a failure's
    for part, word in REASONS:
        if part in head:
            if word: return word
            # 12 Dec 2026: the broker's own word (its fixed vocabulary, e.g. undeclared_connection), not the outside service's text
            w = head.rsplit(": ", 1)[-1].strip() if head.count(": ") >= 2 else ""
            return ("broker failed" if state == "failed" else "broker refused") + (": " + w if re.fullmatch(r"[a-z][a-z0-9_]{0,47}", w) else "")
    return "not runnable" if state == "refused" else state


def reads_trigger(ab):
    """the automation's steps name the trigger node or copy from record, prev or fact"""
    def walk_(x):
        if isinstance(x, dict):
            if "copy" in x and isinstance(x["copy"], str) and x["copy"] != "cursor": return True
            if A.automations_ops.paths(x): return True                                 # an op tree's get is a copy
            if any(k in ("on", "in", "src", "dst", "to") and v == "record" for k, v in x.items()): return True
            return any(walk_(v) for v in x.values())
        if isinstance(x, list): return any(walk_(v) for v in x)
        return False
    return walk_(ab.get("steps")) or walk_(ab.get("on_fail"))


def see_enough(tr, held, ctx, person):
    """a request under a grant trigger or a for_each.grant schedule (12 Dec 2026: the same exception, no looser), on the matched person's own
    Person (the trigger's person, the request's `as`): `see` is enough there (sign-in gives run_as `see` on it); any other node it works on
    still needs change (G23). ctx.trigger.person is set by run() only after grant_owner found that person again now (their Grant good,
    grant_good), for both forms; check_grant reads the Grant again before each send (still())"""
    fe = tr.get("for_each") if isinstance(tr.get("for_each"), dict) else {}
    return bool(held) and bool(tr.get("grant") or fe.get("grant")) and held == (ctx.get("trigger") or {}).get("person") == person


def fill(fields, ctx):
    out = {}
    for k, v in fields.items():
        ok, x = A.value(v, ctx)
        if ok: out[k] = x                                         # a missing copy writes no field, never a guess
        elif A.is_times(v) or A.is_multiplied(v): raise Refused("%s is not a whole number: nothing written" % k)    # a multiplied copy is never left out silently
    return out


def fact_source(st, ctx, aid):
    """a write_fact's source: automation:<id>, unless the step names source (14 Dec 2026), a copy of one field of the trigger record
    whose value A.copied_source accepts (a fixed prefix, then a bounded charset, the whole value). Absent or anything else: refused,
    nothing written (no fallback to automation:<id>, which would hide a wrong copy). The fact is by run_as either way."""
    if "source" not in st: return "automation:%s" % aid
    src = st["source"]
    if not (isinstance(src, dict) and set(src) == {"copy"} and isinstance(src["copy"], str) and A.SOURCE_FROM.match(src["copy"])):
        raise Refused("source copy refused: the step's source is not one field of the trigger record")
    x = A.at_path(src["copy"], ctx)
    if x is A.MISSING: raise Refused("source copy refused: %s is absent: nothing written" % src["copy"])
    v = A.copied_source(x)
    if v is None: raise Refused("source copy refused: %s is not one of the fixed prefixes then 3 to 200 of [A-Za-z0-9._/:#-]: nothing written" % src["copy"])
    return v


def grant_problem(g, facts, person, connection, automation, broker, call=None):
    """rule 4's tests on a Grant node g ({body, by, at}) and its `grant` facts ([{body, by}]) -> None, or why it does not hold now:
    written by the person, naming this connection, person and automation, unexpired, at most 365 days, never revoked or expired,
    not ended (C6: g["ended"] is the node's end as get_node answers it, from core_ended_at; after an unend it is gone, and the Grant is good
    again), `active` from the broker's identity. call: also the call it must cover (a request); None for rule 23's check"""
    if not g or str(g.get("by")) != str(person): return "no grant from this person for this automation on %s" % connection
    if g.get("ended"): return "the grant was revoked or expired: its node is ended (C6)"   # the word "grant ended", as a revoked one
    if S.erased(str(person)): return "the person's account was erased: no grant of theirs holds"
    gb = body_of(g)
    if A.check("broker.schema.json#/$defs/grant", gb) or gb.get("connection") != connection or gb.get("person") != person or gb.get("automation") != automation:
        return "the grant does not name this connection, person and automation"
    if call is not None and gb.get("calls") and call not in gb["calls"]: return "the grant does not cover %s" % call
    try: exp = datetime.datetime.fromisoformat(gb["expires"].replace("Z", "+00:00"))
    except ValueError: return "the grant's expiry is not a time"
    if exp <= datetime.datetime.now(datetime.timezone.utc): return "the grant expired"
    st = [f for f in facts if isinstance(f.get("body"), dict) and f["body"].get("kind") == "grant"]
    if any(f["body"].get("state") in ("revoked", "expired") for f in st): return "the grant was revoked or expired: a new connect is a new grant"
    if not broker or not any(f["body"].get("state") == "active" and str(f.get("by")) == broker for f in st): return "the grant is not active"
    try:
        at = g["at"] if isinstance(g["at"], datetime.datetime) else datetime.datetime.fromisoformat(str(g["at"]).replace("Z", "+00:00"))
        if exp - at > datetime.timedelta(days=366): return "the grant runs past 365 days"
    except (KeyError, ValueError, TypeError): return "the grant's time is not readable"
    return None


ACCOUNT_GROUP = "account-group:"   # rule 23: a Person's own account group, at their own key (sign-in makes it, as the Person)
KEY_MAX = 200                      # a key is 1 to 200 characters (core/sql/23-own-ids.sql, 37-space-keys.sql: 22023, answered 400)


def mapped_key(conn, match, person, key):
    """a mapped item's node key: <conn>:<match>[:<person>]:<outside id>; when that passes KEY_MAX (2 Dec 2026: an outside id of 181
    characters made a 243-character key, the core answered 400 and the piece stopped), the same head and "h:" and the first 32 hex of
    the whole key's sha256, so every later read finds the same node; its body keeps the full id in its match field"""
    head = "%s:%s:%s" % (conn, match, person) if person is not None else "%s:%s" % (conn, match)
    k = "%s:%s" % (head, key)
    return k if len(k) <= KEY_MAX else "%s:h:%s" % (head, hashlib.sha256(k.encode("utf-8")).hexdigest()[:32])




def extra_key(prefix, owner, key):
    """an extra node's key (mapping.v1 nodes): <prefix>[:<person>]:<the item's key>, the person for a per_person mapping as mapped_key
    keys its item (two people's runs on one outside id must not share a node); past KEY_MAX, the head and "h:"
    and the first 32 hex of the whole key's sha256, so a repeat finds the same node"""
    head = "%s:%s" % (prefix, owner) if owner is not None else prefix
    k = "%s:%s" % (head, key)
    return k if len(k) <= KEY_MAX else "%s:h:%s" % (head, hashlib.sha256(k.encode("utf-8")).hexdigest()[:32])


def account_checks(c, me, op, person, group, coll, gid, connection, trusted, broker):
    """rule 23's checks in the step's own transaction (c), before its write -> None, or why the step is refused. Each read runs as
    the caller the walls need (set local, set back to run_as at the end); a read that fails or cannot be made is a failed check.
    First run_as must hold change on the target, whose row is locked so that a grant written meanwhile waits for this write
    (link.dst references node: the grant's key check waits on the lock)."""
    def as_(who): c.execute("SELECT set_config('core.caller', %s, true)", (str(who),))
    def jb(t):
        try: b = json.loads(t) if isinstance(t, str) else t
        except (TypeError, ValueError): return {}
        return b if isinstance(b, dict) else {}
    try:
        as_(me)
        if not c.execute("SELECT core_may_see(%s)", (coll,)).fetchone()[0]: return "b: no Collection run_as can see at that key"
        r = c.execute("SELECT body FROM node WHERE id = %s AND core_may_change(id) FOR UPDATE", (coll,)).fetchone()
        if not r: return "run_as does not hold change on the target"
        cb = jb(r[0])
        as_(op)                                                   # a: the account group, read as the operator (sign-in gives it see)
        g = c.execute("SELECT body FROM node WHERE id = %s AND core_may_see(id)", (group,)).fetchone()
        if not g: return "a: no account group"
        if jb(g[0]).get("kind") != "Group": return "a: the account group is not a Group"
        if cb.get("kind") != "Collection": return "b: the target is not a Collection"
        creator = None                                            # c: filed_in read as the Collection's creator (only it sees every `in` link out)
        as_(person)                                               # the Person first (sign-in makes it as the Person); the members only if not
        if c.execute("SELECT 1 FROM core_creator WHERE node = %s", (coll,)).fetchone(): creator = person
        else:
            for w in [str(x[0]) for x in c.execute("SELECT node FROM closure WHERE kind = 1 AND anc = %s ORDER BY node LIMIT %s",
                                                   (group, LIMS["creator_try"])).fetchall() if str(x[0]) != person]:
                as_(w)
                if c.execute("SELECT 1 FROM core_creator WHERE node = %s", (coll,)).fetchone(): creator = w; break
        if not creator: return "c: the Collection's creator cannot be read"
        if c.execute("SELECT count(*) FROM link WHERE src = %s AND kind = 5", (coll,)).fetchone()[0]: return "c: the Collection is filed in another Collection"
        as_(me)                                                   # d, e: every live grant on it with its writer (J.4), as run_as (it holds change)
        rows = c.execute("SELECT src::text, kind, by::text FROM link WHERE dst = %s AND kind IN (2, 3) AND (until IS NULL OR until > now())", (coll,)).fetchall()
        if any(src == S.ALL for src, _, _ in rows): return "d: a grant on the Collection is held by all"
        ok = {}
        for _, _, w in rows:
            if w in ok: continue
            if not w: return "e: a grant on the Collection has no writer"
            as_(w)
            ok[w] = c.execute("SELECT 1 FROM node WHERE id = %s AND core_may_change(id) UNION ALL "
                              "SELECT 1 FROM closure WHERE kind = 1 AND node = %s AND anc = %s", (group, w, group)).fetchone() is not None
            if not ok[w]: return "e: a grant on the Collection was written outside the account"
        as_(op)                                                   # f: the Person's Grant naming the trusted identity, read as the operator
        n = c.execute("SELECT body, by::text, at, core_ended_at(id) FROM node WHERE id = %s AND core_may_see(id)", (gid,)).fetchone()   # core_ended_at: get_node's `ended`
        fs = c.execute("SELECT body, by::text FROM fact WHERE node = %s AND body->>'kind' = 'grant' ORDER BY id DESC LIMIT 200", (gid,)).fetchall() if n else []
        why = grant_problem({"body": n[0], "by": n[1], "at": n[2], "ended": n[3]} if n else None, [{"body": b, "by": w} for b, w in fs], person, connection, trusted, broker)
        if why: return "f: " + why
        as_(me)
        return None
    except S.psycopg.Error as e:
        return "a check could not be read (%s)" % type(e).__name__


# ---- the broker (broker.v1) --------------------------------------------------------------------------------------------
def _signing_key(pq=False):
    import os
    from cryptography.hazmat.primitives import serialization
    p = os.environ.get("BRAIN_BROKER_SIGNING_KEY" + ("_PQ" if pq else ""))
    if not p: return None
    with open(p, "rb") as f: return serialization.load_pem_private_key(f.read(), None)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s, *a): return None


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)   # the broker's address only: no proxy, no redirect


class NoBroker(Exception):
    pass


def signed(path, body):
    """a broker.v1 POST (/request or /stream): the exact body bytes signed with the core's broker.v1 key -> urllib Request.
    NoBroker when no broker or no key is configured (the door's own request and stream call use it too)"""
    import os
    url = os.environ.get("BRAIN_BROKER_URL")
    if not url: raise NoBroker("no broker is configured")
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
    try: key, pq = _signing_key(), _signing_key(True)
    except (OSError, ValueError, TypeError): key = None   # a path to a missing, unreadable or malformed key file: refused, never a crash
    if key is None or not isinstance(pq, (MLDSA65PrivateKey, type(None))): raise NoBroker("the core has no broker signing key")
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    sig = base64.urlsafe_b64encode(key.sign(raw)).rstrip(b"=").decode()
    h = {"Content-Type": "application/json", "Brain-Signature": "ed25519=" + sig}
    if pq is not None: h["Brain-Signature-PQ"] = "mldsa65=" + base64.urlsafe_b64encode(pq.sign(raw, b"brain/request/v2")).rstrip(b"=").decode()
    return urllib.request.Request(url.rstrip("/") + path, data=raw, method="POST", headers=h)


def broker_call(req):
    """POST /request, signed; -> a broker.v1 answer (a malformed or missing answer is failed, never ok)"""
    try: r = signed("/request", req)
    except NoBroker as e: return {"v": 1, "request_id": req["request_id"], "status": "refused", "reason": str(e)}
    bump("requests")
    try:
        with OPENER.open(r, timeout=20) as h:
            raw_ans = h.read((1 << 20) + 4096)
            if len(raw_ans) > (1 << 20) + 4095: raise ValueError("answer over 1 MiB")
            ans = json.loads(raw_ans)
    except urllib.error.HTTPError as e:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker answered %d" % e.code}
    except Exception as e:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}
    if not isinstance(ans, dict) or A.check_answer(ans) or ans.get("request_id") != req["request_id"]:
        return {"v": 1, "request_id": req["request_id"], "status": "failed", "reason": "the broker's answer is not broker.v1"}
    return ans


# ---- the connections door's own request and stream call (broker.v1 C1: no run_as, no cause) ----------
def _sk():
    if S is not None: return S.seedkeys
    import seedkeys
    return seedkeys


def account_group_of(person):
    """a Person's own account group: the node at their own key account-group:<person> (sign-in makes it, as the Person)"""
    return _sk().key_id(person, ACCOUNT_GROUP + person)


def in_key_space(node, group, key):
    """node is the node at key in group's key space (core_space_key_id): the connections door's check that a Collection is an
    account group's own (review condition a). The door builds no key itself; this file holds the derivations."""
    try: return str(node) == _sk().space_key_id(group, key)
    except (ValueError, TypeError): return False


def door_grant(person, connection, automation, broker, call=None):
    """the owner's Grant on the connection, the one sign-in writes (grant:<connection>:<automation> in the owner's key space), read as
    the operator and checked as the worker checks it (grant_problem) -> (grant id, None) or (None, why)"""
    op = S.seedkeys.OPERATOR
    gid = grant_of(person, connection, automation); g = read(op, gid, ["grant"])
    why = grant_problem(g, (g or {}).get("facts", []), person, connection, automation, broker, call)
    return (None, why) if why else (gid, None)


def door_request(person, connection, call, args, automation, broker, press=None, by=None, relay=False):
    """one broker.v1 request from the connections door, `as` the owner under their Grant, no run_as and no cause -> (http status,
    answer). No Grant `active`: 409 "connect first", nothing sent. The answer the broker gives is passed back as it is (broker.v1).
    press (with by, the signed-in caller): the caller's id for one press. The request_id is derived from them, so the same press sent twice
    (any hop re-sending a POST) is one call: the second is answered with the first's kept answer (request_id, by the contract).
    relay: the owner's relay door (8 Dec 2026): the broker answers and keeps no copy, and only for a call its pin lists as a relay."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return 409, {"status": "refused", "reason": "connect first"}
    rid = str(uuid.uuid5(NS, "door-press|%s|%s|%s" % (by or person, person, press))) if press else str(uuid.uuid4())
    req = {"v": 1, "request_id": rid, "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
           "sent_at": now()}
    if relay: req["relay"] = True
    if A.check("broker.schema.json#/$defs/request", req): return 400, {"status": "refused", "reason": "not a broker.v1 request"}
    ans = broker_call(req)
    st = {"ok": 200, "refused": 409, "failed": 503}.get(ans.get("status"), 502)   # failed: it may work later, not a bad gateway
    return st, {k: ans[k] for k in ("status", "reason", "answer", "retry_after") if k in ans}


def door_stream(person, connection, call, args, automation, broker, after=None):
    """one broker.v1 stream call from the connections door -> (200, the open response: application/x-ndjson lines {mark, line}) or
    (status, why). No Grant `active`: 409 "connect first", nothing sent."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return 409, {"status": "refused", "reason": "connect first"}
    body = {"v": 1, "stream_id": str(uuid.uuid4()), "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
            "sent_at": now()}
    if isinstance(after, int) and not isinstance(after, bool) and after >= 0: body["after"] = after
    if A.check("broker.schema.json#/$defs/stream", body): return 400, {"status": "refused", "reason": "not a broker.v1 stream call"}
    try: r = signed("/stream", body)
    except NoBroker as e: return 409, {"status": "refused", "reason": str(e)}
    try: return 200, OPENER.open(r, timeout=60)
    except urllib.error.HTTPError as e:
        try: a = json.loads(e.read(4096) or b"{}")
        except ValueError: a = {}
        return (409 if e.code == 409 else 502), {"status": a.get("status") or "failed", "reason": str(a.get("reason") or "the broker answered %d" % e.code)[:200]}
    except Exception as e: return 502, {"status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}


def door_bytes(person, connection, call, args, rng, automation, broker):
    """one bytes call from the connections door -> (200, the open response: its status and headers, the bytes as
    they arrive) or (status, why). No Grant `active`: 409 "connect first", nothing sent."""
    gid, why = door_grant(person, connection, automation, broker, call)
    if why: return 409, {"status": "refused", "reason": "connect first"}
    body = {"v": 1, "bytes_id": str(uuid.uuid4()), "connection": connection, "call": call, "args": args, "as": person, "grant": gid,
            "sent_at": now()}
    if rng: body["range"] = rng
    if A.check("broker.schema.json#/$defs/bytes", body): return 400, {"status": "refused", "reason": "not a broker.v1 bytes call"}
    try: r = signed("/bytes", body)
    except NoBroker as e: return 409, {"status": "refused", "reason": str(e)}
    try: return 200, OPENER.open(r, timeout=30)
    except urllib.error.HTTPError as e:
        try: a = json.loads(e.read(4096) or b"{}")
        except ValueError: a = {}
        return (409 if e.code == 409 else 503 if e.code == 503 else 502), {"status": a.get("status") or "failed", "reason": str(a.get("reason") or "the broker answered %d" % e.code)[:200]}
    except Exception as e: return 502, {"status": "failed", "reason": "the broker did not answer (%s)" % type(e).__name__}


# ---- the worker --------------------------------------------------------------------------------------------------------
class Worker:
    def __init__(s, operator, tick=2.0):
        s.op = operator; s.tick = tick; s.win = None; s.autos = {}; s.stop = False; s.vals = {}; s.known = set(); s.live = None
        s.coll = S.seedkeys.key_id(operator, "worker:automations"); s.queue = S.seedkeys.key_id(operator, "worker:queue")
        # corefast.1: what the change listener named since the last tick (core/api/listen.py). Each starts true: the first tick reads all.
        s.changed = s.dirty = s.queue_named = True; s.enq = False; s.next_claim = 0.0; s.slots = {}; s.sched_why = {}; s.retry_at = {}; s.run_failed = {}; s.run_last = {}; s.retried = {}; s.restored = set(); s.fe_left = {}; s.fe_pos = {}; s.lk = threading.Lock()
        # coredurable.2: s.more, the last read stopped at READS_PER_TICK (read on next tick); s.next_read, the fallback stream read
        s.more = False; s.next_read = 0.0
        s.place_op = S.seedkeys.key_id(operator, "worker:place")                   # the place the operator kept before W3 (W2)
        s.place = S.seedkeys.key_id(S.seedkeys.key_id(operator, "core:worker"), "worker:place"); s.place_made = False; s.next_save = 0.0
        s.next_lapse = 0.0; s.clock_named = True; s.held = None      # C6: the clock (clock()): when it next calls the core
        s.wid = None; s.since = None   # W3: the worker's identity (core_worker()) and when its node was made (the switch); set by on()
        s.spent = {}; s.eff = {}; s.lim_why = None; s.over = {}; s.pruned = 0.0; s.stop_at = {}   # the cap a minute: starter -> times of items queued in the last minute; per automation: its limits
        # load-key (15 Dec 2026): s.key, {id: (rev, ended)} of the automations the last load() read and their run_as identities (None:
        # unknown, the next window reads the window's facts instead); s.idents, those identities; s.why, what set s.dirty; s.auto_named,
        # the listener named an automation or an identity since the last window (only counted: the key decides)
        s.key = None; s.idents = set(); s.why = "other"; s.auto_named = False
        # queue-first (15 Dec 2026): the runners (RUNNERS threads, off the tick). cv/kicks: wake tokens (kick()); claim_lk: one claim at a
        # time in this process, so claims follow the queue's order (sched, seq); holding: target (the item's trigger node) -> the items
        # handed to the runner holding it, in claim order (it runs them one after another); waiting: how many are handed (at most
        # HELD_MAX); open_ev: event items claimed and not done (item -> their time, /readyz only); active: the tick found this process
        # the worker, and on
        s.wake = threading.Event(); s.cv = threading.Condition(); s.kicks = 0; s.claim_lk = threading.Lock(); s.holding = {}; s.waiting = 0; s.open_ev = {}; s.active = False
        s.load_lk = threading.RLock(); s.pm_lk = threading.Lock(); s.runners = []; s.head = None; s.peek_due = 0.0
        s.sched_th = None                                         # sched-thread: the schedules pass under way, on its own thread

    def named(s, nodes):
        """the change listener's tick (on its thread; never blocks): which of the worker's reads may be stale. None: any node."""
        with s.lk:
            if nodes is None: s.changed = s.dirty = s.queue_named = True; s.why = s.why or "other"
            elif not nodes: return
        if nodes is None or s.queue in nodes: s.kick()            # queue-first: an item written: a runner claims (never blocks)
        # worker-event-wake: the tick reads what was named now, not after its sleep; but not for names of the worker's own automations
        # and identities only (its run fact names the automation on every run), else its own writes would spin the loop
        if nodes is None or any(n not in s.autos and n not in s.known and n not in s.idents for n in nodes): s.wake.set()
        if nodes is None: return
        with s.lk:
            s.changed = True
            s.clock_named = True                                  # a new grant may end sooner than the time we were told
            live = s.live or ()
            if ALL in nodes or any(n in live for n in nodes):     # a landing names "all"; a link filed into a live Setup names it
                if not s.dirty: s.why = "setup"
                s.dirty = True
            elif s.coll in nodes:
                if not s.dirty: s.why = "other"
                s.dirty = True
            # load-key: an automation or its identity named is no reason to read them all again (the worker's own run fact on the
            # automation names it on every run): the next window compares the key (load_key), which a fact never changes
            if any(n in s.autos or n in s.known or n in s.idents for n in nodes): s.auto_named = True
            if s.queue in nodes: s.queue_named = True

    def on(s):
        """the core setting worker_on is exactly true, BRAIN_OPERATOR is the database's operator, and the database's worker identity is the
        operator's seed key core:worker, which reads itself (S10: checked once, refused loudly). Step 42 writes no data: on a brain
        where the identity is not made yet, core_worker_ensure() writes it first (54-worker-id.sql)"""
        try: s.vals = {k: S.core_setting(k) for k in ("worker_on", "broker_identity")}    # the core's own settings (step 54)
        except Exception: s.vals = {}; return False
        if s.vals.get("broker_identity") is not None and not S.connections.broker_ok(s.vals["broker_identity"]):
            s.vals["broker_identity"] = None                  # core_broker_ok, read again every tick: a broker with operator rights is none
        if s.vals.get("worker_on") is not True: return False
        if not s.limits(): return False
        if getattr(s, "op_ok", None) is None:
            with S.tx(S.ALL) as c:
                if c.execute("SELECT to_regprocedure('core_worker_ensure()') IS NOT NULL").fetchone()[0]: c.execute("SELECT core_worker_ensure()")
                op, w = c.execute("SELECT CASE WHEN to_regprocedure('core_operator()') IS NULL THEN NULL ELSE core_operator() END, "
                                  "CASE WHEN to_regprocedure('core_worker()') IS NULL THEN NULL ELSE core_worker() END").fetchone()
            want = S.seedkeys.key_id(s.op, "core:worker")
            n = read(want, want) if w is not None and str(w) == want else None    # an identity reads itself
            s.op_ok = op is not None and str(op) == s.op and bool(n)
            if s.op_ok: s.wid, s.since = want, n["at"]                            # never edited: `at` is when it was made
            if not s.op_ok: print("worker: REFUSING to run: BRAIN_OPERATOR %s and worker identity %s are not the database's (%s, %s)" % (s.op, want, op, w), flush=True)
        return s.op_ok

    def limits(s):
        """the operator's Limits record, read this tick (limits.py; pub_node, kept true by the listener). Missing or invalid: False, the
        worker starts nothing (queued work waits), said once per reason in the log and as limits 0 in /healthz."""
        global LIMS, CEILS
        try: v, c, why = S.limits.read()
        except S.Fail: return False                               # busy: try again next tick, as with the settings
        with CL: C["limits"] = 0 if v is None else 1
        if v is None:
            if why != s.lim_why: print("worker: NOT RUNNING: %s (the operator's Limits record at %s)" % (why, S.limits.KEY), flush=True)
            s.lim_why = why; LIMS = CEILS = None; return False
        if s.lim_why is not None or LIMS is None: print("worker: Limits record read", flush=True)
        if (v, c) != (LIMS, CEILS):
            with s.lk: s.why = s.why if s.dirty else "other"; s.dirty = True                            # an edited record: the automations are checked against it again
        s.lim_why = None; LIMS, CEILS = v, c
        if time.monotonic() - s.pruned >= 60.0:                   # starters with nothing in the last minute leave the per-minute table
            s.pruned = time.monotonic(); [s.per_minute(k) for k in list(s.spent)]
        return True

    # 1. automations
    def load(s, why="other"):
        """load-key: counted (loads, last_load_ms, last_load_reason in /readyz); reads every automation and keys what it read"""
        t0 = time.monotonic()
        try:
            with s.load_lk: return s._load()             # queue-first: the tick and the runners' guard both load; one at a time
        finally:
            with CL: LOADS["loads"] += 1; LOADS["ms"] = round((time.monotonic() - t0) * 1000); LOADS["reason"] = why

    def _load(s):
        try: live = s.listing()                                   # HELD and the live Setups, read again with the list
        except S.Fail: return                                     # keep the last list, as a failed walk does
        out, ns, seen = {}, [], set()
        for src in [s.coll] + sorted(live):                       # worker:automations, then what each live Setup files (pkg
            try: w = S.reads.walk(s.op, {"node": [src], "kind": ["in"], "dir": ["in"], "depth": ["1"], "lim": [str(LIMS["list_nodes"])]})
            except S.Fail as f:                                   # install files a package's automations `in` its Setup)
                if f.status == 404: continue                      # a source that does not exist lists nothing
                return                                            # any other failure keeps the last list; the guard re-reads anyway
            for r in w.get("results", []):
                if r["id"] in seen: continue
                seen.add(r["id"]); n = read(s.op, r["id"])
                if n and body_of(n).get("kind") == "Automation": ns.append(n)
        s.known = {n["id"] for n in ns} | set(live)                 # a link filed into a live Setup names it: read again
        for n in ns:
            why = unfit(n)                                        # W1: the checker and the writer, like the limits, refused loudly
            if why:                                               # never fired, never queued: refused once per revision, loudly
                if s.over.get(n["id"]) != (n["rev"], why):           # once per revision and reason (a record edited back and forth: again)
                    s.over[n["id"]] = (n["rev"], why); bump("refused")
                    s.last_run(n["id"], {"automation_rev": n["rev"]}, n["id"], "refused", why, None,
                               item_cause(n["id"], n["rev"], n["id"], 1, chain=s.fresh("load:%s" % n["id"], s.op)))
                continue
            s.over.pop(n["id"], None); out[n["id"]] = n
        s.autos = out
        # load-key: the revisions this load read (an edit after it differs), and the run_as identities' as read now
        s.idents = {body_of(a).get("run_as") for a in out.values() if isinstance(body_of(a).get("run_as"), str)}
        key = {n["id"]: (int(n["rev"]), bool(n.get("ended"))) for n in ns}
        try: key.update(load_key(s.op, s.idents - set(key)))
        except Exception: key = None                              # unknown: the next window reads its facts instead
        s.key = key
        for a in list(out.values()):                               # worker identities: a sealed automation's self-held identity is
            ab = body_of(a)                                       # made when it is loaded, so it can be granted what it reads before
            if A.is_sealed(ab) and ab["run_as"] == identity_of(s.op, a["id"]) and not read(ab["run_as"], ab["run_as"]):   # its first run
                try: s.sealed(a["id"], ab["run_as"], item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("load:%s" % a["id"], ab["run_as"])))
                except S.Fail: bump("errors")

    def listing(s):
        """("only this automations exist"): an automation runs only when a live Setup has
        its identity in `holds`: a Setup landed on "all" that has not ended. Sets HELD, the union of those. The worker only refuses
        (unfit: "not installed"); it never puts an end to an automation: that is the landing tool's own reviewed batch. The list is read from
        the live Setup's body (no schema change: landed_hold, the copy taken at landing, has no reader the core grants)."""
        held, ss = set(), setups(s.op)
        for b in ss.values():
            try: b = json.loads(b) if isinstance(b, str) else b
            except ValueError: continue
            if isinstance(b, dict) and b.get("kind") == "Setup" and isinstance(b.get("holds"), list):
                held |= {x for x in b["holds"] if isinstance(x, str)}
        HELD[0] = frozenset(held); s.live = frozenset(ss)
        return set(ss)                                            # the live Setups: load() reads the automations each files

    # 2. triggers -> items
    @staticmethod
    def fresh(cid, by):
        """a new chain: an outside event (a person's write, a hook, a schedule slot) starts one"""
        return {"id": str(cid)[:200], "by": str(by), "seen": []}

    def per_minute(s, by, take=False):
        """True when the starter `by` may queue one more item this minute (chain_work_per_minute); take: count it"""
        with s.pm_lk:                                             # queue-first: runners queue next items too
            t = time.monotonic(); q = [x for x in s.spent.get(by, ()) if t - x < 60.0]
            if take: q.append(t)
            if q: s.spent[by] = q
            else: s.spent.pop(by, None)
            return len(q) < LIMS["chain_work_per_minute"] or take

    def enqueue(s, a, key, inp, depth, chain):
        k = "work:%s/%s" % (a["id"], key); iid = S.seedkeys.key_id(s.wid, k)        # the worker's node at the item's key
        if read(s.op, S.seedkeys.key_id(s.op, k)): return      # W3's switch: the same trigger, queued before it at the operator's key
        if not s.per_minute(chain["by"]) and not read(s.op, iid):       # loud: the run fact and the chain's stop, never queued (an item
            # already queued, met again when a window is read twice, is no new work: it passes and counts nothing)
            why = "cap: %s queued %d work items in the last minute, the Limits record's chain_work_per_minute" % (chain["by"], LIMS["chain_work_per_minute"])
            cause = item_cause(a["id"], a["rev"], iid, depth, inp.get("event"), chain)
            bump("refused"); s.last_run(a["id"], {"automation_rev": a["rev"]}, iid, "refused", why, None, cause)
            s.stop_chain(chain, a["id"], iid, inp.get("node"), why, cause)
            return
        body = {"kind": "Work", "automation": a["id"], "automation_rev": a["rev"], "trigger": key, "input": inp, "depth": depth, "chain": chain}
        for wait in ENQUEUE_WAITS + (None,):                     # enqueue-retry (17 Dec, bug): a lock_wait on this small write is tried
            try:                                                  # again within the phase, not after a whole tick; the node is at a fixed
                r = act(s.wid, [{"op": "node", "key": k, "body": body, "as": "w"}, {"op": "link", "src": "w", "dst": s.queue, "kind": "in"}],
                        item_cause(a["id"], a["rev"], iid, depth, inp.get("event"), chain))   # key, so a second try is the same write
                break
            except S.Fail as f:
                if f.status == 409: return
                if wait is None or (getattr(f, "extra", None) or {}).get("reason") != "lock_wait" or s.stop: raise
                time.sleep(wait)
        if not r[0].get("existing"): bump("queued"); s.enq = True; s.per_minute(chain["by"], True); s.kick()   # queue-first: a runner claims it

    def stop_chain(s, chain, aid, item, node, why, cause):
        """a loud stop: the chain's node (key chain:<id>, the worker's) filed in worker:stops, with a stop fact. A failure here is
        counted, never raised: the run fact (last_run) is written either way."""
        word = reason_word(why, "refused"); bump("stopped")
        t, k = time.monotonic(), (chain["id"], word)
        if t - s.stop_at.get(k, -1e9) < 60.0: return                # one stop fact a minute per chain and reason (the run facts say each)
        if len(s.stop_at) > 4 * len(s.spent) + 64: s.stop_at = {x: y for x, y in list(s.stop_at.items()) if t - y < 60.0}   # list(): runners stop chains too
        try:
            r = act(s.wid, [{"op": "node", "key": "chain:%s" % chain["id"], "body": {"kind": "Chain", "chain": chain["id"], "by": chain["by"]}, "as": "c"}], cause)
            cid = r[0]["id"]
            try: act(s.wid, [{"op": "link", "src": cid, "dst": S.seedkeys.key_id(s.op, "worker:stops"), "kind": "in"}], cause)
            except S.Fail as f:
                if f.status != 409: bump("errors")             # 409: filed already (a second stop in this chain)
            act(s.wid, [{"op": "fact", "node": cid, "body": {"kind": "stop", "reason": word, "why": str(why)[:500], "automation": str(aid),
                                                            "item": str(item), "node": str(node) if node else None, "at": now()}, "source": "worker"}], cause)
            s.stop_at[k] = t                                      # stamped once filed: a failed filing is tried again on the next stop
        except S.Fail: bump("errors")

    def in_scope(s, me, nid, scope):
        """the node is `in` scope within scope_hops hops (Limits record), walked as run_as (me): only through nodes run_as may see"""
        try: w = S.reads.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(LIMS["scope_hops"])], "lim": [str(LIMS["scope_nodes"])],
                                   "ended": ["1"]})   # structure, ended or not
        except S.Fail: return False
        return scope in {r["id"] for r in w.get("results", [])}

    def in_account_scope(s, me, nid, key):
        """scope {account: <key>} (12 Dec 2026): nid is `in` (within scope_hops hops, walked as run_as, as in_scope) the node at <key>
        in some person's own account group's key space, and run_as holds that node through an account.right:<key>:<group> the landed
        declarations name: a live see or change from that group on the node, run_as that group or a member of it (each read as run_as).
        The person is only a candidate, the collection's writer; the match is the derived id space_key_id(account_group_of(person),
        key), never an id read from a field. No account.new:<key> landed, or no account.right on it: nothing is in scope. Fail-closed on
        the writer: the candidate is the collection's last writer, so a collection last edited by someone other than its person no longer
        matches, and its records stop firing until that person writes it again."""
        groups = s.account_rights(key)
        if not groups: return False
        lst, mine = str(LIMS["list_nodes"]), None
        try: w = S.reads.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(LIMS["scope_hops"])], "lim": [str(LIMS["scope_nodes"])],
                                   "ended": ["1"]})
        except S.Fail: return False
        for r in w.get("results", []):
            c = read(me, r["id"]); p = c and c.get("by")
            if not p or not in_key_space(r["id"], account_group_of(str(p)), key): continue
            held = set()
            for k in ("see", "change"):                           # the holders of a live right on this account's node, that run_as sees
                try: held |= {x["id"] for x in S.reads.walk(me, {"node": [r["id"]], "kind": [k], "dir": ["in"], "depth": ["1"], "lim": [lst]}).get("results", [])}
                except S.Fail: pass
            if not held & groups: continue                        # this account does not grant the declared right
            if mine is None: mine = own_groups(me)                # run_as and its groups (core_groups), not a walk from its own node
            if held & groups & mine: return True
        return False

    def account_rights(s, key):
        """the groups an account.right:<key>:<group> {kind: see|change} names, when account.new:<key> is landed too (the landed
        declarations, read again at most once a minute) -> a set of ids, empty when none"""
        t = time.monotonic()
        if getattr(s, "decl_at", None) is None or t - s.decl_at >= 60.0:
            s.decl = S.connections.declared(); s.decl_at = t
        d = s.decl or {}
        if not isinstance(d.get("account.new:%s" % key), dict): return set()
        pre = "account.right:%s:" % key
        return {k[len(pre):] for k, v in d.items() if k.startswith(pre) and A.UUID.match(k[len(pre):])
                and isinstance(v, dict) and v.get("kind") in ("see", "change")}

    def grant_owner(s, me, nid, n, connection):
        """a grant trigger (9 Dec 2026; the loose first version, the writer is not checked yet): the person whose records nid is
        -> their id, or None. run_as must see the node. The person: the node itself when it is a Person; else the one Person whose own
        collection (a key new_account declares, in their own group's key space, written by them at sign-in) the node is filed `in`.
        Then that person's Grant grant:<connection>:<run_as> must be good now (grant_problem, as door_grant).
        More than one such person: None."""
        if not n: return None
        try:
            if body_of(n).get("kind") == "Person": owners = {str(nid)}
            else:
                w = S.reads.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": ["1"], "lim": [str(LIMS["list_nodes"])]})
                owners = set()                                    # read as run_as: only through collections run_as may see
                for r in w.get("results", []):
                    c = read(me, r["id"]); p = c and c.get("by")
                    if not p: continue
                    g, keys = s.own_space(str(p))
                    if any(in_key_space(r["id"], g, k) for k in keys): owners.add(str(p))
            if len(owners) != 1: return None
            p = owners.pop()
            return p if s.grant_good(p, connection, me) else None
        except S.Fail: return None

    def own_space(s, p, keys=None):
        """person p's own group and the keys declared in its key space (keys: already read)"""
        return account_group_of(p), keys if keys is not None else [e["key"] for e in S.connections.new_account()]

    def grant_good(s, p, connection, me):
        """p's Grant grant:<connection>:<run_as>, read as the operator, is good now (grant_problem, as door_grant): one check for
        the grant trigger and for_each.grant"""
        g = read(s.op, grant_of(p, connection, me), ["grant"])
        return not grant_problem(g, (g or {}).get("facts", []), p, connection, me, s.broker())

    def grant_persons(s, me, connection, cursor=None):
        """for_each.grant (12 Dec 2026): one read of the Grants of that connection and automation the operator sees (find: live
        nodes only) -> (their writers, the next cursor or None). Candidates only: each is checked with grant_good when visited"""
        where = {"all": [{"path": "record.connection", "op": "eq", "value": connection}, {"path": "record.automation", "op": "eq", "value": me}]}
        q = {"kind": ["Grant"], "where": [json.dumps(where, separators=(",", ":"))], "lim": [str(LIMS["list_nodes"])], "fields": ["kind"]}
        if cursor: q["cursor"] = [cursor]
        f = S.reads.find(s.op, q)
        out = []
        for r in f.get("results", []):
            p = str(r.get("by") or "")
            if A.UUID.match(p) and p not in out: out.append(p)
        return out, f.get("cursor")

    def triggers(s):
        """worker identities (28 Nov 2026): ONE window of the stream at a time, [lo, hi), read once per automation identity AS it,
        LIM events a read, at most READS_PER_TICK full reads a tick (a read that drains an identity's share does not count); at the cap the next tick goes on in the same window without a change
        named (s.more). Events fire in fact id order across identities, as one stream read them: an event is fired only once every
        identity still reading has read past it (the frontier), so an item an automation queues for an earlier fact is never queued
        after one for a later fact (a node one automation writes is there before another writes into it). The window closes, and the next
        begins at its top, only when every identity has read its share and every read event is fired; a failure halfway fires the
        same events again (the item keys make the repeat write nothing). One window for all (h is the snapshot's xmin, the same for
        every caller: core/sql/17-stream.sql) means an identity whose automation arrives later loses nothing and repeats nothing.
        The operator reads only its own: the window's marks (no fact) and whether worker:automations or an automation changed in the
        window (then the list is read again, before any event is matched). worker-keepup (14 Dec 2026): while behind (a window that
        closed full: flow.top stopped before now) the next window is read in the same tick, until WINDOWS_S has passed; a window left at
        READS_PER_TICK goes on on the next tick, as before. The schedules (bounded by their own SCHEDULES_S) are the loop's next phase
        (queue-first), not this one's. worker-priority (14 Dec 2026): only once caught up. While behind (s.more: the last window closed full, or was left at
        READS_PER_TICK) no schedule slot is queued, so the window frontier is not slowed by new every/for_each items (each a claim, a
        lease and a done in the stream) while events wait; the first tick that reads to now runs them. A slot that came and went while
        behind is not queued late: the pass after it queues the slot of its own time (an every automation runs once when caught up,
        not once per slot missed). The one throttle; the claim order (core_claim, step 74) puts event items first in the queue."""
        t0 = time.monotonic()
        s.tc = new_tc()                                           # trigger-seen: this tick's, the tick thread's own
        try:
            while s.window() and not s.stop and time.monotonic() - t0 < WINDOWS_S: pass
        finally:
            s.tc["ms"]["total"] = int((time.monotonic() - t0) * 1000)
            with CL: TRIG.clear(); TRIG.update(s.tc)               # prefilter-fire: written once a tick (see trigger-seen)   # s.more stays set: the next tick reads on
        # queue-first (15 Dec 2026): the schedules are their own phase of the loop, after this one (and only once caught up and with no
        # open event item in the queue)

    def window(s):
        """one go at the current window: -> True when it closed full (the next window is due), else False (caught
        up, held, or left at READS_PER_TICK: s.more says the next tick reads on)"""
        with s.lk: s.more = False
        if getattr(s, "tc", None) is None: s.tc = new_tc()        # a window read outside triggers() (tests): its own breakdown
        if s.win is None:                                         # first: from the saved place (C11), else from now
            lo, t = S.flow.mark(s.op); p = s.kept_place()
            s.win = {"lo": p if p and int(p) <= int(lo) else lo, "t": t, "hi": None}
        w = s.win
        if w["hi"] is None:                                       # begin the window: its top, the automations as of it, the identities
            tq = time.monotonic()
            w["hi"], w["th"], w["full"] = S.flow.top(s.op, w["lo"], LIM)   # about LIM facts a window, so a backlog is read window by window
            trig_ms(s.tc, "top", tq); tq = time.monotonic()
            s.tc["windows"] += 1
            w["seen"] = 0
            with s.lk: d, s.dirty = s.dirty, False; why, s.why = (s.why or "other") if d else None, None; na, s.auto_named = s.auto_named, False
            try: lv = live_ids(s.op)                             # a Setup landed or ended since the last load: read again
            except Exception: lv = s.live                         # a failed read is no change: the next window reads again
            if lv != s.live and not d: d, why = True, "setup"
            if not d:                                             # worker:automations, "all" and the live Setups moved in the window
                ev = S.flow.window(s.op, w["lo"], w["hi"], w["t"], 0, [s.coll, ALL] + sorted(s.live or ()), 1)
                if ev: d, why = True, "other" if ev[0].get("node") == s.coll else "setup"
            if not d: why = s.moved(w); d = why is not None      # load-key: an automation's or an identity's rev or end
            if d: s.load(why)
            elif na:                                              # named, nothing it depends on moved: the worker's own run facts
                with CL: LOADS["skipped"] += 1
            ids = sorted({body_of(a)["run_as"] for a in s.autos.values() if "on" in body_of(a)["trigger"]})
            w["after"] = {me: 0 for me in ids}; w["reading"] = set(ids); w["read"] = []   # read: a heap of (fact id, run_as, event), not fired yet
            trig_ms(s.tc, "prep", tq)                                   # trigger-seen: live_ids, the config window, moved() and any load()
        tq = time.monotonic()
        hooks = [a for a in s.autos.values() if body_of(a)["trigger"].get("on") == "fact" and body_of(a)["trigger"].get("fact_kind") == "hook"]
        if s.held is None: f = s.newest(S.seedkeys.key_id(s.op, "worker:stops"), "window_held", lambda f: f["source"] == "worker" and f.get("by") == s.wid, s.op); s.held = bool(f and f["body"].get("held") is True)   # a window another process left held
        if hooks and s.broker() is None:                          # a hook cannot be judged without the hook writer's identity: held,
            if not s.held and s.say_held(True, w["lo"]): s.held = True; print("worker: window held at %s: a hook automation is live and the hook writer's identity is unset" % w["lo"], flush=True); [s.last_run(a["id"], {"automation_rev": a["rev"]}, a["id"], "refused", "held: the hook writer's identity is unset; hook events wait", None, item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("held:%s" % a["id"], s.op))) for a in hooks]
            w["hi"] = None; return False                          # not closed: lo stays, said once; when the identity is set it goes on from here
        if s.held and s.say_held(False, w["lo"]): s.held = False   # a failed write is tried again on the next tick
        trig_ms(s.tc, "held", tq)
        keys, always = s.fidx()
        ev_of = {}                                                # prefilter-fire: each identity's evented automations, once a window pass
        reads = 0
        while True:
            if w["reading"]:                                      # the frontier: the lowest id an identity still reading has read to
                front = min(w["after"][me] for me in w["reading"])
            else: front = None
            tq = time.monotonic()
            try:                                                  # prefilter-fire: a heap in (fact id, run_as) order, the order the sort gave
                while w["read"] and (front is None or w["read"][0][0] <= front):
                    _, me, _, ev = w["read"][0]
                    if me not in ev_of: ev_of[me] = [a for a in s.autos.values() if "on" in body_of(a)["trigger"] and body_of(a)["run_as"] == me]
                    s.fire(me, [ev], ev_of[me]); heapq.heappop(w["read"])   # only now: a failure in fire() fires it again next tick
                    s.tc["fired"] += 1
            finally: trig_ms(s.tc, "fire", tq)
            if not w["reading"]: break
            if reads >= READS_PER_TICK:
                with s.lk: s.more = True                          # the window is not drained: the next tick reads on
                return False
            me = min(w["reading"], key=lambda x: (w["after"][x], x))   # the identity keeping the frontier lowest reads next
            tq = time.monotonic()
            evs = S.flow.window(me, w["lo"], w["hi"], w["t"], w["after"][me], None, LIM)
            trig_ms(s.tc, "read", tq)
            s.tc["reads"] += 1; s.tc["events"] += len(evs); s.tc["outside"] += sum(1 for e in evs if e.get("source") not in ("worker", "queue"))
            keep = []                                             # prefilter-fire: an event no automation can match is never queued to fire;
            for e in evs:                                         # the batch is sorted out first, then queued whole, so nothing raises halfway
                if always or fire_key(e) in keys: keep.append(e)
                else: s.tc["dropped"] += 1
            for e in keep:                                        # (id, run_as, n, event): n, a counter, so the heap never compares events
                s.hn = getattr(s, "hn", 0) + 1; heapq.heappush(w["read"], (e["id"], me, s.hn, e))
            w["seen"] += sum(1 for e in evs if e.get("source") not in ("worker", "queue"))   # not the worker's own bookkeeping
            if len(evs) == LIM: w["after"][me] = evs[-1]["id"]; reads += 1   # only a full read counts against the cap: a quiet
            else: w["reading"].discard(me)                                    # window is read whole in one tick, however many identities
        s.win = {"lo": w["hi"], "t": w["th"], "hi": None}         # every identity's share read and fired: the next window starts at its top
        tq = time.monotonic()
        if w["seen"] and time.monotonic() >= s.next_save: s.keep_place()
        trig_ms(s.tc, "place", tq)
        if w["full"]:
            with s.lk: s.more = True                              # catching up: the next window is read next (this tick or the next)
        return bool(w["full"])

    def moved(s, w):
        """load-key: why the automations must be read again before this window fires (automation, identity), None when nothing load()
        depends on moved. The key: each automation's and run_as identity's (rev, ended), one read by id (load_key). A run fact, or any
        fact, on an automation changes no revision, so the worker's own writes never make it read everything again; windows still
        fire on them (fire() reads them as each run_as). Without a key (its read failed), the window's facts on the automations decide
        (the worker's own left out; an identity is not read there: the operator reads facts only on its own config)."""
        k = None
        if s.key is not None:
            try: k = load_key(s.op, set(s.key) | s.idents)
            except Exception: k = None
            if k is not None and not set(s.autos) <= set(k): k = None   # an automation the operator read is not there: decide by the facts
        if k is not None:
            diff = {i for i in set(k) | set(s.key) if k.get(i) != s.key.get(i)}
            if not diff: return None
            return "identity" if diff <= s.idents else "automation"
        own = lambda e: e.get("source") in ("worker", "queue") and str(e.get("by")) == str(s.wid)
        nodes, after = sorted((s.known - set(s.live or ())) | set(s.autos)), 0   # the operator reads facts only on its own config
        if not nodes: return None
        for _ in range(READS_PER_TICK):
            evs = S.flow.window(s.op, w["lo"], w["hi"], w["t"], after, nodes, LIM)
            for e in evs:
                if not own(e): return "automation"
            if len(evs) < LIM: return None
            after = evs[-1]["id"]
        return "automation"                                       # more of the worker's own than READS_PER_TICK pages: read again

    def kept_place(s):            # the newest stream_place on the worker's worker:place; until it has one, the operator's last (W2, before W3)
        ok = lambda by: (lambda f: f["source"] == "worker" and f.get("by") == by and str(f["body"].get("lo", "")).isdigit())
        f = s.newest(s.place, "stream_place", ok(s.wid), s.wid) or s.newest(s.place_op, "stream_place", ok(s.op))
        return f["body"]["lo"] if f else None

    def keep_place(s):            # make worker:place once, then record the next window's bottom; a failure is counted, never raised
        try:
            if not s.place_made:
                act(s.wid, [{"op": "node", "key": "worker:place", "body": {"kind": "StreamPlace", "name": "Worker stream place"}}]); s.place_made = True
            record(s.wid, s.place, {"kind": "stream_place", "lo": s.win["lo"]}, None)
        except Exception as e:
            bump("errors"); print("worker: the stream place was not kept (%s)" % type(e).__name__, flush=True)
            s.next_save = time.monotonic() + CLAIM_S; return
        s.next_save = time.monotonic() + LIMS["place_save_s"]   # the Limits record (W0), read by on() each tick before any window is read

    def say_held(s, held, lo):    # when a window is first held and when it is let go, once each, on worker:stops (the operator's node, which
        try:                          # the worker may change and the operator reads): True when it was written
            record(s.wid, S.seedkeys.key_id(s.op, "worker:stops"), {"kind": "window_held", "held": held, "since_place": lo, "since_at": now(), "why": "the hook writer's identity is unset" if held else None}, None); return True
        except Exception as e: bump("errors"); print("worker: the held window was not recorded (%s)" % type(e).__name__, flush=True); return False

    def fidx(s):
        """prefilter-fire: fire_index of the automations loaded now, made again whenever the set or a revision in it changed: load()
        puts a new set in place, and guard() puts the revision it checked into the set in place (so the key is the ids and revs)"""
        a = dict(s.autos); k = tuple(sorted((i, n.get("rev")) for i, n in a.items()))
        if getattr(s, "_fidx_of", None) != k: s._fidx, s._fidx_of = fire_index(a), k
        return s._fidx

    def fire(s, me, evs, evented=None):
        """the events run_as (me) read: one work item per event named by the trigger of an automation run as me (its node read as me,
        its scope walked as me). evented: those automations, when the caller has them (prefilter-fire: once a window pass)"""
        if evented is None: evented = [a for a in s.autos.values() if "on" in body_of(a)["trigger"] and body_of(a)["run_as"] == me]
        for ev in evs if evented else []:
            b = ev["body"] if isinstance(ev["body"], dict) else {}
            cz = b.get("cause") if isinstance(b.get("cause"), dict) else {}
            depth = cz.get("depth", 0) if A.is_int(cz.get("depth")) else 0
            chain = cz.get("chain") if valid_chain(cz.get("chain")) else None   # a write of a chain: the item goes on in it
            op = b.get("op") if ev["source"] == "core" else None
            n = None
            for a in evented:
                ab = body_of(a); t = ab["trigger"]
                if t["on"] == "create" and op != "node.create": continue
                if t["on"] == "change" and op != "node.edit": continue
                if t["on"] == "end" and op != "node.end": continue
                if t["on"] == "unlink" and (op != "link.remove" or ("link" in t and b.get("kind") != t["link"])): continue
                if t["on"] == "fact" and (ev["source"] == "core" or b.get("kind") != t["fact_kind"]): continue
                if ev["source"] in ("worker", "queue") and b.get("kind") != "answer": continue   # B1: run, cursor, lease: no trigger
                if t["on"] == "fact" and t["fact_kind"] == "hook" and not s.from_hook(ev["source"], ev["by"]): continue
                if t["on"] == "fact" and A.fact_only(ab.get("when")) and not when_at_read(ab["when"], b):
                    bump("when_at_read"); continue                # W1: the trigger fact decides it and is never edited: no work item
                if n is None: n = read(me, ev["node"]) or {}
                if body_of(n).get("kind") != t["kind"]: continue
                if body_of(n).get("kind") == "Work" and n.get("by") in (s.wid, s.op): continue   # B1: the worker's own items fire nothing (the operator's: from before W3)
                prev = {}
                if t["on"] == "change":
                    try: prev = json.loads(b.get("prev") or "{}")
                    except (ValueError, TypeError): prev = {}
                    if t.get("field") and prev.get(t["field"]) == body_of(n).get(t["field"]): continue
                who = None
                if "grant" in t:                                  # 9 Dec 2026 (loose now, tightened later): a person's
                    if str(ev.get("by")) in (str(me), str(s.wid)): continue   # own records; run_as's and the worker's writes never fire it (the operator's
                    # do: the operator is a person too)
                    who = s.grant_owner(me, ev["node"], n, t["grant"])
                    if not who: continue
                elif A.is_account_scope(ab["scope"]):
                    if not s.in_account_scope(me, ev["node"], ab["scope"]["account"]): continue
                elif not s.in_scope(me, ev["node"], resolve(ab["scope"], {"run_as": me}, s.op)): continue
                inp = {"node": ev["node"], "event": ev["id"], "on": t["on"]}   # references only (worker refs, 28 Nov 2026): the item is the
                # operator's bookkeeping, so it carries no copy of the trigger fact or of the node's earlier body; run() reads both as run_as
                if who: inp["person"] = who                       # the person it fired for: the run checks it again (owner and Grant)
                if chain is None:                                 # an outside event: a fresh chain, counted on whoever started it (a
                    hook = ev["source"] != "core" and b.get("kind") == "hook"   # hook: the node it landed on, not the one hook writer of all)
                    chain = s.fresh("event:%s" % ev["id"], ev["node"] if hook else ev["by"])
                s.enqueue(a, "%s/%s" % (t["on"], ev["id"]), inp, depth + 1, chain)

    def schedules_bg(s):
        """sched-thread (18 Dec 2026, speed): the schedules pass on a thread of its own, one at a time; the tick starts it and goes on.
        A pass was a phase of the tick, and one for_each listing in it (a walk, then a read per node as run_as) is not cut by
        SCHEDULES_S: passes ran 8-15 s about once a minute, and the tick's stream read, which queues every event's items,
        waited behind them (a hook's first items were queued 10-12 s after it landed, 18 Dec 2026). The pass
        keeps to its own state (slots, fe_pos, fe_left, sched_at, retry_at, restored) and one copy of the automations; it queues
        through enqueue(), as the runners' chains do. Its time and whether one is under way: /readyz worker.schedules"""
        th = s.sched_th
        if th is not None and th.is_alive(): return              # one pass at a time: the next starts on a tick after this one is done
        def go():
            S.AGENT.v = "worker"; t0 = time.monotonic()
            with CL: SCHED["running"] = True
            try: s.schedules()
            except Exception:
                with CL: PHASES["schedules"] += 1; C["errors"] += 1
                print("worker: the schedules pass failed (counted: %d)" % PHASES["schedules"], flush=True); traceback.print_exc()
            finally:
                with CL: SCHED["ms"] = round((time.monotonic() - t0) * 1000); SCHED["at"] = now(); SCHED["running"] = False
        s.sched_th = threading.Thread(target=go, name="worker-schedules", daemon=True); s.sched_th.start()

    def schedules(s):
        """each schedule slot that came due, once per slot in this process (the item's key makes a repeat elsewhere write nothing).
        S5: one automation's slot does not stop the others. A listing that raises or is refused marks its slot (not tried again each
        tick) and is said once per revision, reason and slot as a refused run on the automation; a failure while queueing is said the
        same way and tried again on the next tick (the item's key: the repeat writes nothing). worker-keepup (14 Dec 2026): a pass
        goes SCHEDULES_S at most (at least one automation, and one item of it), so a pass over many for_each slots does not keep the
        windows and the queue back for minutes: the next pass goes on at the automation it stopped at (s.sched_at), and a for_each slot
        stopped halfway keeps the rest of its share (s.fe_left: its slot, the nodes still to queue, its place in the listing), queued
        first on that automation's next turn, without listing it again; only then is the slot marked"""
        t0, end = time.time(), time.monotonic() + SCHEDULES_S
        autos = s.autos                                           # sched-thread: one copy; load() on the tick may swap s.autos
        order = list(autos); at = getattr(s, "sched_at", None); s.sched_at = None
        if at in autos: k = order.index(at); order = order[k:] + order[:k]   # from where the last pass stopped, round once
        left_ = s.fe_left
        for k, aid in enumerate(order):
            if k and time.monotonic() >= end: s.sched_at = aid; break      # the pass's time is up: the next one goes on here
            a = autos[aid]
            e = slot = pos0 = info = None; listed = took = False; todo, nids, i = [], [], 0
            try:
                e = body_of(a)["trigger"].get("every")
                if not isinstance(e, int): continue
                slot = int(t0 // e)
                fe = body_of(a)["trigger"].get("for_each")
                if a["id"] not in s.restored: s.restore(a, e, slot, fe)   # once per process: the state its last run fact left
                left = left_.get(a["id"]) if fe else None
                if left and (left[0][0] != e or left[0][1] > slot): left_.pop(a["id"], None); left = None   # its every was edited: gone
                if left:                                          # a share stopped halfway (this slot's, or the one before): its rest first
                    if s.retry_at.get(a["id"], 0) > t0: continue    # its queueing failed: tried again at most once a minute
                    left_.pop(a["id"]); (e, slot), todo, info = left
                else:
                    if s.slots.get(a["id"]) == (e, slot):
                        # 11 Dec 2026, trigger.retry (seconds): after a failed run the slot runs again each retry seconds, until a run is
                        # done (run_failed cleared) or the next slot comes; no retry declared: none
                        r, f = body_of(a)["trigger"].get("retry"), s.run_failed.get(a["id"]); listed = True
                        if A.is_int(r) and r > 0 and not fe and f is not None and t0 - f >= r and s.retried.get(a["id"]) != (slot, int(t0 // r)):
                            s.retried[a["id"]] = (slot, int(t0 // r))
                            s.enqueue(a, "every/%d/%d/retry/%d" % (e, slot, int(t0 // r)), {"slot": slot, "at": slot * e, "retry": int(t0 // r)}, 1,
                                      s.fresh("every:%s/%d/retry/%d" % (a["id"], slot, int(t0 // r)), body_of(a)["run_as"]))
                        continue
                    if s.retry_at.get(a["id"], 0) > t0: continue    # a queueing failure is tried again at most once a minute
                    pos0, took = s.fe_pos.get(a["id"]), True       # restored when queueing fails: the retry lists the same share
                    if fe:                                        # once per matching node, as on a create trigger (ctx.node = it)
                        nids, why = Worker.for_each_list(s, a, fe, slot)
                        if why:                                   # refused: the slot queues none, and says why once
                            s.slots[a["id"]] = (e, slot); s.schedule_refused(a, slot, why[1], why[0]); continue
                        by = (getattr(s, "fe_by", None) or {}) if fe.get("grant") else {}
                        todo = [(nid, by.get(nid)) for nid in nids]   # per node its person (for_each.grant): the item names it
                        # the share's place in the listing, on each of its items: restore() rebuilds fe_pos from it after a restart
                        info = {"from": pos0, "next": s.fe_pos.get(a["id"]), "last": nids[-1] if nids else None}
                listed = True                                     # listed: what fails from here is queueing, tried again next tick
                if fe:
                    while i < len(todo):
                        nid, p = todo[i]
                        s.enqueue(a, "every/%d/%d/%s" % (e, slot, nid), dict({"slot": slot, "at": slot * e, "node": nid, "on": "each", "fe": info}, **({"person": p} if p else {})), 1,
                                  s.fresh("every:%s/%d/%s" % (a["id"], slot, nid), nid))   # per node: one person's node, not the identity all use
                        i += 1
                        if i < len(todo) and time.monotonic() >= end: break   # time is up: the rest of the share on the next pass
                    if i < len(todo): left_[a["id"]] = ((e, slot), todo[i:], info); s.sched_at = aid; break
                    if took and not nids: s.empty_run(a, slot)    # no item, so no run of its own: the slot says it ran
                else:
                    s.enqueue(a, "every/%d/%d" % (e, slot), {"slot": slot, "at": slot * e}, 1, s.fresh("every:%s/%d" % (a["id"], slot), body_of(a)["run_as"]))
                s.slots[a["id"]] = (e, slot); s.retry_at.pop(a["id"], None)   # the whole share queued: the slot is marked
            except Exception as x:                                # no poison item: this automation's slot is refused, the next go on
                bump("errors")
                why = "the schedule could not %s: %s" % ("queue its items" if listed else "list its nodes", type(x).__name__)
                print("worker: schedule %s: %s: %s" % (a.get("id"), why, str(x)[:120]), flush=True)   # the exception's text: the log only
                if slot is not None and not listed: s.slots[a["id"]] = (e, slot)
                elif took and listed:                             # queueing failed: the same share next time, not before a minute
                    if pos0 is None: s.fe_pos.pop(a["id"], None)
                    else: s.fe_pos[a["id"]] = pos0
                    s.retry_at[a["id"]] = t0 + 60
                elif listed and i < len(todo):                    # queueing a share's rest failed: the same rest, not before a minute
                    left_[a["id"]] = ((e, slot), todo[i:], info); s.retry_at[a["id"]] = t0 + 60
                s.schedule_refused(a, slot, why, type(x).__name__)

    def restore(s, a, e, slot, fe):
        """14 Dec 2026 (schedule-restart): slots and run_failed are this process's memory, so a worker restarted (every roll) forgot a
        refused or failed slot, queued its key again (it exists: nothing written) and did not retry it until the next slot. The first
        time this process reads a schedule that declares trigger.retry (no for_each: those do not retry), its retry state is rebuilt
        from its newest run fact: the slot it ran for (its item's input.slot, else the slot of its time), its state and its time. That
        fact for this slot refused or failed: the slot is marked and run_failed is its time, so the retry goes on at the same cadence
        under its own retry key (an item already there, done or dead, blocks nothing: each retry has a new key). Done: the slot is
        marked, no rerun. No fact for this slot (none, or an older slot's): all stays as it was, the slot's key is queued as before
        and an item already at it runs once. A read that fails leaves it as it was too. Not rebuilt: a run fact the automation's node
        refused (filed on the item instead), and a slot whose queueing failed before the restart (its retry comes on the retry key, one
        retry later, still in the slot)"""
        aid = a["id"]; s.restored.add(aid)
        r = body_of(a)["trigger"].get("retry")
        if aid in s.slots: return
        if fe: return s.restore_each(a, e, slot)
        if not (A.is_int(r) and r > 0): return
        try:
            fs = (read(s.op, aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = A.epoch(b.get("at"))
            if at is None or b.get("state") not in ("done", "failed", "refused"): return
            ib = body_of(read(s.op, b["item"]) or {}) if isinstance(b.get("item"), str) and b["item"] != aid else {}
            inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
            mine = ib.get("automation") == aid and str(ib.get("trigger", "")).startswith("every/%d/" % e) and A.is_int(inp.get("slot"))
            if (inp["slot"] if mine else int(at // e)) != slot: return
            s.slots[aid] = (e, slot)
            if b["state"] == "done": s.run_failed.pop(aid, None)
            else: s.run_failed[aid] = at
        except Exception as x:
            bump("errors"); print("worker: schedule %s: its retry state was not rebuilt: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def restore_each(s, a, e, slot):
        """worker-keepup (14 Dec 2026): slots and fe_pos are this process's memory too, so a restarted worker listed every for_each
        schedule again at once (one pass of 9 minutes, no window read meanwhile) and started each from the start of its listing.
        As restore() does for a retry, the first time this process reads a for_each schedule its state is rebuilt from its newest run
        fact: its item's input.slot and input.fe (the share's place in the listing: from, next, and its last node). That slot is this
        one and its last node's item is queued (or it was the slot's empty run): the slot is marked, not listed again, and fe_pos goes on
        at next. This slot, its last node not queued (stopped halfway): fe_pos at from, so the listing gives the same share and the
        items already queued write nothing. An older slot: fe_pos at next, the slot listed as before. No such fact, or a read that
        fails: all as it was (listed from the start)"""
        aid = a["id"]
        try:
            fs = (read(s.op, aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = A.epoch(b.get("at"))
            if at is None or b.get("state") not in ("done", "failed", "refused"): return
            if b.get("items") == 0 and not b.get("item"):        # the slot's empty run (empty_run): it listed and found none
                if b["state"] == "done" and int(at // e) == slot: s.slots[aid] = (e, slot)
                return
            if not isinstance(b.get("item"), str) or b["item"] == aid: return
            ib = body_of(read(s.op, b["item"]) or {}); inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
            fi = inp.get("fe")
            if not (ib.get("automation") == aid and str(ib.get("trigger", "")).startswith("every/%d/" % e) and A.is_int(inp.get("slot"))
                    and isinstance(fi, dict)) or inp["slot"] > slot: return
            pos = fi.get("next")
            if inp["slot"] == slot:
                last = fi.get("last")
                if isinstance(last, str) and read(s.op, S.seedkeys.key_id(s.wid, "work:%s/every/%d/%d/%s" % (aid, e, slot, last))): s.slots[aid] = (e, slot)
                else: pos = fi.get("from")                        # stopped halfway: the same share again
            if isinstance(pos, list): s.fe_pos[aid] = tuple(pos)   # none: from the start, as before
        except Exception as x:
            bump("errors"); print("worker: schedule %s: its for_each state was not rebuilt: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def empty_run(s, a, slot):
        """12 Dec 2026: a for_each slot that found no matching node queues no item, so no run fact would say it ran at all. It files
        one done run on the automation, ok, items 0, wrote 0, no item; at most one each EMPTY_RUN_SECONDS:
        none when the automation's newest run fact is itself an empty one (items 0) younger than that. A run that queued items files
        its own run facts as before. A failure here is counted and logged, not raised into the tick"""
        aid = a["id"]; t0 = time.time()
        try:
            fs = (read(s.op, aid, ["run"]) or {}).get("facts") or []
            b = fs[0].get("body") if fs and isinstance(fs[0].get("body"), dict) else {}
            at = A.epoch(b.get("at")) if b.get("items") == 0 else None
            if at is not None and t0 - at < EMPTY_RUN_SECONDS: return
            t = datetime.datetime.fromtimestamp(t0, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            record(s.wid, aid, {"kind": "run", "state": "done", "at": t, "started": t, "ended": t, "ok": True, "items": 0, "writes": 0,
                                "wrote": 0, "rev": a["rev"] if A.is_int(a.get("rev")) and a["rev"] >= 1 else 1},
                   item_cause(aid, a.get("rev"), aid, 1, chain=s.fresh("every:%s/%d" % (aid, slot), body_of(a)["run_as"])))
        except Exception as x:
            bump("errors"); print("worker: schedule %s: its empty run was not filed: %s: %s" % (aid, type(x).__name__, str(x)[:120]), flush=True)

    def schedule_refused(s, a, slot, why, error):
        """a schedule slot that queued nothing it should have: one refused run on the automation per (revision, error, slot); error:
        the exception's type name, or one word of SCHEDULE_WORDS, not its text (that is in the log)"""
        k = (a.get("rev"), error, slot)                           # not the message: it may change each try
        if s.sched_why.get(a.get("id")) == k: return
        s.sched_why[a.get("id")] = k; bump("refused")
        try:
            s.last_run(a["id"], {"automation_rev": a["rev"]}, a["id"], "refused", why, None,
                       item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("schedule:%s/%s" % (a["id"], slot), s.op)), error=error)
        except Exception as x:
            bump("errors"); print("worker: schedule %s: its refused run was not filed: %s: %s" % (a.get("id"), type(x).__name__, str(x)[:120]), flush=True)

    def for_each_nodes(s, a, fe, slot=0):
        """the nodes for_each_list picks (none when it is refused)"""
        return Worker.for_each_list(s, a, fe, slot)[0]

    def for_each_list(s, a, fe, slot=0):
        """-> (nodes, None), or ([], why) when the listing is refused (S5: the caller says it loudly). The nodes a for_each schedule runs on this slot: of fe.kind, in the automation's scope (5 hops, as in_scope walks), or with
        fe.space (2 Dec 2026, the list read every 6 hours) among the nodes that Group has change on (which include every node keyed in
        its key space, core/sql/37-space-keys.sql), visible to run_as, whose record meets fe.when and fe.due. At most for_each_nodes (the
        automation's limits, automations.effective);
        read as run_as, never the operator. With space (review 1): run_as must be a member of that Group (at any depth), so the
        automation reaches past its scope only through a membership someone gave it. With or without space, each slot starts further
        along the matching nodes, so more than for_each_nodes of them are each visited in turn: share by share, part by part (the
        walk's cursor), then from the first again (12 Dec 2026: before, a scope or space larger than list_nodes was not reached past
        its first part, and a scope's matches past the first for_each_nodes were not reached)."""
        ab = body_of(a); me = ab["run_as"]; cur = s.fe_pos; pos = (None, 0)
        e, why = A.effective(ab, LIMS, CEILS)
        if why: return [], ("limits", "limits: %s" % why)         # a slot queues none, and schedules says why
        most, lst = e["for_each_nodes"], str(LIMS["list_nodes"])
        if fe.get("grant"): return s.for_each_granted(a, fe, me, e)
        try:
            if fe.get("space"):
                space = resolve(fe["space"], {"run_as": me}, s.op)
                # 14 Dec 2026: run_as's groups as the walls read them (core_groups: closure kind 1, any depth; an ended group keeps
                # granting, index decision 11), not a walk from run_as's own node: an Identity's node is granted to the operator
                # alone, so that walk answered 404 and every for_each over a space was refused (walk_failed, from the first run)
                if space not in own_groups(me):                   # ids only in the log; the run says the word
                    print("worker: schedule %s: run_as %s is not a member of the space %s" % (a.get("id"), me, space), flush=True)
                    return [], ("not_member", NOT_LISTED + "run_as is not a member of the space")
                q = {"node": [space], "kind": ["change"], "dir": ["out"], "depth": ["1"], "lim": [lst]}
            elif A.is_account_scope(ab["scope"]): return [], ("scope", NOT_LISTED + "an account scope is for event triggers only")   # automations.check
            else:
                scope = resolve(ab["scope"], {"run_as": me}, s.op)
                q = {"node": [scope], "kind": ["in"], "dir": ["in"], "depth": [str(LIMS["scope_hops"])], "lim": [lst]}
            # 12 Dec 2026: a space or a scope larger than one list read is gone through in parts: each slot runs on the next share of
            # the current part, then the next part (the walk's own sealed cursor), and wraps to the first after the last. Kept in
            # this process only: a restart starts again from the first part
            pos = cur.get(a["id"]) or (None, 0)
            try: w = S.reads.walk(me, dict(q, cursor=[pos[0]]) if pos[0] else q)
            except S.Fail:
                if not pos[0]: raise
                pos = (None, 0); w = S.reads.walk(me, q)              # a cursor that no longer reads: from the first part
        except Refused as x:                                      # a keyed space or scope that names nothing (its text: the log only)
            print("worker: schedule %s: %s: %s" % (a.get("id"), type(x).__name__, str(x)[:120]), flush=True)
            return [], (type(x).__name__, NOT_LISTED + type(x).__name__)
        except S.Fail as f:
            return [], ("walk_failed", NOT_LISTED + "the walk was refused (%s)" % getattr(f, "status", None))
        out = []                                          # every match of the part is collected, then a slot's share is taken in turn
        seen = {}
        for r in w.get("results", []):
            n = read(me, r["id"])
            if not n: continue
            b = body_of(n)
            if b.get("kind") != fe["kind"]: continue
            if Worker.fe_match(s, me, fe, r["id"], b, seen, e): out.append(r["id"])
        off = pos[1] if pos[1] < len(out) else 0
        if off + most < len(out): cur[a["id"]] = (pos[0], off + most)                  # this part has more: its next share next slot
        else: cur[a["id"]] = (w.get("cursor"), 0)                                     # the next part; none: wrap to the first
        return out[off:off + most], None

    def for_each_granted(s, a, fe, me, e):
        """for_each.grant: the nodes of fe.kind among the records of each person grant_persons finds, whose Grant is good now
        (grant_good, read once per person visited), with fe.when and fe.due: the person's Person node (kind Person), or the nodes of
        fe.kind `in` their own collections (own_space, last written by them; one find a read, as run_as). grant_owner is not run per
        node here: the run checks it. A slot stops at for_each_nodes matches or 2 x for_each_nodes + 8 persons visited, keeps its place in
        fe_pos (the Grants' cursor, the person, the key, the find's cursor), so the next slot goes on from there; past the last
        Grant it starts from the first again on the next slot"""
        cur = s.fe_pos; most, lst = e["for_each_nodes"], LIMS["list_nodes"]
        pos = cur.get(a["id"])
        gc, pi, ki, ic = pos if isinstance(pos, tuple) and len(pos) == 4 else (None, 0, 0, None)
        try:
            try: ps, nxt = s.grant_persons(me, fe["grant"], gc)
            except S.Fail:
                if not gc: raise
                gc, pi, ki, ic = None, 0, 0, None; ps, nxt = s.grant_persons(me, fe["grant"])
            out, got, by, leads, visited, good, wrapped, start = [], set(), {}, {}, 0, None, False, (gc, pi)
            s.fe_by = by                                          # node -> its person: the item names it, the run checks it again
            keys = gp = None
            while len(out) < most:
                if pi >= len(ps):                                 # past the last Grant: from the first again, once a slot
                    if not nxt:
                        if wrapped: gc, pi, ki, ic = None, 0, 0, None; break
                        wrapped = True
                    gc, pi, ki, ic = nxt, 0, 0, None; ps, nxt = s.grant_persons(me, fe["grant"], gc); continue
                if wrapped and (gc, pi) == start: break           # round to where this slot began: next slot starts here
                p = ps[pi]
                if good != p:                                     # a person this slot visits: their Grant, checked once
                    if visited >= 2 * most + 8: break             # a slot's reads: in proportion to the persons it visits
                    visited += 1
                    if not s.grant_good(p, fe["grant"], me): pi, ki, ic = pi + 1, 0, None; continue
                    good = p
                if fe["kind"] == "Person":
                    n = read(me, p)
                    if n and not n.get("ended") and body_of(n).get("kind") == "Person" and s.fe_match(me, fe, p, body_of(n), leads, e) and p not in got:
                        out.append(p); got.add(p); by[p] = p
                    pi, ki, ic = pi + 1, 0, None; continue
                if keys is None or gp != p: (g, keys), gp = s.own_space(p, keys), p
                if ki >= len(keys): pi, ki, ic = pi + 1, 0, None; continue
                try: cid = _sk().space_key_id(g, keys[ki])
                except (ValueError, TypeError): ki, ic = ki + 1, None; continue
                c = read(me, cid)
                if not c or str(c.get("by")) != p: ki, ic = ki + 1, None; continue
                q = {"kind": [fe["kind"]], "in": [cid], "lim": [str(lst if most - len(out) > lst else most - len(out))], "body_bytes": [str(LIMS["get_bytes"])]}
                if ic: q["cursor"] = [ic]
                try: f = S.reads.find(me, q)
                except S.Fail:                                    # a cursor that no longer reads: that collection from its first
                    if ic: ic = None
                    else: ki += 1
                    continue
                for r in f.get("results", []):
                    nid = r.get("id")
                    if not nid or nid in got or r.get("ended"): continue
                    b = body_of(read(me, nid) or {}) if r.get("left_out") else body_of(r)
                    if b.get("kind") == fe["kind"] and s.fe_match(me, fe, nid, b, leads, e): out.append(nid); got.add(nid); by[nid] = p
                if f.get("cursor"): ic = f["cursor"]
                else: ki, ic = ki + 1, None
        except S.Fail as f:
            return [], ("walk_failed", NOT_LISTED + "the find was refused (%s)" % getattr(f, "status", None))
        cur[a["id"]] = (gc, pi, ki, ic)
        return out, None

    def fe_match(s, me, fe, nid, b, leads, e):
        """the record b of node nid passes fe.when and fe.due (a refused or failed read: it does not)"""
        ld = (fe.get("due") or {}).get("lead")
        try:
            return A.holds(fe.get("when"), {"record": b}) and \
                A.due(fe, b, lead=s.due_lead(me, fe["due"], nid, b, leads, e["due_lead_seconds"]) if isinstance(ld, dict) else None)
        except (Refused, S.Fail):
            return False

    def due_lead(s, me, d, nid, b, seen, top):
        """2 Dec 2026: a due lead {on, field, default}: the whole seconds in field of the node on names (the record, or one it names:
        the same targets as require's on), read as run_as, at most top (the automation's due_lead_seconds, needs applied); the default
        when that node is not named, not readable, or its field has no whole number >= 0. seen: the nodes already read this slot (node
        -> value). Review 1 (H1): this runs in the tick, so what a record has never raises out of it (a copied id the id pattern lets
        through and uuid refuses, e.g. one with a trailing newline, is a ValueError): any such answer is the default"""
        ld = d["lead"]
        try: tid = resolve(ld["on"], {"node": nid, "record": b, "run_as": me}, s.op)
        except (Refused, S.Fail, ValueError, TypeError): return A.lead_default(d)
        if tid not in seen:
            if tid == nid: seen[tid] = b.get(ld["field"])
            else:
                try: t = read(me, tid)
                except S.Fail: t = None
                seen[tid] = body_of(t).get(ld["field"]) if t else None
        return A.lead_read(d, seen[tid], top)

    def broker(s):
        """the hook writer's identity (the core setting broker_identity): hooks and grant activations count only from it; unset: none"""
        b = s.vals.get("broker_identity")
        return b if isinstance(b, str) and A.UUID.match(b) and b not in (s.op, s.wid) else None   # never the operator's or the worker's identity

    # 3. claim, guard, run, done
    def guard(s, it, ib):
        if not it or not (it.get("by") == s.wid or (it.get("by") == s.op and str(it.get("at")) < str(s.since))):
            return "the work item was not written by the worker"   # the operator's items count only from before W3's switch
        aid = str(ib.get("automation"))
        if aid not in s.autos: s.load()                       # written after this tick's read: read again before refusing
        if aid not in s.autos:                                # after C6, load()'s walk skips an ended automation; get_node still reads it, with `ended`
            gone = read(s.op, aid)
            if gone and gone.get("ended"): return ENDED
            if (s.over.get(aid) or (None, None))[1] == UNINSTALLED: return UNINSTALLED   # in worker:automations, listed by no live Setup
            return "the automation is not one of worker:automations' (or no longer valid)"
        a = read(s.op, aid)
        if not a: return "the automation is not readable"
        if a.get("ended"): return ENDED                       # ended since the last load(): still in s.autos
        if a["rev"] != ib.get("automation_rev"):
            return "the automation changed after this item was queued (rev %s, queued at %s)" % (a["rev"], ib.get("automation_rev"))
        if not by_operator(a): return "the automation's current revision was not written by the operator"
        why = A.check_automation(body_of(a))
        if why: return "the automation does not fit automation.v1: %s" % why
        sealed = A.is_sealed(body_of(a))
        if body_of(a)["run_as"] != identity_of(s.op, aid) and (sealed or not s.shared(aid, body_of(a)["run_as"])):
            return "run_as is not the identity created with this automation"
        if not sealed:
            idn = read(s.op, body_of(a)["run_as"])
            if not idn or idn.get("by") != s.op: return "the automation's identity does not exist (the operator creates it at automation-identity:<id>)"
            if idn.get("ended"): return "run_as has ended: an ended identity has no rights (C16), so nothing runs as it"
        d = ib.get("depth")
        if not A.is_int(d) or d < 1: return "the item's depth %s is not a whole number of at least 1" % d
        e, why = A.effective(body_of(a), LIMS, CEILS)
        why = why or A.within(body_of(a), LIMS, CEILS)
        if why: return "limits: %s" % why
        s.eff[aid] = e; LOCAL.eff = e                             # queue-first: run() takes this runner's (LOCAL), not another revision's
        if sealed:
            why = s.sealed(aid, body_of(a)["run_as"], item_cause(aid, a["rev"], it["id"], d, chain=ib.get("chain")))
            if why: return why
        s.autos[aid] = a; LOCAL.auto = a                          # run() runs exactly the revision the guard just checked (queue-first:
                                                                  # this runner's, kept per thread: a load() on another thread may swap s.autos)
        return None

    def shared(s, aid, me):
        """True when run_as (me) is the operator's identity of another automation that lists this one: the node at key
        automation-identity:<first> (made by the operator, so only it lists) with body {kind: Identity, automation: first, shared: [ids]}
        and aid among them. One identity then carries the Grants and the rights of the automations that do one piece of work together
        (a Person's Grant names one identity; the Person of a mapped row is checked against run_as)"""
        n = read(s.op, me)
        b = body_of(n) if n else {}
        first, lst = b.get("automation"), b.get("shared")
        return bool(n and n.get("by") == s.op and b.get("kind") == "Identity" and isinstance(first, str) and A.UUID.match(first)
                    and identity_of(s.op, first) == me and isinstance(lst, list) and aid in lst)

    def kick(s, n=1):
        """queue-first: wake up to n runners to claim (never blocks; tokens beyond RUNNERS are dropped)"""
        with s.cv: s.kicks = min(s.kicks + n, s.nrun()); s.cv.notify(n)

    def claim_one(s):
        """queue-first: one claim, under claim_lk (claims in this process follow the queue's order) -> None (nothing to claim, or
        HELD_MAX items already wait behind held targets), HANDED, or (claim, target). target is serial_of's key: the item's trigger
        node (input.node; None for an item without one, a schedule slot), or a hook item's own event. An item whose target another
        runner holds is handed to that runner (its deque, in claim order) and this runner claims on: no runner waits on another's target. Per trigger node the items run one at a time
        in claim order, as when one thread ran the whole queue; items of different nodes run at once"""
        S.AGENT.v = "worker"
        with s.claim_lk:
            if s.waiting >= HELD_MAX: return None                 # bounded: so few leases are held unrun (a roll strands at most these)
            try: c = S.flow.claim(s.wid, {"queue": s.queue, "seconds": 3600})   # S4: longer than the longest run (10 steps x 3 tries x 20 s)
            except S.Fail as f: raise RuntimeError("claim: %s %s" % (f.status, f)) from f
            if not c: return None
            with CL: C["claims"] += 1; SEEN["claim_at"] = now()   # worker-seen
            b = body_of(c); inp = b.get("input") if isinstance(b.get("input"), dict) else {}
            tgt = s.serial_of(b, inp)
            if not str(b.get("trigger") or "").startswith("every/"):
                with CL: s.open_ev[c["item"]] = time.time()      # an event item, open until done (/readyz only; its node's time once run reads it)
            if tgt is None: return c, None
            if tgt in s.holding:
                s.holding[tgt].append(c); s.waiting += 1; return HANDED
            s.holding[tgt] = collections.deque(); return c, tgt

    def serial_of(s, b, inp):
        """queue-first: the key a claimed item runs in order under (claim_one's target). An item of a hook automation (trigger on a
        fact of kind hook, as run() reads it) is keyed by its own event, not by the Connection the hook landed on: one Connection gets
        every hook sent to it, so keyed by that node they all ran one at a time on one runner while the others idled (hook-spread,
        18 Dec 2026, speed: a status a hook carried reached its record 11-17 s after the hook). The items of one event still run one
        at a time in claim order (a step may require what an automation before it made from the same event); different events run
        at once, their order kept by the writes themselves (keyed creates, "newer" and "once" fields, a link already there found).
        Any other item: its trigger node, as before; None (a schedule slot) as before; an automation not loaded here: its node"""
        node = inp.get("node") if isinstance(inp.get("node"), str) else None
        if node is None or inp.get("on") != "fact" or not A.is_int(inp.get("event")): return node
        a = s.autos.get(b.get("automation"))                     # s.autos may be swapped by load(): one read of whichever is there
        t = (body_of(a).get("trigger") or {}) if isinstance(a, dict) else {}
        if t.get("on") == "fact" and t.get("fact_kind") == "hook": return "event:%d" % inp["event"]
        return node

    def next_of(s, tgt):
        """queue-first: the item handed to the runner holding tgt, next in claim order; None: the target is let go"""
        if tgt is None: return None
        with s.claim_lk:
            q = s.holding.get(tgt)
            if q: s.waiting -= 1; return q.popleft()
            s.holding.pop(tgt, None); return None

    def run_one(s, c):
        """one claimed item: guard, run, done (S5: never a poison item: an unexpected error ends it failed)"""
        S.AGENT.v = "worker"
        item, lease = c["item"], c["lease"]
        LOCAL.started, LOCAL.writes, LOCAL.applied, LOCAL.run_as, LOCAL.item, LOCAL.auto = now(), 0, 0, None, item, None   # the run fact's started, writes and wrote (last_run)
        LOCAL.eff = LOCAL.read_now = None; LOCAL.fact_source = ""   # queue-first: a run's own state, per runner, fresh for each item
        try:
            it = read(s.op, item); ib = body_of(it) if it else {}
            if it and item in s.open_ev:
                try: t = datetime.datetime.fromisoformat(str(it.get("at")).replace("Z", "+00:00")).timestamp()
                except (TypeError, ValueError): t = None
                if t:
                    with CL:
                        if item in s.open_ev: s.open_ev[item] = t
            cause = item_cause(ib.get("automation") or item, ib.get("automation_rev"), item, ib.get("depth"), chain=ib.get("chain"))
            try:
                why = s.guard(it, ib)
                if why:
                    bump("refused"); res = {"refused": why}
                    record(s.wid, item, {"op": "refused", "why": why}, cause)
                    if str(ib.get("automation")) in s.autos or why == ENDED:   # an ended automation is out of s.autos (C6); its last run still says why
                        s.last_run(str(ib["automation"]), ib, item, "refused", why, None, cause)
                else:
                    res = s.run(item, ib)
            except Exception as e:                                # S5: never a poison item: an unexpected error ends it failed
                bump("errors"); bump("failed"); traceback.print_exc(); res = {"failed": "internal error (%s)" % type(e).__name__}
                if str(ib.get("automation")) in s.autos:
                    s.last_run(str(ib["automation"]), ib, item, "failed", res["failed"], None, cause)
            S.flow.done(s.wid, {"item": item, "lease": lease, "result": res})
        finally: LOCAL.auto = LOCAL.eff = LOCAL.read_now = None

    def run_held(s, c, tgt):
        """queue-first: run a claimed item, then each item handed to this runner for the same target, in claim order, until none is
        left; a failure in one (its done refused) is counted and the next goes on, so no handed item is left behind a failure"""
        while c is not None:
            try: s.run_one(c)
            except Exception:
                with CL: PHASES["work"] += 1; C["errors"] += 1
                print("worker: an item's run or done failed (counted); its lease runs out and it is claimed again", flush=True); traceback.print_exc()
            finally:
                with CL: s.open_ev.pop(c["item"], None)          # done (or given up): no longer an open event item
            if s.stop:                                            # stopping: what is handed and not started is given back (release-claims)
                with s.claim_lk:
                    q = s.holding.pop(tgt, None) if tgt is not None else None
                    s.waiting -= len(q or ())
                s.give_back(list(q or ()))
                return
            c = s.next_of(tgt)
            if c is not None: s.kick()                            # a handed item taken: room under HELD_MAX, a runner claims on

    def give_back(s, items, until=None):
        """release-claims: each claimed item not started goes back to the queue (core_release: its lease runs out now), so another worker
        claims it at once and a stop strands none for the lease's hour; one refused or failing is left to its lease. until: a monotonic
        deadline (a stop has seconds, not minutes). -> how many were given back"""
        n = 0
        for c in items:
            if until is not None and time.monotonic() > until: break
            try:
                if S.flow.release(s.wid, {"item": c["item"], "lease": c["lease"]}).get("released"): n += 1
            except Exception: traceback.print_exc()
            with CL: s.open_ev.pop(c["item"], None)
        with CL: C["released"] += n
        return n

    def stopping(s, seconds=5.0):
        """release-claims: the process is stopping (SIGTERM, a roll): no runner claims or takes a handed item again, and every item handed
        to a runner and not started is given back at once. An item a runner has begun is left to its run or its lease, as before"""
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
        """claim and run queued items on this thread until none is left, or WORK_ITEMS or WORK_S (a direct drain: the loop no longer
        calls it; the runners do the queue, queue-first)"""
        t0, n = time.monotonic(), 0
        while not s.stop:
            if n >= WORK_ITEMS or time.monotonic() - t0 >= WORK_S:
                s.enq = True; return
            r = s.claim_one()
            if not r: return
            n += 1
            if r is not HANDED: s.run_held(*r)

    def runner(s, k):
        """queue-first (15 Dec 2026): one of RUNNERS threads, off the tick. Idle, it waits for a kick (an item written, the queue named,
        or the tick's CLAIM_S); woken, it claims and runs until the queue gives nothing, waking one more runner for each item it takes
        (so a backlog spreads over all runners and an empty queue costs one claim). Leases make claims safe; claim_lk keeps them in
        the queue's order; per trigger node the items run one at a time, in that order, on the runner holding the node: an item of a
        held node is handed to it and this runner claims on (claim_one), never waiting"""
        S.AGENT.v = "worker"
        while not s.stop:
            with s.cv:
                while not s.kicks and not s.stop: s.cv.wait(1.0)
                if s.stop: return
                s.kicks -= 1
            if not s.may_claim(): continue
            with CL: RUN["busy"] += 1
            try:
                while s.may_claim():
                    r = s.claim_one()
                    if not r: break
                    s.kick()                                      # took one: the next runner claims the next
                    if r is not HANDED: s.run_held(*r)
            except Exception:
                with CL: PHASES["work"] += 1; C["errors"] += 1
                print("worker: runner %d failed (counted); it waits for the next kick" % k, flush=True); traceback.print_exc()
                time.sleep(s.tick)
            finally:
                with CL: RUN["busy"] -= 1

    def may_claim(s):
        """queue-first: this process is the worker now: the tick found it so (s.active) and, the listener up, it still holds the lock
        (in memory, no query; a lock lost between ticks stops the runners before the next tick says so)"""
        L = getattr(s, "L", None)
        return s.active and not s.stop and (L is None or not L.up or bool(L.leader))

    def start_runners(s):
        """queue-first: nrun() runner threads, once a process (the loop starts them; they claim only while s.active)"""
        while len(s.runners) < s.nrun():
            t = threading.Thread(target=s.runner, args=(len(s.runners),), daemon=True, name="worker-runner-%d" % len(s.runners))
            s.runners.append(t); t.start()

    def nrun(s):
        """runner-share (15 Dec 2026): how many runners this process starts: RUNNERS, but never more than the request pool's max less
        POOL_KEEP, so the tick (its windows, schedules and connections) and the API's requests always find a free connection. 8
        runners on a pool of 8 held every connection and the tick's triggers waited ~20 s a tick for one.
        Tuning, not a limit (pool and page sizes): raise the pool (api.pool.max) and the runners follow"""
        if getattr(s, "_nrun", None) is None:
            p = getattr(S, "pool", None); pmax = getattr(p, "max_size", None)
            s._nrun = RUNNERS if not isinstance(pmax, int) else max(1, min(RUNNERS, pmax - POOL_KEEP))
        return s._nrun

    def events_open(s):
        """queue-first: event items wait unclaimed at the queue's head: the runners can take no more (every runner busy, or HELD_MAX
        items handed and waiting) and the head is an event item. Items claimed and running do not count (under steady hook traffic the schedules would never run, and a schedule queues only its current slot, so a missed slot is
        lost). The head is read with a dry claim (rolled back, nothing written) at most every PEEK_S, only while saturated, on the
        tick (never on the /readyz probe). The oldest open event item (claimed and not done, or the head) is kept for seen() only"""
        with CL: ev = list(s.open_ev.values()); busy = RUN["busy"]
        if busy < s.nrun() and s.waiting < HELD_MAX: s.head = None  # a runner can take more: nothing waits unclaimed past a kick
        elif time.monotonic() >= s.peek_due:
            s.peek_due = time.monotonic() + PEEK_S
            try:
                with s.claim_lk: c = S.flow.claim(s.wid, {"queue": s.queue, "seconds": 1}, dry=True)
                h = None
                if c and not str(body_of(c).get("trigger") or "").startswith("every/"):
                    it = read(s.op, c["item"]) or {}
                    try: h = datetime.datetime.fromisoformat(str(it.get("at")).replace("Z", "+00:00")).timestamp()
                    except (TypeError, ValueError): h = time.time()
                s.head = h
            except Exception as e:
                bump("errors"); print("worker: the queue's head was not read (%s)" % type(e).__name__, flush=True); s.head = None
        ts = ev + ([s.head] if s.head else [])
        with CL: QSEEN["event_items_open"], QSEEN["oldest_open_event_at"], QSEEN["at"] = bool(ts), (min(ts) if ts else None), time.time()
        return s.head is not None

    def again(s, word):
        """rights were added (the declared pass of schema step 32): each item an automation refused for that reason word (RIGHTS_WORD:
        the checks of a create step's target) is queued once more under a new key, its trigger plus /again-<generation>, with its own input and depth:
        the run checks everything again, as any run does. Read from each automation's newest run facts. -> how many"""
        AGAIN[0] += 1; n = 0
        for aid, a in list(s.autos.items()):
            last = {}                                  # per trigger node: the run of its newest event (the input still current)
            for f in (read(s.op, aid, ["run"]) or {}).get("facts", []):
                b = f.get("body") if isinstance(f.get("body"), dict) else {}
                it = b.get("item")
                if not it or any(it == x[1] for x in last.values()): continue
                ib = body_of(read(s.op, it) or {}) or {}; inp = ib.get("input") if isinstance(ib.get("input"), dict) else {}
                if ib.get("automation") != aid or not isinstance(ib.get("trigger"), str) or not isinstance(inp.get("event"), int): continue
                k = inp.get("node")
                if k in last and last[k][0] >= inp["event"]: continue
                last[k] = (inp["event"], it, b, ib)
            t = body_of(a).get("trigger") or {}
            for k, (ev, it, b, ib) in last.items():    # only a node whose newest event was refused for the word, and never an again item
                # review 2 #3: never a next item (again() of the first item reuses the next keys; a next item's newer run fact can hide a refused
                # first item from this loop, which is the safer side: running the first item again would write its first items again)
                if b.get("state") != "refused" or b.get("reason") != word or "/again-" in ib["trigger"] or "/next-" in ib["trigger"]: continue
                fs = (read(s.op, k, [t["fact_kind"]] if t.get("on") == "fact" and t.get("fact_kind") else None) or {}).get("facts") or []
                if any(isinstance(f.get("id"), int) and f["id"] > ev for f in fs): continue   # the node has a newer fact since (another automation's
                # or none's: a false when writes no run): its newest fact is the input now, never this one
                ch = ib.get("chain") if valid_chain(ib.get("chain")) else s.fresh("again:%s" % it, s.op)
                s.enqueue(a, "%s/again-%d-%d" % (ib["trigger"], AGAIN[1], AGAIN[0]), ib.get("input") or {}, ib.get("depth") or 1, ch); n += 1
        if n: print("again: %d refused items queued once more (%s)" % (n, word), flush=True)
        return n

    def last_run(s, aid, ib, item, state, reason, step, cause, error=None):
        """the run record on the automation, read by whoever sees it: its reason is one word from a fixed list (REASONS); the full
        text goes on the item as a run-detail note, which only holders of change read. writes: the node and edit ops its steps sent.
        wrote: the ops its steps applied (applied(): a repeat at a key, the same link again, a set_field that leaves the node as it
        was, an end of an ended node apply nothing), summed over its steps, on_fail's included; a mapping counts its answer fact's
        written, so the two agree. 0 on a refused or failed run: each step is its own transaction, so the steps before the one that
        stopped it stay applied; the run fact says 0, and those writes are found by their cause (the item). A false automation
        when files no run fact at all (as before)."""
        t = now(); ok = state == "done"
        b = {"kind": "run", "state": state, "at": t, "item": item, "rev": ib.get("automation_rev") or 1,
             "started": t, "ended": t, "ok": ok, "writes": 0, "wrote": 0}
        if getattr(LOCAL, "item", None) == item:                  # this claim's own run
            b["started"], b["writes"] = LOCAL.started or t, int(LOCAL.writes or 0)
            if ok: b["wrote"] = int(getattr(LOCAL, "applied", 0) or 0)   # refused or failed: 0, whatever its earlier steps applied
        if reason and ok: b["reason"] = reason_word(str(reason), state)   # a done run with a reason: a condition not met (nothing to do), no error
        elif reason: b["reason"] = b["error"] = reason_word(str(reason), state)   # error: the word, as reason (the text: run-detail below)
        if isinstance(error, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", error): b["error"] = error   # a type name or a fixed word
        if step is not None: b["step"] = step
        if ((ib.get("input") or {}) if isinstance(ib.get("input"), dict) else {}).get("retry") is not None: b["retry"] = True
        tr = (body_of(s.autos[aid]).get("trigger") or {}) if aid in s.autos else {}
        h = int(time.time() // 3600)
        if state == "refused":                                    # readyz-refused: by the run's one word, never an id or a name
            w = b.get("reason") or "not runnable"
            with CL:
                if w in REFUSED_BY or len(REFUSED_BY) < REFUSED_WORDS: REFUSED_BY[w] = REFUSED_BY.get(w, 0) + 1
                else: REFUSED_BY["other"] = REFUSED_BY.get("other", 0) + 1
        if state in ("failed", "refused"): s.run_failed[aid] = time.time()   # 12 Dec 2026: a refused read retries too (bounded by its slot)
        elif ok: s.run_failed.pop(aid, None)
        # 11 Dec 2026: an every under an hour files a done run only when ok flips or on its first run in each clock hour; a refused
        # or failed run is always filed
        quiet = ok and A.is_int(tr.get("every")) and tr["every"] < 3600 and s.run_last.get(aid) == (True, h)
        s.run_last[aid] = (ok, h)
        if quiet: return
        # 12 Dec 2026: every run files a fact. When the automation's own node refuses it (the worker may not change that node), the
        # run fact goes on the item instead (the worker's own node), and the refusal is said in the log, not lost
        try: record(s.wid, aid, b, cause)
        except S.Fail as f:
            bump("errors"); print("run fact: %s refused it (%s); filed on item %s" % (aid, f.status, item), flush=True)
            if item != aid:
                try: record(s.wid, item, dict(b, filed_on="item", refused=f.status), cause)
                except S.Fail as g: print("run fact: item %s refused it too (%s)" % (item, g.status), flush=True)
        if reason:
            try: record(s.wid, item, {"op": "run-detail", "state": state, "reason": str(reason)[:500]}, cause)
            except S.Fail: bump("errors")

    def run(s, item, ib):
        aid = ib["automation"]; a = getattr(LOCAL, "auto", None)
        if not (isinstance(a, dict) and a.get("id") == aid): a = s.autos[aid]
        ab = body_of(a); me = ab["run_as"]
        LOCAL.run_as = me
        inp = ib.get("input") or {}
        ctx = {"node": inp.get("node"), "prev": inp.get("prev"), "fact": inp.get("fact"), "run_as": me, "item_body": ib}
        chain = ib.get("chain") if valid_chain(ib.get("chain")) else s.fresh("item:%s" % item, me)   # an item queued before chains: its own
        ctx["chain"], ctx["seen"], ctx["lim"] = chain, list(chain["seen"]), (getattr(LOCAL, "eff", None) if a is getattr(LOCAL, "auto", None) else None) or s.eff.get(aid) or A.effective(ab, LIMS, CEILS)[0]
        cause = item_cause(aid, a["rev"], item, ib["depth"], inp.get("event"), chain)
        hooked = (ab.get("trigger") or {}).get("on") == "fact" and (ab.get("trigger") or {}).get("fact_kind") == "hook"
        if hooked and not (inp.get("on") == "fact" and ctx["node"]):   # review 28 Nov: a hook item names its fact; a copy is never trusted
            why = "a hook item carries no reference to its fact"
            bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
        if inp.get("on") in ("fact", "change", "end", "unlink") and ctx["node"]:   # an item of references: the trigger fact, read as run_as
            b, by = s.trigger_fact(me, ctx["node"], inp.get("event"), hooked)
            if b is None:
                why = "run_as may not see the trigger fact"
                bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            if inp["on"] in ("fact", "end", "unlink"): ctx["fact"], ctx["fact_by"], ctx["fact_source"] = b, by, getattr(LOCAL, "fact_source", "")   # fact_by: who wrote it (R23)
            else:
                try: ctx["prev"] = json.loads(b.get("prev") or "{}")
                except (ValueError, TypeError): ctx["prev"] = {}
        if ctx["node"]:
            n = read(me, ctx["node"])
            if not n:
                why = "run_as may not see the trigger node"
                bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            if inp.get("on") == "each" and n.get("ended"):      # 12 Dec 2026: a for_each node ended since its slot: absent now
                why = "run_as may not see the trigger node: it has ended"
                bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            ctx["record"] = body_of(n)
            tg = (ab.get("trigger") or {}).get("grant")
            fg = ((ab.get("trigger") or {}).get("for_each") or {}).get("grant") if inp.get("on") == "each" else None
            if fg:                                                # for_each.grant: the person and their Grant, again now
                pid = s.grant_owner(me, ctx["node"], n, fg)
                if not pid or pid != inp.get("person"):
                    why = "the for_each grant's person has no good Grant on %s to run_as now, or the record is no longer theirs" % fg
                    bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
                ctx["trigger"] = {"person": pid}
            if tg:                                                # a grant trigger: the person, found and checked again now (never the item's copy alone)
                who = s.grant_owner(me, ctx["node"], n, tg)
                if not who or who != inp.get("person"):
                    why = "the grant trigger's person has no good Grant on %s to run_as now, or the record is no longer theirs" % tg
                    bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
                ctx["trigger"] = {"person": who}
        elif reads_trigger(ab):                                   # S7, rule 9: a schedule has no trigger node to read
            why = "a schedule has no trigger node: the steps may not name record, prev or fact"
            bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
        ctx["_clock"] = A.now()                                   # one clock per run: its when, every {now}, now_plus and epoch({now}), and reduce's
        # age_over. A step tried again keeps it; the item claimed again is a new run and reads its own. Grants, waits, leases and timeouts read the real clock
        with CL: C["runs"] += 1; SEEN["run_at"] = now()   # worker-seen
        try:
            if not when_true(ab.get("when"), ctx):                # a false when does nothing, writes nothing
                if inp.get("next") is not None: record(s.wid, item, {"op": "fanout-next-stopped", "why": "when"}, cause)   # review #7
                return {"ok": True, "when": False}
        except (Refused, S.Fail) as e:
            bump("refused"); s.last_run(aid, ib, item, "refused", e, None, cause); return {"refused": str(e)}
        state, reason, at = "done", None, None
        steps = list(enumerate(ab["steps"]))
        pg = inp.get("next")
        if pg is not None:                                        # a next item of a fan-out step with items > 1: that step alone, from its cursor
            if next_step(ab, pg, ctx["lim"]) is None:
                why = "a next item names no fan-out step of this automation with that many items"
                bump("refused"); s.last_run(aid, ib, item, "refused", why, None, cause); return {"refused": why}
            ctx["next"], ctx["next_after"] = pg, pg["after"]
            steps = [x for x in steps[:pg["step"]] if x[1].get("action") == "require"] + [steps[pg["step"]]]   # review #3: its guards again
        for i, st in steps:
            retried = False
            while True:
                # 12 Dec 2026: a step whose edit is refused 409 stale_revision (another write to its target landed between the step's
                # read and its write, e.g. two automations on one record) is read and run again ONCE. Safe because nothing of it took effect: act()
                # is one S.write, one transaction (all or none), so the refused batch rolled back whole, and the retry is only taken
                # when no write at all committed during this try (LOCAL.commits unchanged: a step of several acts, fan-out or
                # bookkeeping, that wrote before the 409 is not run again) and the step sends nothing outside (request, fetch).
                # The retry starts from a deep snapshot of the whole ctx taken before the first try (whatever the try set or changed
                # in it, at any depth, the chain's fingerprints included, is taken back), so it reads as the first try did and the
                # same write is not mistaken for a loop. Once per step per item: a second 409 refuses the run, reason word "conflict".
                # The snapshot is taken only for a step that can retry (not OUTSIDE). "nothing done" (NothingDone) is an ok end, not a
                # refused write, so it is not retried.
                if not retried:                                   # a ctx that cannot be copied: no retry for this step (a 409 is "conflict")
                    try: back = deepcopy(ctx) if st.get("action") not in OUTSIDE else None
                    except Exception: back = None
                commits = getattr(LOCAL, "commits", 0)
                try: s.step(i, st, ctx, ab, aid, item, cause)
                except NothingDone as e: state, reason, at = "done", str(e), i   # a condition not met: the run stops here, ok
                except Refused as e: state, reason, at = "refused", str(e), i
                except Failed as e: state, reason, at = "failed", str(e), i
                except S.Fail as f:
                    if stale(f) and getattr(LOCAL, "commits", 0) == commits and st.get("action") not in OUTSIDE:
                        if not retried and back is not None:
                            retried = True; ctx.clear(); ctx.update(back); bump("retried"); continue
                        state, reason, at = "refused", STALE, i
                    else:
                        ctx["_core_status"] = f.status
                        state, reason, at = ("failed" if f.status in (503,) or f.status >= 500 else "refused"), "the core refused the write (%d)" % f.status, i
                break
            if reason is not None: break
        looped = state == "refused" and reason_word(reason, state) == "loop"
        if looped: s.stop_chain(chain, aid, item, ctx.get("node"), reason, cause)   # loud: the chain's stop beside the run fact
        if state != "done" and not looped:                         # a loop stops the chain: its on_fail never carries it on; a next item runs
            # on_fail for its own failure (review 3 #1: its first item may have succeeded, so nothing else would mark it)
            ctx["_on_fail"] = True
            ctx["failure"] = dict({"status": state, "reason": ctx.pop("_outside_reason", None) or reason, "step": at},
                                  **({"core": ctx.pop("_core_status")} if "_core_status" in ctx else {}))   # what on_fail reads
            for j, st in enumerate(ab.get("on_fail") or []):
                try:
                    if "when" in st:                              # {when, step}: only for the failure its when names
                        if not when_true(st["when"], ctx): continue
                        st = st["step"]
                    s.step(100 + j, st, ctx, ab, aid, item, cause)
                except Loop as e:                                 # a loop inside on_fail is a stop too, filed as one
                    reason = "%s; on_fail step %d: %s" % (reason, j, e); s.stop_chain(chain, aid, item, ctx.get("node"), str(e), cause); break
                except (Refused, Failed, S.Fail) as e: reason = "%s; on_fail step %d: %s" % (reason, j, e); break
        bump(state if state != "done" else "done")
        s.last_run(aid, ib, item, state, reason, at, cause)
        return {"ok": state == "done", "state": state, "reason": reason, "step": at}

    def linked(s, me, src, dst, kind):
        """the link src -> dst of this kind is there, read as run_as (its out links, the kind as get_node names it)"""
        n = read(me, src)
        return bool(n) and any(str(l.get("id")) == str(dst) and l.get("dir") == "out" and S.kind_of(l.get("kind")) == S.kind_of(kind)
                               for l in n.get("links") or [])

    def from_hook(s, src, by):
        """a hook fact counts only from the hook writer's identity, under its source prefix (fire() and run() both check it)"""
        who = s.broker(); return bool(who) and str(src or "").startswith("broker:") and str(by) == str(who)

    def trigger_fact(s, me, node, event, hook=False):
        """(the body of fact `event` on `node`, who wrote it), read as run_as (me); (None, None) when it may not see it or it is not there.
        hook: the fact must be a hook fact by the hook writer's identity, under its source prefix (review 28 Nov: fire() checks it, and so does
        every run, so an item written by hand never stands in for it)"""
        if not A.is_int(event) or event < 1: return None, None
        try: n = S.get_node(me, str(node), {"facts_before": [str(event + 1)], "facts_limit": ["1"]})
        except S.Fail: return None, None
        f = (n.get("facts") or [None])[0]
        if not (isinstance(f, dict) and f.get("id") == event and isinstance(f.get("body"), dict)): return None, None
        if hook and not (s.from_hook(f.get("source"), f.get("by")) and f["body"].get("kind") == "hook"): return None, None
        LOCAL.fact_source = str(f.get("source") or "")           # cal.2: a grant on a mapped fact needs the worker's broker: source (queue-first: per runner)
        return f["body"], str(f.get("by"))

    def step(s, i, st, ctx, ab, aid, item, cause):
        ctx["_raw"], ctx["_step"] = st, ("on_fail:%d" % (i - 100) if ctx.get("_on_fail") else i)   # the step as written, its own index
        st = A.bind_new(st, NS, item, i)                          # {new: "uuid"}: a uuid5 of (item, step, name), the same on a retry
        me = ab["run_as"]; a = st["action"]
        if "lim" not in ctx:                                      # run() sets these; a step called alone gets its item's own chain
            ctx["lim"] = A.effective(ab, LIMS, CEILS)[0]
        if "chain" not in ctx: ctx["chain"] = s.fresh("item:%s" % item, me)
        ctx.setdefault("seen", list(ctx["chain"]["seen"]))
        if a in ("write_fact", "set_field") and is_fanout(st["on"]):
            s.each(st, ctx, aid, item, cause, me, i)
        elif a == "write_fact":
            nid, body = resolve(st["on"], ctx, s.op), fill(st["body"], ctx)
            act(me, [{"op": "fact", "node": nid, "body": body, "source": fact_source(st, ctx, aid)}], s.wrote(ctx, cause, aid, nid, ["fact", stable(ctx["_raw"].get("body"), body, ctx)]))
        elif a == "require":                                      # a guard: read as run_as, the field must be the literal, nothing written
            n = read(me, resolve(st["on"], ctx, s.op), [st["fact"]] if "fact" in st else None)   # fact: only facts of that kind
            if not n or n.get("ended"): raise Refused("run_as may not see the node the step requires%s" % (" (it has ended)" if n else ""))   # 12 Dec 2026: an ended node is absent
            if "fact" in st:                                      # a fact of the kind run_as may read is there, or (value null) none is
                has = any(isinstance(f, dict) and isinstance(f.get("body"), dict) and f["body"].get("kind") == st["fact"] for f in n.get("facts") or [])
                if has != (st["value"] == "exists"): raise NothingDone("a %s fact is %s%s" % (st["fact"][:40], "there" if has else "not there", NOTHING))
                return
            v = body_of(n).get(st["field"])
            if v != st["value"] or type(v) is not type(st["value"]): raise NothingDone("%s is not %s%s" % (st["field"], json.dumps(st["value"])[:40], NOTHING))   # cal.2: type-strict (1 is not true)
        elif a == "set_field":
            s.set_field(me, resolve(st["on"], ctx, s.op), st, ctx, cause, aid)
        elif a == "create":
            pre = None
            if A.is_account(st["in"]): dst, pre = s.account_in(st["in"], ctx, me, ab)   # rule 23: worked out and checked here, never read from a field
            else: dst = resolve(st["in"], ctx, s.op)
            if A.is_keyed(st["key"]):                         # step 26: in a group's key space; the core refuses a run_as outside the group
                ok, v = A.value(st["key"]["key"], ctx)
                if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise Refused("the key's path is missing")
                node = {"op": "node", "key": "%s:%s" % (st["key"]["prefix"], v), "space": resolve(st["key"]["space"], ctx, s.op)}
                kv = stable(ctx["_raw"]["key"].get("key"), v, ctx)
            else:
                ok, k = A.key_value(st["key"], ctx)
                if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise Refused("the key's path is missing")
                node = {"op": "node", "key": "%s" % k}
                kv = stable(ctx["_raw"].get("key"), k, ctx)
            also = [{"op": "link", "src": "n", "dst": resolve(st["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in st else []
            act(me, [dict(node, body=fill(st["body"], ctx), **{"as": "n"}),   # the same key again: the core answers existing, writes nothing
                     {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also, s.wrote(ctx, cause, aid, dst, ["create", kv]), pre)
        elif a in ("link", "unlink"):
            src, dst = resolve(st["src"], ctx, s.op), resolve(st["dst"], ctx, s.op)
            try: act(me, [{"op": a, "src": src, "dst": dst, "kind": st["kind"]}], s.wrote(ctx, cause, aid, src, [a, dst, st["kind"]]))
            except S.Fail as f:                                   # 28 Nov 2026: the same link again writes nothing, as a create at the same key
                if not (a == "link" and f.status == 409 and s.linked(me, src, dst, st["kind"])): raise
        elif a in ("end", "unend"):                               # op end (C6), op unend (C10), as run_as like every write step
            nid = resolve(st["on"], ctx, s.op)
            act(me, [{"op": a, "id": nid, "reason": st["reason"]}], s.wrote(ctx, cause, aid, nid, [a, st["reason"]]))
        elif a in ONE_CALL:                                       # each has a method of its own
            getattr(s, ONE_CALL[a])(i, st, ctx, ab, aid, item, cause)
        elif a in OUTSIDE[1:]:                                    # the two fetches
            s.fetched(i, st, ctx, ab, aid, item, cause, me)
        else:                                                     # a step that works out what it writes (tally, grant, check_states,
            c2 = s.wrote(ctx, cause, aid, ctx.get("node") or aid, ["step", a])   # project, snapshot, put_copies, verify): the same step
            if a == "tally": s.tally(st, ctx, me, c2)                            # again for the same trigger node along one chain is a loop
            elif a == "grant": s.grant(st, ctx, ab, me, c2)
            elif a == "check_states": s.check_states(st, ctx, ab, aid, item, c2)
            elif a == "project": s.project(st, ctx, ab, aid, item, c2)
            elif a == "snapshot": s.snapshot(st, ctx, ab, aid, item, c2)
            elif a == "put_copies": s.put_copies(st, ctx, ab, aid, item, c2)
            elif a == "verify": s.verify(st, ctx, ab, aid, item, c2)

    def fetched(s, i, st, ctx, ab, aid, item, cause, me):
        """fetch_url: a guarded GET (core/api/fetch.py); its answer is answer.* for the next steps, nothing written. keep_file_from:
        the same GET kept as a node the bytes door serves, made the way create does (in, key, body, also_in) with the step's own
        content, encoding and content_type; answer.* is {id, final, content_type, bytes}. A guard or limit that says no fails the step"""
        ok, loc = A.value(st["url"], ctx)
        if not ok or not isinstance(loc, str): raise Refused("the location's path is missing")
        try:
            if st["action"] == "fetch_url": ctx["answer"] = FETCH.fetch_url(loc); return
            got = FETCH.keep(loc, tuple(st.get("types") or FETCH.KEEP_DEFAULT), st.get("max_px"))
        except FETCH.Blocked as e: raise Failed("fetch: %s" % e) from e
        s.keep_node(st, ctx, {k: st[k] for k in ("in", "key", "also_in") if k in st}, got, aid, cause, me)
        ctx["answer"] = {"id": ctx.pop("_kept_id", None), "final": got["final"], "content_type": got["content_type"], "bytes": got["bytes"]}

    def keep_node(s, st, ctx, mk, got, aid, cause, me):
        """the create step's write, with a body the worker filled (the content does not pass through fill or a copy path)"""
        dst = resolve(mk["in"], ctx, s.op)
        if A.is_keyed(mk["key"]):
            ok, v = A.value(mk["key"]["key"], ctx)
            if not ok or not isinstance(v, (str, int)) or isinstance(v, bool) or not str(v): raise Refused("the key's path is missing")
            node = {"op": "node", "key": "%s:%s" % (mk["key"]["prefix"], v), "space": resolve(mk["key"]["space"], ctx, s.op)}; kv = stable(ctx["_raw"]["key"].get("key"), v, ctx)
        else:
            ok, k = A.key_value(mk["key"], ctx)
            if not ok or not isinstance(k, (str, int)) or isinstance(k, bool): raise Refused("the key's path is missing")
            node = {"op": "node", "key": "%s" % k}; kv = stable(ctx["_raw"].get("key"), k, ctx)
        filled = dict(fill({k: v for k, v in st["body"].items()}, ctx), content=got["content"], encoding="base64", content_type=got["content_type"])
        also = [{"op": "link", "src": "n", "dst": resolve(mk["also_in"], ctx, s.op), "kind": "in"}] if "also_in" in mk else []
        r = act(me, [dict(node, body=filled, **{"as": "n"}), {"op": "link", "src": "n", "dst": dst, "kind": "in"}] + also,
                s.wrote(ctx, cause, aid, dst, ["keep_file_from", kv]))
        ctx["_kept_id"] = (r[0] or {}).get("id") if isinstance(r, list) and r else None

    def wrote(s, ctx, cause, aid, node, what):
        """the cause of one write in the item's chain: its fingerprint added to chain.seen. The same automation writing the same value on
        the same node again in this chain is a loop: Loop (a Refused) before anything is written."""
        if len(ctx["seen"]) >= ctx["lim"]["chain_seen"]:          # the path's writes past the record's chain_seen: stopped, not grown
            raise Loop("loop: this chain (%s) already carries %d writes on one path, the Limits record's chain_seen" % (ctx["chain"]["id"], len(ctx["seen"])))
        f = fingerprint(aid, node, [ctx.get("_step")] + list(what))
        if f in ctx["seen"]:
            raise Loop("loop: this automation already wrote the same %s on node %s in this chain (%s): stopped before writing it again"
                       % (what[0] if isinstance(what, list) else "value", node, ctx["chain"]["id"]))
        v = fingerprint(aid, "", ["return", ctx.get("_step")]); mine = ctx.setdefault("_visited", set())
        if v not in mine:                                         # once per item: how often this automation's step ran again along the
            n = ctx["seen"].count(v)                              # path that led here, on any node (chain_revisits, Limits record): a
            if n >= ctx["lim"]["chain_revisits"]:                 # cycle repeats some step, so every cycle is bounded; distinct
                raise Loop("loop: this automation's step %s ran %d times already along this chain (%s), the Limits record's chain_revisits"
                           % (ctx.get("_step"), n, ctx["chain"]["id"]))   # automations one after another are not
            mine.add(v); ctx["seen"].append(v)
        ctx["seen"].append(f)
        return dict(cause, chain={"id": ctx["chain"]["id"], "by": ctx["chain"]["by"], "seen": list(ctx["seen"])})

    def set_field(s, me, nid, st, ctx, cause, aid):
        n = read(me, nid)
        if not n: raise Refused("run_as may not see the target node")
        if not n.get("can_change"): raise Refused("run_as may not change the target node")
        b = body_of(n)
        if "from" in st and b.get(st["field"]) != st["from"]:
            raise Refused("%s does not hold the value the step expects (from): nothing written" % st["field"])
        ok, v = A.value(st["value"], ctx)
        if not ok: raise Refused("the value's path is missing: nothing written")
        if "newer" in st:                                         # only when later than the guard field's time (an older event: no write)
            ok, t = A.value(st["newer"]["value"], ctx); was = b.get(st["newer"]["field"])
            if not ok or A.epoch(t) is None: raise Refused("the newer value is not a time: nothing written")
            if was is not None:
                if A.epoch(was) is None: raise Refused("%s is not a time: nothing written" % st["newer"]["field"])
                if A.epoch(t) <= A.epoch(was): return
            b[st["newer"]["field"]] = t
        b[st["field"]] = v
        if b == body_of(n): return                                # the node stays as it was: nothing written, so nothing fires
        act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], s.wrote(ctx, cause, aid, nid, ["set", st["field"], stable((ctx.get("_raw") or st).get("value"), v, ctx)]))

    def go_on(s, st, ctx, aid, item, cause, i, cursor):
        """each_linked.items (2 Dec 2026, back-compatible: absent or 1 is the one item a step always had): the rest of a capped or
        unread fan-out step goes on as a new work item of the same automation, with the same trigger input, its chain and depth 1,
        that runs ONLY that step (and the require steps before it), from the link after the last one taken. At most `items` work
        items per step in all, never above the Limits record's fanout_items; each capped one records the cap. Only a depth-1 item
        goes on (the first automation of a chain: one event may reach up to items x fanout_nodes
        linked records, the ones it sets off keep fanout_nodes), never an on_fail step, and only after the step's own writes. A next
        item carries the first item's chain as it was queued: a sibling of it, never a revisit. Needs the item's own body (run()
        keeps it in ctx): a step run outside run() never goes on."""
        ib = ctx.get("item_body"); el = st["on"]["each_linked"]
        most = min(el.get("items", 1), ctx["lim"].get("fanout_items", 1))
        n = ((ctx.get("next") or {}).get("n") or 1) + 1
        if not isinstance(ib, dict) or not A.is_int(i) or not 0 <= i < 100 or not A.is_int(most) or n > most or aid not in s.autos: return
        if ib.get("depth") != 1:                                  # review 1202 #1: only the first automation of a chain goes on
            record(s.wid, item, {"op": "fanout-next-refused", "why": "depth"}, cause); return
        base = str(ib.get("trigger")).split("/next-")[0].split("/again-")[0]   # review #6: an again of the first item reuses its next keys
        key = "%s/next-%d-%d" % (base, i, n)
        inp = dict(ib.get("input") or {}, next={"step": i, "after": cursor or "", "n": n})
        s.enqueue(s.autos[aid], key, inp, 1, ctx["chain"])
        record(s.wid, item, {"op": "fanout-next", "next": key, "n": n}, cause)

    def each(s, st, ctx, aid, item, cause, me, i=None):
        """write_fact or set_field on each node of an each_linked target, one write each as run_as. A node the core refuses (or
        whose set_field does not hold) is noted on the item and the others still get theirs; the step is refused only when every
        node refused. One work item writes at most fanout_nodes nodes (its limits) over all its fan-out steps (on_fail included): past
        that the rest is not written and the item says so (review, finding 1: no 10 x 50 per item)."""
        most = ctx["lim"]["fanout_nodes"]
        left = ctx.setdefault("fanout_left", most)
        if left <= 0:
            record(s.wid, item, {"op": "fanout-capped", "written_at_most": most}, cause)
            s.go_on(st, ctx, aid, item, cause, i, ctx.get("next_after") or ""); return   # review #2: none written here, all go on
        ids, note, large, cursor = fanout(me, st["on"], ctx, s.op, left, ctx.get("next_after"))
        if note == "capped": record(s.wid, item, {"op": "fanout-capped", "written_at_most": most}, cause)
        if note == "unread": record(s.wid, item, {"op": "fanout-unread", "links_read": LIMS["fanout_reads"] * 200}, cause)
        for nid in large: record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": "too large to read"}, cause)
        ctx["fanout_left"] = left - len(ids)
        done, why = 0, None
        for nid in ids:
            try:
                if st["action"] == "write_fact":
                    body = fill(st["body"], ctx)
                    act(me, [{"op": "fact", "node": nid, "body": body, "source": fact_source(st, ctx, aid)}], s.wrote(ctx, cause, aid, nid, ["fact", stable((ctx.get("_raw") or st).get("body"), body, ctx)]))
                else: s.set_field(me, nid, st, ctx, cause, aid)
                done += 1
            except Loop: raise                                    # a loop stops the item, loudly (run): never one skipped node
            except Refused as e: why = str(e); record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": why[:200]}, cause)
            except S.Fail as f:
                if f.status >= 500: raise
                why = "the core refused the write (%d)" % f.status; record(s.wid, item, {"op": "fanout-skipped", "node": nid, "status": f.status}, cause)
        if ids and not done: raise Refused(why or "every node refused")
        if cursor: s.go_on(st, ctx, aid, item, cause, i, cursor)   # review #6: after this item's own writes, never past a failed one

    # ---- sealed automations: snapshot, put_copies, verify (generic: no kind, key or field of anything they copy is named here) --------
    # A sealed automation is one with a snapshot or put_copies step; it has only snapshot, put_copies and verify steps
    # (automation.v1). Its identity (identity_of(operator, automation), as for any) is made by the worker as itself (core_node_self:
    # the node's id is its maker's), so it alone has change on it: nobody can join it or grant on it, and brain-api refuses any signed
    # token naming it (server.sealed_identity). A copy counts only when such an identity wrote it, never edited. A node handed to one
    # (every other change ended, out of every collection) is then written by put_copies alone. Why new steps (no existing one could
    # carry it): create writes one node from copied fields and cannot read another node's body text, hash it, or write many nodes and
    # an index in one write (snapshot); set_field sets one field of one node and compares one field, so it cannot replace a whole
    # body from a copy, refuse on a sha256 drift, or write several nodes all or none (put_copies); a when compares the trigger's own
    # values and cannot hash another node's body (verify).
    def sealed(s, aid, me, cause):
        """None when run_as is this sealed automation's self-held identity (made now when missing), else why"""
        # C7: its owner link to its automation (it goes when its automation is gone, C1) needs sight of the automation (a kind-6 tie
        # needs sight of its target, step 48). Nobody can grant a node that does not exist yet, so the identity is made alone when it
        # sees nothing, and tied once it sees its automation (the operator's grant, after it exists).
        n = read(me, me)
        if not n:
            ops = [{"op": "node", "id": me, "body": {"kind": "Identity", "automation": aid, "sealed": True}}]
            if read(me, aid): ops.append({"op": "link", "src": me, "dst": aid, "kind": 6})
            try: act(me, ops, cause)
            except S.Fail as f:
                if f.status >= 500: raise
            n = read(me, me)
        if not n or n.get("by") != me or n.get("rev") != 1:
            return "a sealed automation's identity is self-held, made by the worker as itself; this one is not (an identity the operator made never runs one)"
        b = body_of(n)
        if b.get("kind") != "Identity" or b.get("automation") != aid or b.get("sealed") is not True:
            return "a sealed automation's identity is self-held and names its automation; this one does not"
        if changers(n) != {me}: return "a sealed automation's identity is self-held: others have change on it"
        if S.joined_into(me, me): return "a sealed automation's identity is self-held: someone joined it"
        if not any(str(l.get("id")) == str(aid) and l.get("dir") == "out" and S.kind_of(l.get("kind")) == S.kind_of(6)
                   for l in n.get("links") or []) and read(me, aid):
            try: act(me, [{"op": "link", "src": me, "dst": aid, "kind": 6}], cause)   # C7: tied once it sees its automation
            except S.Fail as f:
                if f.status >= 500: raise
        return None

    def self_held(s, w):
        """w is the self-held identity of a current sealed automation: its own node, by itself, rev 1, {kind: Identity, sealed: true,
        automation}, w = identity_of(operator, that automation), and that automation is one of worker:automations', sealed, run_as w.
        An unknown automation reloads the list at most once a minute."""
        n = read(w, w) if isinstance(w, str) and A.UUID.match(w) else None
        b = body_of(n) if n else {}
        aid = b.get("automation")
        if not (n and n.get("by") == w and n.get("rev") == 1 and b.get("kind") == "Identity" and b.get("sealed") is True
                and isinstance(aid, str) and A.UUID.match(aid) and identity_of(s.op, aid) == w): return False
        if aid not in s.autos:
            miss = getattr(s, "_misses", None) or {}; s._misses = miss
            if time.monotonic() - miss.get(aid, -1e9) < 60: return False
            s.load()
            if aid not in s.autos:
                if len(miss) > 1000: miss.clear()
                miss[aid] = time.monotonic(); return False
        a = s.autos[aid]
        return A.is_sealed(body_of(a)) and body_of(a).get("run_as") == w

    def items_of(s, me, st, ctx):
        """-> (the list node's id, its body, the list): st.list {of, field}, read as run_as"""
        lid = resolve(st["list"]["of"], ctx, s.op); n = read(me, lid)
        if not n: raise Refused("run_as may not see the list's node")
        b = body_of(n); xs = b.get(st["list"]["field"])
        if not isinstance(xs, list) or not 1 <= len(xs) <= 200 or not all(isinstance(x, dict) for x in xs):
            raise Refused("the list field is 1 to 200 objects")
        return lid, b, xs

    def copy_of(s, me, cid):
        """-> (body text, its object): a copy snapshot wrote (the self-held identity of a sealed automation, rev 1) whose sha256 is its
        body's, read as run_as; else Refused"""
        c = read(me, cid, ["none"]) if isinstance(cid, str) and A.UUID.match(cid) else None
        if not c or c.get("rev") != 1 or not s.self_held(c.get("by")): raise Refused("a copy is not one a sealed automation wrote, never edited (rev 1)")
        cb = body_of(c); t = cb.get("body")
        if not isinstance(t, str) or cb.get("sha256") != sha(t): raise Refused("a copy's sha256 is not its body's")
        try: o = json.loads(t)
        except ValueError: o = None
        if not isinstance(o, dict) or not isinstance(o.get("kind"), str): raise Refused("a copy's body is not a node body with a kind")
        return t, o

    def report_op(s, st, ctx, body, cause):
        return [{"op": "fact", "node": resolve(st["report"], ctx, s.op), "body": body, "source": "automation:%s" % cause["automation"]}] if "report" in st else []

    def report_alone(s, me, st, ctx, body, cause):
        ops = s.report_op(st, ctx, body, cause)
        if ops: act(me, ops, cause)

    def snapshot(s, st, ctx, ab, aid, item, cause):
        """snapshot {list, kind, index_kind, key, in, carry?, report?}: one copy per item {kind, from, name, sha256, body} at
        <key>/<name> and an index {kind: index_kind, from, items, hash, carried fields} at key, under run_as, `in` in, one write"""
        me = ab["run_as"]
        try:
            ok, key = A.key_value(st["key"], ctx)
            if not ok or not isinstance(key, str) or not A.KEY.match(key): raise Refused("the key is missing or is not a key")
            coll = resolve(st["in"], ctx, s.op); lid, lb, xs = s.items_of(me, st, ctx)
            names = [x.get("name") for x in xs]
            if not all(isinstance(k, str) and A.NAME_IN.match(k) for k in names) or len(set(names)) != len(names):
                raise Refused("each list item has its own name")
            ops, out = [], []
            for i, x in enumerate(xs):
                src = x.get("node")
                n = read(me, src) if isinstance(src, str) and A.UUID.match(src) else None
                if not n: raise Refused("run_as may not see the node of %s" % json.dumps(x["name"])[:140])
                t = text_of(n); h = sha(t); ck = "%s/%s" % (key, x["name"])
                if len(ck) > 200: raise Refused("the copy key of %s is over 200 characters" % json.dumps(x["name"])[:140])
                ops += [{"op": "node", "key": ck, "body": {"kind": st["kind"], "from": src, "name": x["name"], "sha256": h, "body": t}, "as": "c%d" % i},
                        {"op": "link", "src": "c%d" % i, "dst": coll, "kind": "in"}]
                e = {k: v for k, v in x.items() if k not in ("name", "node", "sha256") and (v is None or isinstance(v, (str, int, float, bool)))}
                e.update(name=x["name"], node=S.seedkeys.key_id(me, ck), sha256=h); out.append(e)
            ib = {k: lb[k] for k in st.get("carry") or [] if k in lb}
            ib.update(kind=st["index_kind"], items=out, hash=sha(json.dumps(out, separators=(",", ":"), sort_keys=True)))
            ib["from"] = lid
            iid = S.seedkeys.key_id(me, key)
            ops += [{"op": "node", "key": key, "body": ib, "as": "i"}, {"op": "link", "src": "i", "dst": coll, "kind": "in"}]
            ops += s.report_op(st, ctx, {"kind": "snapshot", "index": iid, "count": len(out)}, cause)
            r = act(me, ops, cause)
            if r and r[0].get("existing"): raise Refused("a node at this key exists: a snapshot is never written twice")
        except Refused as e:
            s.report_alone(me, st, ctx, {"kind": "snapshot_refused", "reason": str(e)[:300]}, cause); raise

    def one_put(s, me, aid, cid, t, o, nid):
        """the ops that put copy cid (body text t, object o) onto nid, None when it is there already from this copy; Refused else"""
        if nid == me: raise Refused("a sealed automation never writes its own identity")
        n = read(me, nid, ["put"])
        if not n: raise Refused("run_as may not see the target node")
        if not n.get("can_change"): raise Refused("run_as may not change the target node")
        if changers(n) != {me}: raise Refused("the target's change is not only run_as's: it is handed over first")
        if n.get("filed_in"): raise Refused("the target is in a collection, whose holders would change it too: it leaves it first")
        cur = text_of(n)
        if body_of(n).get("kind") != o["kind"]: raise Refused("a copy never alters a node's kind")
        last = next((f["body"] for f in n.get("facts") or [] if isinstance(f.get("body"), dict) and f["body"].get("kind") == "put"
                     and f.get("by") == me and str(f.get("source", "")).startswith("automation:")), None)
        if last is not None:                                      # drift: the body is not the bytes last put (their sha256 is on the fact)
            if sha(cur) != last.get("sha256"): raise Refused("drift: the target's body is not what was last put there: nothing written")
            if last.get("copy") == cid: return None
        f = {"op": "fact", "node": nid, "source": "automation:%s" % aid,
             "body": {"kind": "put", "copy": cid, "sha256": sha(t), "from_rev": n["rev"], "to_rev": n["rev"] + 1}}
        tie = [{"op": "link", "src": nid, "dst": me, "kind": 6}] if last is None else []   # first put
        if cur == t: f["body"]["to_rev"] = n["rev"]; return [f] + tie
        return [{"op": "edit", "id": nid, "rev": n["rev"], "body": t}, f] + tie

    def put_copies(s, st, ctx, ab, aid, item, cause):
        """put_copies {list, report?}: every item {node: copy, target} at once, in one write with the report, or nothing"""
        me = ab["run_as"]
        try:
            _, _, xs = s.items_of(me, st, ctx)
            ts = [x.get("target") for x in xs]
            if not all(isinstance(t, str) and A.UUID.match(t) for t in ts): raise Refused("a list item names no target")
            if len(set(ts)) != len(ts): raise Refused("two list items name the same target")
            ops = []
            for x, nid in zip(xs, ts, strict=False):
                t, o = s.copy_of(me, x.get("node")); ops += s.one_put(me, aid, x["node"], t, o, nid) or []
        except Refused as e:
            s.report_alone(me, st, ctx, {"kind": "put_refused", "reason": reason_word(str(e), "refused")}, cause); raise
        ops += s.report_op(st, ctx, {"kind": "put_report", "count": len(xs), "written": sum(1 for o in ops if o["op"] == "edit")}, cause)
        if ops: act(me, ops, cause)

    def verify(s, st, ctx, ab, aid, item, cause):
        """verify {list, report}: each item's target body against its copy's sha256 (read as run_as); one fact"""
        me = ab["run_as"]; _, _, xs = s.items_of(me, st, ctx); bad = []
        for x in xs:
            try: t, _o = s.copy_of(me, x.get("node"))
            except Refused: bad.append(str(x.get("name"))); continue
            n = read(me, x.get("target"), ["none"]) if isinstance(x.get("target"), str) and A.UUID.match(x["target"]) else None
            if not n or sha(text_of(n)) != sha(t): bad.append(str(x.get("name")))
        f = {"kind": "verified", "count": len(xs)} if not bad else {"kind": "drift", "names": bad[:50], "count": len(bad)}
        act(me, [{"op": "fact", "node": resolve(st["report"], ctx, s.op), "body": f, "source": "automation:%s" % aid}], cause)

    def tally(s, st, ctx, me, cause):
        """tally onto the node `on` from the table node `table` (automations.tally: the table is that node's data, and its current
        revision must be the operator's). A target is tallied once: a repeat with the same answer writes nothing, any other answer
        is refused (a correction is a new node, never an edit)."""
        nid = resolve(st["on"], ctx, s.op); n = read(me, nid)
        if not n: raise Refused("run_as may not see the target node")
        if not n.get("can_change"): raise Refused("run_as may not change the target node")
        tid = resolve(st["table"], ctx, s.op); tn = read(me, tid)
        if not tn or not isinstance(body_of(tn).get("choose"), dict) or not by_operator(tn): raise Refused("the table node is not one the operator wrote")
        val = lambda v: (lambda ok, x: x if ok else None)(*A.value(v, ctx))
        inputs = {}
        for k, v in st["inputs"].items():
            ok, x = A.value(v, ctx)
            if ok: inputs[k] = x
        span = ((None, None, val(st["minutes"]), None) if "minutes" in st else (None, None, None, val(st["microminutes"])) if "microminutes" in st
                else (val(st["start"]), val(st["end"]), None, None))
        got = dict(A.tally(body_of(tn), span[0], span[1], inputs, st.get("only"), st.get("variant"), span[2], span[3]), table=tid)
        b = body_of(n)
        if st.get("close"):
            # close an open target (25 Nov 2026): only from state open, once; the same answer again writes nothing, any other is
            # refused (never open again, never tallied again). An answer that needs reconciliation keeps the open total (never lower).
            if got["state"] == A.RECON:                          # review core-fg #4: the target stays open, so a later correct close lands
                got = {k: v for k, v in got.items() if not k.startswith("total_") and k not in ("state", "reason")}
                got["reconcile"] = A.RECON
            else:
                got["state"] = "closed"; got["result"] = got.pop("reason", None) or A.TALLIED
                if "outcome" in st: got["outcome"] = st["outcome"]
            if b.get("state") != "open":
                if all(k in b and b[k] == v for k, v in got.items()): return
                raise Refused("the target is not open: a closed one stays closed")
            b.update(got)
            act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause); return
        if b.get("state") in (A.TALLIED, A.NOTHING, A.RECON, "open", "closed") or any(k.startswith("total_") for k in b):
            if all(k in b and b[k] == v for k, v in got.items()): return
            raise Refused("the target is tallied already: it is never tallied again")
        b.update(got)
        act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause)

    def reduce_step(s, i, st, ctx, ab, aid, item, cause):
        """reduce: one subject, or (on each_linked: a linked node changed) each subject linked to it. Its cause is taken only when
        it writes: its own edit queues it again, which then writes nothing"""
        me = ab["run_as"]
        if is_fanout(st["on"]): return s.reduce_each(st, ctx, aid, item, cause, me)
        nid = resolve(st["on"], ctx, s.op)
        s.reduce(st, nid, me, lambda: s.wrote(ctx, cause, aid, nid, ["step", "reduce"]), A.clock_of(ctx).timestamp())

    def reduce_each(s, st, ctx, aid, item, cause, me):
        """reduce with on each_linked: the subjects linked to the node that changed (fanout: as run_as, read 200 links a read, each once, at most
        fanout_nodes), each reduced as one subject is. A subject refused is said on the item and the others go on; the step is
        refused only when every subject refused. Each write goes through the loop guard with its own subject."""
        ids, capped, large, _cursor = fanout(me, st["on"], ctx, s.op)
        if capped: record(s.wid, item, {"op": "fanout-" + capped, "written_at_most": LIMS["fanout_nodes"]}, cause)
        for nid in large: record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": "too large to read"}, cause)
        done, why = 0, None
        for nid in ids:
            try: s.reduce(st, nid, me, lambda nid=nid: s.wrote(ctx, cause, aid, nid, ["step", "reduce"]), A.clock_of(ctx).timestamp()); done += 1
            except Loop: raise
            except Refused as e: why = str(e); record(s.wid, item, {"op": "fanout-skipped", "node": nid, "why": why[:200]}, cause)
            except S.Fail as f:
                if f.status >= 500: raise
                why = "the core refused the write (%d)" % f.status; record(s.wid, item, {"op": "fanout-skipped", "node": nid, "status": f.status}, cause)
        if ids and not done: raise Refused(why or "every node refused")

    def reduce(s, st, nid, me, cause, now_s):
        """cause: called only when it writes. now_s: the run's clock (age_over). reduce (automations.reduce_of): the nodes linked to `on` by one link kind in one direction, read as run_as, aggregated and
        written to `on`'s own fields in one edit at the revision read; nothing written when they are that already. A link listed
        without its node (run_as may not read it, or too large to read in one answer) is passed on as unread, not read here. Every
        link is read or the step is refused (no partial aggregate is written)."""
        nodes, n = s.linked_bodies(st, nid, me)
        v, d = A.reduce_of(st, nodes, now_s)
        if v is A.MISSING: raise Refused("reduce: agg did not compute")     # an op tree that is absent: nothing is written
        b = body_of(n); want = {st["write"]: v}
        if "write_detail" in st: want[st["write_detail"]] = None if d is A.MISSING else d
        if all(k in b and A._same(b[k], x) for k, x in want.items()): return
        b.update(want)
        act(me, [{"op": "edit", "id": nid, "rev": n["rev"], "body": b}], cause())

    def linked_bodies(s, st, nid, me):
        """(the linked bodies in link order, None for each one run_as lists but may not read, and nid as run_as reads it) for
        reduce. Everything is read as run_as: the links it may list (links to ended nodes are not listed, an ended link is left
        out), then their nodes NODES_MAX at a time with only the top-level fields where and detail use. Every link is read or
        the step is refused (no partial aggregate)."""
        q = {"include": ["body", "links"], "link_kind": [str(st["link"])], "links_limit": ["1000"]}
        ids, n, after = [], None, None
        for _ in range(LIMS["fanout_reads"]):
            if after: q["links_after"] = [after]
            try: got = S.get_node(me, str(nid), q)
            except S.Fail as f:
                if f.status == 404: raise Refused("run_as may not see the node the step reduces onto") from f
                raise
            n = n or got
            ids += [l["id"] for l in got.get("links") or [] if l.get("kind") == st["link"] and l.get("dir") == st["dir"] and not l.get("ended") and l.get("id") not in ids]
            after = got.get("links_next")
            if not after: break
        else: raise Refused("the links to reduce are more than one step reads (limits: fanout_reads)")
        if not n.get("can_change"): raise Refused("run_as may not change the node the step reduces onto")
        return s.bodies_of(st, ids, me), n

    def bodies_of(s, st, ids, me):
        """the bodies of ids as run_as reads them, only the top-level fields reduce uses; None for one it may not read, an ended one left out"""
        w = st["where"]; ps = [w["age_over"]["time"], w["age_over"]["span"]] if "age_over" in w else [w["path"]]
        fs = sorted({p.split(".")[0] for p in ps + [st[k] for k in ("detail", "take") if k in st]})
        out = {}
        for k in range(0, len(ids), REDUCE_BATCH):
            chunk = ids[k:k + REDUCE_BATCH]
            got = S.get_nodes(me, {"ids": [",".join(chunk)], "include": ["body"], "fields": [",".join(fs)]})
            if got.get("unread"): raise Refused("the linked nodes are more than one step reads (unread)")
            for x in got.get("nodes") or []: out[x["id"]] = "ended" if x.get("ended") else body_of(x)
        return [out.get(i) for i in ids if out.get(i) != "ended"]

    def newest(s, nid, kind, pred, caller=None):
        n = read(caller or s.op, nid, [kind])                    # the operator's sight, unless a node only its writer sees
        for f in (n or {}).get("facts", []):                      # newest first
            if isinstance(f.get("body"), dict) and pred(f): return f
        return None

    def mapping_of(s, st, ctx):
        """the step's Mapping -> (its id, its body): the operator's current revision, valid by mapping.v1, within the run's limits"""
        mid = resolve(st["mapping"], ctx, s.op); m = read(s.op, mid)
        if not m or A.check_mapping(body_of(m)) or not by_operator(m): raise Refused("the mapping is not a valid operator mapping")
        mapping = body_of(m)
        why = A.mapping_within(mapping, ctx["lim"])
        if why: raise Refused("limits: the mapping %s" % why)
        if mapping["node"]["match"] == "kind": raise Refused("a mapping may not put an outside id in kind")   # S8
        return mid, mapping

    def map_hook(s, i, st, ctx, ab, aid, item, cause):
        """map (12 Dec 2026): a Mapping applied to the value at `from` in the broker's hook fact, as piece() applies one to a request's
        answer (the same converters, max_items and skipped), with nothing sent outside. The connection is the hook fact's source
        broker:<connection>; the request id is a uuid5 of (the automation, the hook fact, the step), so the same hook maps once: the
        result is an answer fact (call map) on the work item, and a repeat finds it and writes nothing. write facts: today's mapped fact
        per item. write fields: one edit of the node's body per item at the revision read (a 409 is read and tried once more, then
        refused); a null or missing value writes no field; rules once and newer skip a field, never refuse. Every write carries the
        run's cause: the automation and the hook fact id (event)."""
        me = ab["run_as"]; tr = ab.get("trigger") or {}
        if not (tr.get("on") == "fact" and tr.get("fact_kind") == "hook"): raise Refused("a map step runs only on the broker's hook fact")
        src = str(ctx.get("fact_source") or "")
        conn = src[7:] if src.startswith("broker:") else ""
        if not A.NAME.match(conn): raise Refused("the hook fact names no broker connection in its source")
        ev = ((ctx.get("item_body") or {}).get("input") or {}).get("event")
        if not A.is_int(ev) or ev < 1: raise Refused("the work item names no hook fact")
        mid, mapping = s.mapping_of(st, ctx)
        for k in ("next", "cursor", "per_person"):
            if k in mapping: raise Refused("a map step's mapping has no %s: no request ran, nothing pages, no person" % k)
        rid = str(uuid.uuid5(NS, "map/%s/%s/%d" % (aid, ev, i)))
        if s.newest(item, "answer", lambda f: f["source"] == "worker" and f["body"].get("request_id") == rid and f["body"].get("status") == "ok"): return   # mapped before: nothing again (a failed answer is done again: S6)
        ok, val = A.value(st["from"], ctx)
        if not ok: val = None                                     # nothing at from: no item carries a key, nothing is written
        cause = s.wrote(ctx, cause, aid, ctx.get("node") or aid, ["map", mid, ev])
        fact = {"kind": "answer", "request_id": rid, "connection": conn, "call": "map", "status": "ok"}
        s.write_mapping(ctx, me, mapping, mid, rid, conn, val, fact, cause, item)

    def write_mapping(s, ctx, me, mapping, mid, rid, conn, val, fact, cause, item, person=None, on=None, args=None, aid=None):
        """one Mapping, whatever its input (13 Dec 2026): a hook fact's value (map_hook) or a request's answer (piece). The same
        converters, literals, max_items and skipped; the same placement (node.key: a keyed create; else
        <connection>:<match>[:<person>]:<key>), filed in node.in (a Person's Collection: its checks in the create's own transaction).
        write facts: one mapped fact per item, source <connection>'s. write fields: one edit of the node's body per item at the
        revision read, as run_as (it must see the node, may change it, and it is of node.kind); a 409 is read and tried once more, then
        refused; kind and the match field are not set; a null or missing value writes no field; once and newer skip a field,
        not refuse. Every write is act(run_as) with the run's cause. Then the answer fact (fact: written, and skipped_older for write
        fields) on the work item, and the cursor fact (a request's) on the automation.
        19 Dec 2026, nodes (mapping.v1): after an item's own node, each extra node (at most 2) at core_space_key_id(node.key.space,
        <its prefix>:<the item's key>), a keyed create filed in its target (as node.in is), its own fields only (write fields' way,
        whatever the mapping's write: not in a mapped fact), the same 409 retry and run_as checks; its about target, resolved as
        run_as with `answer` the item, is linked when run_as sees it, else skipped and counted. Reasons carry counts and status only"""
        dflt = LIMS["mapping_items_default"]; cap = mapping.get("max_items", dflt); fields_mode = mapping.get("write", "facts") == "fields"
        cursor, items, _over = (A.apply_fields if fields_mode else A.apply_mapping)(mapping, val, dflt, A.clock_of(ctx))
        if mapping.get("next"):                                   # 29 Nov 2026: a piece never writes silently fewer rows than it held
            held = A.held_of(mapping, val)
            if held > cap:                                        # cal.2: a piece holding more than max_items would drop rows silently
                fact.update(status="failed", reason="the answer held %d items, more than the mapping's max_items %d: ask for fewer per piece" % (held, cap), written=0)
                record(s.wid, item, fact, cause); raise Failed("mapping: " + fact["reason"])
            if len(items) < min(held, cap):
                fact.update(status="failed", reason="the answer held %d items and %d carry the key %s: nothing of this piece is written" % (held, len(items), mapping["key"]), written=0)
                record(s.wid, item, fact, cause); raise Failed("mapping: " + fact["reason"])
        n = mapping["node"]; pre = None
        def filed(t):                                             # node.in, or an extra node's target -> (its Collection, pre or None)
            if A.is_account(t): return s.account_in(t, ctx, me)  # rule 23, its checks in the create's own transaction
            return resolve(t, ctx, s.op), None
        coll, pre = filed(n["in"])
        space = resolve(n["key"]["space"], ctx, s.op) if "key" in n else None
        per = mapping.get("per_person") is True
        if per and not (isinstance(person, str) and A.UUID.match(person)): raise Refused("a per_person mapping takes only a request made as a person")
        extras = []                                               # 19 Dec 2026: (entry, its Collection, its pre) per extra node, resolved once
        for e in mapping.get("nodes") or []:
            extras.append((e,) + tuple(filed(e["target"])))
        about_kind = None
        if any("about" in e for e, _, _ in extras):
            try: about_kind = S.kind_named("about")
            except S.Fail: about_kind = None                     # no such link kind: every about link is skipped and counted
        xbad, xabout = [0], [0]                                   # extra nodes the core refused (400); about links skipped
        def place(key, body):                                     # where the item lands: a keyed create, or <connection>:<match>[:<person>]:<key>
            if space: return {"op": "node", "key": "%s:%s" % (n["key"]["prefix"], key), "space": space, "body": body, "as": "n"}
            return {"op": "node", "key": mapped_key(conn, n["match"], person if per else None, key), "body": body, "as": "n"}
        # 2 Dec 2026 (a long first read: its 8th piece, of ~2,000 records in all, stopped on one "503" and the whole read failed): a core
        # 503 is busy by name (a statement past the bound, a deadlock with a concurrent write: each rolled back; a dropped database
        # link answers 500 and is not tried again), so one item's write is tried again, at most busy_retries times with a growing pause,
        # and at most busy_retries_piece retries in one piece (Limits record; review L: a piece never outlasts its lease); any other answer stops as before.
        # Safe: a 503 wrote nothing, the node is keyed (found again), and a fact this request already wrote is skipped (S6).
        tries = [0]
        def act503(ops, pre=None):
            n503, piece503 = LIMS["busy_retries"], LIMS["busy_retries_piece"]
            for k in range(n503 + 1):
                try: return act(me, ops, cause, pre)
                except S.Fail as f:
                    if f.status != 503 or k == n503 or tries[0] >= piece503: raise
                    tries[0] += 1; time.sleep(1.5 * (k + 1))
        rules = mapping.get("rules") or {}
        def body_for(b0, fields, ats):                            # write fields: the body with the fields once and newer let through
            b, old = dict(b0), 0
            for f, v in fields.items():
                r = rules.get(f) or {}
                if r.get("once") and b0.get(f) is not None: continue          # once: a held value stays
                if "newer" in r:
                    t, was = ats.get(f), b0.get(r["newer"])
                    if t is None or (was is not None and A.epoch(was) is None): continue   # no time to compare: the field is left out
                    if was is not None and A.epoch(t) <= A.epoch(was): old += 1; continue
                    b[r["newer"]] = t
                b[f] = v
            return b, old
        written = older = 0; base = getattr(LOCAL, "applied", 0)  # a mapping adds to wrote what its answer fact says it wrote
        bad = []                                                  # items the core refused as bad (400): named, never silent
        try:
            for it in items:
                xok = True                                    # 19 Dec 2026: the item reached its own node (a 400 did not): its extra nodes follow
                for _ in (0,):                                # the item's own node; a continue stops it, as before
                    key, fields, skipped = it[:3]
                    if per:                                           # the worker's own fields: who the request ran as (R23), the node it ran on, and
                        fields = dict(fields, person=person, on=on)   # the request's own carried arguments; never the answer
                        fields.update({k: (args or {})[k] for k in mapping.get("carry", []) if isinstance((args or {}).get(k), (str, int, float, bool))})
                    fresh = {"kind": n["kind"], n["match"]: key}
                    if fields_mode:
                        fields = {f: v for f, v in fields.items() if f not in ("kind", n["match"])}   # kind and the match field are never set by fields
                        b, _ = body_for(fresh, fields, it[3])
                        if b == fresh: continue                       # every field left out: nothing written, not counted
                    else: b = fresh
                    try: r = act503([place(key, b), {"op": "link", "src": "n", "dst": coll, "kind": "in"}], pre)
                    except S.Fail as f:
                        # a 400 is this item's own shape, refused by the core: it is named in the answer fact and the piece goes on
                        # (one item never loses the rest of the piece); any other answer stops the piece as before
                        if f.status != 400: raise
                        xok = False; bad.append({"key": str(key)[:80], "reason": str(getattr(f, "msg", "") or f)[:160]}); continue
                    nid = r[0]["id"]
                    if fields_mode:
                        if not r[0].get("existing"): written += 1; continue
                        for k in (0, 1):                              # one edit at the revision read; a 409 is read and tried once more
                            got = read(me, nid)
                            if not got: raise Refused("run_as may not see the node at the item's key")
                            if not got.get("can_change"): raise Refused("run_as may not change the node at the item's key")
                            b0 = body_of(got)
                            if b0.get("kind") != n["kind"]: raise Refused("the node at the item's key is not a %s" % n["kind"])
                            b, old = body_for(b0, fields, it[3])
                            if b == b0: older += old; break
                            try: act(me, [{"op": "edit", "id": nid, "rev": got["rev"], "body": b}], cause)
                            except S.Fail as f:
                                if not stale(f): raise
                                if k: raise Refused(STALE) from f
                                bump("retried"); continue
                            written += 1; older += old; break
                        continue
                    if r[0].get("existing"):                          # S6: a node mapped by this request already holds its fact
                        got = read(me, nid, ["mapped"])
                        if any(isinstance(f.get("body"), dict) and f["body"].get("request_id") == rid for f in (got or {}).get("facts", [])):
                            written += 1; continue
                    mf = {"kind": "mapped", "mapping": mid, "request_id": rid, "fields": fields}
                    if skipped: mf["skipped"] = skipped
                    act503([{"op": "fact", "node": nid, "body": mf, "source": "broker:%s" % conn}]); written += 1
                if xok and extras: s.write_extras(ctx, me, cause, it, space, extras, about_kind, act503, xbad, xabout, person if per else None)
        except S.Fail as f:
            fact.update(status="failed", reason="the mapping stopped after %d of %d items (the core answered %d)" % (written, len(items), f.status), written=written)
            record(s.wid, item, fact, cause); raise Failed("mapping: " + fact["reason"]) from f
        if bad:                                                   # named in the fact's reason (its keys are sealed: automations.py answer)
            fact["reason"] = ("the core refused %d of %d items (400): %s" % (len(bad), len(items), json.dumps(["%s: %s" % (b["key"], b["reason"]) for b in bad[:5]], ensure_ascii=False)))[:600]
            if not written:                                       # every item refused: the mapping itself is wrong, never a quiet success
                fact.update(status="failed", reason="the core refused all %d items (400), the first: %s" % (len(bad), bad[0]["reason"]), written=0)
                record(s.wid, item, fact, cause); raise Failed("mapping: " + fact["reason"])
        if xbad[0] or xabout[0]:                                  # 19 Dec 2026: the extra nodes' misses, as counts only (no key, no value)
            fact["reason"] = ((fact.get("reason") + "; ") if fact.get("reason") else "") + "extra nodes: %d refused (400), %d about links skipped (no target run_as sees)" % (xbad[0], xabout[0])
        if cursor is not None: record(s.wid, aid, {"kind": "cursor", "mapping": mid, "request_id": rid, "value": cursor}, cause)
        fact["written"] = written
        if fields_mode: fact["skipped_older"] = older
        record(s.wid, item, fact, cause)
        LOCAL.applied = base + written                            # the mapping's writes, as written counts them (not its nodes and links)

    def write_extras(s, ctx, me, cause, it, space, extras, about_kind, act503, xbad, xabout, owner=None):
        """19 Dec 2026 (mapping.v1 nodes): one item's extra nodes, after its own node. Each is a keyed create at
        core_space_key_id(space, <prefix>[:<person>]:<the item's key>) (node.key's space; the person of a per_person mapping;
        the item's own key: a repeat finds the same node) filed in its Collection, its body {kind} and its own fields; found there already, one edit of its fields at the revision
        read (a 409 read and tried once more, then refused), as run_as, which must see it, may change it, and it is of its kind. A null
        or missing value writes no field. Then its about link, to the keyed target resolved as run_as with `answer` the item: a target
        run_as does not see, or that does not resolve, is skipped and counted (xabout), not refused. A 400 on the create is counted
        (xbad) and the piece goes on. Nothing here names a key or a value in a reason"""
        key, x = it[0], it[4]                                    # x: apply_mapping's {nodes: each extra node's own fields, item}
        for (e, xcoll, xpre), fields in zip(extras, x["nodes"], strict=False):
            fields = {f: v for f, v in fields.items() if f != "kind"}
            if not fields: continue                               # every field left out: nothing written, as for the item's own node under write fields
            fresh = dict(fields, kind=e["kind"])
            try: r = act503([{"op": "node", "key": extra_key(e["key"]["prefix"], owner, key), "space": space, "body": fresh, "as": "x"},
                             {"op": "link", "src": "x", "dst": xcoll, "kind": "in"}], xpre)
            except S.Fail as f:
                if f.status != 400: raise
                xbad[0] += 1; continue
            xid = r[0]["id"]
            if r[0].get("existing") and fields:
                for k in (0, 1):                                  # one edit at the revision read; a 409 is read and tried once more
                    got = read(me, xid)
                    if not got: raise Refused("run_as may not see an extra node at the item's key")
                    if not got.get("can_change"): raise Refused("run_as may not change an extra node at the item's key")
                    b0 = body_of(got)
                    if b0.get("kind") != e["kind"]: raise Refused("an extra node at the item's key is not a %s" % e["kind"])
                    if not s.linked(me, xid, xcoll, "in"):           # no edit of a node this run did not file
                        raise Refused("an extra node at the item's key is not filed in this run's target")
                    b = dict(b0, **fields)
                    if b == b0: break
                    try: act(me, [{"op": "edit", "id": xid, "rev": got["rev"], "body": b}], cause)
                    except S.Fail as f:
                        if not stale(f): raise
                        if k: raise Refused(STALE) from f
                        bump("retried"); continue
                    break
            if "about" not in e: continue
            tid = None
            if about_kind is not None:
                try: tid = resolve(e["about"], dict(ctx, answer=x["item"], run_as=me), s.op)
                except Refused: tid = None
            if tid is None or not read(me, tid): xabout[0] += 1; continue
            try: act(me, [{"op": "link", "src": xid, "dst": tid, "kind": about_kind}], cause)
            except S.Fail as f:
                if f.status == 409 and s.linked(me, xid, tid, about_kind): continue   # linked before: the same link writes nothing again
                if f.status in (400, 403, 404, 409): xabout[0] += 1; continue
                raise

    def kept_cursor(s, aid, mid, node):
        """next.resume: the cursor fact the worker kept on the automation for this for_each node and mapping, in one read: its kind is
        keyed (resume_kind), so the newest fact of that one kind is it, however many other nodes' slots came between (before, a cursor
        of kind cursor was looked for among the automation's newest cursor facts, and a node past them started at the first piece)"""
        try: n = S.get_node(s.op, str(aid), {"facts_limit": ["1"], "fact_kinds": [resume_kind(node, mid)]}) or {}
        except S.Fail: return None
        for f in n.get("facts") or []:
            b = f.get("body")
            if isinstance(b, dict) and f.get("source") == "worker" and b.get("mapping") == mid and b.get("node") == node: return f
        return None

    def named_call(s, st, ctx):
        """a request's connection and call copied from the for_each node: checked as a literal would be"""
        if not (A.is_copy(st["connection"]) or A.is_copy(st["call"])): return st
        okc, conn = A.value(st["connection"], ctx); okk, call = A.value(st["call"], ctx)
        if not (okc and okk and isinstance(conn, str) and A.NAME.match(conn) and isinstance(call, str) and A.CALL.match(call)):
            raise Refused("the connection or call named by the node is missing or not a name")
        if A.NOSEND.search(call): raise Refused("no call named send")
        return dict(st, connection=conn, call=call)

    def cursor_pieces(s, mapping, cur, lim, send, mark, kept):
        """next.cursor (15 Dec 2026): the pieces, each sent with the value the op tree gave over the one before. Null, false or "" ends
        the list; a tree that did not compute is refused, never read as the end, and so is a cursor equal to the one sent: it cannot
        advance. kept (next.resume) is called once, at the last piece: more left, or keep's value at the end"""
        nxt = mapping["next"]; tok = cur if isinstance(cur, str) and cur else None
        def read(what, ans, sent):
            v = A.next_cursor(mapping, ans, sent, what)
            if v is A.MISSING: raise Refused("next.%s did not compute" % what)
            return v
        for _ in range(lim):
            sent = tok; arg = {}
            if sent is not None:
                if nxt.get("as") == "int" and A.whole(sent) is None: raise Refused("next.cursor is not a whole number")
                arg = {nxt["arg"]: A.whole(sent) if nxt.get("as") == "int" else sent}
            prid, ans = send(sent, arg)
            tok = read("cursor", ans, sent)
            if tok is not None and tok == sent: raise Refused("next.cursor stalled: the piece sent %r and named the same one" % tok[:80])
            mark(prid, tok or "")
            if tok is None: break
        if kept: kept(prid, tok or ("keep" in nxt and read("keep", ans, sent)) or "")
        elif tok is not None: raise Failed("the answer has more pieces than the mapping's next.limit (%d)" % lim)

    def request(s, i, st, ctx, ab, aid, item, cause):
        me = ab["run_as"]; rid = str(uuid.uuid5(NS, "%s/%d" % (item, i))); st = s.named_call(st, ctx)
        on = aid
        if "on" in st:                                            # B2: `on` names a node run_as may change (a per_person mapping
                                                                  # names it in its fields); the answer lands on the item (W3)
            on = resolve(st["on"], ctx, s.op); tn = read(me, on)
            if not tn or not tn.get("can_change"): raise Refused("run_as may not change the node the answer is written on")
        mapping, mid = None, None
        if st.get("mapping"):
            mid, mapping = s.mapping_of(st, ctx)
            trg = ab.get("trigger") or {}                            # a copied Person in node.in only where a create may copy one (a map step is hook-only);
            for nin in [mapping["node"]["in"]] + [e["target"] for e in mapping.get("nodes") or []]:   # 19 Dec 2026: an extra node's target too
                if A.is_account(nin) and A.is_copy(nin["of"]) and not (trg.get("on") == "fact" and (trg.get("fact_kind") == "hook"
                        or (trg.get("fact_kind") == "mapped" and nin["of"] == {"copy": A.MAPPED_PERSON}))):
                    raise Refused("a Person copied into node.in only on the hook fact, as for create")
        nxt = (mapping or {}).get("next")
        cur = A.MISSING
        # 13 Dec 2026, next.resume (opt-in): on a scheduled for_each run the cursor is kept per (automation, for_each node, mapping), not
        # per work item (each slot is a new item, so without it every slot starts at the first piece). Any other run reads its pieces as before
        tr0 = ab.get("trigger") or {}
        keep = str(ctx["node"]) if (nxt or {}).get("resume") is True and isinstance(tr0.get("every"), int) and tr0.get("for_each") \
            and isinstance(ctx.get("node"), str) and A.UUID.match(ctx["node"]) else None
        if mid:
            if keep:                                              # next.resume: the cursor the last slot left for this node
                f = s.kept_cursor(aid, mid, keep)
            elif nxt:                                             # next: the offset this work item reached, kept per item (a re-claimed item resumes)
                f = s.newest(aid, "cursor", lambda f: f["source"] == "worker" and f["body"].get("mapping") == mid and f["body"].get("item") == str(item))
            else:
                f = s.newest(aid, "cursor", lambda f: f["source"] == "worker" and f["body"].get("mapping") == mid and "item" not in f["body"])
            if f: cur = f["body"]["value"]
        args = {}
        for k, v in (st.get("args") or {}).items():
            ok, x = A.value(v, ctx, A.MISSING if nxt else cur)
            if ok: args[k] = x
        person, grant = None, None
        if st.get("as") not in (None, "self"):
            ok, person = A.value(st["as"], ctx) if A.is_copy(st["as"]) else (True, st["as"])
            if not ok or not isinstance(person, str) or not A.UUID.match(person): raise Refused("as names no person")
            grant = s.check_grant(person, st["connection"], st["call"], me)
        # G23 (7 Dec 2026): under a Grant, run_as must still change the node the item works on each time a request goes out. When
        # run_as's rights are taken back, its writes are refused, but the outside call was checked on the Grant alone. A hook item
        # is the exception: its node is the operator's Connection the hook landed on, which run_as only sees (G3 closes it)
        tr = ab.get("trigger") or {}
        held = ctx.get("node") if grant and not (tr.get("on") == "fact" and tr.get("fact_kind") == "hook") else None
        if see_enough(tr, held, ctx, person): held = None        # the Grant is still read again before each send
        # the same request again (the step's names, its arguments, the person, the node its answer is written on) by this automation in
        # this chain is a loop: two automations answering each other would otherwise go on with a new request id each time
        cause = s.wrote(ctx, cause, aid, on, ["request", i, sorted((k, v) for k, v in st.items() if isinstance(v, str)), args, person])
        if not nxt:                                               # the kept answer: the next steps of this run copy from answer.* (29 Nov 2026)
            ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held)
            return
        # next (28 Nov 2026): the answer comes in pieces; each piece is its own request (its own id, from the item, the step and
        # the offset), mapped once like any request; the offset is the number of items the earlier pieces held (counted, never read from
        # the answer). After each piece the reached offset is kept as a cursor fact naming the item; the last piece keeps an empty one.
        # With next.resume (keep: the for_each node) the step keeps one cursor fact naming the node too, once, at its last piece: the end of the
        # list keeps an empty one (the next slot starts at the first piece again), and limit reached with more left is no failure: the
        # step is ok and the next slot goes on from the cursor kept. One fact per node per slot (not one per piece), of a kind keyed by node and mapping: kept_cursor reads it.
        def mark(prid, value):
            if keep: return
            record(s.wid, aid, {"kind": "cursor", "mapping": mid, "request_id": prid, "value": value, "item": str(item)}, cause)
        def kept(prid, value):
            record(s.wid, aid, {"kind": resume_kind(keep, mid), "mapping": mid, "request_id": prid, "value": value, "item": str(item), "node": keep}, cause)
        lim = nxt.get("limit", ctx["lim"]["request_pieces"])
        if "cursor" in nxt:
            def send(sent, arg):
                prid = rid if sent is None else str(uuid.uuid5(NS, "%s/%d#%s" % (item, i, sent)))
                ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, dict(args, **arg), person, grant, cause, item, held)
                return prid, ctx["answer"]
            return s.cursor_pieces(mapping, cur, lim, send, mark, kept if keep else None)
        if "token" in nxt or "last" in nxt:                       # cal.2 (1 Dec 2026): page tokens; the kept cursor is the next token ("" at the end); 14 Dec 2026: or the last item's value (keyset)
            tok = cur if isinstance(cur, str) and cur else None
            reached = tok                                         # next.last with resume: the newest value read, kept at the end (a running cursor)
            for _ in range(lim):
                prid = rid if tok is None else str(uuid.uuid5(NS, "%s/%d#%s" % (item, i, tok)))
                ans = ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, args if tok is None else dict(args, **{nxt["arg"]: tok}), person, grant, cause, item, held)
                sent, tok = tok, A.next_token(mapping, ans) if ans is not None else None
                if "last" in nxt and ans is not None: reached = A.last_value(mapping, ans) or reached
                if tok is not None and tok == sent and "last" in nxt:    # 14 Dec 2026, C1: a full piece whose last value is the one it went on
                    raise Refused("next.last stalled: the piece sent %r and ended on the same value (more items share it than one piece carries)" % tok[:80])   # from: it cannot advance, so refused, not looped
                mark(prid, tok or "")
                if not tok: break
            if keep: kept(prid, tok or (reached if "last" in nxt else None) or ""); return   # next.resume: more next slot, from what is kept; the end wraps, or (last) goes on after the newest value read
            if not tok: return
            raise Failed("the answer has more pieces than the mapping's next.limit (%d)" % lim)
        off = int(cur) if isinstance(cur, str) and cur.isdigit() else 0
        for _ in range(lim):
            prid = rid if off == 0 else str(uuid.uuid5(NS, "%s/%d@%d" % (item, i, off)))
            ans = ctx["answer"] = s.piece(st, ctx, aid, me, on, mapping, mid, prid, dict(args, **{nxt["offset"]: off}), person, grant, cause, item, held)
            more, n = A.more_of(mapping, ans) if ans is not None else (False, 0)
            off += n; more = more and n > 0
            mark(prid, str(off) if more else "")
            if not more: break
        if keep: kept(prid, str(off) if more else ""); return    # next.resume: the end (wrap) or more next slot, from the offset kept
        if not more: return
        raise Failed("the answer has more pieces than the mapping's next.limit (%d); the offset reached is %d" % (lim, off))

    def piece(s, st, ctx, aid, me, on, mapping, mid, rid, args, person, grant, cause, item, held=None):
        """one request out and its answer mapped once (B1..B3, S6): -> the answer (also when this request was mapped before: then nothing is written).
        The answer fact goes on the work item, the worker's own (W3), never on `on`"""
        req = {"v": 1, "request_id": rid, "connection": st["connection"], "call": st["call"], "args": args, "as": person,
               "run_as": me, "cause": {k: v for k, v in cause.items() if k != "chain"}, "sent_at": now()}   # the chain stays in the core (v1 request)
        if grant: req["grant"] = grant
        why = A.check_request(req)
        if why: raise Refused("the request does not fit broker.v1: %s" % why)
        def still():                                              # read again right before each send (each piece, each retry): a Grant
            if grant: s.check_grant(person, st["connection"], st["call"], me)   # ended or revoked meanwhile signs nothing more,
            if held:                                              # and run_as must still change the item's node (G23, can_change as run_as)
                n = read(me, held)
                if not n or not n.get("can_change"): raise Refused("run_as may not change the node the item works on: nothing is sent")
        still(); ans = broker_call(req)
        for _ in range(LIMS["request_retries"]):                  # failed: retried with the same id, never kept by the broker
            if ans["status"] != "failed": break
            time.sleep(min(int(ans.get("retry_after") or 2), 5)); still(); ans = broker_call(dict(req, sent_at=now()))
        fact = {"kind": "answer", "request_id": rid, "connection": st["connection"], "call": st["call"], "status": ans["status"]}
        if ans["status"] != "ok":
            fact["reason"] = str(ans.get("reason"))[:500]; record(s.wid, item, fact, cause)
            if isinstance(ans.get("reason"), str) and ans["reason"]: ctx["_outside_reason"] = fact["reason"]   # failure.reason: the service's own
            raise (Failed if ans["status"] == "failed" else Refused)("broker: %s.%s: %s" % (st["connection"], st["call"], fact["reason"]))
        if s.newest(item, "answer", lambda f: f["source"] == "worker" and f["body"].get("request_id") == rid and f["body"].get("status") == "ok"):
            return ans.get("answer")                              # this request was mapped before: a repeat writes nothing
        if mapping: s.write_mapping(ctx, me, mapping, mid, rid, st["connection"], ans.get("answer"), fact, cause, item, person, on, args, aid)
        else: fact["written"] = 0; record(s.wid, item, fact, cause)
        return ans.get("answer")

    # ---- two fixed actions on the Types' own rules (core/api/states.py) ------------------------------------------------------
    # Both read one Type (the step's `type`, written by the operator): its derived.broken.terms name the link codes, the kinds and
    # the groups the walk follows; every rule, stage and kind word is data there, none is written here. The other Types (the
    # ends', the groups') are type:<kind>, read as the operator.
    # check_states {type, from, queue}: the illegal states of the items it reaches, by each item's own Type's derived.broken. Per
    # break: a finding fact once (while it holds, never again), one claimable item in queue, and the one move its rule names
    # (moves_to, in terms.move_order) at the revision read; a resolved fact and the item out of the queue when it clears; a side
    # state in terms.leaves back on a sign of life. On a schedule also the rule over findings (applies.on findings: no reaction
    # within its minutes -> an incident on the group terms.groups marks incidents).
    # project {type, from, queue}: the ETA of each group it reaches (the kit's path math, states.path_of, by the group's Type's
    # derived.eta): an eta fact when the finish or the schedule moved, eta_slip past slip_min, an incident on an execution slip,
    # pace, the pace alarm, and the group's fields eta / eta_slip / pace. from "record": the trigger node and its neighbours; else
    # a group node, walked: its members in (terms.groups[kind].members), and each member group's members. Both read and write as
    # run_as.
    SRC_STATES = "automation:check_states"

    @staticmethod
    def eta_sources(t):
        """{fact kind: source} the group Type declares for the recorder's facts (fields.<f>.written_by_source); every other recorder
        fact takes eta's. None when the Type names no source for eta: then nothing is recorded (readers trust only that source)"""
        F = (t or {}).get("fields") or {}
        src = {k: (F.get(k) or {}).get("written_by_source") for k in F if isinstance(F.get(k), dict)}
        src = {k: v for k, v in src.items() if isinstance(v, str) and v}
        return src if src.get("eta") else None
    OWN_KINDS = ["event", "state", "answer", "finding", "resolved", "reaction"]   # the facts the actions themselves read and write

    @staticmethod
    def read_kinds(types):
        """the fact kinds a pass reads: the actions' own, every kind the Types' rules name (kinds, heartbeat kinds, reactions) and the
        groups' derived.eta.pace.fact_kinds. An approval cited (cite_keys) on a fact of another kind is not read."""
        k = set(Worker.OWN_KINDS)
        for t in {id(x): x for x in types.values()}.values():
            for r in ST.rules_of(t):
                k.update(x for x in r.get("kinds") or [] if isinstance(x, str))
                k.update(x for x in (r.get("heartbeat") or {}).get("kinds") or [] if isinstance(x, str))
                if isinstance((r.get("reaction") or {}).get("fact"), str): k.add(r["reaction"]["fact"])
            for lv in (ST.terms_of(t).get("leaves") or {}).values():
                if isinstance(lv, dict) and isinstance(lv.get("reaction"), str): k.add(lv["reaction"])
            k.update(x for x in ST.eta_rules(t)["fact_kinds"] if isinstance(x, str))   # the ETA's approved-scope test reads these
        return sorted(k)

    def nread(s, me, nid, kinds=None):
        q = {"ends": ["1"], "links_limit": ["500"], "facts_limit": ["200"]}
        if kinds: q["fact_kinds"] = [",".join(kinds)]
        try: return S.get_node(me, str(nid), q)
        except S.Fail: return None

    def type_of(s, name):
        if not isinstance(name, str) or not name: return {}
        n = read(s.op, S.seedkeys.key_id(s.op, "type:%s" % name))
        # the exact writer (server.op_wrote): only a Type whose current revision core_operator()
        # itself wrote (s.op, checked against the database at start) is used. A member of the operator's group, or a sealed
        # automation's self-held identity, may vouch for content, but its Type is refused here: fail safe, the step is refused.
        return body_of(n) if n and n.get("by") is not None and str(n.get("by")) == s.op else {}

    def rulebook(s, st, ctx):
        """the step's Type and its terms, and {kind: Type} for every kind the terms name (the Type's own kinds, its ends, its groups)"""
        t = s.type_of(st.get("type"))
        if not t: raise Refused("the step's type is not a Type the operator wrote")
        if t.get("name") != st.get("type"): raise Refused("the Type read is not named as the step's type")
        T = ST.terms_of(t)
        if not T or not T.get("links"): raise Refused("the step's type declares no derived.broken terms with links")
        types = {t["name"]: t}
        for k in list(T.get("ends") or []) + list(T.get("groups") or {}):
            if k not in types: types[k] = s.type_of(k)
        for k in T.get("ends") or []:
            if not ST.terms_of(types.get(k)): raise Refused("the Type of the end kind %s declares no derived.broken terms" % k)
        watch = []                                                # terms.watch [{type, via, dir}]: nodes linked to the items (an agent
        for w in T.get("watch") or []:                            # assigned_to a card) whose own Type's rules are checked too
            if not isinstance(w, dict): continue
            tw = s.type_of(w.get("type")); code = (T.get("links") or {}).get(w.get("via"))
            ap = tw.get("applies_to") if isinstance(tw.get("applies_to"), dict) else {}
            kind = ap.get("kind") or tw.get("name")
            if not tw or not isinstance(code, int) or not isinstance(kind, str): continue
            types.setdefault(kind, tw)
            watch.append({"code": code, "dir": "in" if w.get("dir") == "in" else "out", "kind": kind,
                            "where": ap.get("where") if isinstance(ap.get("where"), dict) else {}})
        types = ST.with_aliases(types)
        LOCAL.read_now = s.read_kinds(types)                     # queue-first: per runner (two runners' rulebooks swapped it)
        return t, T, types, watch

    def writers(s, action):
        """the identities of the automations that run this action: only their facts count as findings or readings"""
        return {body_of(a).get("run_as") for a in s.autos.values() if any(x.get("action") == action for x in body_of(a).get("steps") or [])}

    @staticmethod
    def kinds(T, t):
        """the kinds of the items (the Type's own, terms.also, terms.ends) and of the groups"""
        items = [t.get("name")] + list(T.get("also") or []) + list(T.get("ends") or [])
        return set(items), set(T.get("groups") or {})

    @staticmethod
    def member_code(T, kind):
        g = (T.get("groups") or {}).get(kind) or {}
        return (T.get("links") or {}).get(g.get("members"))

    def reach(s, me, st, ctx, t, T, watch=()):
        """-> (root node or None, {id: node}): the nodes the action looks at, read with ends and facts"""
        L = T["links"]; IK, GK = s.kinds(T, t); codes = {v for v in L.values() if isinstance(v, int)}
        got = {}
        def take(nid):
            if nid in got: return got[nid]
            n = s.nread(me, nid, getattr(LOCAL, "read_now", None)); got[nid] = n; return n
        if st["from"] == "record":
            r = take(ctx["node"])
            if not r: raise Refused("run_as may not see the trigger node")
            for l in r.get("links") or []:
                if l.get("kind") in codes and ST.body(l.get("node") or {}).get("kind") in (IK | GK): take(l["id"])
            fk = (T.get("for_field") or "")
            f = ST.body(r).get(fk) if fk else None
            if isinstance(f, str) and A.UUID.match(f): take(f)
        else:
            root = take(resolve(st["from"], ctx, s.op))
            if not root: raise Refused("run_as may not see the from node")
            g = (T.get("groups") or {}).get(ST.body(root).get("kind"))
            if not isinstance(g, dict): raise Refused("the from node is not a group the step's type names")
            rc = {L.get(x) for x in g.get("reach") or [g.get("members")]}
            for l in root.get("links") or []:
                if l.get("dir") == "in" and l.get("kind") in rc:
                    n = take(l["id"])
                    k2 = ST.body(n or {}).get("kind")
                    if n and k2 in GK:
                        c2 = s.member_code(T, k2)
                        for m in n.get("links") or []:
                            if m.get("dir") == "in" and m.get("kind") == c2: take(m["id"])
        for n in list(got.values()):                          # the ends the items wait on: their answers and their own waits_on
            for l in (n or {}).get("links") or []:
                if l.get("kind") == L.get("waits_on") and l.get("dir") == "out": take(l["id"])
        for n in list(got.values()):                          # terms.watch: the nodes linked to an item or a group (its agents)
            if not n or ST.body(n).get("kind") not in (IK | GK): continue
            for l in n.get("links") or []:
                for w in watch:
                    eb = ST.body(l.get("node") or {})
                    if l.get("kind") == w["code"] and l.get("dir") == w["dir"] and eb.get("kind") == w["kind"] and \
                            all(k in eb and eb[k] == v and type(eb[k]) is type(v) for k, v in w["where"].items()):
                        take(l["id"])
        got = {k: v for k, v in got.items() if v}
        return (None if st["from"] == "record" else got.get(resolve(st["from"], ctx, s.op))), got

    def queue_item(s, me, qid, key, b, fact_node, fact, src, cause, extra=None):
        """one batch: the claimable item at a key (so a repeat or a second replica writes nothing), the fact, and any extra ops"""
        try:
            r = act(me, [{"op": "node", "key": key, "body": b, "as": "q"}, {"op": "link", "src": "q", "dst": qid, "kind": "in"},
                         {"op": "fact", "node": fact_node, "body": fact, "source": src}] + (extra or []), cause)
            return not (r and r[0].get("existing"))           # a keyed repeat rolls the whole batch back: nothing was written
        except S.Fail as f:
            if f.status != 409: raise
            return False

    def move_ops(s, n, mv, why, T):
        """the edit that moves an item (at the revision read: one that moved since answers 409 and is left alone) and its state fact"""
        b = ST.body(n); prev = ST.state_in(T, b); b.update(mv["set"])
        sk = (T.get("state") or [None])[0]
        for k in (T.get("state") or [])[1:]:                       # the other state fields the body holds follow the first
            if k in b and sk in mv["set"]: b[k] = mv["set"][sk]
        return [{"op": "edit", "id": n["id"], "rev": n["rev"], "body": b},
                {"op": "fact", "node": n["id"], "body": dict({"kind": "state", "from": prev, "to": mv["to"], "rule": mv["rule"], "by": "check_states"}, **why), "source": s.SRC_STATES}]

    def answers(s, got, types):
        """{key: answered} for every node whose Type says an answer closes it"""
        return {k: ST.answer_of([{"id": x.get("id"), "kind": ST.fact_kind(x), "at": x.get("at"), "body": x.get("body")} for x in n.get("facts") or []],
                                n.get("rev"), n.get("at")) is not None
                for k, n in got.items() if ST.terms_of(types.get(ST.body(n).get("kind"))).get("answered_closes")}

    def check_states(s, st, ctx, ab, aid, item, cause):
        me = ab["run_as"]; qid = resolve(st["queue"], ctx, s.op); now = time.time() * 1000.0
        t, T, types, watch = s.rulebook(st, ctx)
        if not ST.rules_of(t): raise Refused("the step's type declares no derived.broken rules")
        root, got = s.reach(me, st, ctx, t, T, watch)
        mine = s.writers("check_states")
        ans = s.answers(got, types)
        crit = s.critical(got, t, T, types, ans, now) if root is not None else None   # from record the graph is partial: not read
        open_findings = []
        IK, GK = s.kinds(T, t)
        extra = (GK | {w["kind"] for w in watch}) - IK            # groups and watched nodes: judged by their own Type, but only by the
        jt = dict(types)                                          # `holds` rules, which read the node itself: no other rule,
        for x in extra: jt[x] = ST.self_rules(types.get(x))       # no move, unless the step's Type makes them items
        IK = IK | extra
        for k, n in got.items():
            try: s.check_node(me, qid, k, n, jt, IK, ans, crit, mine, now, cause, open_findings)
            except S.Fail as f: bump("errors"); record(s.wid, item, {"op": "node-refused", "node": k, "status": f.status}, cause)   # one node never stops the pass
        if root is None: return                                   # the rule over findings runs on the schedule, over the whole group
        s.incidents(me, qid, root, got, t, T, types, open_findings, crit or set(), now, cause)

    def check_node(s, me, qid, k, n, types, IK, ans, crit, mine, now, cause, open_findings):
            b = ST.body(n)
            if b.get("kind") not in IK or not n.get("can_change"): return   # only what run_as may change
            ty = types.get(b.get("kind")) or {}; TT = ST.terms_of(ty)
            it = ST.item_of(n, types, ans)
            if n.get("facts_next"):                               # findings past the first answer: read them on their own
                more = s.nread(me, k, ["finding", "resolved", "reaction", "state"])
                seen_ = {x.get("id") for x in it["facts"]}
                it["facts"] += [{"id": x.get("id"), "kind": ST.fact_kind(x), "at": x.get("at"), "body": x.get("body"), "source": x.get("source"), "by": x.get("by")}
                                for x in (more or {}).get("facts") or [] if x.get("id") not in seen_]
            if any("holds" in r for r in ST.rules_of(ty)):          # a `holds` rule may read the newest facts of any kind
                try: it["recent"] = [{"id": x.get("id"), "kind": ST.fact_kind(x), "at": x.get("at"), "source": x.get("source"), "by": x.get("by")}
                                     for x in S.get_node(me, str(k), {"facts_limit": ["200"], "links_limit": ["1"]}).get("facts") or []]
                except S.Fail: it["recent"] = None
                it["sweep_writers"] = sorted(x for x in mine if x); it["edited_by"] = n.get("by")
            if TT.get("answered_closes"): it["answered"] = ans.get(k)
            else: it["critical"] = (k in crit) if crit is not None else None
            breaks, _nr = ST.broken(types, it, now)
            own = [x for x in it["facts"] if x.get("source") == s.SRC_STATES and x.get("by") in mine]
            new, res = ST.decide_findings(own, breaks, now, None)
            mv = ST.decide_move(ty, it, breaks)
            moved = False
            for nb in new:
                fb = {"kind": "finding", "rule": nb["rule"], "text": nb["text"], "evidence": nb["evidence"], "owner": b.get("owner") or "", "at": ST.iso(now)}
                extra = []
                if mv and mv["rule"] == nb["rule"] and not moved: extra = s.move_ops(n, mv, {"finding_rule": nb["rule"]}, TT); moved = True
                if ST.quiet(ty, nb["rule"], nb["evidence"]):      # the rule's quiet data: the finding on the node only, no claimable item
                    act(me, [{"op": "fact", "node": k, "body": fb, "source": s.SRC_STATES}] + extra, cause); continue
                ok = s.queue_item(me, qid, "state-finding:%s:%s:%d" % (k, nb["rule"], nb["n"]),
                                  {"kind": "Finding", "node": k, "rule": nb["rule"], "text": nb["text"], "owner": b.get("owner") or "", "at": fb["at"]},
                                  k, fb, s.SRC_STATES, cause, extra)
                if extra and not ok: moved = False
            if mv and not moved and not new and any(x.get("rule") == mv["rule"] for x in breaks):
                try: act(me, s.move_ops(n, mv, {"finding_rule": mv["rule"], "held": True}, TT), cause)   # the finding stands, the move did not land before
                except S.Fail as f:
                    if f.status != 409: raise
            un = ST.decide_unstick(ty, it, now) if not mv else None
            if un:
                try: act(me, s.move_ops(n, un, {"sign": un["by"]}, TT), cause)
                except S.Fail as f:
                    if f.status != 409: raise
            for rb in res:
                n_ = sum(1 for x in own if ST.fact_kind(x) == "finding" and (x.get("body") or {}).get("rule") == rb["rule"]) - 1
                qn = S.seedkeys.key_id(me, "state-finding:%s:%s:%d" % (k, rb["rule"], max(0, n_)))
                rf = {"kind": "resolved", "rule": rb["rule"], "finding": rb["finding"], "at": ST.iso(now)}
                ops = [{"op": "fact", "node": k, "body": rf, "source": s.SRC_STATES}]
                if read(me, qn): ops += [{"op": "fact", "node": qn, "body": rf, "source": s.SRC_STATES}, {"op": "unlink", "src": qn, "dst": qid, "kind": "in"}]
                act(me, ops, cause)
            last = {}
            for x in sorted(own, key=lambda x: (ST.ms(x.get("at")) or 0, x.get("id") or 0)):
                rid = (x.get("body") or {}).get("rule")
                if ST.fact_kind(x) == "finding": last[rid] = x
                elif ST.fact_kind(x) == "resolved": last[rid] = None
            for rid, x in last.items():
                if x and not ST.quiet(ty, rid, (x.get("body") or {}).get("evidence")): open_findings.append({"id": x.get("id"), "node": k, "at": x.get("at"), "rule": rid, "owner": b.get("owner") or "", "facts": it["facts"]})

    def critical(s, got, t, T, types, ans, now):
        """the keys on any goal group's critical path (its chain and its NOW card), or None when no goal group was read"""
        crit, seen = set(), False
        for k, n in got.items():
            g = (T.get("groups") or {}).get(ST.body(n).get("kind")) or {}
            if not g.get("goal"): continue
            seen = True
            cards, _f, scope = s.cards_of(n, got, ans, t, T, types)
            gd = [l["id"] for l in n.get("links") or [] if l.get("kind") == T["links"].get("waits_on") and l.get("dir") == "out"]
            M = ST.path_of(t, cards, k, gd, True, None, now, None, scope)
            crit.update(M["chain"])
            if M.get("now"): crit.add(M["now"])
        return crit if seen else None

    def incidents(s, me, qid, root, got, t, T, types, open_findings, crit, now, cause):
        G = T.get("groups") or {}
        r = ST.incident_rule(t)
        if not r: return
        rk = (r.get("reaction") or {}).get("fact") or "reaction"
        rb = ST.body(root)
        home = root if (G.get(rb.get("kind")) or {}).get("incidents") else None
        if home is None:
            for l in root.get("links") or []:
                eb = ST.body(l.get("node") or {})
                hg = G.get(eb.get("kind")) or {}
                if l.get("dir") == "out" and hg.get("incidents") and l.get("kind") == T["links"].get(hg.get("members")):
                    home = s.nread(me, l["id"], ["incident", "pace_alarm", "resolved", rk]); break
        if not home: return
        watched = [w for w in open_findings if w["node"] in crit]
        etaw = s.writers("project")
        for k, n in got.items():
            if ST.body(n).get("kind") not in G: continue
            fs = s.nread(me, k, ["pace_alarm", "resolved", rk]) or n
            al = None
            srcs = s.eta_sources(types.get(ST.body(n).get("kind")))
            if not srcs: continue
            for x in sorted([x for x in fs.get("facts") or [] if x.get("source") in set(srcs.values()) and x.get("by") in etaw],
                            key=lambda x: (ST.ms(x.get("at")) or 0, x.get("id") or 0)):
                if ST.fact_kind(x) == "pace_alarm": al = x
                elif ST.fact_kind(x) == "resolved" and (x.get("body") or {}).get("rule") == "pace_alarm": al = None
            if al: watched.append({"id": al.get("id"), "node": k, "at": al.get("at"), "rule": "pace_alarm", "owner": (al.get("body") or {}).get("owner") or "", "facts": fs.get("facts") or []})
        sid_ = home["id"]
        inc = [x for x in s.nread(me, sid_, ["incident"]).get("facts") or [] if x.get("source") == s.SRC_STATES and x.get("by") in s.writers("check_states")]
        for ib in ST.decide_incidents(t, watched, now, inc):
            ib["escalate_to"] = ST.body(home).get("owner") or ""
            s.queue_item(me, qid, "state-incident:%s" % ib["finding"], {"kind": "Finding", "node": sid_, "rule": ib["rule"], "text": ib["text"],
                         "owner": ib["escalate_to"], "finding": ib["finding"], "at": ib["at"]}, sid_, ib, s.SRC_STATES, cause)

    def cards_of(s, subj, got, ans, t, T, types):
        """the path's cards for a group as the kit's view builds them (the group Type's template cpath): its own items, the items and
        ends they wait on (an end whose Type has as_step is his step: done once closed, open while asked or not yet asked)
        -> (cards, facts, scope)"""
        L = T["links"]; IK, _GK = s.kinds(T, t); own_k = {t.get("name")} | set(T.get("also") or [])
        mc = s.member_code(T, ST.body(subj).get("kind")); own = []
        def add(lst, k):
            if k not in lst: lst.append(k)
        for l in subj.get("links") or []:
            if l.get("dir") != "in": continue
            if l.get("kind") == mc and ST.body(l.get("node") or {}).get("kind") in own_k: add(own, l["id"])
        keys = list(own)
        for k in own:
            for l in (got.get(k) or {}).get("links") or []:
                if l.get("kind") == L.get("waits_on") and l.get("dir") == "out" and ST.body(l.get("node") or {}).get("kind") in IK: add(keys, l["id"])
        sk = (T.get("state") or ["stage"])[0]
        cards, facts = [], {}
        for k in keys:
            n = got.get(k)
            if not n: continue
            f = ST.body(n); facts[k] = n.get("facts") or []
            ET = ST.terms_of(types.get(f.get("kind")))
            if ET.get("as_step"):
                stt = ST.state_in(ET, f); closed = stt in (ET.get("closed") or [])
                pl = not closed and stt not in (ET.get("asked") or [])     # not yet asked
                op = not closed and not ans.get(k)
                cards.append({"key": k, "request": True, "not_asked": pl, "f": dict(f, **{sk: ET["as_step"]["open"] if (pl or op) else ET["as_step"]["closed"]}),
                              "updated_at": n.get("at"), "done": not pl and not op, "dropped": stt in (ET.get("dropped") or []), "deps": []})
                continue
            st_ = ST.state_in(T, f)
            deps = [l["id"] for l in n.get("links") or [] if l.get("kind") == L.get("waits_on") and l.get("dir") == "out" and ST.body(l.get("node") or {}).get("kind") in IK]
            cards.append({"key": k, "f": f, "updated_at": n.get("at"), "done": st_ in (T.get("done") or []), "dropped": st_ in (T.get("dropped") or []), "deps": deps})
        return cards, facts, own

    def project(s, st, ctx, ab, aid, item, cause):
        me = ab["run_as"]; qid = resolve(st["queue"], ctx, s.op); now = time.time() * 1000.0
        t, T, types, _w = s.rulebook(st, ctx); G = T.get("groups") or {}; L = T["links"]
        stypes = {k: types.get(k) or {} for k in G}
        if not any(((x or {}).get("derived") or {}).get("eta") for x in stypes.values()): raise Refused("no group Type declares derived.eta")
        if st["from"] == "record":                                # a change: the groups it is in, each read whole
            r = s.nread(me, ctx["node"]) or {}
            codes = {L.get(g.get("members")) for g in G.values()}
            subs = [l["id"] for l in r.get("links") or [] if l.get("dir") == "out" and l.get("kind") in codes
                    and ST.body(l.get("node") or {}).get("kind") in G]
            for sub in subs: s.project(dict(st, **{"from": sub}), ctx, ab, aid, item, cause)
            return
        root, got = s.reach(me, st, ctx, t, T)
        if root is not None and (G.get(ST.body(root).get("kind")) or {}).get("nested"):   # its member groups' items, for their own ETAs
            for k in [k for k, n in got.items() if ST.body(n).get("kind") in G and k != root["id"]]:
                c2 = s.member_code(T, ST.body(got[k]).get("kind"))
                for m in got[k].get("links") or []:
                    if m.get("dir") == "in" and m.get("kind") == c2 and m["id"] not in got:
                        n = s.nread(me, m["id"], getattr(LOCAL, "read_now", None))
                        if n: got[m["id"]] = n
        ans = s.answers(got, types)
        mine = s.writers("project")
        for k in [k for k, n in got.items() if ST.body(n).get("kind") in G]:
            n = s.nread(me, k, ["eta", "eta_slip", "pace_alarm", "resolved", "answer"]) or got[k]
            nb = ST.body(n); g = G.get(nb.get("kind")) or {}
            if not (((stypes.get(nb.get("kind")) or {}).get("derived") or {}).get("eta")): continue
            cards, cf, own = s.cards_of(got[k], got, ans, t, T, types)
            if not own: continue
            items = []
            for c in cards:
                if c.get("request") or not got.get(c["key"]): continue
                items.append(ST.item_of(got[c["key"]], types, ans))
            bl = ST.blocked_of(types, items, now)
            gd = [l["id"] for l in n.get("links") or [] if l.get("kind") == L.get("waits_on") and l.get("dir") == "out"] if g.get("goal") else None
            srcs = s.eta_sources(stypes.get(nb.get("kind")))
            if not srcs: record(s.wid, item, {"op": "no-eta-source", "node": k}, cause); continue   # the Type names no source: nothing is guessed
            sf = [x for x in n.get("facts") or [] if ST.fact_kind(x) == "answer" or (x.get("source") in set(srcs.values()) and x.get("by") in mine)]
            out, fields, _M = ST.eta_step(t, stypes[nb.get("kind")], cards, sf, now, k, gd, bool(g.get("goal")), nb.get("owner") or "", cf, bl, own)
            for fb in out:
                if fb["kind"] == "pace_alarm":
                    s.queue_item(me, qid, "state-pace:%s:%s" % (k, fb["since"]), {"kind": "Finding", "node": k, "rule": "pace_alarm", "text": fb["text"],
                                 "owner": fb["owner"], "at": fb["at"]}, k, fb, srcs.get(fb["kind"], srcs["eta"]), cause)
                else:
                    act(me, [{"op": "fact", "node": k, "body": fb, "source": srcs.get(fb["kind"], srcs["eta"])}], cause)
            if fields and any(nb.get(f_) != v for f_, v in fields.items() if v is not None):
                b2 = dict(nb, **{f_: v for f_, v in fields.items() if v is not None})
                try: act(me, [{"op": "edit", "id": k, "rev": n["rev"], "body": b2}], cause)
                except S.Fail as f:
                    if f.status != 409: raise                     # edited since the read: the facts stand, the next pass sets the fields

    def check_grant(s, person, connection, call, me):
        gid = grant_of(person, connection, me); g = read(s.op, gid, ["grant"])
        why = grant_problem(g, (g or {}).get("facts", []), person, connection, me, s.broker(), call)
        if why: raise Refused(why)
        return gid

    def grant(s, st, ctx, ab, me, cause):
        """rule 24 (28 Nov 2026): `see` for the account group of the Person the broker's hook fact names (automations.check holds the
        trigger), on one node whose current revision run_as wrote and that run_as may change. The group is the node at that Person's own
        key account-group:<person>, read as the operator, and must be a Group. A live see the group already holds: done, nothing written.
        From a security review (28 Nov): the target is a record, never a Collection or a Group (a see on one would show everything filed
        in it or held by it); and the target's checks run again in the write's own transaction, its row locked (GRANT_PRE), so a
        revision by another writer between the read and the write refuses."""
        tr = ab.get("trigger") or {}
        hook = tr.get("on") == "fact" and tr.get("fact_kind") == "hook" and ctx.get("fact")
        mapped = tr.get("on") == "fact" and tr.get("fact_kind") == "mapped" and ctx.get("fact")
        if not (hook or mapped): raise Refused("grant: only under the broker's hook fact or a mapped fact")
        if st.get("kind") != "see": raise Refused("grant: see only")
        src = st.get("to", {}).get("account_group")
        if not (isinstance(src, dict) and set(src) == {"copy"} and str(src["copy"]).startswith("fact.")): raise Refused("grant: the Person is copied from the hook fact only")
        if mapped and not hook:                                   # cal.2 (1 Dec 2026): rule 23's own test, and the worker's broker: source
            f = ctx.get("fact") or {}
            m = read(s.op, f.get("mapping")) if isinstance(f.get("mapping"), str) and A.UUID.match(f["mapping"]) else None
            if not (src == {"copy": A.MAPPED_PERSON} and f.get("kind") == "mapped" and ctx.get("fact_by") == str(me)
                    and str(ctx.get("fact_source", "")).startswith("broker:") and m and by_operator(m)
                    and not A.check_mapping(body_of(m)) and body_of(m).get("per_person") is True):
                raise Refused("grant: the Person is not one a per_person mapping of run_as wrote")
        nid = resolve(st["on"], ctx, s.op)
        ok, person = A.value(src, ctx)
        if not ok or not isinstance(person, str) or not A.UUID.match(person): raise Refused("grant: no Person to give sight to")
        n = read(me, nid)
        if not n: raise Refused("grant: run_as may not see the target node")
        if not n.get("can_change"): raise Refused("grant: run_as may not change the target node")
        if str(n.get("by")) != str(me): raise Refused("grant: the target was last written by another than run_as")
        if body_of(n).get("kind") in GRANT_NOT: raise Refused("grant: the target is a Collection or a Group")
        group = S.seedkeys.key_id(person, ACCOUNT_GROUP + person)
        g = read(s.op, group)
        if not g or body_of(g).get("kind") != "Group": raise Refused("grant: no account group")
        if any(str(x.get("holder")) == group and x.get("kind") in ("see", "change") and not x.get("until") for x in n.get("grants") or []): return
        def pre(c):
            why = grant_checks(c, me, nid)
            if why: raise Refused("grant: %s" % why)
        act(me, [{"op": "link", "src": group, "dst": nid, "kind": "see"}], cause, pre=pre)

    def account_in(s, t, ctx, me, ab=None):
        """rule 23: create's `in` {account, of, grant} -> (the Collection's id, pre(c): the checks a to f in the write's own
        transaction). The Person comes from a hop with via and by (read like any keyed target) or, under the broker's hook fact
        only (automations.check), from a copy; the account group is at that Person's own key, the Collection at the literal key in
        the group's key space: no id is read from any field. A miss raises Refused, "account target: ...": one word on the run.
        On a schedule (12 Dec 2026: the own-Person exception, no looser) a copied `of` is only the slot's own Person: own_slot.
        ab: the automation's body (the step's own; else the one the item names)."""
        if ab is None: ab = body_of((getattr(s, "autos", None) or {}).get((ctx.get("item_body") or {}).get("automation")) or {"body": "{}"})
        tr = ab.get("trigger") if isinstance(ab.get("trigger"), dict) else {}
        try:
            if A.is_copy(t["of"]) and "every" in tr: s.own_slot(t, ctx, me, ab)
            if not A.is_copy(t["of"]): person = resolve(t["of"], ctx, s.op)
        except Refused as e: raise Refused("account target: %s" % e) from e
        if A.is_copy(t["of"]):
            if t["of"] == {"copy": A.MAPPED_PERSON}:               # R23 (30 Nov 2026): only a per_person row that run_as itself wrote
                f = ctx.get("fact") or {}
                m = read(s.op, f.get("mapping")) if isinstance(f.get("mapping"), str) and A.UUID.match(f["mapping"]) else None
                if not (f.get("kind") == "mapped" and ctx.get("fact_by") == str(me) and m and by_operator(m)
                        and not A.check_mapping(body_of(m)) and body_of(m).get("per_person") is True):
                    raise Refused("account target: the Person is not one a per_person mapping of run_as wrote")
            ok, person = A.value(t["of"], ctx); trusted = me
        else: ok, trusted = True, t["of"]["by"]
        if not ok or not isinstance(person, str) or not A.UUID.match(person): raise Refused("account target: no Person to file for")
        group = S.seedkeys.key_id(person, ACCOUNT_GROUP + person)
        coll = S.seedkeys.space_key_id(group, t["account"])
        gid, broker = grant_of(person, t["grant"], trusted), s.broker()
        def pre(c):
            why = account_checks(c, me, s.op, person, group, coll, gid, t["grant"], trusted, broker)
            if why: raise Refused("account target: %s" % why)
        return coll, pre

    def own_slot(s, t, ctx, me, ab):
        """R23 on a schedule (12 Dec 2026: the own-Person exception, no looser): a copied `of` only as a for_each {kind: Person,
        grant: C} slot's own Person ({copy: node}, A.own_person_slot), with `grant` C. That Person must be ctx.trigger.person, which
        run() sets only after grant_owner found them again with their Grant good, and the item's own node, still a live Person run_as
        sees; and their Grant on C good now (grant_good, read again here). Check f reads it once more in the write's own transaction.
        Raises Refused (the caller words it), else None"""
        fe, held = ab["trigger"].get("for_each") or {}, (ctx.get("trigger") or {}).get("person")
        inp = (ctx.get("item_body") or {}).get("input") or {}
        if not (A.own_person_slot(ab) and t["of"] == {"copy": "node"} and t["grant"] == fe.get("grant") and inp.get("on") == "each"
                and isinstance(held, str) and held == ctx.get("node") == inp.get("node")):
            raise Refused("a schedule files only in the slot's own Person's collection, under its for_each grant")
        n = read(me, held)
        if not n or n.get("ended") or body_of(n).get("kind") != "Person": raise Refused("the slot's Person is not one run_as sees now")
        if not s.grant_good(held, fe["grant"], me): raise Refused("f: the slot's Person has no good Grant on %s to run_as now" % fe["grant"])

    def lifetime(s, ch):
        """C7: dependents of ended owners end (core_end_cascade): life_batch nodes a transaction, at most life_batches a tick, as the worker"""
        if LIFE_ON[0] is None:
            with S.tx(S.ALL) as c: LIFE_ON[0] = c.execute("SELECT to_regprocedure('core_end_cascade(integer)') IS NOT NULL").fetchone()[0]
        if not LIFE_ON[0] or not s.limits(): return               # the Limits record: on() reads it only while automations are on
        wid, now = s.wid or S.seedkeys.key_id(s.op, "core:worker"), time.monotonic()   # as C6's clock
        if ch or now >= NEXT_LIFE[0]:
            NEXT_LIFE[0] = now + CLAIM_S
            for _ in range(LIMS["life_batches"]):
                with S.tx(wid) as c: k = c.execute("SELECT core_end_cascade(%s)", (LIMS["life_batch"],)).fetchone()[0]
                if k < LIMS["life_batch"]: break
            else: NEXT_LIFE[0] = now                              # more is due: the next tick goes on

    def connections_pass(s):
        """the worker's connections passes, each fault printed and the next tick tries again: declared rights (schema step 32), then
        the sight net (a Grant ended early: one statement, at most once in SIGHT_S; a bounded pass, sight-bound)"""
        try:
            r = S.connections.declared_pass()   # a settings revision's rights reach every Person (connections.py)
            if r and r.get("added"): s.again(RIGHTS_WORD)
        except Exception: traceback.print_exc()
        try: S.connections.sight_net()
        except Exception: traceback.print_exc()

    def loop(s):
        """corefast.1: one worker per brain (the process whose change listener holds the lock), and no database work at idle: the
        stream is read only after the listener named a change, the automations only when it named them, the queue claimed after an
        item was written (here or named on the queue) and every CLAIM_S for a lease that ran out; settings come from the process's
        copy (server.pub_node). coredurable.2: a read drains the stream's window LIM events at a time (READS_PER_TICK a tick, the
        rest on the next tick without a change named), and the stream is also read every CLAIM_S. With the listener down it works as
        before, every tick. While off, the window is kept: turned on again,
        it triggers what happened during the pause (as far as the stream still holds)."""
        S.AGENT.v = "worker"
        L = S.listen.ensure(S.listen.dsn()); L.subscribe_nodes(s.named); s.L = L
        s.start_runners()                                         # queue-first: the queue is claimed and run on its own threads
        while not s.stop:
            t0 = time.monotonic()
            s.wake.clear()                                        # a name that comes during this tick wakes the next one at once
            with CL: TICK["t0"], TICK["phase"], TICK["since"], TICK["ms"] = t0, None, None, {}   # worker-seen: the tick under way
            try:
                live = L.up
                if L.alone():                                     # the core's own clock: on the one worker (W3's alone()), whether or not worker_on is set
                    t1 = time.monotonic()
                    try: s.clock()
                    except Exception: bump("errors"); traceback.print_exc()   # its own try: a failed clock never skips the tick
                    t2 = time.monotonic()
                    try: s.lifetime(s.changed)                    # C7: the cascade, beside the clock (step-04 rev 10's box: outside on())
                    except Exception: bump("errors"); traceback.print_exc()
                    with CL: TICK["ms"]["clock"] = round((t2 - t1) * 1000); TICK["ms"]["lifetime"] = round((time.monotonic() - t2) * 1000)
                if not L.alone():                                 # W3 (SR2 M11): one worker at a time, the listener up or down
                    s.active = False                              # queue-first: no runner claims on a standby process
                    with CL: C["on"] = 0; C["standby"] = 1         # another process runs this brain's worker
                elif s.on():
                    with CL: C["on"] = 1; C["standby"] = 0
                    with s.lk: ch, s.changed = s.changed or s.more, False
                    # worker-priority: each phase on its own (phase(): caught, printed, counted), so a failed one never skips the next
                    s.active = True                               # queue-first: the runners claim while this process is the worker
                    read_ok = True
                    if ch or not live or time.monotonic() >= s.next_read:
                        if not phase("triggers", s.triggers):
                            read_ok = False                       # a window that raised: no schedules pass this tick
                            with s.lk: s.changed = s.dirty = True     # read again next tick (as the tick's own catch did)
                        s.next_read = time.monotonic() + CLAIM_S   # coredurable.2: also every CLAIM_S (a missed tick)
                    # queue-first: the schedules, their own phase: never while behind (worker-priority), nor while event items wait unclaimed
                    # at the queue's head (events_open); items claimed and running never hold them
                    eo = s.events_open()                          # runner-share: every tick, so /readyz's queue is never stale (it ran
                    if read_ok and not s.more and not eo: s.schedules_bg()   # only when not behind: "and" skipped it); sched-thread: started, not waited for
                    with s.lk: q, s.queue_named = s.queue_named, False
                    if q or s.enq or not live or time.monotonic() >= s.next_claim:   # queue-first: the queue is the runners'; the tick
                        s.enq = False; s.kick()                   # only wakes one (an item written, a missed listener tick, or CLAIM_S:
                        s.next_claim = time.monotonic() + CLAIM_S   # a lease that ran out)
                    if time.monotonic() >= NEXT_DECLARED[0] and getattr(S, "connections", None) and S.connections.CFG:   # schema step 32
                        NEXT_DECLARED[0] = time.monotonic() + CLAIM_S
                        phase("connections", s.connections_pass)
                    bump("ticks")
                else:
                    s.active = False
                    with CL: C["on"] = 0
            except Exception:
                s.active = False                                  # queue-first: no runner claims until a tick finds this process the worker again
                with s.lk: s.changed = s.dirty = s.queue_named = True   # read everything again next tick
                bump("errors"); traceback.print_exc()
            with CL:                                              # worker-seen: the finished tick, as /readyz shows it
                SEEN["phase_ms"], SEEN["tick_ms"], SEEN["tick_at"] = dict(TICK["ms"]), round((time.monotonic() - t0) * 1000), now()
                TICK["t0"] = TICK["phase"] = TICK["since"] = None; TICK["ms"] = {}
            # worker-event-wake: sleep out the tick, but a change the listener names wakes it (at most one tick per WAKE_GAP_S, so a
            # burst of names never spins the loop); before, an event waited out the whole tick (up to s.tick, 2 s) before its read
            s.wake.wait(max(0.0, s.tick - (time.monotonic() - t0)))
            time.sleep(max(0.0, WAKE_GAP_S - (time.monotonic() - t0)))


    def clock(s):
        """C2: grants past their end time get their lapse record (core_lapse_due, at most LIM a call; a full batch calls it again at once)"""
        t = time.time()
        with s.lk: named, s.clock_named = s.clock_named, False
        if not named and t < s.next_lapse: return
        wid = s.wid or S.seedkeys.key_id(s.op, "core:worker")    # W3: on() sets s.wid only while automations are on; the clock runs either way
        with S.tx(wid) as c: n, nxt = c.execute("SELECT lapsed, next_due FROM core_lapse_due(%s)", (LIM,)).fetchone()
        s.next_lapse = t if n >= LIM else min(t + CLAIM_S, nxt.timestamp() if nxt else t + CLAIM_S)


GRANT_NOT = ("Collection", "Group")   # the grant step: kinds a grant step never targets (security review 28 Nov, MED)


def grant_checks(c, me, nid):
    """the grant step's target checks in the grant's own transaction (security review 28 Nov, MED): as run_as, the target row locked FOR
    UPDATE under core_may_change; its current revision by run_as; not a Collection or a Group -> None, or why"""
    c.execute("SELECT set_config('core.caller', %s, true)", (str(me),))
    r = c.execute("SELECT body, by::text FROM node WHERE id = %s AND core_may_change(id) FOR UPDATE", (nid,)).fetchone()
    if not r: return "run_as may not change the target node"
    if str(r[1]) != str(me): return "the target was last written by another than run_as"
    try: b = json.loads(r[0]) if isinstance(r[0], str) else r[0]
    except (TypeError, ValueError): b = None
    if not isinstance(b, dict): return "the target has no body"
    if b.get("kind") in GRANT_NOT: return "the target is a Collection or a Group"
    return None


CLAIM_S = 60.0   # the queue is also claimed this often with nothing named: a lease that ran out (a lost worker) is taken again
                 # (coredurable.2: and the stream read this often, so a change the listener missed waits at most CLAIM_S)
LIM = 500            # events per stream read
AGAIN = [0, int(time.time())]   # the generation of again(): this process's count and its start, so each pass's keys are new
NEXT_DECLARED = [0.0]   # schema step 32: when the worker next looks at values.new_account (connections.declared_pass)
NEXT_LIFE = [0.0]          # when the cascade next runs
LIFE_ON = [None]           # the schema has core_end_cascade(integer): probed once
READS_PER_TICK = 10  # coredurable.2: stream reads in one tick before the loop lets the queue run; the rest is read on the next tick
WINDOWS_S = 5.0     # worker-keepup: while behind, windows are read in one tick until this many seconds have passed
WORK_S, WORK_ITEMS = 5.0, 200   # work(), the direct drain (not the loop's): it claims until either is reached
RUNNERS = 8          # queue-first (tuning): runner threads claiming and running the queue, off the tick
POOL_KEEP = 3        # runner-share (tuning): request-pool connections the runners leave free (the tick, the API's requests)
PEEK_S = 5.0         # queue-first (tuning): the queue's head is read (a dry claim) at most this often, only while the runners can take no more
HELD_MAX = 8         # queue-first (tuning): at most this many claimed items wait, handed to the runner holding their trigger node
HANDED = object()    # queue-first: claim_one's answer for an item handed to the runner holding its node
LEAVE_S = 12.0       # term-exit (tuning): from SIGTERM to the process's end at most; the pod has 15 s (grace 20 less the 5 s preStop)
CALM_S = 0.3         # term-exit (tuning): nothing running and nothing being answered for this long before the process ends
SCHEDULES_S = 2.0    # worker-keepup: one schedules pass goes this long at most, then goes on from where it stopped on the next tick


def stop(seconds=5.0):
    """release-claims: called by leave() when brain-api is stopping, before the process ends: each worker gives back what it holds unstarted"""
    for w in list(INST):
        try: w.stopping(seconds)
        except Exception: traceback.print_exc()


def leave():
    """term-exit: a thread of brain-api, waiting for SIGTERM (S.LEAVING; a roll): give back what is unstarted (stop, on a thread of its
    own, so a slow release cannot hold this one), let the items the runners have begun and the requests being answered (S.REQS) finish,
    then end the process: once all that has been quiet for CALM_S (an answer just written gets out, a request just accepted is seen),
    or at LEAVE_S whatever is left. Nothing here waits on a lock. os._exit, not SIGTERM re-raised: in the pod python is PID 1, and the
    kernel ignores a default-action SIGTERM there, so the process served on, its worker stopped, until the kubelet's SIGKILL"""
    while not S.LEAVING[0]: time.sleep(0.1)
    t0 = time.monotonic(); calm, busy, reqs = t0, 0, 0
    try:
        back = threading.Thread(target=stop, args=(5.0,), daemon=True, name="give-back"); back.start()
        while time.monotonic() - t0 < LEAVE_S:
            busy, reqs = RUN["busy"], len(S.REQS)
            if busy or reqs or back.is_alive(): calm = time.monotonic()
            elif time.monotonic() - calm >= CALM_S: break
            time.sleep(0.05)
        print("worker: leaving after %.1f s, %d runner(s) and %d request(s) still busy" % (time.monotonic() - t0, busy, reqs), flush=True)
    finally: os._exit(0)



WAKE_GAP_S = 0.05     # worker-event-wake: the shortest time between two ticks when names keep waking it (tuning)

def start(server, operator, tick=2.0):
    """called from brain-api's main(): one daemon thread; it does nothing until the core setting worker_on is true"""
    global S
    S = server
    w = Worker(str(uuid.UUID(operator)), tick)
    INST[:] = [w]                 # worker-seen: seen() reads its window and s.more
    threading.Thread(target=w.loop, daemon=True, name="worker").start()
    return w
