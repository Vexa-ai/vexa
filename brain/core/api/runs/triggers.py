"""Which automations a change starts, and what each is given to read."""

import time

from core.api.language import clock
from core.api.language import forms
from core.api.language import ops as core
from core.api.language import repeats
from core.api.language import pipeline as language_steps
from core.api.language import when_written as language_triggers
from core.api.language import when as language_when
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.records import nodes as records_revisions
from core.api.request import errors
from core.api.runs import chain as runs_chain
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import reach
from core.api.runs import rows
from core.api.runs import state as runs_state
from core.api.runs import step_kinds as runs_steps
from core.api.runs import window
from core.api.runs.trigger_reads import views, view_of, reads_trigger, see_enough   # cut into trigger_reads.py

ENQUEUE_WAITS = (0.25, 0.5, 1.0)   # seconds before each further try of a work item's write after a lock_wait (tuning)
STOPS_KEPT = 1024                  # chains whose last stop is remembered; past it, those older than a minute are forgotten


ON_OP = {"create": "node.create", "change": "node.edit", "end": "node.end", "unlink": "link.remove"}   # the core op that each `on` reads


def fire_key(ev):
    """What an event can be matched by, as fire() matches it: ("op", the core op) for a core fact, ("fact", its kind) for any other. None
    for one no automation can fire on: the worker's and the queue's own facts, but an answer."""
    b = ev["body"] if isinstance(ev.get("body"), dict) else {}
    if ev.get("source") in ("worker", "queue") and b.get("kind") != "answer": return None
    k = b.get("op") if ev.get("source") == "core" else b.get("kind")
    # Every key fire() matches is a string. A body is free JSON, so any other value matches nothing and is never hashed.
    if not isinstance(k, str): return None
    return ("op" if ev.get("source") == "core" else "fact", k)


def trigger_of(a, inp):
    """the trigger that queued a work item, {} when the automation or that trigger is not there"""
    t = records_nodes.body_of(view_of(a, inp) or {}).get("trigger")
    return t if isinstance(t, dict) else {}


def order_of(a, inp):
    """the key a work item runs in order under, one at a time: its trigger node, or, for a hook, its own event. One connection gets every
    hook sent to it, so keyed by that node they would all wait for each other; the items of one event still follow one another, as a step
    may need what an automation before it made of the same event. None for an item without a node (a schedule's slot)"""
    node = inp.get("node") if isinstance(inp.get("node"), str) else None
    if node is None or inp.get("on") != "fact" or not forms.is_int(inp.get("event")): return node
    t = trigger_of(a, inp)
    return "event:%d" % inp["event"] if t.get("on") == "fact" and t.get("fact_kind") == "hook" else node


def evented(autos, me=None):
    """the automations an event can fire, once for each such trigger; me: only those run as that identity"""
    return [v for a in autos.values() for v in views(a) if "on" in (records_nodes.body_of(v).get("trigger") or {})
            and (me is None or records_nodes.body_of(v)["run_as"] == me)]


def scheduled(a):
    """the automation with its schedule as its trigger (at most one of a list is one), or None"""
    return next((v for v in views(a) if language_triggers.is_schedule(records_nodes.body_of(v).get("trigger"))), None)


def fire_index(autos):
    """Made from the loaded automations: the event keys that some event automation can match, and "always" when one's trigger is not one of
    the kinds fire() checks (it is then asked about every event). A key here only means that fire() is called; fire() decides."""
    keys, always = set(), False
    for a in evented(autos):
        t = records_nodes.body_of(a)["trigger"]
        on = t.get("on")
        if on in ON_OP: keys.add(("op", ON_OP[on]))
        elif on == "fact" and isinstance(t.get("fact_kind"), str): keys.add(("fact", t["fact_kind"]))
        else: always = True
    return keys, always


def tick(w):
    """One turn of the triggers loop: the stream is read when a change was named, when the last read left some of it, and every CLAIM_S."""
    with w.lk: named, w.changed = w.changed or w.more, False
    if not named and w.L.up and time.monotonic() < w.next_read: return
    with w.reading:   # no schedules pass begins while the stream is read
        ok = figures.phase("triggers", w.triggers)
        if not ok:
            with w.lk: w.changed = w.dirty = True   # read again on the next turn
        w.caught_up = ok and not w.more
        if w.caught_up and w.put_off: w.put_off = False; w.wakes["schedules"].set()   # one that was put off takes its turn now
    w.next_read = time.monotonic() + runs_state.CLAIM_S


