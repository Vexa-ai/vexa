"""Which automations a change starts, and what each is given to read."""

import heapq
import json
import time
import traceback

from core.api.connections import broker as connections_broker
from core.api.connections import calls
from core.api.connections import grants
from core.api.language import clock
from core.api.language import forms
from core.api.language.ops import core
from core.api.language import repeats
from core.api.language import steps as language_steps
from core.api.language import triggers as language_triggers
from core.api.language import when as language_when
from core.api.records import changes
from core.api.records import find
from core.api.records import keys as records_keys
from core.api.records import nodes as records_nodes
from core.api.records import search
from core.api.request import errors
from core.api.runs import by_position
from core.api.runs import chain as runs_chain
from core.api.runs import figures
from core.api.runs import loading
from core.api.runs import outcomes
from core.api.runs import rows
from core.api.runs import state as runs_state
from core.api.runs import steps as runs_steps

ENQUEUE_WAITS = (0.25, 0.5, 1.0)   # seconds before each further try of a work item's write after a lock_wait (tuning)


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


def views(a):
    """an automation's node once for each of its triggers, its body with that one trigger and `t` its place in the list; a node whose
    automation has a single trigger is itself"""
    b = records_nodes.body_of(a)
    if not isinstance(b.get("trigger"), list): return [a]
    return [dict(a, body=v, t=i) for i, v in enumerate(language_triggers.views(b))]


def view_of(a, inp):
    """the automation as the trigger that queued a work item left it (the item's input names its place, `t`); None when it has no such trigger"""
    b = records_nodes.body_of(a) if isinstance(a, dict) else {}
    if not isinstance(b.get("trigger"), list): return a
    v = language_triggers.view(b, (inp or {}).get("t") if isinstance(inp, dict) else None)
    return None if v is None else dict(a, body=v, t=inp["t"])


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


def reads_trigger(ab):
    """the automation's steps name the trigger node or copy from record, prev or fact"""
    def walk_(x):
        if isinstance(x, dict):
            if "copy" in x and isinstance(x["copy"], str) and x["copy"] != "cursor" and x["copy"].split(".")[0] not in repeats.ROOTS: return True
            if any(p.split(".")[0] not in repeats.ROOTS for p in core.paths(x)): return True   # an op tree's get is a copy
            if any(k in ("on", "in", "src", "dst", "to") and v == "record" for k, v in x.items()): return True
            return any(walk_(v) for v in x.values())
        if isinstance(x, list): return any(walk_(v) for v in x)
        return False
    return walk_(ab.get("steps")) or walk_(ab.get("on_fail"))


def see_enough(tr, held, ctx, person):
    """True when `see` is enough on the node a request works on: only under a grant trigger or a for_each.grant schedule, and only when that
    node is the matched person's own Person and the request is made `as` that person (sign-in gives run_as `see` on it). Any other node
    still needs change. ctx.trigger.person is set by run() only after grant_owner found that person again with their Grant good, and
    check_grant reads the Grant again before each send."""
    fe = tr.get("for_each") if isinstance(tr.get("for_each"), dict) else {}
    return bool(held) and bool(tr.get("grant") or fe.get("grant")) and held == (ctx.get("trigger") or {}).get("person") == person



def frm_of(w):
    """the last fact id read of the window's first transaction where the window begins inside it, else 0"""
    return int(w["lo"]) if w.get("pos") else int(w.get("frm") or 0)   # by position: the window's bottom


def next_window(w):
    """the window after w: at w's top, or, where w ended inside its transaction, after w's last fact there"""
    if w.get("pos"): return by_position.following(w)
    if w.get("upto") is not None: return {"lo": w["lo"], "frm": w["upto"], "t": w["th"], "hi": None}
    return {"lo": w["hi"], "frm": 0, "t": w["th"], "hi": None}

