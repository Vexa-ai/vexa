"""The worker's window of the change stream: from the place it kept, at most a page of positions at a time, read once for each automation
identity, so what fires an automation is what its own identity may see. Its events are fired in position order (Triggers.fire, runs/
triggers.py); the place is kept after a window is read and fired whole, so a process that stops reads the window again and starts no run
twice (a run's id is made from its automation and the fact id, work/runs.sql)."""

import heapq
import time

from core.api.language import clock
from core.api.stream import changes
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.request import errors
from core.api.runs import figures
from core.api.runs import chain as runs_chain
from core.api.runs import loading
from core.api.runs import rows
from core.api.runs import state as runs_state
from core.api.runs import step_kinds as runs_steps

WINDOWS_S = 5.0   # while behind, windows are read in one turn until this many seconds have passed


def next_window(w):
    """the window after w: it begins at w's top"""
    return {"lo": w["hi"], "t": clock.now_text(), "hi": None}


def page_full(w):
    """whether the last read of w stopped at a page and the window may hold more"""
    return w["scan"][1] == runs_state.LIM


class Window:
    """the stream read a window at a time by the worker (a mixin of runs/triggers.py Triggers)"""

    def triggers(s):
        """Reads the stream one window at a time, the positions (lo, hi], once per automation identity AS that identity, and queues an item for each event
        a trigger names. A read takes LIM events; after READS_PER_TICK full reads of a window the next turn goes on in the same window, with
        no change named (s.more).

        Events fire in position order across identities, as one stream would give them: an event is fired only once every identity still
        reading has read past it. So an item queued for an earlier fact is never queued after one for a later fact, and a node that one
        automation writes is there before another writes into it.

        The window closes, and the next begins at its top, only when every identity has read its share and every event read is fired. A
        failure halfway fires the same events again; the item keys make the repeat write nothing. There is one window for all, and its top
        is the same for every caller, so an identity whose automation arrives later loses nothing and repeats nothing. The operator reads
        only its own: the window's marks, and whether worker:automations or an automation changed in the window; then the automations are
        read again before any event is matched.

        While behind (a window's top stopped before now), the next window is read in the same turn, until WINDOWS_S has passed. The
        schedules loop queues no slot meanwhile (s.caught_up), so events are not held back by new schedule items. A slot that came and went
        while behind is not queued late: the next pass queues the slot of its own time, once."""
        t0 = time.monotonic()
        s.tc = figures.new_tc()   # this turn's breakdown, this thread's own
        try:
            while s.window() and not s.stop and time.monotonic() - t0 < WINDOWS_S: pass
        finally:
            s.tc["ms"]["total"] = int((time.monotonic() - t0) * 1000)
            with runs_state.CL: figures.TRIG.clear(); figures.TRIG.update(s.tc)   # written once a turn; s.more stays set, so the next turn reads on

    def window(s):
        """One go at the current window -> True when it closed and the next is due at once; else False: caught up, held, or left at
        READS_PER_TICK (s.more says that the next turn reads on)."""
        with s.lk: s.more = False
        if getattr(s, "tc", None) is None: s.tc = figures.new_tc()   # a window read outside triggers() has its own breakdown
        if s.win is None:   # first: from the saved place, else from now
            s.win = s.first_window()
        w = s.win
        # "reading" is set last of what begins a window. A beginning that failed leaves none: the next turn begins the window again from the
        # same place, and tick() has the automations read again.
        if "reading" not in w:   # begin the window: its top, the automations as of it, the identities
            tq = time.monotonic()
            # about LIM facts a window, so a backlog is read window by window
            w["hi"], w["full"] = changes.top(s.op, w["lo"], runs_state.LIM)
            figures.trig_ms(s.tc, "top", tq); tq = time.monotonic()
            s.tc["windows"] += 1
            w["seen"] = 0
            with s.lk: d, s.dirty = s.dirty, False; why, s.why = (s.why or "other") if d else None, None; na, s.auto_named = s.auto_named, False
            try: lv = loading.live_ids(s.op)   # a Setup landed or ended since the last load: read again
            except Exception: lv, d, why = s.live, True, why or "setup"   # not read is not «unchanged»: everything is read again
            if lv != s.live and not d: d, why = True, "setup"
            if not d:   # worker:automations, "all" or a live Setup moved in the window
                ev = s.read_window(s.op, w, w["lo"], [s.coll, loading.EVERYONE] + sorted(s.live or ()), 1)
                if ev: d, why = True, "other" if ev[0].get("node") == s.coll else "setup"
            ids = s.readers(w, why if d else None, na)
            # read: a heap of (fact id, run_as, n, event), not fired yet
            w["after"] = {me: w["lo"] for me in ids}; w["reading"] = set(ids); w["read"] = []
            figures.trig_ms(s.tc, "prep", tq)
        tq = time.monotonic()
        hooks = [a for a in s.evented(s.autos) if records_nodes.body_of(a)["trigger"].get("on") == "fact" and records_nodes.body_of(a)["trigger"].get("fact_kind") == "hook"]
        # a window another process left held
        if s.held is None: f = s.newest(records_keys.key_id(s.op, "worker:stops"), "window_held", lambda f: f["source"] == "worker" and f.get("by") == s.wid, s.op); s.held = bool(f and f["body"].get("held") is True)
        if hooks and s.broker() is None:   # A hook cannot be judged without the hook writer's identity: the window is held.
            if not s.held and s.say_held(True, w["lo"]): s.held = True; print("worker: window held at %s: a hook automation is live and the hook writer's identity is unset" % w["lo"], flush=True); [s.last_run(a["id"], {"automation_rev": a["rev"]}, a["id"], "refused", "held: the hook writer's identity is unset; hook events wait", None, runs_chain.item_cause(a["id"], a["rev"], a["id"], 1, chain=s.fresh("held:%s" % a["id"], s.op))) for a in hooks]
            w["hi"] = None; w.pop("reading"); return False   # not closed: lo stays, said once; when the identity is set it goes on from here
        if s.held and s.say_held(False, w["lo"]): s.held = False   # a failed write is tried again on the next turn
        figures.trig_ms(s.tc, "held", tq)
        keys, always = s.fidx()
        ev_of = {}   # each identity's event automations, once a window pass
        reads = 0
        while True:
            if w["reading"]:   # the frontier: the lowest id an identity still reading has read to
                front = min(w["after"][me] for me in w["reading"])
            else: front = None
            tq = time.monotonic()
            try:   # a heap in (fact id, run_as) order
                while w["read"] and (front is None or w["read"][0][0] <= front):
                    _, me, _, ev = w["read"][0]
                    if me not in ev_of: ev_of[me] = s.evented(s.autos, me)
                    # only now: after a failure in fire() the event is fired again on the next turn
                    k = (ev["id"], me)
                    try: s.fire(me, [ev], ev_of[me], (s.fire_busy.get(k) or {}).get("skip"))
                    except errors.Fail as f:
                        if not s.busy_past(k, me, ev, f, ev_of[me]): raise
                        continue   # the automation refused past FIRE_BUSY_TRIES is filed and left out; the others are fired now
                    s.fire_busy.pop(k, None); heapq.heappop(w["read"])
                    s.tc["fired"] += 1
            finally: figures.trig_ms(s.tc, "fire", tq)
            if not w["reading"]: break
            if reads >= runs_state.READS_PER_TICK:
                with s.lk: s.more = True   # the window is not drained: the next turn reads on
                return False
            me = min(w["reading"], key=lambda x: (w["after"][x], x))   # the identity keeping the frontier lowest reads next
            tq = time.monotonic()
            evs = s.read_window(me, w, w["after"][me], None, runs_state.LIM)
            figures.trig_ms(s.tc, "read", tq)
            s.tc["reads"] += 1; s.tc["events"] += len(evs); s.tc["outside"] += sum(1 for e in evs if e.get("source") not in ("worker", "queue"))
            # An event no automation can match is never kept to fire. The batch is sorted out first and then queued whole, so nothing raises
            # halfway.
            keep = []
            for e in evs:
                if always or s.fire_key(e) in keys: keep.append(e)
                else: s.tc["dropped"] += 1
            for e in keep:   # n, a counter, so the heap never compares events
                s.hn = getattr(s, "hn", 0) + 1; heapq.heappush(w["read"], (e["pos"], me, s.hn, e))
            w["seen"] += sum(1 for e in evs if e.get("source") not in ("worker", "queue"))   # not the worker's own bookkeeping
            # Only a full read counts against READS_PER_TICK: a quiet window is read whole in one turn, however many identities there are.
            if page_full(w): w["after"][me] = w["scan"][0]; reads += 1
            else: w["reading"].discard(me)
        s.win = next_window(w)   # every identity's share is read and fired
        tq = time.monotonic()
        if w["seen"] and time.monotonic() >= s.next_save: s.keep_place()
        figures.trig_ms(s.tc, "place", tq)
        if w["full"]:
            with s.lk: s.more = True   # catching up: the next window is read next, in this turn or the next
        return bool(w["full"])

    def readers(s, w, why, named):
        """The automations read again, when something they depend on moved (why, or found here) -> the identities that read this window. named:
        a fact of the window named an automation."""
        grouped = s.groups_in(w)
        if not why and grouped[0]: why = "group"   # what a group's package brought was changed, or a group ended
        why = why or s.moved(w)   # a revision or an end of an automation or an identity
        if why: s.load(why); grouped = s.groups_in(w)   # by the list just read
        elif named:   # but nothing load() depends on moved: the worker's own run facts
            with runs_state.CL: runs_state.LOADS["skipped"] += 1
        # A group's automations read the window only when something happened in their collection, so groups where nothing did cost nothing.
        return sorted({records_nodes.body_of(a)["run_as"] for a in s.evented(s.autos) if not a.get("hand") or records_nodes.body_of(a)["scope"] in grouped[1]})

    def groups_in(s, w):
        """what the window holds for the automations of groups: changes.groups_touched over their collections"""
        scopes = sorted({records_nodes.body_of(a)["scope"] for a in s.evented(s.autos) if a.get("hand")})
        return changes.groups_touched(s.wid, w["lo"], w["hi"], scopes)

    def moved(s, w):
        """Why the automations must be read again before this window fires (automation, identity); None when nothing load() depends on
        moved. The key is each automation's and run_as identity's (rev, ended), one read by id (load_key). A fact on an automation, such as
        its run fact, changes no revision, so the worker's own writes never make it read everything again. Without a key (its read failed),
        the window's facts on the automations decide, the worker's own left out; an identity is not read there, as the operator reads facts
        only on its own configuration."""
        k = None
        if s.key is not None:
            k = loading.load_key(s.op, set(s.key) | s.idents)   # a failed read raises: the window is tried again, never judged unread
            if k is not None and not {i for i, a in list(s.autos.items()) if not a.get("hand")} <= set(k): k = None   # an automation the operator read is not there: decide by the facts
        if k is not None:
            diff = {i for i in set(k) | set(s.key) if k.get(i) != s.key.get(i)}
            if not diff: return None
            return "identity" if diff <= s.idents else "automation"
        own = lambda e: e.get("source") in ("worker", "queue") and str(e.get("by")) == str(s.wid)
        nodes, after = sorted((s.known - set(s.live or ())) | set(s.autos)), w["lo"]   # the operator reads facts only on its own configuration
        if not nodes: return None
        for _ in range(runs_state.READS_PER_TICK):
            evs = s.read_window(s.op, w, after, nodes, runs_state.LIM)
            for e in evs:
                if not own(e): return "automation"
            if not page_full(w): return None
            after = w["scan"][0]
        return "automation"   # more than READS_PER_TICK pages of the worker's own facts: read again

    def first_window(s):
        """the first window of a process: after the kept place, else from now. Positions go with the facts, so on a carried base or a
        copy brought back elsewhere the worker goes on from its own place"""
        pos = s.kept_place()
        return {"lo": changes.mark(s.op) if pos is None else pos, "t": clock.now_text(), "hi": None}

    def read_window(s, caller, w, after, nodes, lim):
        """one read of the window (after, w's top] as caller; where it got to and how many positions it read is kept in w["scan"]"""
        evs, upto, n, dropped = changes.page(caller, after, w["hi"], nodes, lim)
        w["scan"] = (upto if upto is not None else after, n)
        if dropped:   # the worker stood still past the stream's term: what went is said, never passed over in silence
            runs_state.bump("errors"); print("worker: positions after %s went past the stream's term before they were read" % after, flush=True)
        return evs

    # The stream_place the worker keeps on worker:place, in run_kept (work/runs.sql). None only when none was ever kept: a read refused for
    # now raises, as starting from now would skip what changed since.
    def kept_place(s):
        """the position the worker kept, where it keeps it (run_kept), or None"""
        k = rows.kept_at(s.wid, s.place, "stream_place")
        pos = (k or {}).get("body", {}).get("pos")
        return pos if type(pos) is int else None

    def keep_place(s):   # Makes worker:place once, then records the next window's bottom. A failure is counted, never raised.
        try:
            if not s.place_made:
                runs_steps.act(s.wid, [{"op": "node", "key": "worker:place", "body": {"kind": "StreamPlace", "name": "Worker stream place"}}]); s.place_made = True
            at = {"kind": "stream_place", "pos": s.win["lo"]}
            loading.record(s.wid, s.place, at, None)
        except Exception as e:
            runs_state.bump("errors"); print("worker: the stream place was not kept (%s)" % type(e).__name__, flush=True)
            s.next_save = time.monotonic() + runs_state.CLAIM_S; return
        s.next_save = time.monotonic() + loading.LIMS["place_save_s"]   # the Limits record, read by on() before any window is read

    # Says when a window is first held and when it is let go, once each, on worker:stops, the operator's node, which the worker may change
    # and the operator reads. True when it was written.
    def say_held(s, held, lo):
        try:
            loading.record(s.wid, records_keys.key_id(s.op, "worker:stops"), {"kind": "window_held", "held": held, "since_place": lo, "since_at": clock.now_text(), "why": "the hook writer's identity is unset" if held else None}, None); return True
        except Exception as e: runs_state.bump("errors"); print("worker: the held window was not recorded (%s)" % type(e).__name__, flush=True); return False