when_true = language_when.holds   # a when over ctx (record, prev, fact, answer, failure)


def when_at_read(when, fact):
    """A `when` that the trigger fact alone decides, read with the event, before any work item exists. The event's body is the stored fact's
    whole body, the one run() reads again (trigger_fact), and a fact is never edited. On an error the item is made and its run decides."""
    try: return when_true(when, {"fact": fact})
    except (outcomes.Refused, errors.Fail, TypeError, ValueError): return True


GONE = (403, 404, 410)   # a revision not visible, not there, or whose text is not kept: read as nothing, never tried again

class Triggers(window.Window, reach.Reach):
    """which automations a change starts: the window of the stream is read in runs/window.py, whom a run may reach is judged in
    runs/reach.py, and the firing is here"""
    evented, fire_key = staticmethod(evented), staticmethod(fire_key)

    def per_minute(s, by, take=False):
        """True when the starter `by` may queue one more item this minute (chain_work_per_minute). take: count it."""
        with s.pm_lk:   # several threads queue items
            t = time.monotonic(); q = [x for x in s.spent.get(by, ()) if t - x < 60.0]
            if take: q.append(t)
            if q: s.spent[by] = q
            else: s.spent.pop(by, None)
            return len(q) < loading.LIMS["chain_work_per_minute"] or take

    def enqueue(s, a, key, inp, depth, chain):
        # which trigger of a list; the key names the event alone, so two triggers that match one event give one run
        if "t" in a: inp = dict(inp, t=a["t"])
        k = "work:%s/%s" % (a["id"], key); iid = records_keys.key_id(s.wid, k)   # the worker's node at the item's key
        # Past the cap the item is not queued, and that is said on the automation and on the chain. An item already queued, met again when a
        # window is read twice, is no new work: it passes and counts nothing.
        # What a group's package starts counts for the group too, whoever set it off.
        by = [chain["by"]] + (["group %s" % a["place"]] if a.get("place") else [])
        full = next((x for x in by if not s.per_minute(x)), None)
        if full and not rows.read(s.wid, iid):
            why = "cap: %s queued %d work items in the last minute, the Limits record's chain_work_per_minute" % (full, loading.LIMS["chain_work_per_minute"])
            cause = runs_chain.item_cause(a["id"], a["rev"], iid, depth, inp.get("event"), chain)
            runs_state.bump("refused"); s.last_run(a["id"], {"automation_rev": a["rev"]}, iid, "refused", why, None, cause)
            s.stop_chain(chain, a["id"], iid, inp.get("node"), why, cause)
            return
        body = {"kind": "Work", "automation": a["id"], "automation_rev": a["rev"], "trigger": key, "input": inp, "depth": depth, "chain": chain}
        # A lock_wait on this small write is tried again here, not after a whole turn. A run's id is made from its key, so a second try is
        # the same write.
        for wait in ENQUEUE_WAITS + (None,):
            try: new = rows.queue(s.wid, a["id"], body); break
            except errors.Fail as f:
                if wait is None or (getattr(f, "extra", None) or {}).get("reason") != "lock_wait" or s.stop: raise
                time.sleep(wait)
        # a runner claims it
        if new:
            runs_state.bump("queued"); s.enq = True
            for x in by: s.per_minute(x, True)
            s.kick()

    def stop_chain(s, chain, aid, item, node, why, cause):
        """A loud stop: the chain's node (key chain:<id>, the worker's) filed in worker:stops, with a stop fact. A failure here is counted,
        never raised: the run fact (last_run) is written either way."""
        word = outcomes.reason_word(why, "refused"); runs_state.bump("stopped")
        t, k = time.monotonic(), (chain["id"], word)
        if t - s.stop_at.get(k, -1e9) < 60.0: return   # one stop fact a minute per chain and reason; the run facts say each
        # list(): runners stop chains too
        if len(s.stop_at) > STOPS_KEPT: s.stop_at = {x: y for x, y in list(s.stop_at.items()) if t - y < 60.0}
        try:
            r = runs_steps.act(s.wid, [{"op": "node", "key": "chain:%s" % chain["id"], "body": {"kind": "Chain", "chain": chain["id"], "by": chain["by"]}, "as": "c"}], cause)
            cid = r[0]["id"]
            try: runs_steps.act(s.wid, [{"op": "link", "src": cid, "dst": records_keys.key_id(s.op, "worker:stops"), "kind": "in"}], cause)
            except errors.Fail as f:
                if f.status != 409: runs_state.bump("errors")   # 409: filed already, by an earlier stop of this chain
            runs_steps.act(s.wid, [{"op": "fact", "node": cid, "body": {"kind": "stop", "reason": word, "why": str(why)[:500], "automation": str(aid),
                                                            "item": str(item), "node": str(node) if node else None, "at": clock.now_text()}, "source": "worker"}], cause)
            s.stop_at[k] = t   # stamped once filed: a failed filing is tried again on the next stop
        except errors.Fail: runs_state.bump("errors")

    def fidx(s):
        """fire_index of the automations loaded, made again whenever the set or a revision in it changed: load() puts a new set in place,
        and guard() puts the revision it checked into the set in place, so the key is the ids and their revisions."""
        a = dict(s.autos); k = tuple(sorted((i, n.get("rev")) for i, n in a.items()))
        if getattr(s, "_fidx_of", None) != k: s._fidx, s._fidx_of = fire_index(a), k
        return s._fidx

    def body_after(s, me, n, b):
        """the body the edit event b left on the node n, read as me: n's own when b made its current revision, else the body at b's
        revision, from the node's history. Not visible to me, not there or its text not kept (403, 404, 410): n's own body. Any other failure raises: it
        says nothing of the revision, and fire() is tried again (busy_past)."""
        if not forms.is_int(b.get("rev")) or b["rev"] == n.get("rev"): return records_nodes.body_of(n)
        try: return records_nodes.body_of(records_revisions.get_revision(me, n["id"], b["rev"]))
        except errors.Fail as e:
            if e.status not in GONE: raise   # refused for now, or any other failure: fire() is tried again
            runs_state.bump("errors")   # counted; the field change is judged against what can be read
            return records_nodes.body_of(n)

    @staticmethod
    def body_before(me, node, b):
        """the body the edit event b replaced on the node: the event's own prev, which the core gives whoever may change the record
        (core_edit_body) on an edit. Not given, or not a body: {}."""
        return records_nodes.body_of({"body": b.get("prev")})

    def busy_past(s, k, me, ev, f, autos=()):
        """fire() refused for now on the event k = (event id, run_as) -> True when it has now been refused FIRE_BUSY_TRIES turns running
        and for FIRE_BUSY_S since its first refusal: the automation it was matching (every automation left that the event could fire, when the read
        refused was the event's own node, which they share) gets a run filed as refused by the core, and the event is fired again at once without it.
        Else False, and the event is fired again on the next turn. Only a read cut off at its own bound is ever left out, and only past
        FIRE_BOUND_S, the longest a release holds its locks: one that waits for a lock or a busy database waits until it answers."""
        if not errors.for_now(f): return False
        if (getattr(f, "extra", None) or {}).get("reason") != "bound": runs_state.bump("busy_waits"); return False
        now = time.monotonic()
        b = s.fire_busy.setdefault(k, {"n": 0, "since": now, "skip": set()})
        b["n"] += 1
        a = s.firing
        if b["n"] < runs_state.FIRE_BUSY_TRIES or now - b["since"] < max(runs_state.FIRE_BUSY_S, runs_state.FIRE_BOUND_S) or a is None or a["id"] in b["skip"]: return False
        # the event's node is shared: every automation left that the event itself does not rule out (before_node), never one it could not fire
        left = [x for x in autos if x["id"] not in b["skip"] and Triggers.before_node(s, x, ev)] if s.firing_node else [a]
        b["n"] = 0
        for x in left:
            b["skip"].add(x["id"]); runs_state.bump("refused")
            print("worker: automation %s refused for now on event %s past its last try; filed as refused" % (x["id"], ev["id"]), flush=True)
            try:
                s.last_run(x["id"], {"automation_rev": x["rev"]}, x["id"], "refused", outcomes.BUSY % f.status, None,
                           runs_chain.item_cause(x["id"], x["rev"], x["id"], 1, chain=s.fresh("busy:%s:%s" % (x["id"], ev["id"]), me)))
            except errors.Fail: runs_state.bump("errors")   # the run fact is not written; the event goes on all the same
        return True

    def before_node(s, a, ev, count=False):
        """whether the event may fire automation a on what it says itself, before its node is read: the trigger's op, kind of fact,
        source and a when that the fact alone decides. count: a when that the fact decides against is counted (when_at_read)"""
        b = ev["body"] if isinstance(ev["body"], dict) else {}
        ab = records_nodes.body_of(a); t = ab["trigger"]
        if ev["source"] in ("worker", "queue") and b.get("kind") != "answer": return False   # run, cursor, lease: no trigger
        k = fire_key(ev)
        if t["on"] in ON_OP and k != ("op", ON_OP[t["on"]]): return False
        if t["on"] == "unlink" and "link" in t and b.get("kind") != t["link"]: return False
        if t["on"] == "fact" and k != ("fact", t["fact_kind"]): return False
        if t["on"] == "fact" and t["fact_kind"] == "hook" and not s.from_hook(ev["source"], ev["by"]): return False
        if t["on"] == "fact" and language_when.fact_only(ab.get("when")) and not when_at_read(ab["when"], b):
            if count: runs_state.bump("when_at_read")   # the trigger fact decides it and is never edited: no work item
            return False
        return True

    def fire(s, me, evs, autos=None, skip=None):
        """Queues one work item for each event read as run_as (me) that the trigger of an automation run as me names; the event's node is
        read, and its scope walked, as me. autos: those automations, when the caller has them; skip: ids of automations left out. A read
        refused for now raises, with s.firing the automation it was matching, and the event is fired again on the next turn: it is not taken
        for a node that does not match (busy_past bounds how often)."""
        if autos is None: autos = evented(s.autos, me)
        s.firing, s.firing_node = None, False
        for ev in evs if autos else []:
            b = ev["body"] if isinstance(ev["body"], dict) else {}
            cz = b.get("cause") if isinstance(b.get("cause"), dict) else {}
            depth = cz.get("depth", 0) if forms.is_int(cz.get("depth")) else 0
            chain = cz.get("chain") if runs_chain.valid_chain(cz.get("chain")) else None   # a write of a chain: the item goes on in it
            op = b.get("op") if ev["source"] == "core" else None
            n = after = before = None   # the event's node, the body its edit left and the one it replaced, each read once for all automations
            for a in autos:
                if skip and a["id"] in skip: continue
                s.firing = a
                ab = records_nodes.body_of(a); t = ab["trigger"]
                if not Triggers.before_node(s, a, ev, count=True): continue
                if n is None: s.firing_node = True; n = records_nodes.node_or_none(me, ev["node"]) or {}; s.firing_node = False   # read for all automations
                if records_nodes.body_of(n).get("kind") != t["kind"]: continue
                prev = {}
                if t["on"] == "change":
                    if before is None: before = s.body_before(me, ev["node"], b)
                    prev = before
                    if t.get("field"):
                        if after is None: after = s.body_after(me, n, b)
                        if prev.get(t["field"]) == after.get(t["field"]): continue
                who = None
                if "grant" in t:   # a person's own records
                    # The writes of run_as and of the worker never fire it. The operator's do: the operator is a person too.
                    if str(ev.get("by")) in (str(me), str(s.wid)): continue
                    who = s.grant_owner(me, ev["node"], n, t["grant"])
                    if not who: continue
                elif language_steps.is_account_scope(ab["scope"]):
                    if not s.in_account_scope(me, ev["node"], ab["scope"]["account"]): continue
                elif not s.in_scope(me, ev["node"], runs_steps.resolve(ab["scope"], {"run_as": me}, s.op)): continue
                # References only. The item is bookkeeping, so it carries no copy of the trigger fact or of the node's earlier body; run()
                # reads both as run_as.
                inp = {"node": ev["node"], "event": ev["id"], "on": t["on"]}
                if who: inp["person"] = who   # the person it fired for: the run checks owner and Grant again
                # An outside event starts a fresh chain, counted on whoever caused it. For a hook that is the node it landed on, not the one
                # identity that writes all hooks.
                if chain is None:
                    hook = ev["source"] != "core" and b.get("kind") == "hook"
                    chain = s.fresh("event:%s" % ev["id"], ev["node"] if hook else ev["by"])
                s.enqueue(a, "%s/%s" % (t["on"], ev["id"]), inp, depth + 1, chain)