class Triggers:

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
        if full and not rows.read(s.wid, s.op, iid):
            why = "cap: %s queued %d work items in the last minute, the Limits record's chain_work_per_minute" % (full, loading.LIMS["chain_work_per_minute"])
            cause = runs_chain.item_cause(a["id"], a["rev"], iid, depth, inp.get("event"), chain)
            runs_state.bump("refused"); s.last_run(a["id"], {"automation_rev": a["rev"]}, iid, "refused", why, None, cause)
            s.stop_chain(chain, a["id"], iid, inp.get("node"), why, cause)
            return
        body = {"kind": "Work", "automation": a["id"], "automation_rev": a["rev"], "trigger": key, "input": inp, "depth": depth, "chain": chain}
        if runs_state.EVERYWHERE and order_of(a, inp): body["order"] = order_of(a, inp)
        # A lock_wait on this small write is tried again here, not after a whole turn. A run's id is made from its key, so a second try is
        # the same write.
        for wait in ENQUEUE_WAITS + (None,):
            try: new = rows.queue(s.wid, a["id"], body); break
            except errors.Fail as f:
                if wait is None or (getattr(f, "extra", None) or {}).get("reason") != "lock_wait" or s.stop: raise
                time.sleep(wait)
        # a runner claims it
        if new: runs_state.bump("queued"); s.enq = True; [s.per_minute(x, True) for x in by]; s.kick()

    def stop_chain(s, chain, aid, item, node, why, cause):
        """A loud stop: the chain's node (key chain:<id>, the worker's) filed in worker:stops, with a stop fact. A failure here is counted,
        never raised: the run fact (last_run) is written either way."""
        word = outcomes.reason_word(why, "refused"); runs_state.bump("stopped")
        t, k = time.monotonic(), (chain["id"], word)
        if t - s.stop_at.get(k, -1e9) < 60.0: return   # one stop fact a minute per chain and reason; the run facts say each
        # list(): runners stop chains too
        if len(s.stop_at) > 4 * len(s.spent) + 64: s.stop_at = {x: y for x, y in list(s.stop_at.items()) if t - y < 60.0}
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

    def in_scope(s, me, nid, scope):
        """The node is `in` scope within scope_hops hops (Limits record), walked as run_as (me): only through nodes run_as may see.
        A walk refused for now raises, here and in the two checks below: it does not say that the node is outside."""
        try: w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(loading.LIMS["scope_hops"])], "lim": [str(loading.LIMS["scope_nodes"])],
                                   "ended": ["1"]})   # structure, ended or not
        except errors.Fail as f:
            errors.raise_busy(f)
            return False
        return scope in {r["id"] for r in w.get("results", [])}

    def in_account_scope(s, me, nid, key):
        """Scope {account: <key>}: nid is `in` (within scope_hops hops, walked as run_as, as in_scope) the node at <key> in some person's
        own account group's key space, and run_as holds that node through an account.right:<key>:<group> that the landed declarations name:
        a live see or change from that group on the node, where run_as is that group or a member of it. Each is read as run_as. The match is
        the id worked out from the person's group and the key, never an id read from a field. No account.new:<key> landed, or no
        account.right on it: nothing is in scope.

        The person is only a candidate: the collection's last writer. A collection last edited by anyone else does not match, and its
        records fire nothing until its person writes it again."""
        groups = s.account_rights(key)
        if not groups: return False
        lst, mine = str(loading.LIMS["list_nodes"]), None
        try: w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": [str(loading.LIMS["scope_hops"])], "lim": [str(loading.LIMS["scope_nodes"])],
                                   "ended": ["1"]})
        except errors.Fail as f:
            errors.raise_busy(f)
            return False
        for r in w.get("results", []):
            c = records_nodes.node_or_none(me, r["id"]); p = c and c.get("by")
            if not p or not connections_broker.in_key_space(r["id"], connections_broker.account_group_of(str(p)), key): continue
            held = set()
            for k in ("see", "change"):   # the holders of a live right on this account's node that run_as sees
                try: held |= {x["id"] for x in search.walk(me, {"node": [r["id"]], "kind": [k], "dir": ["in"], "depth": ["1"], "lim": [lst]}).get("results", [])}
                except errors.Fail as f:
                    errors.raise_busy(f)
            if not held & groups: continue   # this account does not grant the declared right
            if mine is None: mine = runs_steps.own_groups(me)   # run_as and its groups (core_groups), not a walk from its own node
            if held & groups & mine: return True
        return False

    def account_rights(s, key):
        """The groups an account.right:<key>:<group> {kind: see|change} names, when account.new:<key> is landed too -> a set of ids, empty
        when there are none. The landed declarations are read again at most once a minute."""
        t = time.monotonic()
        if getattr(s, "decl_at", None) is None or t - s.decl_at >= 60.0:
            s.decl = calls.declared_now(); s.decl_at = t
        d = s.decl or {}
        if not isinstance(d.get("account.new:%s" % key), dict): return set()
        pre = "account.right:%s:" % key
        return {k[len(pre):] for k, v in d.items() if k.startswith(pre) and forms.UUID.match(k[len(pre):])
                and isinstance(v, dict) and v.get("kind") in ("see", "change")}

    def grant_owner(s, me, nid, n, connection):
        """For a grant trigger: the person whose records nid is -> their id, or None. run_as must see the node. The person is the node
        itself when it is a Person; else the one Person whose own collection the node is filed `in`: at a key new_account declares, in their
        own group's key space, last written by them. More than one such person: None. That person's Grant grant:<connection>:<run_as> must
        be good now (grant_problem). Who wrote the node itself is not checked. A read refused for now raises: it does not say that there is
        no such person."""
        if not n: return None
        try:
            if records_nodes.body_of(n).get("kind") == "Person": owners = {str(nid)}
            else:
                w = search.walk(me, {"node": [nid], "kind": ["in"], "dir": ["out"], "depth": ["1"], "lim": [str(loading.LIMS["list_nodes"])]})
                owners, keys = set(), None   # read as run_as: only through collections run_as may see
                for r in w.get("results", []):
                    c = records_nodes.node_or_none(me, r["id"]); p = c and c.get("by")
                    if not p: continue
                    g, keys = s.own_space(str(p), keys)
                    if any(connections_broker.in_key_space(r["id"], g, k) for k in keys): owners.add(str(p))
            if len(owners) != 1: return None
            p = owners.pop()
            return p if s.grant_good(p, connection, me) else None
        except errors.Fail as f:
            errors.raise_busy(f)
            return None

    def own_space(s, p, keys=None):
        """Person p's own group and the keys declared in its key space (keys: already read)."""
        return connections_broker.account_group_of(p), keys if keys is not None else [e["key"] for e in grants.new_account(now=True)]

    def grant_good(s, p, connection, me):
        """p's Grant grant:<connection>:<run_as>, read as the operator, is good now (grant_problem). One check for the grant trigger and
        for_each.grant."""
        g = records_nodes.node_or_none(s.op, grants.grant_of(p, connection, me), ["grant"])
        return not grants.grant_problem(g, (g or {}).get("facts", []), p, connection, me, s.broker())

    def grant_persons(s, me, connection, cursor=None):
        """For for_each.grant: one read of the Grants of that connection and automation that the operator sees (find: live nodes only) ->
        (their writers, the next cursor or None). They are candidates only: each is checked with grant_good when visited."""
        where = {"all": [{"path": "record.connection", "op": "eq", "value": connection}, {"path": "record.automation", "op": "eq", "value": me}]}
        q = {"kind": ["Grant"], "where": [json.dumps(where, separators=(",", ":"))], "lim": [str(loading.LIMS["list_nodes"])], "fields": ["kind"]}
        if cursor: q["cursor"] = [cursor]
        f = find.find(s.op, q)
        out = []
        for r in f.get("results", []):
            p = str(r.get("by") or "")
            if forms.UUID.match(p) and p not in out: out.append(p)
        return out, f.get("cursor")

    def triggers(s):
        """Reads the stream one window at a time, [lo, hi), once per automation identity AS that identity, and queues an item for each event
        a trigger names. A read takes LIM events; after READS_PER_TICK full reads of a window the next turn goes on in the same window, with
        no change named (s.more).

        Events fire in fact id order across identities, as one stream would give them: an event is fired only once every identity still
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
        if "reading" not in s.win:   # the way the stream is read now; what was kept is used once
            kept, s.kept_body = getattr(s, "kept_body", None), None
            s.win = by_position.moved(s.op, s.win, kept)
        w = s.win
        # "reading" is set last of what begins a window. A beginning that failed leaves none: the next turn begins the window again from the
        # same place, and tick() has the automations read again.
        if "reading" not in w:   # begin the window: its top, the automations as of it, the identities
            tq = time.monotonic()
            # about LIM facts a window, so a backlog is read window by window
            w["hi"], w["th"], w["full"] = by_position.top(s.op, w, runs_state.LIM)
            s.cut_window(w)
            figures.trig_ms(s.tc, "top", tq); tq = time.monotonic()
            s.tc["windows"] += 1
            w["seen"] = 0
            with s.lk: d, s.dirty = s.dirty, False; why, s.why = (s.why or "other") if d else None, None; na, s.auto_named = s.auto_named, False
            try: lv = loading.live_ids(s.op)   # a Setup landed or ended since the last load: read again
            except Exception: lv = s.live   # a failed read is no change: the next window reads again
            if lv != s.live and not d: d, why = True, "setup"
            if not d:   # worker:automations, "all" or a live Setup moved in the window
                ev = s.read_window(s.op, w, frm_of(w), [s.coll, loading.EVERYONE] + sorted(s.live or ()), 1)
                if ev: d, why = True, "other" if ev[0].get("node") == s.coll else "setup"
            ids = s.readers(w, why if d else None, na)
            # read: a heap of (fact id, run_as, n, event), not fired yet
            w["after"] = {me: frm_of(w) for me in ids}; w["reading"] = set(ids); w["read"] = []
            figures.trig_ms(s.tc, "prep", tq)
        tq = time.monotonic()
        hooks = [a for a in evented(s.autos) if records_nodes.body_of(a)["trigger"].get("on") == "fact" and records_nodes.body_of(a)["trigger"].get("fact_kind") == "hook"]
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
                    if me not in ev_of: ev_of[me] = evented(s.autos, me)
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
                if always or fire_key(e) in keys: keep.append(e)
                else: s.tc["dropped"] += 1
            for e in keep:   # n, a counter, so the heap never compares events
                s.hn = getattr(s, "hn", 0) + 1; heapq.heappush(w["read"], (by_position.key(e), me, s.hn, e))
            w["seen"] += sum(1 for e in evs if e.get("source") not in ("worker", "queue"))   # not the worker's own bookkeeping
            # Only a full read counts against READS_PER_TICK: a quiet window is read whole in one turn, however many identities there are.
            if by_position.full(w, evs, runs_state.LIM): w["after"][me] = by_position.last(w, evs); reads += 1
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
        return sorted({records_nodes.body_of(a)["run_as"] for a in evented(s.autos) if not a.get("hand") or records_nodes.body_of(a)["scope"] in grouped[1]})

    def groups_in(s, w):
        """what the window holds for the automations of groups: changes.groups_touched over their collections"""
        scopes = sorted({records_nodes.body_of(a)["scope"] for a in evented(s.autos) if a.get("hand")})
        return changes.groups_touched(s.wid, w, frm_of(w), scopes)

    def moved(s, w):
        """Why the automations must be read again before this window fires (automation, identity); None when nothing load() depends on
        moved. The key is each automation's and run_as identity's (rev, ended), one read by id (load_key). A fact on an automation, such as
        its run fact, changes no revision, so the worker's own writes never make it read everything again. Without a key (its read failed),
        the window's facts on the automations decide, the worker's own left out; an identity is not read there, as the operator reads facts
        only on its own configuration."""
        k = None
        if s.key is not None:
            try: k = loading.load_key(s.op, set(s.key) | s.idents)
            except Exception: k = None
            if k is not None and not {i for i, a in list(s.autos.items()) if not a.get("hand")} <= set(k): k = None   # an automation the operator read is not there: decide by the facts
        if k is not None:
            diff = {i for i in set(k) | set(s.key) if k.get(i) != s.key.get(i)}
            if not diff: return None
            return "identity" if diff <= s.idents else "automation"
        own = lambda e: e.get("source") in ("worker", "queue") and str(e.get("by")) == str(s.wid)
        nodes, after = sorted((s.known - set(s.live or ())) | set(s.autos)), frm_of(w)   # the operator reads facts only on its own configuration
        if not nodes: return None
        for _ in range(runs_state.READS_PER_TICK):
            evs = s.read_window(s.op, w, after, nodes, runs_state.LIM)
            for e in evs:
                if not own(e): return "automation"
            if not by_position.full(w, evs, runs_state.LIM): return None
            after = by_position.last(w, evs)
        return "automation"   # more than READS_PER_TICK pages of the worker's own facts: read again

    def first_window(s):
        """the first window of a process: from the kept place (a transaction, and the last fact id read of it where a window ended inside
        it), else from now; a brain restored from a copy is found first, so that the copy's history never comes as news (core_stream_restored)"""
        lo, t = changes.mark(s.op); p, frm = s.kept_at()
        if rows.restored(s.wid, p): print("worker: this brain was restored from a copy; its history is kept out of the stream", flush=True)
        if p and int(p) <= int(lo): return {"lo": p, "frm": frm, "t": t, "hi": None}
        return {"lo": lo, "frm": 0, "t": t, "hi": None}

    def cut_window(s, w):
        """Where a window just begun ends. One that begins inside a transaction (frm: the last fact id read of it), or whose first
        transaction alone fills a window, ends inside it: the window is that transaction, up to the LIM-th fact after frm (upto), and the
        next window begins there. Otherwise a full window whose last transaction alone holds a window of facts or more leaves it to the
        next window, which is then that transaction alone."""
        w["upto"] = None
        if w.get("pos"): return   # a window by position ends anywhere: nothing to cut
        lo, frm, one = int(w["lo"]), frm_of(w), str(int(w["lo"]) + 1)
        if frm or (w["full"] and int(w["hi"]) == lo + 1):
            more = w["full"] or int(w["hi"]) > lo + 1
            w["hi"] = one
            w["upto"] = changes.cut(s.op, w["lo"], frm, runs_state.LIM)
            w["full"] = more or w["upto"] is not None
        elif w["full"] and int(w["hi"]) - 1 > lo and changes.cut(s.op, str(int(w["hi"]) - 1), 0, runs_state.LIM) is not None:
            w["hi"] = str(int(w["hi"]) - 1)

    def read_window(s, caller, w, after, nodes, lim):
        """one read of the window as caller, ended inside its transaction where cut_window cut it"""
        if w.get("pos"): return by_position.read(caller, w, after, nodes, lim)
        if w.get("upto") is None: return changes.window(caller, w["lo"], w["hi"], w["t"], after, nodes, lim)
        return changes.part(caller, w["lo"], after, w["upto"], nodes, lim)

    # The newest stream_place on the worker's worker:place; while it has none, the operator's last, from before the worker had its own
    # identity. None only when neither was ever kept: a read refused for now raises, as starting from now would skip what changed since.
    def kept_place(s): return s.kept_at()[0]

    def kept_at(s):
        """(the kept place's transaction, the last fact id read of it, 0 when the window began at the transaction's start), or (None, 0). A
        place kept before windows were cut has no `after`: it begins at its transaction's start"""
        ok = lambda by: (lambda f: f["source"] == "worker" and f.get("by") == by and str(f["body"].get("lo", "")).isdigit())
        f = s.newest(s.place, "stream_place", ok(s.wid), s.wid) or s.newest(s.place_op, "stream_place", ok(s.op))
        if not f: return None, 0
        s.kept_body, a = f["body"], f["body"].get("after")
        return f["body"]["lo"], a if type(a) is int and a > 0 else 0

    def keep_place(s):   # Makes worker:place once, then records the next window's bottom. A failure is counted, never raised.
        try:
            if not s.place_made:
                runs_steps.act(s.wid, [{"op": "node", "key": "worker:place", "body": {"kind": "StreamPlace", "name": "Worker stream place"}}]); s.place_made = True
            at = {"kind": "stream_place", "lo": s.win["lo"]}
            if s.win.get("frm"): at["after"] = s.win["frm"]
            if s.win.get("pos"): at.update(by_position.place(s.wid, s.win))   # the window begins inside its transaction, after this fact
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

    def fidx(s):
        """fire_index of the automations loaded, made again whenever the set or a revision in it changed: load() puts a new set in place,
        and guard() puts the revision it checked into the set in place, so the key is the ids and their revisions."""
        a = dict(s.autos); k = tuple(sorted((i, n.get("rev")) for i, n in a.items()))
        if getattr(s, "_fidx_of", None) != k: s._fidx, s._fidx_of = fire_index(a), k
        return s._fidx

    def body_after(s, me, n, b):
        """the body the edit event b left on the node n, read as me: n's own when b made its current revision, else the body at b's
        revision, from the node's history. Not readable there (not kept, me holds no change, or the read failed): n's own body. A read
        refused for now raises: it says nothing of the revision, and fire() is tried again (busy_past)."""
        if not forms.is_int(b.get("rev")) or b["rev"] == n.get("rev"): return records_nodes.body_of(n)
        try: return records_nodes.body_of(records_nodes.get_revision(me, n["id"], b["rev"]))
        except Exception as e:
            errors.raise_busy(e)
            return records_nodes.body_of(n)   # a database error too: the event is still fired, as before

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
        op = b.get("op") if ev["source"] == "core" else None
        ab = records_nodes.body_of(a); t = ab["trigger"]
        if t["on"] == "create" and op != "node.create": return False
        if t["on"] == "change" and op != "node.edit": return False
        if t["on"] == "end" and op != "node.end": return False
        if t["on"] == "unlink" and (op != "link.remove" or ("link" in t and b.get("kind") != t["link"])): return False
        if t["on"] == "fact" and (ev["source"] == "core" or b.get("kind") != t["fact_kind"]): return False
        if ev["source"] in ("worker", "queue") and b.get("kind") != "answer": return False   # run, cursor, lease: no trigger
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
            n = after = None   # the event's node and the body its edit left, each read once for all automations
            for a in autos:
                if skip and a["id"] in skip: continue
                s.firing = a
                ab = records_nodes.body_of(a); t = ab["trigger"]
                if not Triggers.before_node(s, a, ev, count=True): continue
                if n is None: s.firing_node = True; n = records_nodes.node_or_none(me, ev["node"]) or {}; s.firing_node = False   # read for all automations
                if records_nodes.body_of(n).get("kind") != t["kind"]: continue
                # the worker's own items fire nothing, nor the operator's from before the worker had its own identity
                if records_nodes.body_of(n).get("kind") == "Work" and n.get("by") in (s.wid, s.op): continue
                prev = {}
                if t["on"] == "change":
                    try: prev = json.loads(b.get("prev") or "{}")
                    except (ValueError, TypeError): prev = {}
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

    def connections_pass(s):
        """The worker's passes over the connections: first the declared rights, then grants.sight_net, which takes back the sight a Grant
        gave when it ended before its expiry (at most once in SIGHT_S, in bounded passes). A failure is printed, and a later turn tries
        again; a net whose reads failed is due at the next turn, not SIGHT_S later."""
        try:
            r = grants.declared_pass()   # rights newly declared reach every Person
            s.again_due = s.again_due or bool(r and r.get("added"))
            if s.again_due: s.again(outcomes.RIGHTS_WORD); s.again_due = False   # one that failed halfway is done again on the next turn
        except Exception: traceback.print_exc()
        try: grants.sight_net()
        except Exception as e:
            if errors.for_now(e): print("worker: the sight net was refused for now; due again at the next turn", flush=True)
            else: traceback.print_exc()
WINDOWS_S = 5.0   # while behind, windows are read in one turn until this many seconds have passed
